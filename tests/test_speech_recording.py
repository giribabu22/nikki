"""Tests for the voice layer's said-listener (nikki/interaction/tts.py) and
NikkiState.record_spoken: every line Nikki speaks -- whoever speaks it --
reaches the conversation history and the bus as nikki_said. Uses tts's
no-voice-model path, which still runs the listeners but plays nothing."""
from types import SimpleNamespace

import pytest

from nikki.ai.conversation import ConversationContext
from nikki.core.state import NikkiState
from nikki.interaction import tts


def _no_voice_model(monkeypatch):
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "last_said", tts.last_said)  # say() sets it; restore afterwards


@pytest.fixture
def heard(monkeypatch):
    lines = []
    _no_voice_model(monkeypatch)
    monkeypatch.setattr(tts, "_said_listeners", [lambda text, mood, priority: lines.append((text, mood, priority))])
    return lines


def test_say_notifies_listeners_with_the_spoken_text(heard):
    tts.say("Weather where?")
    assert heard == [("Weather where?", None, None)]


def test_perform_passes_mood_and_tier_through(heard):
    tts.perform("You won!", "excited")
    assert heard == [("You won!", "excited", "reacting")]


def test_nothing_left_to_say_notifies_nobody(heard):
    tts.say("   ")
    assert heard == []


def test_a_broken_listener_costs_neither_the_line_nor_other_listeners(monkeypatch):
    seen = []

    def broken(*_args):
        raise RuntimeError("boom")

    _no_voice_model(monkeypatch)
    monkeypatch.setattr(tts, "_said_listeners", [broken, lambda text, *_rest: seen.append(text)])
    tts.say("Still here.")
    assert seen == ["Still here."]
    assert tts.last_said == "Still here."


def test_add_and_remove_listener_are_idempotent(monkeypatch):
    monkeypatch.setattr(tts, "_said_listeners", [])

    def listener(*_args):
        pass

    tts.add_said_listener(listener)
    tts.add_said_listener(listener)
    assert tts._said_listeners == [listener]
    tts.remove_said_listener(listener)
    tts.remove_said_listener(listener)
    assert tts._said_listeners == []


def test_record_spoken_feeds_conversation_and_publishes_nikki_said():
    published = []
    state = SimpleNamespace(
        conversation=ConversationContext(),
        bus=SimpleNamespace(publish=lambda name, **payload: published.append((name, payload))),
    )
    NikkiState.record_spoken(state, "Nice song!", "playful", "ambient")
    # An ambient remark joins the conversation once the user answers it.
    state.conversation.add_user("thanks, it's my favorite")
    assert state.conversation.build_history() == [
        {"role": "assistant", "content": "Nice song!"},
        {"role": "user", "content": "thanks, it's my favorite"},
    ]
    assert published == [("nikki_said", {"text": "Nice song!", "mood": "playful", "priority": "ambient"})]
