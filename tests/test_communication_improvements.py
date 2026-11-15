"""Tests for the communication improvements between users and Nikki."""
from types import SimpleNamespace
import pytest

from nikki.automation import commands, command_intents
from nikki.interaction import tts
from nikki.ai import intelligence


@pytest.fixture
def test_state(monkeypatch):
    said = []
    performed = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    monkeypatch.setattr(tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))
    monkeypatch.setattr(commands.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))
    monkeypatch.setattr(command_intents.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(command_intents.tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))

    # Dynamic intelligence response generator
    def mock_gen_resp(state, spoken_text, context=None, history=None, stream=False):
        low = spoken_text.lower()
        if "thank" in low:
            res = {"speech": "You're very welcome!", "emotion": "grateful", "body_action": "jump"}
        elif "sorry" in low:
            res = {"speech": "No worries at all!", "emotion": "content", "body_action": "turn"}
        elif "tired" in low:
            res = {"speech": "Make sure to rest and take it easy!", "emotion": "content", "body_action": None}
        elif "what can you do" in low:
            res = {"speech": "I can check the weather, play games, and more!", "emotion": "happy", "body_action": None}
        elif "fact" in low:
            res = {"speech": "Fun fact: Honey never spoils even after thousands of years!", "emotion": "curious", "body_action": None}
        elif "day" in low:
            res = {"speech": "My day is going great on your desktop!", "emotion": "happy", "body_action": None}
        elif any(g in low for g in ("hey", "hello", "hi")):
            res = {"speech": "Hello there!", "emotion": "happy", "body_action": None}
        elif "sounds good" in low or "ok" in low:
            res = {"speech": "Awesome, sounds good!", "emotion": "content", "body_action": None}
        else:
            res = {"speech": "I hear you!", "emotion": "happy", "body_action": None}

        if stream:
            def _gen():
                yield res
            return _gen()
        return res

    monkeypatch.setattr(intelligence, "generate_conversational_response", mock_gen_resp)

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
