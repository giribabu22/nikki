from __future__ import annotations

import hashlib
import http.client
import subprocess
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from nikki.ai import local_llm_server as srv
from nikki.ai import ollama_manager as om
from nikki.ai import threads
from nikki.ai.agenda import Agenda
from nikki.companion.daily import LaptopUptimeWatcher, SessionTracker
from nikki.core import resources
from nikki.mind import triggers
from nikki.mind.suggestions import Suggestion, SuggestionLog

NOON = datetime(2026, 12, 28, 12, 0).timestamp()
NIGHT = datetime(2026, 12, 28, 3, 0).timestamp()
MIN = 60.0


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(at=NOON)
    monkeypatch.setattr(time, "time", lambda: now.at)
    return now


@pytest.fixture
def state(tmp_path):
    return SimpleNamespace(muted=False, agenda=Agenda(), suggestions=SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json"))


def _offer(state, kind="break_offer", ttl=1200.0):
    return triggers.propose_logged(state, kind, "Break?", 0.6, ttl, "work", threads.BREAK_OFFER)


def test_def10_a_daytime_offer_is_still_made(state, clock):
    assert _offer(state) is True and len(state.agenda.pending(clock.at)) == 1


@pytest.mark.parametrize("hour,allowed", [(0, False), (3, False), (5, False), (6, True), (23, True)])
def test_def10_live_offers_respect_quiet_hours(state, clock, hour, allowed):
    clock.at = datetime(2026, 12, 28, hour, 30).timestamp()
    assert _offer(state) is allowed
    assert len(state.suggestions._rows) == int(allowed)


def test_def10_two_kinds_do_not_stack_inside_the_global_gap(state, clock):
    assert _offer(state, "break_offer") is True
    clock.at += 5 * MIN
    assert _offer(state, "long_session") is False
    clock.at += 20 * MIN
    assert _offer(state, "long_session") is True


def test_def10_an_offer_nobody_saw_does_not_start_a_cooldown(state, clock):
    assert _offer(state, ttl=5 * MIN) is True
    clock.at += 6 * MIN
    assert state.suggestions.blocked("break_offer", clock.at) is None
    assert _offer(state) is True
    assert state.suggestions._rows[0]["outcome"] == "not_shown"


def test_def10_an_unseen_keyed_offer_may_be_made_again(state, clock):
    log = state.suggestions
    sid = log.record_proposed(Suggestion("meeting_prep", "x", 0.5, key="standup", ttl_s=60.0), clock.at)
    clock.at += 21 * MIN
    assert log.blocked("meeting_prep", clock.at, key="standup") is None
    seen = log.record_proposed(Suggestion("meeting_prep", "x", 0.5, key="standup", ttl_s=60.0), clock.at)
    log.mark_shown(seen, clock.at)
    clock.at += 21 * MIN
    assert log.blocked("meeting_prep", clock.at, key="standup") == "already_offered"
    assert sid != seen


def test_def10_a_waiting_or_seen_offer_still_counts(state, clock):
    log = state.suggestions
    sid = log.record_proposed(Suggestion("break_offer", "x", 0.5, ttl_s=1200.0), clock.at)
    assert log.blocked("focus_offer", clock.at + 10 * MIN) == "global_gap"
    log.mark_shown(sid, clock.at)
    assert log.blocked("break_offer", clock.at + 30 * MIN) == "kind_gap"


def test_def10_a_held_long_session_alert_comes_back(tmp_path, monkeypatch):
    from nikki.companion import session_watch

    monkeypatch.setattr(session_watch, "is_screen_locked", lambda: False)
    tick = SimpleNamespace(at=1000.0)
    monkeypatch.setattr(time, "monotonic", lambda: tick.at)
    fired = []
    unlocked = time.time() - 9 * 3600
    watcher = LaptopUptimeWatcher(SimpleNamespace(publish=lambda name, **k: fired.append(name)),
                                  tmp_path / "l.json", threshold_hours=5, uptime_fn=lambda: unlocked)
    watcher.check()
    watcher.check()
    assert fired == ["long_session"]
    watcher.retry_later()
    watcher.check()
    assert fired == ["long_session"]
    tick.at += 15 * MIN
    watcher.check()
    assert fired == ["long_session"] * 2


def test_def10_a_held_break_offer_returns_in_minutes_not_hours():
    published = []
    tracker = SessionTracker(bus=SimpleNamespace(publish=lambda name, **k: published.append(name)), interval_min=90, path=None)
    tracker.retry_later()
    for _ in range(14):
        tracker.tick(paused=False)
    assert published == []
    tracker.tick(paused=False)
    assert published == ["break_suggested"]


@pytest.mark.parametrize("ram,free,vram_total,vram_free,low,limit", [
    (4, 3, 0, 0, None, 1), (8, 5, 8192, 8000, None, 1), (16, 6, 0, 0, None, 1), (16, 10, 8192, 7000, None, 2),
    (32, 20, 0, 0, None, 2), (32, 20, 8192, 7000, None, 2), (32, 20, 8192, 3000, None, 1), (32, 5, 24576, 24000, None, 1),
    (32, 20, 0, 0, True, 1), (32, None, 0, 0, None, 1), (0, 0, 0, 0, None, 1),
])
def test_def12_a_second_model_needs_free_memory(ram, free, vram_total, vram_free, low, limit):
    profile = resources.execution_profile_for(ram, free, vram_total_mb=vram_total, vram_free_mb=vram_free, forced_low_memory=low)
    assert profile.max_loaded_models == limit


def test_def12_a_forced_low_profile_keeps_one_model():
    assert resources.execution_profile_for(64, 50, forced_profile="low").max_loaded_models == 1


class _Reply:
    def __init__(self, body=b"", status=200, data=None):
        self.body, self.status_code, self.data = body, status, data
        self.headers = {"content-length": str(len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise om.requests.HTTPError(str(self.status_code))

    def iter_content(self, chunk_size):
        yield self.body

    def json(self):
        return self.data


@pytest.fixture
def used(monkeypatch):
    monkeypatch.setattr(om, "_used_models", set())
    posted = []
    monkeypatch.setattr(om.requests, "post", lambda url, json=None, timeout=None: posted.append(json) or _Reply())
    return posted


def test_def12_quitting_unloads_only_what_nikki_used(monkeypatch, used):
    loaded = [{"name": "smollm2:latest"}, {"name": "someone-elses:7b"}]
    monkeypatch.setattr(om.requests, "get", lambda url, timeout=None: _Reply(data={"models": loaded}))
    om.note_used("http://127.0.0.1:11434/v1", "smollm2")
    om.note_used("https://cloud.example/v1", "someone-elses:7b")
    assert om.unload_used_models() == ["smollm2:latest"]
    assert used == [{"model": "smollm2:latest", "keep_alive": 0}]


def test_def12_quitting_is_quiet_when_nothing_was_used_or_ollama_is_down(monkeypatch, used):
    def down(*_a, **_k):
        raise om.requests.ConnectionError("down")

    monkeypatch.setattr(om.requests, "get", down)
    assert om.unload_used_models() == []
    om.note_used("http://127.0.0.1:11434", "m")
    assert om.unload_used_models() == [] and used == []


def test_def12_the_router_and_chat_calls_are_remembered(monkeypatch, used):
    from nikki.ai import llm, request_router as rr

    monkeypatch.setattr(rr.requests, "post", lambda *a, **k: _Reply(data={"message": {"content": "x"}}))
    rr._ollama_chat("router-model", [], [], 1.0)
    llm._complete_message_at(llm._Endpoint("http://127.0.0.1:11434/v1", "chat-model", "k", True), {}, 1.0, "chat")
    assert om._used_models == {"router-model", "chat-model"}


BODY = b"installer"
SUM = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def install(monkeypatch, tmp_path):
    import nikki.core.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(om.sys, "platform", "win32")
    monkeypatch.setattr(om, "is_installed", lambda: False)
    ran = []
    monkeypatch.setattr(om.subprocess, "run", lambda cmd, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))

    def go(sums, signed=(True, "")):
        def get(url, **_k):
            if url != om.OLLAMA_SUMS_URL:
                return _Reply(BODY)
            if isinstance(sums, Exception):
                raise sums
            return sums if isinstance(sums, _Reply) else _Reply(sums.encode())

        monkeypatch.setattr(om.requests, "get", get)
        monkeypatch.setattr(om, "windows_signature", lambda path: signed)
        ok, message = om.install_ollama()
        return ok, message, ran, list((tmp_path / "downloads").glob("*")) if (tmp_path / "downloads").exists() else []

    return go


def test_def12_a_matching_signed_installer_runs(install):
    _ok, message, ran, left = install(f"{'0' * 64}  ./other.zip\n{SUM}  ./OllamaSetup.exe\n")
    assert len(ran) == 1 and left == [] and "wasn't found" in message


@pytest.mark.parametrize("sums", [
    f"{'0' * 64}  ./OllamaSetup.exe\n", f"{SUM}  ./Ollama-darwin.zip\n", "", "junk  ./OllamaSetup.exe\n",
    _Reply(status=404), ConnectionError("offline"),
])
def test_def12_an_installer_that_cannot_be_checked_never_runs(install, sums):
    ok, _message, ran, left = install(sums)
    assert ok is False and ran == [] and left == []


def test_def12_an_installer_from_another_signer_never_runs(install):
    ok, message, ran, left = install(f"{SUM}  ./OllamaSetup.exe\n", (False, "it isn't signed by Ollama"))
    assert ok is False and ran == [] and left == [] and "signed" in message


@pytest.mark.parametrize("output,ok", [
    ("Valid\nCN=Ollama Inc., O=Ollama Inc., C=US\n", True), ("Valid\nCN=Ollama Inc., O=Someone, C=US\n", False),
    ("NotSigned\n\n", False), ("HashMismatch\nCN=Ollama Inc., O=Ollama Inc.\n", False), ("", False),
])
def test_def12_the_signature_must_be_valid_and_ollamas(monkeypatch, tmp_path, output, ok):
    monkeypatch.setattr(om.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, output, ""))
    assert om.windows_signature(tmp_path / "x.exe")[0] is ok


@pytest.fixture
def server():
    brain = SimpleNamespace(ready=threading.Event(), error="", model_id="m")
    brain.ready.set()
    made = srv._Server(("127.0.0.1", 0), brain, verbose=False)
    threading.Thread(target=made.serve_forever, daemon=True).start()
    yield made.server_address[1]
    made.shutdown()
    made.server_close()


@pytest.mark.parametrize("length,status", [("-1", 400), ("abc", 400), (str(10**12), 413)])
def test_def12_the_local_server_refuses_absurd_lengths(server, length, status):
    conn = http.client.HTTPConnection("127.0.0.1", server, timeout=5)
    conn.putrequest("POST", "/v1/chat/completions")
    conn.putheader("Content-Length", length)
    conn.endheaders()
    assert conn.getresponse().status == status
    conn.close()


@pytest.mark.parametrize("limit,blocked", [(1, "would unload gemma3:4b"), (2, "")])
def test_def12_a_startup_warm_only_joins_a_loaded_model_when_two_are_allowed(monkeypatch, limit, blocked):
    from nikki.ai import request_router as rr

    monkeypatch.setattr(rr, "_seen_loaded", (time.monotonic(), ["gemma3:4b"]))
    monkeypatch.setattr(resources, "execution_profile", lambda *a, **k: SimpleNamespace(max_loaded_models=limit))
    assert rr._startup_warm_blocker("qwen2.5:7b-instruct") == blocked


@pytest.mark.skipif(om.sys.platform != "win32", reason="Authenticode is Windows only")
def test_def12_the_real_signature_check_refuses_an_unsigned_file(tmp_path):
    fake = tmp_path / "OllamaSetup.exe"
    fake.write_bytes(b"MZ not signed")
    assert om.windows_signature(fake)[0] is False
