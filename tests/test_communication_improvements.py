"""Tests for the communication improvements between users and Nikki."""
from types import SimpleNamespace
import pytest

from nikki.automation import commands, command_intents
from nikki.interaction import tts


@pytest.fixture
def test_state(monkeypatch):
    said = []
    performed = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    # The canned replies under test, not a live (billed) model call when an AI key is set.
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    monkeypatch.setattr(tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, mood, **kw: performed.append((text, mood)))
    monkeypatch.setattr(commands.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, mood, **kw: performed.append((text, mood)))
    monkeypatch.setattr(command_intents.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(command_intents.tts, "perform", lambda text, mood, **kw: performed.append((text, mood)))

    return SimpleNamespace(
        muted=False,
        bus=None,
        state=None,
        needs=SimpleNamespace(energy=80, curiosity=70),
        affection=SimpleNamespace(record=lambda *a: None),
        dialogue_history=None,
        on_quit=None,
        said=said,
        performed=performed,
    )


def test_thank_you_intent(test_state):
    commands.handle("thank you so much", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert mood == "grateful"
    assert "welcome" in text.lower() or "help" in text.lower() or "for you" in text.lower()


def test_apology_intent(test_state):
    commands.handle("sorry about that", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert mood == "content"
    assert "worries" in text.lower() or "good" in text.lower() or "apologize" in text.lower() or "problem" in text.lower()


def test_user_empathy_tired(test_state):
    commands.handle("i'm really tired today", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert "rest" in text.lower() or "easy" in text.lower()


def test_what_can_you_do(test_state):
    commands.handle("what can you do", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert "weather" in text.lower() and "games" in text.lower()


def test_fun_fact(test_state):
    commands.handle("tell me a fact", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert mood == "curious"
    assert len(text) > 20


def test_how_is_your_day(test_state):
    commands.handle("how is your day going", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert "day" in text.lower() or "desktop" in text.lower() or "exploring" in text.lower()


def test_natural_greetings(test_state):
    commands.handle("hey there", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert "hello" in text.lower()


def test_conversational_ok(test_state):
    commands.handle("sounds good", None, test_state)
    assert len(test_state.performed) == 1
    text, mood = test_state.performed[0]
    assert any(w in text.lower() for w in ("sounds", "awesome", "got it", "perfect", "great"))
