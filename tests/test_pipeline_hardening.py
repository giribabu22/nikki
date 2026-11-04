"""Hardening of the reply pipeline:

* a line enters the conversation history when it starts playing, so a
  sentence an interruption dropped (or one that failed to synthesize) was
  never "said";
* the planner shares llm's transport -- one retry on a dropped connection,
  timing in the debug log, and "content": null is no reply, not a crash;
* the API key is never sent over plain http to another machine;
* reaction refusals published every tick don't flood the debug log.
"""
from __future__ import annotations

import queue
import time
from types import SimpleNamespace

import numpy as np
import pytest
import requests

from nikki.ai import llm, planner
from nikki.core import debug_log
from nikki.interaction import tts
from nikki.ui import bubble as ui


# -- Recorded when heard ---------------------------------------------------------


class _FakeModel:
    def __init__(self, fail_on=None):
        self.fail_on = fail_on

    def generate(self, **kwargs):
        if self.fail_on and self.fail_on in kwargs["text"]:
            raise RuntimeError("synthesis failed")
        return (np.zeros(240, dtype=np.float32),)


@pytest.fixture
def voice(monkeypatch):
    """A real worker + playback thread with a fake model and speaker."""
    def setup(model=None, play_s=0.0):
        monkeypatch.setattr(tts, "_load_model", lambda: model or _FakeModel())
        monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda _m: object())
        monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
        monkeypatch.setattr(tts, "_worker_thread", None)
        monkeypatch.setattr(tts.voice_interrupt, "enabled", lambda: False)
        monkeypatch.setattr(tts, "_queue", queue.Queue())  # other tests' workers wait on the old one
        played = []
        monkeypatch.setattr(tts.sd, "play", lambda *_a: played.append(tts.current_performance.text))
        monkeypatch.setattr(tts.sd, "wait", lambda: time.sleep(play_s))
        monkeypatch.setattr(tts.sd, "stop", lambda: None)
        heard = []
        monkeypatch.setattr(tts, "_said_listeners", [lambda text, mood, priority: heard.append(text)])
        return played, heard

    yield setup
    tts._worker_thread = None


def test_a_line_is_recorded_as_it_starts_playing_not_when_queued(voice):
    played, heard = voice(play_s=0.2)
    first = tts.say("First line of the reply.", wait=False)
    second = tts.say("Second line of the reply.", wait=False)
    assert heard == []  # queued, not said yet
    assert first.wait(5)
    assert heard[0] == "First line of the reply."
    assert second.wait(5)
    assert heard == played == ["First line of the reply.", "Second line of the reply."]
    assert tts.last_said == "Second line of the reply."


def test_a_line_dropped_by_an_interruption_never_enters_the_history(voice):
    played, heard = voice(play_s=0.2)
    first = tts.say("First line of the reply.", wait=False)
    second = tts.say("Second line of the reply.", wait=False)
    deadline = time.monotonic() + 5
    while not played and time.monotonic() < deadline:
        time.sleep(0.01)
    tts.stop_speaking()  # cut off during the first line
    assert first.wait(5) and second.wait(5)
    assert heard == ["First line of the reply."]  # she started saying it; the second was never heard


def test_a_line_that_fails_to_synthesize_is_not_recorded(voice):
    played, heard = voice(model=_FakeModel(fail_on="broken"))
    tts.say("This one is broken.")
    tts.say("This one is fine.")
    assert heard == played == ["This one is fine."]


def test_no_speaker_still_counts_as_said(voice, monkeypatch):
    _played, heard = voice()

    def no_device(*_a):
        raise OSError("no default output device")

    monkeypatch.setattr(tts.sd, "play", no_device)
    tts.say("You can still read this one.")
    assert heard == ["You can still read this one."]  # the bubble showed it


def test_a_playback_error_after_starting_records_the_line_once(voice, monkeypatch):
    _played, heard = voice()

    def dies(*_a):
        raise OSError("device unplugged")

    monkeypatch.setattr(tts.sd, "wait", dies)
    tts.say("Halfway through this line.")
    assert heard == ["Halfway through this line."]


# -- Planner on llm's transport -----------------------------------------------------


class _Resp:
    def __init__(self, message):
        self._message = message

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": self._message}]}


def _planner_state():
    return SimpleNamespace(threads=None, journal=None, agenda=None, conversation=None)


def test_planner_retries_a_dropped_connection(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.delenv("NIKKI_LLM_BASE_URL", raising=False)
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(llm, "build_context", lambda _s, **_k: {})
    calls = []

    def post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        if len(calls) == 1:
            raise requests.ConnectionError("connection reset")
        return _Resp({"content": "All good."})

    monkeypatch.setattr(requests, "post", post)
    result = planner.AIPlanner(_planner_state()).plan_and_run("what's up")
    assert result.ok and result.final_speech == "All good."
    assert len(calls) == 2 and calls[0]["tools"] and calls[0]["tool_choice"] == "auto"


def test_planner_null_content_is_no_reply_not_an_error(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.delenv("NIKKI_LLM_BASE_URL", raising=False)
    monkeypatch.setattr(llm, "build_context", lambda _s, **_k: {})
    monkeypatch.setattr(requests, "post", lambda *a, **k: _Resp({"content": None}))
    result = planner.AIPlanner(_planner_state()).plan_and_run("hm")
    assert result.ok and result.final_speech == "" and result.steps == []


def test_planner_http_error_fails_cleanly(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.delenv("NIKKI_LLM_BASE_URL", raising=False)
    monkeypatch.setattr(llm, "build_context", lambda _s, **_k: {})

    class _Unauthorized:
        def raise_for_status(self):
            raise requests.HTTPError("401")

    monkeypatch.setattr(requests, "post", lambda *a, **k: _Unauthorized())
    assert planner.AIPlanner(_planner_state()).plan_and_run("hi").ok is False


# -- Never send the key in the clear -------------------------------------------------


@pytest.mark.parametrize("url, allowed", [
    ("https://api.openai.com/v1", True),
    ("http://localhost:11434/v1", True),
    ("http://127.0.0.1:8080/v1", True),
    ("http://[::1]:8080/v1", True),
    ("http://192.168.1.20:11434/v1", False),
    ("http://api.example.com/v1", False),
    ("ftp://api.example.com", False),
])
def test_only_https_or_loopback_endpoints_get_the_key(monkeypatch, url, allowed):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", url)
    monkeypatch.delenv("NIKKI_LLM_ALLOW_HTTP", raising=False)
    assert llm.available() is allowed


def test_plain_http_elsewhere_can_be_allowed_explicitly(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://192.168.1.20:11434/v1")
    monkeypatch.setenv("NIKKI_LLM_ALLOW_HTTP", "true")
    assert llm.available() is True


def test_an_insecure_endpoint_sends_nothing(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://api.example.com/v1")
    monkeypatch.delenv("NIKKI_LLM_ALLOW_HTTP", raising=False)
    sent = []
    monkeypatch.setattr(requests, "post", lambda *a, **k: sent.append(1))
    assert llm.chat([{"role": "user", "content": "hi"}]) is None
    assert list(llm.chat_stream([{"role": "user", "content": "hi"}])) == []
    assert sent == []


# -- Debug log stays readable while music plays ----------------------------------------


def _bare_bubble():
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "thinking"  # not idle, so proximity/music are always gated out
    b._drag_offset = None
    b._is_wandering = False
    b._dancing_until = 0.0
    b._last_reaction = {}
    return b


def test_per_tick_refusals_are_logged_once():
    b = _bare_bubble()
    debug_log.recent.clear()
    for _ in range(90):  # three seconds of ticks with music on and the cursor nearby
        b._dispatch_reaction("music")
        b._dispatch_reaction("proximity")
    refusals = [e for e in debug_log.recent if e["category"] == "reaction"]
    assert [(e["event"], e["selected"]) for e in refusals] == [("music", False), ("proximity", False)]
