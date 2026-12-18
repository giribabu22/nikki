"""Tests for the on-device brain's wiring: local_brain.py (lifecycle and
the ready flag) and llm.py's routing -- local first when it's up, the
cloud as the fallback, and exactly the old cloud behaviour when local mode
is off. No server or model is involved."""
import requests

from nikki.ai import llm, local_brain


class _FakeResponse:
    def __init__(self, payload=None, lines=()):
        self._payload = payload
        self._lines = list(lines)
        self.closed = False

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload

    def iter_lines(self):
        yield from self._lines

    def close(self):
        self.closed = True


def _reply(text):
    return _FakeResponse({"choices": [{"message": {"content": text}}]})


def _local_up(monkeypatch, up=True):
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "local")
    monkeypatch.setattr(local_brain, "_ready", local_brain.threading.Event())
    if up:
        local_brain._ready.set()


def _litert_installed(monkeypatch):
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a, **k: object() if name == "litert_lm" else real(name, *a, **k))


def test_local_mode_is_off_by_default():
    assert not local_brain.enabled()
    assert not local_brain.ready()
    assert local_brain.start() is False


def test_ready_needs_local_mode_and_a_healthy_server(monkeypatch):
    _local_up(monkeypatch, up=False)
    assert not local_brain.ready()
    local_brain._ready.set()
    assert local_brain.ready()
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "cloud")
    assert not local_brain.ready()


def test_mark_unhealthy_stops_routing_until_the_next_health_check(monkeypatch):
    _local_up(monkeypatch)
    local_brain.mark_unhealthy()
    assert not local_brain.ready()
    assert local_brain._recheck.is_set()


def test_start_reuses_a_server_already_running(monkeypatch):
    _local_up(monkeypatch, up=False)
    monkeypatch.setattr(local_brain, "_healthy", lambda: True)
    monkeypatch.setattr(local_brain, "_ensure_watcher", lambda: None)
    spawned = []
    monkeypatch.setattr(local_brain.subprocess, "Popen", lambda *a, **kw: spawned.append(a))
    assert local_brain.start() is True
    assert spawned == []


def test_start_explains_a_missing_model_instead_of_spawning(monkeypatch, capsys, tmp_path):
    _local_up(monkeypatch, up=False)
    _litert_installed(monkeypatch)
    monkeypatch.setenv("NIKKI_LOCAL_LLM_MODEL", str(tmp_path / "absent.litertlm"))
    monkeypatch.setattr(local_brain, "_healthy", lambda: False)
    spawned = []
    monkeypatch.setattr(local_brain.subprocess, "Popen", lambda *a, **kw: spawned.append(a))
    assert local_brain.start() is False
    assert spawned == []
    assert "no model at" in capsys.readouterr().out


def test_start_spawns_the_server_tied_to_this_process(monkeypatch, tmp_path):
    model = tmp_path / "m.litertlm"
    model.write_bytes(b"")
    _local_up(monkeypatch, up=False)
    _litert_installed(monkeypatch)
    monkeypatch.setenv("NIKKI_LOCAL_LLM_MODEL", str(model))
    monkeypatch.setenv("NIKKI_LOCAL_LLM_PORT", "9555")
    monkeypatch.setattr(local_brain, "_healthy", lambda: False)
    monkeypatch.setattr(local_brain, "_ensure_watcher", lambda: None)
    monkeypatch.setattr(local_brain, "LOG_FILE", tmp_path / "local_brain.log")
    monkeypatch.setattr(local_brain, "_process", None)
    spawned = []

    class _Proc:
        def poll(self):
            return 0

    def _popen(cmd, **kwargs):
        spawned.append(cmd)
        return _Proc()

    monkeypatch.setattr(local_brain.subprocess, "Popen", _popen)
    try:
        assert local_brain.start() is True
    finally:
        local_brain.stop()
    (cmd,) = spawned
    assert cmd[1:3] == ["-m", "nikki.ai.local_llm_server"]
    assert cmd[cmd.index("--model") + 1] == str(model)
    assert cmd[cmd.index("--port") + 1] == "9555"
    assert cmd[cmd.index("--parent-pid") + 1] == str(local_brain.os.getpid())


def test_cloud_only_is_unchanged_when_local_mode_is_off(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    sent = []
    monkeypatch.setattr(requests, "post", lambda url, **kw: sent.append(url) or _reply("cloud"))
    assert llm.chat([{"role": "user", "content": "hi"}]) == "cloud"
    assert sent == ["https://api.openai.com/v1/chat/completions"]


def test_local_brain_answers_without_any_api_key(monkeypatch):
    _local_up(monkeypatch)
    sent = []
    monkeypatch.setattr(requests, "post", lambda url, **kw: sent.append((url, kw)) or _reply("local"))
    assert llm.available()
    assert llm.chat([{"role": "user", "content": "hi"}]) == "local"
    (url, kwargs), = sent
    assert url == local_brain.base_url() + "/chat/completions"
    assert kwargs["json"]["model"] == local_brain.model_id()


def test_local_failure_falls_back_to_the_cloud_and_marks_local_down(monkeypatch):
    _local_up(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    sent = []

    def _post(url, **kwargs):
        sent.append(url)
        if url.startswith(local_brain.base_url()):
            raise requests.ConnectionError("local brain crashed")
        return _reply("cloud")

    monkeypatch.setattr(requests, "post", _post)
    assert llm.chat([{"role": "user", "content": "hi"}]) == "cloud"
    assert [u.startswith(local_brain.base_url()) for u in sent] == [True, True, False]
    assert not local_brain.ready()


def test_local_down_without_a_key_is_the_offline_fallback(monkeypatch):
    _local_up(monkeypatch, up=False)
    monkeypatch.setattr(requests, "post", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no request")))
    assert not llm.available()
    assert llm.chat([{"role": "user", "content": "hi"}]) is None


def test_tool_calls_go_to_the_local_brain(monkeypatch):
    _local_up(monkeypatch)
    call = {"id": "c1", "type": "function", "function": {"name": "get_weather", "arguments": "{}"}}
    sent = []
    monkeypatch.setattr(requests, "post", lambda url, **kw: sent.append(kw["json"]) or _FakeResponse(
        {"choices": [{"message": {"content": None, "tool_calls": [call]}}]}))
    message = llm.chat_with_tools([{"role": "user", "content": "weather?"}], [{"type": "function"}])
    assert message["tool_calls"] == [call]
    assert sent[0]["tools"] == [{"type": "function"}]


def test_stream_falls_back_when_the_local_brain_refuses(monkeypatch):
    _local_up(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    cloud = _FakeResponse(lines=[b'data: {"choices": [{"delta": {"content": "Hi"}}]}', b"data: [DONE]"])

    def _post(url, **kwargs):
        if url.startswith(local_brain.base_url()):
            raise requests.ConnectionError("refused")
        return cloud

    monkeypatch.setattr(requests, "post", _post)
    assert list(llm.chat_stream([{"role": "user", "content": "hi"}])) == ["Hi"]
    assert cloud.closed


def test_an_abandoned_stream_closes_the_connection(monkeypatch):
    _local_up(monkeypatch)
    resp = _FakeResponse(lines=[b'data: {"choices": [{"delta": {"content": "one "}}]}',
                                b'data: {"choices": [{"delta": {"content": "two"}}]}'])
    monkeypatch.setattr(requests, "post", lambda *a, **kw: resp)
    stream = llm.chat_stream([{"role": "user", "content": "hi"}])
    assert next(stream) == "one "
    stream.close()
    assert resp.closed


def _capture_stream(monkeypatch, sent):
    def _post(url, **kwargs):
        sent.append((url, kwargs["json"]["messages"]))
        return _FakeResponse(lines=[b'data: {"choices": [{"delta": {"content": "{\\"emotion\\": \\"happy\\", '
                                    b'\\"speech\\": \\"Yay.\\"}"}}]}', b"data: [DONE]"])
    monkeypatch.setattr(requests, "post", _post)


def test_conversation_reply_reminds_the_local_brain_of_the_json_format(monkeypatch):
    _local_up(monkeypatch)
    sent = []
    _capture_stream(monkeypatch, sent)
    history = [{"role": "user", "content": "it broke"}, {"role": "assistant", "content": "Oh no, what broke?"}]
    out = list(llm.stream_complete_with_history("the camera", {"mood": "content"}, history))
    assert ("", "happy") in out
    (_, messages), = sent
    assert messages[-1]["role"] == "user"
    assert messages[-1]["content"] == f"the camera\n\n{llm._LOCAL_JSON_REMINDER}"


def test_the_cloud_gets_no_format_reminder(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    sent = []
    _capture_stream(monkeypatch, sent)
    list(llm.stream_complete_with_history("the camera", {"mood": "content"}, []))
    (_, messages), = sent
    assert messages[-1] == {"role": "user", "content": "the camera"}


def _hybrid(monkeypatch, local_up=True):
    _local_up(monkeypatch, up=local_up)
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "hybrid")
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("NIKKI_LLM_MODEL", "free-a,free-b")
    monkeypatch.setattr(llm, "_model_cooling_until", {})


def test_hybrid_starts_the_local_server_and_reports_its_mode(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "hybrid")
    assert local_brain.mode() == "hybrid" and local_brain.enabled()
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "nonsense")
    assert local_brain.mode() == "cloud" and not local_brain.enabled()


def test_hybrid_asks_the_cloud_first_then_local(monkeypatch):
    _hybrid(monkeypatch)
    models = [(e.model, e.local) for e in llm._endpoints()]
    assert models == [("free-a", False), ("free-b", False), (local_brain.model_id(), True)]


def test_hybrid_puts_local_before_a_rate_limited_cloud_model(monkeypatch):
    _hybrid(monkeypatch)
    llm._model_cooling_until["free-a"] = llm.time.monotonic() + 60
    models = [(e.model, e.local) for e in llm._endpoints()]
    assert models == [("free-b", False), (local_brain.model_id(), True), ("free-a", False)]


def test_hybrid_with_local_still_loading_is_just_the_cloud(monkeypatch):
    _hybrid(monkeypatch, local_up=False)
    assert [e.model for e in llm._endpoints()] == ["free-a", "free-b"]


def test_local_mode_keeps_local_first(monkeypatch):
    _hybrid(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "local")
    assert llm._endpoints()[0].local is True


def test_a_big_brain_log_is_rotated_before_the_next_start(tmp_path, monkeypatch):
    log = tmp_path / "local_brain.log"
    log.write_text("x" * 100, encoding="utf-8")
    monkeypatch.setattr(local_brain, "LOG_FILE", log)
    monkeypatch.setattr(local_brain, "LOG_MAX_BYTES", 10)
    local_brain._rotate_log()
    assert not log.exists()
    assert (tmp_path / "local_brain.log.1").read_text(encoding="utf-8") == "x" * 100


def test_a_small_brain_log_is_kept(tmp_path, monkeypatch):
    log = tmp_path / "local_brain.log"
    log.write_text("x", encoding="utf-8")
    monkeypatch.setattr(local_brain, "LOG_FILE", log)
    local_brain._rotate_log()
    assert log.read_text(encoding="utf-8") == "x"
