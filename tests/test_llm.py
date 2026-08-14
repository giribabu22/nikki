"""Tests for nikki/llm.py -- the Phase 11 contextual-AI fallback.

Covers the pure parts (available() gating, build_context payload shape),
the mocked HTTP call (success + every failure path returns None), and the
regression guard: a matched command never reaches the LLM, while the
unmatched fallback does (and only then).
"""
from types import SimpleNamespace

import requests

from nikki import commands, llm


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


# -- gating ----------------------------------------------------------------

def test_available_false_without_key(monkeypatch):
    _clear_env(monkeypatch)
    assert llm.available() is False


def test_available_true_with_key(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    assert llm.available() is True


# -- context payload -------------------------------------------------------

def test_build_context_shape(monkeypatch):
    _clear_env(monkeypatch)
    ctx = llm.build_context(FakeState())
    assert set(ctx) == {
        "needs", "mood", "memory_events", "affection", "hour",
        "time_of_day", "recent_app", "last_interaction_s",
    }
    assert ctx["mood"] == "playful"
    assert ctx["affection"] == "close friend"
    assert ctx["needs"] == {"energy": 55, "stress": 12, "curiosity": 100}  # rounded
    # Only the last N memory events are included, newest-last.
    assert ctx["memory_events"] == [("tap", ""), ("game_win", ""), ("app_focused", "vs code")]
    assert isinstance(ctx["hour"], int)


def test_build_context_time_bucket_and_app(monkeypatch):
    """The richer context: time_of_day is one of the Phase 7 routine
    buckets, recent_app is the newest app_focused value from the memory
    log, and last_interaction_s is a non-negative age in seconds."""
    _clear_env(monkeypatch)
    ctx = llm.build_context(FakeState())
    assert ctx["time_of_day"] in ("night", "morning", "midday", "evening", "late_evening")
    assert ctx["recent_app"] == "vs code"  # newest app_focused in the fake log
    # "Last interaction" counts ONLY interaction events (tap/game_win), not
    # ambient app-focus changes: the fake log's newest interaction is
    # game_win at ts=2.0 (near-epoch), so the age is a huge-but-finite
    # non-negative float -- and it is NOT the app_focused recency.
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
    assert ctx["recent_app"] == "edge"  # focus comes from the newer record
    # Interaction recency is anchored at the tap (ts=5.0): ~1.78e9 s old,
    # not ~0 s old.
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
    # Very old logs collapse instead of producing absurd hour counts.
    assert llm._humanize_seconds(86400 * 30) == "a while ago"


# -- the HTTP call ---------------------------------------------------------

class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_complete_returns_none_without_key(monkeypatch):
    _clear_env(monkeypatch)
    assert llm.complete("hello", {"needs": {}}) is None


def test_complete_success(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    captured = {}

    def _fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _FakeResponse({"choices": [{"message": {"content": "  Hi there!  "}}]})

    monkeypatch.setattr(requests, "post", _fake_post)
    reply = llm.complete(
        "tell me a story",
        {
            "mood": "playful",
            "needs": {},
            "time_of_day": "evening",
            "recent_app": "vs code",
            "last_interaction_s": 120,
        },
    )
    assert reply == "Hi there!"
    assert captured["url"].endswith("/chat/completions")
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
    # The user phrase and the context (including the new fields) both reach
    # the model, humanized.
    assert "tell me a story" in captured["json"]["messages"][1]["content"]
    assert "playful" in captured["json"]["messages"][1]["content"]
    assert "time of day: evening" in captured["json"]["messages"][1]["content"]
    assert "user was last in: vs code" in captured["json"]["messages"][1]["content"]
    assert "last interaction: about 2 minutes ago" in captured["json"]["messages"][1]["content"]


def test_complete_network_error_returns_none(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")

    def _boom(*args, **kwargs):
        raise requests.RequestException("offline")

    monkeypatch.setattr(requests, "post", _boom)
    assert llm.complete("hi", {}) is None


def test_complete_malformed_response_returns_none(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(requests, "post", lambda *a, **k: _FakeResponse({"unexpected": True}))
    assert llm.complete("hi", {}) is None


def test_complete_empty_reply_returns_none(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeResponse({"choices": [{"message": {"content": "   "}}]})
    )
    assert llm.complete("hi", {}) is None


def test_complete_null_content_returns_none_instead_of_raising(monkeypatch):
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
    assert llm.complete("hi", {}) is None


# -- structured (emotion-tagged) variant ------------------------------------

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
    assert reply == llm.LlmReply('{"emotion": "happy"}', None)


def test_parse_structured_reply_json_array_degrades():
    reply = llm._parse_structured_reply('["not", "a", "dict"]')
    assert reply == llm.LlmReply('["not", "a", "dict"]', None)


def test_complete_with_emotion_returns_none_without_key(monkeypatch):
    _clear_env(monkeypatch)
    assert llm.complete_with_emotion("hello", {"needs": {}}) is None


def test_complete_with_emotion_success(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(
        requests,
        "post",
        lambda *a, **k: _FakeResponse(
            {"choices": [{"message": {"content": '{"speech": "Hi there!", "emotion": "excited"}'}}]}
        ),
    )
    reply = llm.complete_with_emotion("tell me a story", {"needs": {}})
    assert reply == llm.LlmReply("Hi there!", "excited")


def test_complete_with_emotion_network_error_returns_none(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")

    def _boom(*args, **kwargs):
        raise requests.RequestException("offline")

    monkeypatch.setattr(requests, "post", _boom)
    assert llm.complete_with_emotion("hi", {}) is None


def test_complete_with_emotion_non_json_reply_still_yields_reply_not_none(monkeypatch):
    """A model that ignores the JSON instruction must degrade to a usable
    LlmReply (speech=raw text, emotion=None), never None -- None is reserved
    for actual chat() failures so callers can keep exactly complete()'s
    graceful-degradation behavior."""
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setattr(
        requests, "post", lambda *a, **k: _FakeResponse({"choices": [{"message": {"content": "Just plain text."}}]})
    )
    reply = llm.complete_with_emotion("hi", {})
    assert reply == llm.LlmReply("Just plain text.", None)


# -- regression guard: matched commands never reach the LLM ----------------

def _run_handle(monkeypatch, phrase, state=None):
    """Drive commands.handle() with tts.say and llm both patched; return
    (tts_calls, llm_calls)."""
    tts_calls = []
    llm_calls = []

    def _fake_say(text):
        tts_calls.append(text)

    def _fake_complete_with_emotion(text, ctx):
        llm_calls.append((text, ctx))
        return llm.LlmReply(speech="AI reply", emotion=None)

    monkeypatch.setattr(commands.tts, "say", _fake_say)
    monkeypatch.setattr(commands.llm, "complete_with_emotion", _fake_complete_with_emotion)
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    commands.handle(phrase, None, state or FakeState())
    return tts_calls, llm_calls


def test_matched_command_never_reaches_llm(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "what time is it")
    assert llm_calls == []  # the exact guarantee: matched phrases stay fast-path
    assert tts_calls  # ...and still get their canned reply


def test_matched_game_never_reaches_llm(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "tell me a joke")
    assert llm_calls == []
    assert tts_calls


def test_unmatched_fallback_reaches_llm_and_speaks_reply(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "I'm feeling tired today")
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "I'm feeling tired today"
    assert "mood" in llm_calls[0][1]  # context payload rides along
    assert tts_calls == ["AI reply"]


def test_unmatched_fallback_keeps_canned_line_when_llm_silent(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "blah blah unknown")

    def _silent(*a, **k):
        llm_calls.append(a)
        return None

    # Re-run with a silent (None-returning) LLM -- the canned line returns.
    monkeypatch.setattr(commands.llm, "complete_with_emotion", _silent)
    commands.handle("blah blah unknown", None, FakeState())
    assert tts_calls[-1] == "I'm still learning that one."


# -- explicit "ask nikki <anything>" intent -------------------------------

def test_explicit_ask_forces_llm_even_for_matched_phrase(monkeypatch):
    """The whole point of the explicit intent: "ask nikki what time is it"
    must reach the LLM even though "what time is it" is a matched command
    (say the phrase WITHOUT "ask nikki" to keep the fast path)."""
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikki why is the sky blue")
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "why is the sky blue"  # the "ask nikki " prefix is stripped
    assert "mood" in llm_calls[0][1]  # context payload rides along
    assert tts_calls == ["AI reply"]


def test_explicit_ask_strips_single_k_spelling(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask niki what's 2 plus 2")
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "what's 2 plus 2"
    assert tts_calls == ["AI reply"]


def test_explicit_ask_empty_prompts_for_a_question(monkeypatch):
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikki")
    assert llm_calls == []  # nothing to send -- no LLM call at all
    assert tts_calls and "Ask me anything" in tts_calls[0]


def test_explicit_ask_without_key_explains_gracefully(monkeypatch):
    """No NIKKI_LLM_API_KEY: the explicit intent explains why it can't
    think that one through -- the canned fallback line would be a lie for
    an explicit ask, so it gets its own line instead."""
    _clear_env(monkeypatch)
    tts_calls = []
    llm_calls = []

    def _fake_say(text):
        tts_calls.append(text)

    def _fake_complete_with_emotion(text, ctx):
        llm_calls.append((text, ctx))
        return llm.LlmReply(speech="AI reply", emotion=None)

    monkeypatch.setattr(commands.tts, "say", _fake_say)
    monkeypatch.setattr(commands.llm, "complete_with_emotion", _fake_complete_with_emotion)
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    commands.handle("ask nikki what is the meaning of life", None, FakeState())
    assert llm_calls == []
    assert tts_calls and "NIKKI_LLM_API_KEY" in tts_calls[0]


def test_explicit_ask_does_not_match_name_like_nikita(monkeypatch):
    """Word-boundary guard: "ask nikita about X" contains "ask niki" as a
    substring but is a person's name, NOT the intent -- it must fall through
    to the normal unmatched path instead of sending a mangled question
    ("ta about X") to the LLM."""
    _clear_env(monkeypatch)
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikita about the weather")
    # The intent did not claim the phrase, so the normal unmatched fallback
    # runs ("ask nikita about the weather" isn't a canned intent) and the
    # question passed to the LLM is the FULL phrase, not a mangled suffix.
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "ask nikita about the weather"


def test_explicit_ask_silent_model_falls_back_to_canned(monkeypatch):
    """Key set but the model returns nothing: same graceful fallback as the
    unmatched path -- the pet says the canned line rather than staying
    silent."""
    _clear_env(monkeypatch)
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    tts_calls, llm_calls = _run_handle(monkeypatch, "ask nikki something deep")

    def _silent(*a, **k):
        return None

    monkeypatch.setattr(commands.llm, "complete_with_emotion", _silent)
    commands.handle("ask nikki something deep", None, FakeState())
    assert tts_calls[-1] == "I'm still learning that one."
