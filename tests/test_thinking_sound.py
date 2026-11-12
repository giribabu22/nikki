"""A slow reply gets a short thinking sound ("Hmm, let me think.") so the
silence doesn't read as "she didn't hear me" -- only when the model is
slow, never over her own speech, and never in the conversation history."""
import time
from types import SimpleNamespace

import pytest

from nikki.ai import llm
from nikki.ai.conversation import ConversationContext
from nikki.automation import commands
from nikki.interaction import tts


@pytest.fixture
def spoken(monkeypatch):
    calls = []

    def fake_say(text, *a, record_as=None, wait=True, **k):
        calls.append((text, record_as))

    def fake_perform(text, emotion=None, wait=True, **k):
        calls.append((text, None))

    monkeypatch.setattr(tts, "say", fake_say)
    monkeypatch.setattr(tts, "perform", fake_perform)
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    monkeypatch.setattr(commands, "_THINKING_AFTER_S", 0.1)
    monkeypatch.setattr(llm, "build_context", lambda state, query=None: {})
    monkeypatch.delenv("NIKKI_THINKING_SOUNDS", raising=False)
    return calls


def _model(delay_s: float):
    def stream(prompt, context, history):
        def gen():
            time.sleep(delay_s)
            yield "Here's the thing.", "happy"
        return gen()
    return stream


def _state():
    return SimpleNamespace(bus=None, mood=None)


def test_a_slow_reply_gets_a_thinking_sound_first(spoken, monkeypatch):
    monkeypatch.setattr(llm, "stream_complete_with_history", _model(0.4))
    assert commands._stream_ai_reply(_state(), "explain monads", [])
    texts = [t for t, _ in spoken]
    assert texts[0] in commands._THINKING_LINES
    assert texts[1] == "Here's the thing."
    assert spoken[0][1] == ""  # kept out of the conversation history


def test_a_quick_reply_has_no_filler(spoken, monkeypatch):
    monkeypatch.setattr(llm, "stream_complete_with_history", _model(0.0))
    commands._stream_ai_reply(_state(), "hi", [])
    time.sleep(0.2)  # past the filler delay: the cancelled timer stays quiet
    assert [t for t, _ in spoken] == ["Here's the thing."]


def test_no_filler_over_something_she_is_already_saying(spoken, monkeypatch):
    monkeypatch.setattr(tts, "is_busy", lambda: True)
    monkeypatch.setattr(llm, "stream_complete_with_history", _model(0.3))
    commands._stream_ai_reply(_state(), "explain monads", [])
    assert [t for t, _ in spoken] == ["Here's the thing."]


def test_the_filler_can_be_switched_off(spoken, monkeypatch):
    monkeypatch.setenv("NIKKI_THINKING_SOUNDS", "false")
    monkeypatch.setattr(llm, "stream_complete_with_history", _model(0.3))
    commands._stream_ai_reply(_state(), "explain monads", [])
    assert [t for t, _ in spoken] == ["Here's the thing."]


def test_the_same_filler_never_twice_running(monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, **k: said.append(text))
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    for _ in range(20):
        commands._say_thinking()
    assert all(a != b for a, b in zip(said, said[1:]))


def test_an_unrecorded_line_never_reaches_the_history(monkeypatch):
    """record_as="" -- heard, shown, but not a conversation turn."""
    conv = ConversationContext()
    conv.add_user("explain monads")
    def listener(text, mood, priority):
        conv.add_spoken(text)

    tts.add_said_listener(listener)
    try:
        tts.say("Hmm, let me think.", record_as="")
        tts.say("A monad wraps a value.")
    finally:
        tts.remove_said_listener(listener)
    assert [t.text for t in conv._turns if t.role == "assistant"] == ["A monad wraps a value."]
    assert tts.last_said == "A monad wraps a value."
