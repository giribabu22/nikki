"""Tests for nikki/ai/llm.py -- the Phase 11 contextual-AI fallback.

Covers the pure parts (available() gating, build_context payload shape),
the mocked HTTP call (success + every failure path returns None), and the
regression guard: a matched command never reaches the LLM, while the
unmatched fallback does (and only then).
"""
from types import SimpleNamespace

import pytest
import requests

from nikki.ai import llm
from nikki.automation import commands


class FakeState:
    """Minimal stand-in for NikkiState with exactly the bits the code under
    test reads."""

    def __init__(self, muted=False, mood="playful"):
        self.muted = muted
        self.mood = mood
        self.bus = None
        self.needs = SimpleNamespace(
            snapshot=lambda: {"energy": 55.4, "stress": 12.3, "curiosity": 99.6}
        )
        self.memory = SimpleNamespace(
            events_since=lambda _ts: [("tap", "", 1.0), ("game_win", "", 2.0), ("app_focused", "vs code", 3.0)]
        )
        self.affection = SimpleNamespace(level="close friend")


def _clear_env(monkeypatch):
    monkeypatch.delenv("NIKKI_LLM_API_KEY", raising=False)
    monkeypatch.delenv("NIKKI_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("NIKKI_LLM_MODEL", raising=False)


def test_available_false_without_key(monkeypatch):
    _clear_env(monkeypatch)
    assert llm.available() is False


def test_available_true_with_key(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    assert llm.available() is True


def test_build_context_shape(monkeypatch):
    _clear_env(monkeypatch)
    ctx = llm.build_context(FakeState())
    assert {
        "needs", "mood", "memory_events", "affection", "hour",
        "time_of_day", "recent_app", "last_interaction_s",
    }.issubset(set(ctx))
    assert ctx["mood"] == "playful"
    assert ctx["affection"] == "close friend"
    assert ctx["needs"] == {"energy": 55, "stress": 12, "curiosity": 100}
    assert ctx["memory_events"] == [("tap", ""), ("game_win", ""), ("app_focused", "vs code")]
    assert isinstance(ctx["hour"], int)


def test_build_context_time_bucket_and_app(monkeypatch):
    """The richer context: time_of_day is one of the Phase 7 routine
    buckets, recent_app is the newest app_focused value from the memory
    log, and last_interaction_s is a non-negative age in seconds."""
    _clear_env(monkeypatch)
    ctx = llm.build_context(FakeState())
    assert ctx["time_of_day"] in ("night", "morning", "midday", "evening", "late_evening")
    assert ctx["recent_app"] == "vs code"
    assert isinstance(ctx["last_interaction_s"], float)
    assert ctx["last_interaction_s"] >= 0


def test_last_interaction_ignores_ambient_app_focus(monkeypatch):
    """An app-focus change is NOT an interaction: a log that only ever saw
    app_focused records must report no last interaction at all, even though
    recent_app is populated. (Alt-Tabbing without touching the pet must not
    read as 'just now'.)"""
    _clear_env(monkeypatch)
    state = FakeState()
    state.memory = SimpleNamespace(
        events_since=lambda _ts: [("app_focused", "chrome", 9.0), ("app_focused", "vs code", 12.0)]
    )
    ctx = llm.build_context(state)
    assert ctx["recent_app"] == "vs code"
    assert ctx["last_interaction_s"] is None


def test_last_interaction_uses_newest_interaction_not_newer_focus(monkeypatch):
    """The newest record may be an app-focus change; recency must still
    come from the most recent REAL interaction (tap/game_win), not the
    newer ambient event."""
    _clear_env(monkeypatch)
    state = FakeState()
    state.memory = SimpleNamespace(
        events_since=lambda _ts: [("tap", "", 5.0), ("app_focused", "edge", 99.0)]
    )
    ctx = llm.build_context(state)
    assert ctx["recent_app"] == "edge"
    assert ctx["last_interaction_s"] is not None
    assert ctx["last_interaction_s"] > 1e9


def test_build_context_missing_stores_degrades(monkeypatch):
    _clear_env(monkeypatch)
    empty = SimpleNamespace(mood=None, needs=None, memory=None, affection=None)
    ctx = llm.build_context(empty)
    assert ctx["needs"] == {}
    assert ctx["memory_events"] == []
    assert ctx["affection"] is None
    assert ctx["recent_app"] is None
    assert ctx["last_interaction_s"] is None
    assert ctx["time_of_day"] in ("night", "morning", "midday", "evening", "late_evening")


def test_humanize_seconds(monkeypatch):
    _clear_env(monkeypatch)
    assert llm._humanize_seconds(5) == "just now"
    assert llm._humanize_seconds(60) == "about 1 minute ago"
    assert llm._humanize_seconds(150) == "about 2 minutes ago"
    assert llm._humanize_seconds(3600) == "about 1 hour ago"
    assert llm._humanize_seconds(7200) == "about 2 hours ago"
    assert llm._humanize_seconds(86400) == "about 1 day ago"
    assert llm._humanize_seconds(200000) == "about 2 days ago"
    assert llm._humanize_seconds(86400 * 30) == "a while ago"


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_chat_returns_none_without_key(monkeypatch):
    _clear_env(monkeypatch)
    assert llm.chat([{"role": "user", "content": "hello"}]) is None


def test_chat_sends_the_conversation_with_its_context(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    captured = {}

    def _fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _FakeResponse({"choices": [{"message": {"content": "  Hi there!  "}}]})

    monkeypatch.setattr(requests, "post", _fake_post)
    messages = llm.conversation_messages(
        "tell me a story",
        {
            "mood": "playful",
            "needs": {},
            "time_of_day": "evening",
            "recent_app": "vs code",
            "last_interaction_s": 120,
        },
        [],
    )
    reply = llm.chat(messages)
    assert reply == "Hi there!"
    assert captured["url"].endswith("/chat/completions")
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
    sent = captured["json"]["messages"]
    assert sent[-1] == {"role": "user", "content": "tell me a story"}
    assert "playful" in sent[0]["content"]
    assert "active app: vs code" in sent[0]["content"]
    assert "last talked: about 2 minutes ago" in sent[0]["content"]


def test_chat_network_error_returns_none(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)

    def _boom(*args, **kwargs):
        raise requests.RequestException("offline")

    monkeypatch.setattr(requests, "post", _boom)
    assert llm.chat([{"role": "user", "content": "hi"}]) is None


def test_chat_retries_once_on_transport_failure_then_succeeds(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    calls = []

    def _flaky_post(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("connection reset")
        return _FakeResponse({"choices": [{"message": {"content": "recovered"}}]})

    monkeypatch.setattr(requests, "post", _flaky_post)
    assert llm.chat([{"role": "user", "content": "hi"}]) == "recovered"
    assert len(calls) == 2


def test_chat_gives_up_after_the_retry_budget(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    calls = []

    def _always_fails(*args, **kwargs):
        calls.append(1)
        raise requests.ConnectionError("connection reset")

    monkeypatch.setattr(requests, "post", _always_fails)
    assert llm.chat([{"role": "user", "content": "hi"}]) is None
    assert len(calls) == llm._MAX_TRANSPORT_RETRIES + 1


class _FakeHTTPErrorResponse:
    def raise_for_status(self):
        raise requests.HTTPError("401 unauthorized")


def test_chat_does_not_retry_an_http_error_status(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    calls = []

    def _unauthorized(*args, **kwargs):
        calls.append(1)
        return _FakeHTTPErrorResponse()

    monkeypatch.setattr(requests, "post", _unauthorized)
    assert llm.chat([{"role": "user", "content": "hi"}]) is None
    assert len(calls) == 1


def test_chat_malformed_response_returns_none(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(requests, "post", lambda *a, **k: _FakeResponse({"unexpected": True}))
    assert llm.chat([{"role": "user", "content": "hi"}]) is None


def test_chat_empty_reply_returns_none(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeResponse({"choices": [{"message": {"content": "   "}}]})
    )
    assert llm.chat([{"role": "user", "content": "hi"}]) is None


def test_chat_null_content_returns_none_instead_of_raising(monkeypatch):
    """Regression: some OpenAI-compatible providers return
    "content": null (e.g. a filtered/refused response) instead of omitting
    the key entirely. .strip() on that null used to raise AttributeError
    straight past the except clause below (which didn't catch it),
    crashing the whole voice-command job with no spoken feedback at all --
    caught in the wild via "that one didn't work
    (AttributeError: 'NoneType' object has no attribute 'strip')"."""
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeResponse({"choices": [{"message": {"content": None}}]})
    )
    assert llm.chat([{"role": "user", "content": "hi"}]) is None


def test_parse_structured_reply_valid_json():
    reply = llm._parse_structured_reply('{"speech": "Hi!", "emotion": "happy"}')
    assert reply == llm.LlmReply("Hi!", "happy")


def test_parse_structured_reply_invalid_emotion_dropped():
    reply = llm._parse_structured_reply('{"speech": "Hi!", "emotion": "furious"}')
    assert reply == llm.LlmReply("Hi!", None)


def test_parse_structured_reply_missing_emotion_is_none():
    reply = llm._parse_structured_reply('{"speech": "Hi!"}')
    assert reply == llm.LlmReply("Hi!", None)


def test_parse_structured_reply_plain_text_degrades_gracefully():
    reply = llm._parse_structured_reply("Just a plain sentence, no JSON.")
    assert reply == llm.LlmReply("Just a plain sentence, no JSON.", None)


def test_parse_structured_reply_markdown_fenced_json():
    reply = llm._parse_structured_reply('```json\n{"speech": "Hey", "emotion": "silly"}\n```')
    assert reply == llm.LlmReply("Hey", "silly")


def test_parse_structured_reply_json_but_no_speech_key_degrades():
    reply = llm._parse_structured_reply('{"emotion": "happy"}')
    # JSON has valid emotion but no speech: keep emotion, never return raw JSON
    assert reply == llm.LlmReply("", "happy")


def test_parse_structured_reply_json_array_degrades():
    reply = llm._parse_structured_reply('["not", "a", "dict"]')
    assert reply == llm.LlmReply('["not", "a", "dict"]', None)


def _run_handle(monkeypatch, phrase, state=None):
    """Drive commands.handle() with tts.say and both llm completion paths
    patched; return (tts_calls, llm_calls).
    llm_calls captures calls to stream_complete_with_history (the AI reply)."""
    tts_calls = []
    llm_calls = []

    def _fake_say(text, **kwargs):
        tts_calls.append(text)

    def _fake_perform(text, *a, **kw):
        tts_calls.append(text)

    def _fake_stream_complete_with_history(text, ctx, history):
        llm_calls.append((text, ctx))
        yield "AI reply", None

    monkeypatch.setattr(commands.tts, "say", _fake_say)
    monkeypatch.setattr(commands.tts, "perform", _fake_perform)
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", _fake_stream_complete_with_history)
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    commands.handle(phrase, None, state or FakeState())
    return tts_calls, llm_calls


def test_matched_command_never_reaches_llm(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "what time is it")
    assert llm_calls == []
    assert tts_calls


def test_matched_game_never_reaches_llm(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "tell me a joke")
    assert llm_calls == []


def test_unmatched_fallback_reaches_llm_and_speaks_reply(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "I'm feeling tired today")
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "I'm feeling tired today"
    assert "mood" in llm_calls[0][1]
    assert "AI reply" in tts_calls


def test_unmatched_fallback_keeps_canned_line_when_llm_silent(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "blah blah unknown")

    monkeypatch.setattr(commands.llm, "stream_complete_with_history", lambda *a, **k: None)
    commands.handle("blah blah unknown", None, FakeState())
    assert tts_calls[-1] in commands._AI_DOWN_LINES + commands._NO_AI_LINES


def test_explicit_ask_forces_llm_even_for_matched_phrase(monkeypatch):
    """The whole point of the explicit intent: "ask nikki what time is it"
    must reach the LLM even though "what time is it" is a matched command
    (say the phrase WITHOUT "ask nikki" to keep the fast path)."""
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikki why is the sky blue")
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "why is the sky blue"
    assert "mood" in llm_calls[0][1]
    assert "AI reply" in tts_calls


def test_explicit_ask_strips_single_k_spelling(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask niki what's 2 plus 2")
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "what's 2 plus 2"
    assert "AI reply" in tts_calls


def test_explicit_ask_empty_prompts_for_a_question(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikki")
    assert llm_calls == []
    assert tts_calls and "Ask me anything" in tts_calls[0]


def test_explicit_ask_without_key_explains_gracefully(monkeypatch):
    """No NIKKI_LLM_API_KEY: the explicit intent explains why it can't
    think that one through -- the canned fallback line would be a lie for
    an explicit ask, so it gets its own line instead."""
    _clear_env(monkeypatch)
    tts_calls = []
    llm_calls = []

    def _fake_say(text, **kwargs):
        tts_calls.append(text)

    def _fake_stream(text, ctx, history):
        llm_calls.append((text, ctx))
        yield "AI reply", None

    monkeypatch.setattr(commands.tts, "say", _fake_say)
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", _fake_stream)
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    commands.handle("ask nikki what is the meaning of life", None, FakeState())
    assert llm_calls == []
    assert tts_calls and "NIKKI_LLM_API_KEY" in tts_calls[0]


def test_explicit_ask_does_not_match_name_like_nikita(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikita about the weather")
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "ask nikita about the weather"


def test_explicit_ask_silent_model_falls_back_to_canned(monkeypatch):
    """Key set but the model returns nothing: same graceful fallback as the
    unmatched path -- the pet says the canned line rather than staying
    silent."""
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikki something deep")

    monkeypatch.setattr(commands.llm, "stream_complete_with_history", lambda *a, **k: None)
    commands.handle("ask nikki something deep", None, FakeState())
    assert tts_calls[-1] in commands._AI_DOWN_LINES


def test_unmatched_fallback_keeps_canned_when_llm_unavailable(monkeypatch):
    """If LLM is not available, streaming fallback fails immediately and
    reverts to the canned fallback line."""
    _clear_env(monkeypatch)
    monkeypatch.setattr(llm, "available", lambda: False)
    tts_calls = []
    monkeypatch.setattr(commands.tts, "say", lambda t, **k: tts_calls.append(t))
    commands.handle("random non command", None, FakeState())
    assert tts_calls[-1] in commands._NO_AI_LINES


def test_stream_complete_with_history_plain_text(monkeypatch):
    """Verify that streaming yields individual sentences for plain text stream."""
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    chunks = ["Hello world. ", "How are you? ", "I am fine."]
    monkeypatch.setattr(llm, "chat_stream", lambda *a, **kw: chunks)

    generator = llm.stream_complete_with_history("hi", {}, [])
    results = list(generator)
    sentences = [r[0] for r in results if r[0]]
    emotions = [r[1] for r in results if r[1]]

    assert sentences == ["Hello world.", "How are you?", "I am fine."]
    assert emotions == []


def test_stream_complete_with_history_json(monkeypatch):
    """Verify that streaming correctly extracts 'speech' sentences and
    resolves the 'emotion' field at the end of the JSON stream."""
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    chunks = [
        '{"speech": "Hello.',
        ' How is it going?',
        ' Everything looks fine.',
        '", "emotion": "happy"}'
    ]
    monkeypatch.setattr(llm, "chat_stream", lambda *a, **kw: chunks)

    generator = llm.stream_complete_with_history("hi", {}, [])
    results = list(generator)
    sentences = [r[0] for r in results if r[0]]
    emotions = [r[1] for r in results if r[1]]

    assert sentences == ["Hello. How is it going?", "Everything looks fine."]
    assert emotions == ["happy"]


def test_llm_reply_recorded_in_conversation_context(monkeypatch):
    """The streamed reply reaches the conversation history through the
    voice layer's said-listener (NikkiState.record_spoken in the app) one
    sentence at a time, merged back into a single assistant turn."""
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")

    chunks = ['{"speech": "First sentence. Second sentence.", "emotion": "happy"}']
    monkeypatch.setattr(llm, "chat_stream", lambda *a, **kw: chunks)

    state = FakeState()
    from nikki.ai.conversation import ConversationContext
    state.conversation = ConversationContext()

    monkeypatch.setattr(commands.tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(commands.tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(commands.tts, "last_said", commands.tts.last_said)
    monkeypatch.setattr(
        commands.tts, "_said_listeners", [lambda text, _mood, _priority: state.conversation.add_spoken(text)]
    )

    commands.handle("tell me a story", None, state)

    h = state.conversation.build_history()
    user_msgs = [m["content"] for m in h if m["role"] == "user"]
    assistant_msgs = [m["content"] for m in h if m["role"] == "assistant"]

    assert user_msgs == ["tell me a story"]
    assert assistant_msgs == ["First sentence. Second sentence."]



def test_a_dropped_conversation_turn_surfaces_as_talked_about():
    """End to end: conversation.py's live window drops a turn ->
    episodic_memory records it (kind "conversation") -> build_context()
    reads it back as talked_about, so it isn't lost once the 40-turn
    window moves past it."""
    from nikki.ai.conversation import _MAX_TURNS
    from nikki.core.state import NikkiState

    state = NikkiState()
    marker = f"the gold dragon quest {id(state)}"
    for i in range(_MAX_TURNS + 1):
        state.conversation.add_user(f"{marker} turn {i}")

    context = llm.build_context(state)
    assert any(f"{marker} turn 0" in topic for topic in context["talked_about"])


def test_complete_message_rejects_blank_content_and_falls_back(monkeypatch):
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])
    seen = []

    def fake_at(endpoint, payload, timeout, action):
        seen.append(endpoint.model)
        if endpoint.model == "m1":
            return {"content": "   \n  "}
        return {"content": "Fallback answer"}

    monkeypatch.setattr(llm, "_complete_message_at", fake_at)
    assert llm.chat([{"role": "user", "content": "hi"}]) == "Fallback answer"
    assert seen == ["m1", "m2"]


def test_complete_message_accepts_blank_content_when_tool_calls_present(monkeypatch):
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    monkeypatch.setattr(llm, "_work_endpoints", lambda _a: [ep1])
    tool_msg = {"content": "", "tool_calls": [{"id": "1", "function": {"name": "ping", "arguments": "{}"}}]}
    monkeypatch.setattr(llm, "_complete_message_at", lambda *_a: tool_msg)
    assert llm.chat_with_tools([{"role": "user", "content": "hi"}], []) == tool_msg


def test_chat_fails_over_immediately_on_read_timeout(monkeypatch):
    _clear_env(monkeypatch)
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    calls = []

    def timeout_then_fallback(*_a, json=None, **_kw):
        model = (json or {}).get("model")
        calls.append(model)
        if model == "m1":
            raise requests.ReadTimeout("slow first endpoint")
        return _FakeResponse({"choices": [{"message": {"content": "from fallback"}}]})

    monkeypatch.setattr(requests, "post", timeout_then_fallback)
    assert llm.chat([{"role": "user", "content": "hi"}]) == "from fallback"
    assert calls == ["m1", "m2"]


def test_open_stream_fails_over_immediately_on_read_timeout(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    calls = []

    def always_timeout(*_a, json=None, **_kw):
        calls.append((json or {}).get("model"))
        raise requests.ReadTimeout("slow stream open")

    monkeypatch.setattr(requests, "post", always_timeout)
    ep = llm._Endpoint("https://cloud.example/v1", "m1", "sk-test", False)
    assert llm._open_stream(ep, [{"role": "user", "content": "hi"}], 50, 0.7) is None
    assert calls == ["m1"]

    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])
    stream_calls = []

    class _WorkingStream:
        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield b'data: {"choices": [{"delta": {"content": "Hello from fallback"}}]}'
            yield b"data: [DONE]"

        def close(self):
            pass

    def post_stream(*_a, json=None, **_kw):
        model = (json or {}).get("model")
        stream_calls.append(model)
        if model == "m1":
            raise requests.ReadTimeout("slow local stream")
        return _WorkingStream()

    monkeypatch.setattr(requests, "post", post_stream)
    assert list(llm.chat_stream([{"role": "user", "content": "hi"}])) == ["Hello from fallback"]
    assert stream_calls == ["m1", "m2"]


def test_chat_stream_falls_back_on_error_before_first_token(monkeypatch):
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])

    class _FailingStream:
        def iter_lines(self):
            raise requests.ReadTimeout("stalled mid-open")
            yield  # pragma: no cover

        def close(self):
            self.closed = True

    class _WorkingStream:
        def iter_lines(self):
            yield b'data: {"choices": [{"delta": {"content": "Hello from fallback"}}]}'
            yield b"data: [DONE]"

        def close(self):
            self.closed = True

    streams = {"m1": _FailingStream(), "m2": _WorkingStream()}
    monkeypatch.setattr(llm, "_open_stream", lambda ep, *_a: streams[ep.model])
    assert list(llm.chat_stream([{"role": "user", "content": "hi"}])) == ["Hello from fallback"]


def test_chat_stream_does_not_fallback_after_yielding_tokens(monkeypatch):
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])

    class _PartialStream:
        def iter_lines(self):
            yield b'data: {"choices": [{"delta": {"content": "First chunk"}}]}'
            raise requests.ConnectionError("dropped")

        def close(self):
            pass

    opened = []

    def fake_open(ep, *_a):
        opened.append(ep.model)
        return _PartialStream()

    monkeypatch.setattr(llm, "_open_stream", fake_open)
    assert list(llm.chat_stream([{"role": "user", "content": "hi"}])) == ["First chunk"]
    assert opened == ["m1"]


def test_unified_emotion_inference_and_normalization():
    from nikki.ai import moods

    assert llm._infer_emotion_from_text("Yay that is amazing!") == llm.infer_emotion("Yay that is amazing!")
    assert llm._infer_emotion_from_text("I'm so sorry that happened.") == llm.infer_emotion("I'm so sorry that happened.")
    for sample in ("Yay!", "I'm sorry", "What?", "Thank you!", "Ugh whatever", "Good night"):
        inferred = llm.infer_emotion(sample)
        assert inferred is None or inferred in moods.MOODS
    assert llm.normalize_emotion("sad") in moods.MOODS
    assert llm.normalize_emotion("empathetic") in moods.MOODS
    assert llm.normalize_emotion("thoughtful") in moods.MOODS


def test_parse_structured_reply_prose_lead_in_body_action_and_empty_speech():
    reply = llm._parse_structured_reply(
        'Sure! {"emotion": "empathetic", "speech": "I hear you.", "body_action": "Wave"}'
    )
    assert reply.speech == "I hear you."
    assert reply.emotion in ("grateful", "nervous", "content")
    assert reply.body_action == "wave"

    empty_reply = llm._parse_structured_reply('{"emotion": "happy", "speech": "   "}')
    assert empty_reply.speech == ""
    assert empty_reply.emotion == "happy"


def test_build_and_format_context_include_character_identity(monkeypatch):
    _clear_env(monkeypatch)
    ctx = llm.build_context(FakeState())
    assert ctx["character_likes"]
    assert ctx["character_dislikes"]
    assert ctx["character_quirks"]
    assert ctx["character_social_style"]
    assert ctx["character_boundaries"]
    formatted = llm._format_context(ctx)
    assert "likes:" in formatted
    assert "dislikes:" in formatted
    assert "quirks:" in formatted
    assert "style:" in formatted
    assert "boundaries:" in formatted


def test_build_context_populates_pending_reminders_episodes_milestones_and_first_chat(monkeypatch, tmp_path):
    from datetime import datetime, timedelta
    from nikki.companion import daily
    from nikki.companion.reminders import ReminderStore
    from nikki.ai.episodic_memory import EpisodicMemoryStore
    from nikki.ai.relationship_memory import RelationshipMemory
    from nikki.mind.digests import DigestStore

    _clear_env(monkeypatch)
    now_dt = datetime(2026, 12, 14, 15, 30)  # after 11:00am
    monkeypatch.setattr(daily, "DAILY_ANNOUNCER_FILE", tmp_path / "announcer.json")

    class _FakeDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now_dt

    monkeypatch.setattr(llm, "datetime", _FakeDateTime)

    reminders = ReminderStore(path=tmp_path / "rem.json", fired_path=tmp_path / "fired.json")
    reminders.add("submit tax form", timedelta(hours=2), now=now_dt)

    episodic = EpisodicMemoryStore(path=tmp_path / "ep.json")
    episodic.record("interview", "you practiced a python interview and scored 88 out of 100")
    episodic.record("meeting", "standup: decided to ship Friday")
    episodic.record("game_win", "played trivia and won")

    rel = RelationshipMemory(path=tmp_path / "rel.json")
    rel.mark("first_meeting")
    rel.mark("first_win")

    digests = DigestStore(tmp_path / "digests")
    yday = (now_dt - timedelta(days=1)).date()
    digests.save({
        "day": yday.isoformat(),
        "tough_day": True,
        "plan": "finish auth bug",
        "project_minutes": {"nikki": 95.0, "other": 10.0},
        "app_minutes": {},
        "accomplishments": ["fixed login"],
    })

    state = FakeState()
    state.reminders = reminders
    state.episodic_memory = episodic
    state.relationship_memory = rel
    state.digests = digests
    state.daily_announcer = daily.DailyAnnouncer(path=tmp_path / "announcer.json")

    ctx = llm.build_context(state)
    assert ctx["pending_reminders"]
    assert "submit tax form" in ctx["pending_reminders"][0]
    assert any("python interview" in ep for ep in ctx["recent_episodes"])
    assert any("standup" in ep for ep in ctx["recent_episodes"])
    assert any("trivia" in ep for ep in ctx["recent_episodes"])
    assert ctx["milestones_reached"] == ["first_meeting", "first_win"]
    assert ctx["first_chat_today"] is True
    assert ctx["yesterday_summary"] is not None
    assert "heavy" in ctx["yesterday_summary"]
    assert "finish auth bug" in ctx["yesterday_summary"]
    assert "nikki" in ctx["yesterday_summary"]
    assert "fixed login" in ctx["yesterday_summary"]

    formatted = llm._format_context(ctx)
    assert "pending reminders:" in formatted
    assert "recent events together:" in formatted
    assert "relationship milestones reached: first meeting, first win" in formatted
    assert "yesterday:" in formatted
    assert "first chat today:" in formatted

    # peek must not consume; only mark_chatted_today flips first_chat_today to False
    assert llm.build_context(state)["first_chat_today"] is True
    daily.mark_chatted_today(state, now=now_dt)
    assert llm.build_context(state)["first_chat_today"] is False


def test_conversation_messages_folds_rolling_summary_into_system_prompt():
    msgs = llm.conversation_messages(
        "what next?",
        {},
        [
            {"role": "system", "content": "Earlier conversation summary: discussed auth bug"},
            {"role": "user", "content": "what next?"},
        ],
    )
    assert msgs[0]["role"] == "system"
    assert "Earlier conversation summary: discussed auth bug" in msgs[0]["content"]
    assert len([m for m in msgs if m["role"] == "system"]) == 1
    assert msgs[1:] == [{"role": "user", "content": "what next?"}]


def test_effective_timeout_returns_connect_read_tuples_and_clamps():
    local_ep = llm._Endpoint("http://127.0.0.1:11434/v1", "m-local", "local", True)
    loopback_ep = llm._Endpoint("http://localhost:11434/v1", "m-loop", "sk-x", False)
    cloud_ep = llm._Endpoint("https://cloud.example/v1", "m-cloud", "sk-test", False)

    for action in ("chat", "tools", "work"):
        assert llm._effective_timeout(local_ep, None, action) == (0.5, 22.0)
        assert llm._effective_timeout(local_ep, 15.0, action) == (0.5, 15.0)
        assert llm._effective_timeout(local_ep, 30.0, action) == (0.5, 30.0)
    assert llm._effective_timeout(loopback_ep, None, "chat") == (0.5, 22.0)
    assert llm._effective_timeout(local_ep, 20.0, "stream") == (0.5, 20.0)
    assert llm._effective_timeout(local_ep, 0.2, "stream") == (0.2, 0.2)

    assert llm._effective_timeout(cloud_ep, 15.0, "chat") == (3.0, 15.0)
    assert llm._effective_timeout(cloud_ep, 12.0, "stream") == (3.0, 12.0)
    assert llm._effective_timeout(cloud_ep, 0.25, "chat") == (0.25, 0.25)

    assert llm._clamp_timeout((0.5, 22.0), None) == (0.5, 22.0)
    assert llm._clamp_timeout((3.0, 15.0), 10.0) == (3.0, 10.0)
    assert llm._clamp_timeout((0.5, 22.0), 0.1) == (0.1, 0.1)
    assert llm._clamp_timeout((3.0, 15.0), 0.0) is None
    assert llm._clamp_timeout((3.0, 15.0), -0.5) is None


def test_turn_deadline_s_defaults_and_env_override(monkeypatch):
    monkeypatch.delenv("NIKKI_LLM_TURN_DEADLINE_S", raising=False)
    local_ep = llm._Endpoint("http://127.0.0.1:11434/v1", "m-local", "local", True)
    cloud_ep = llm._Endpoint("https://cloud.example/v1", "m-cloud", "sk-test", False)

    assert llm._turn_deadline_s([local_ep, cloud_ep], None, "chat") == 25.0
    assert llm._turn_deadline_s([local_ep, cloud_ep], 30.0, "tools") == 30.0
    assert llm._turn_deadline_s([cloud_ep], 15.0, "chat") == 15.0
    assert llm._turn_deadline_s([local_ep, cloud_ep], 20.0, "stream") == 20.0

    monkeypatch.setenv("NIKKI_LLM_TURN_DEADLINE_S", "4.5")
    assert llm._turn_deadline_s([local_ep, cloud_ep], 15.0, "chat") == 4.5
    assert llm._turn_deadline_s([cloud_ep], 20.0, "stream") == 4.5

    for invalid in ("0", "-2", "not-a-number"):
        monkeypatch.setenv("NIKKI_LLM_TURN_DEADLINE_S", invalid)
        assert llm._turn_deadline_s([local_ep, cloud_ep], None, "chat") == 25.0


def test_complete_message_stops_calling_remaining_endpoints_after_deadline(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_TURN_DEADLINE_S", "0.25")
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("http://127.0.0.1:11435/v1", "m2", "local", True)
    ep3 = llm._Endpoint("https://cloud.example/v1", "m3", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2, ep3])
    monkeypatch.setattr(llm, "_mark_local_unhealthy", lambda _ep: None)

    clock = {"now": 100.0}
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])
    logs = []
    monkeypatch.setattr(llm.debug_log, "log", lambda *a, **kw: logs.append((a, kw)))
    calls = []

    def stalled_post(*_a, json=None, timeout=None, **_kw):
        calls.append(((json or {}).get("model"), timeout))
        clock["now"] += 0.3
        raise requests.ReadTimeout("stalled")

    monkeypatch.setattr(requests, "post", stalled_post)
    assert llm.chat([{"role": "user", "content": "hi"}]) is None
    assert calls == [("m1", (0.25, 0.25))]
    assert any(kw.get("status") == "deadline_exceeded" for _a, kw in logs)


def test_connect_timeout_fails_over_immediately_and_marks_local_unhealthy(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.delenv("NIKKI_LLM_TURN_DEADLINE_S", raising=False)
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])
    monkeypatch.setattr(llm.time, "sleep", lambda *_a: None)
    marked = []
    monkeypatch.setattr(llm, "_mark_local_unhealthy", lambda ep: marked.append(ep))
    calls = []

    def connect_timeout_then_ok(*_a, json=None, timeout=None, **_kw):
        model = (json or {}).get("model")
        calls.append((model, timeout))
        if model == "m1":
            raise requests.ConnectTimeout("refused")
        return _FakeResponse({"choices": [{"message": {"content": "cloud ok"}}]})

    monkeypatch.setattr(requests, "post", connect_timeout_then_ok)
    assert llm.chat([{"role": "user", "content": "hi"}]) == "cloud ok"
    assert calls == [("m1", (0.5, 22.0)), ("m2", (3.0, 15.0))]
    assert marked == [ep1]


def test_chat_stream_timeout_tuple_connect_timeout_and_shared_deadline(monkeypatch):
    monkeypatch.delenv("NIKKI_LLM_TURN_DEADLINE_S", raising=False)
    monkeypatch.setattr(llm.time, "monotonic", lambda: 100.0)
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    ep3 = llm._Endpoint("https://cloud2.example/v1", "m3", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])
    marked = []
    monkeypatch.setattr(llm, "_mark_local_unhealthy", lambda ep: marked.append(ep))
    seen = []

    class _WorkingStream:
        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield b'data: {"choices": [{"delta": {"content": "stream ok"}}]}'
            yield b"data: [DONE]"

        def close(self):
            pass

    def post_stream(*_a, json=None, timeout=None, **_kw):
        model = (json or {}).get("model")
        seen.append((model, timeout))
        if model == "m1":
            raise requests.ConnectTimeout("local connect stalled")
        return _WorkingStream()

    monkeypatch.setattr(requests, "post", post_stream)
    assert list(llm.chat_stream([{"role": "user", "content": "hi"}])) == ["stream ok"]
    assert seen == [("m1", (0.5, 20.0)), ("m2", (3.0, 12.0))]
    assert marked == [ep1]

    # Shared turn deadline stops calling ep2/ep3 once expired
    monkeypatch.setenv("NIKKI_LLM_TURN_DEADLINE_S", "0.25")
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2, ep3])
    clock = {"now": 50.0}
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])
    logs = []
    monkeypatch.setattr(llm.debug_log, "log", lambda *a, **kw: logs.append((a, kw)))
    deadline_calls = []

    def stalled_stream(*_a, json=None, timeout=None, **_kw):
        deadline_calls.append(((json or {}).get("model"), timeout))
        clock["now"] += 0.3
        raise requests.ConnectTimeout("stalled stream")

    monkeypatch.setattr(requests, "post", stalled_stream)
    assert list(llm.chat_stream([{"role": "user", "content": "hi"}])) == []
    assert deadline_calls == [("m1", (0.25, 0.25))]
    assert any(kw.get("status") == "deadline_exceeded" for _a, kw in logs)


def test_retry_backoff_sleep_capped_by_remaining_deadline(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_TURN_DEADLINE_S", "0.15")
    ep1 = llm._Endpoint("http://127.0.0.1:11434/v1", "m1", "local", True)
    ep2 = llm._Endpoint("https://cloud.example/v1", "m2", "sk-test", False)
    monkeypatch.setattr(llm, "_endpoints", lambda: [ep1, ep2])
    monkeypatch.setattr(llm, "_mark_local_unhealthy", lambda _ep: None)

    for call in (
        lambda: llm.chat([{"role": "user", "content": "hi"}]),
        lambda: list(llm.chat_stream([{"role": "user", "content": "hi"}])),
    ):
        clock = {"now": 100.0}
        sleeps = []
        calls = []
        logs = []
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])
        monkeypatch.setattr(llm.debug_log, "log", lambda *a, **kw: logs.append((a, kw)))

        def fake_sleep(secs):
            sleeps.append(secs)
            clock["now"] += secs

        def conn_err(*_a, json=None, **_kw):
            calls.append((json or {}).get("model"))
            clock["now"] += 0.03
            raise requests.ConnectionError("reset")

        monkeypatch.setattr(llm.time, "sleep", fake_sleep)
        monkeypatch.setattr(requests, "post", conn_err)

        result = call()
        assert result is None or result == []
        assert len(sleeps) == 1
        assert sleeps[0] == pytest.approx(0.12, abs=1e-6)
        assert sleeps[0] < llm._RETRY_BACKOFF_S
        assert calls == ["m1"]
        assert any(kw.get("status") == "deadline_exceeded" for _a, kw in logs)


def test_chat_forwards_response_format_and_falls_back_on_400(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    payloads = []

    def _post(*args, **kwargs):
        payloads.append(dict(kwargs["json"]))
        if len(payloads) == 1:
            resp = requests.Response()
            resp.status_code = 400
            raise requests.HTTPError("unsupported response_format", response=resp)
        return _FakeResponse({"choices": [{"message": {"content": '{"strokes": []}'}}]})

    monkeypatch.setattr(requests, "post", _post)
    out = llm.chat(
        [{"role": "user", "content": "return json"}],
        max_tokens=200,
        temperature=0.2,
        work=True,
        response_format={"type": "json_object"},
    )
    assert out == '{"strokes": []}'
    assert len(payloads) == 2
    assert payloads[0]["response_format"] == {"type": "json_object"}
    assert "response_format" not in payloads[1]
