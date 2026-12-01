"""Tests for Nikki's Pipeline & Intent Dispatch (commands.py & command_intents.py).

Verifies:
1. Dynamic LLM Communication Intelligence routing for all conversational intents & chit-chat.
2. Honest offline response reporting when the local/cloud LLM is offline or unreachable.
3. Explicit tool/action command routing through the Intent Registry with risk tiers intact.
4. Mute / Unmute highest-priority handling.
"""
from types import SimpleNamespace
import pytest

from nikki.automation import commands, command_intents
from nikki.ai import intelligence, llm
from nikki.core.intents import REGISTRY, Risk
from nikki.interaction import tts


@pytest.fixture
def dispatch_state(monkeypatch):
    said = []
    performed = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))
    monkeypatch.setattr(commands.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))
    monkeypatch.setattr(command_intents.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(command_intents.tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))

    bus_events = []
    bus = SimpleNamespace(
        publish=lambda name, **kw: bus_events.append((name, kw)),
        subscribe=lambda *a, **k: None,
    )

    state = SimpleNamespace(
        muted=False,
        focus_until=None,
        bus=bus,
        state=None,
        mood="content",
        needs=SimpleNamespace(energy=80, curiosity=70, apply_event=lambda *a: None),
        affection=SimpleNamespace(record=lambda *a: None, level="friend", nickname=lambda: "Boss"),
        dialogue_history=None,
        threads=SimpleNamespace(take=lambda: None, active=lambda: None, clear=lambda: None),
        conversation=SimpleNamespace(add_user=lambda t: None, build_history=lambda: [], answering_question=lambda: False),
        on_quit=None,
        said=said,
        performed=performed,
        bus_events=bus_events,
    )
    return state


def test_conversational_utterances_route_to_intelligence(dispatch_state, monkeypatch):
    """Conversational lines route directly to LLM Communication Intelligence."""
    monkeypatch.setattr(llm, "available", lambda: True)

    calls = []
    def mock_gen(state, text, context=None, history=None, stream=False):
        calls.append(text)
        chunk = intelligence.ConversationalChunk(
            speech=f"Dynamic response to: {text}",
            emotion="happy",
            body_action="jump",
        )
        if stream:
            def _gen():
                yield chunk
            return _gen()
        return chunk

    monkeypatch.setattr(intelligence, "generate_conversational_response", mock_gen)

    # Conversational prompts
    commands.handle("hello nikki", None, dispatch_state)
    assert len(calls) == 1
    assert "hello nikki" in calls[0].lower()
    assert len(dispatch_state.performed) == 1
    assert "Dynamic response to: hello nikki" in dispatch_state.performed[0][0]

    # Chit-chat
    commands.handle("what are your thoughts on black holes?", None, dispatch_state)
    assert len(calls) == 2
    assert "black holes" in calls[1].lower()


def test_honest_offline_response_when_model_unreachable(dispatch_state, monkeypatch):
    """When LLM is offline or unreachable, reports status honestly without canned fake lines."""
    monkeypatch.setattr(llm, "available", lambda: False)

    offline_calls = []
    def mock_offline(state=None):
        offline_calls.append(1)
        return intelligence.ConversationalResponse(
            speech="My local brain is still initializing, give me a few moments to catch up!",
            emotion="sleepy",
            body_action="turn",
        )

    monkeypatch.setattr(intelligence, "honest_offline_response", mock_offline)

    commands.handle("how are you doing today?", None, dispatch_state)
    assert len(offline_calls) >= 1
    # Spoken honestly
    all_spoken = [t[0] for t in dispatch_state.performed] + dispatch_state.said
    assert any("local brain is still initializing" in s.lower() for s in all_spoken)


def test_explicit_tool_action_preserves_registry_and_safety(dispatch_state, monkeypatch):
    """Explicit tool/action commands route through Intent Registry with safety checks intact."""
    # Low-risk action: SYSTEM_TIME
    time_called = []
    monkeypatch.setattr(command_intents.system_control, "say_current_time", lambda: time_called.append(1))

    commands.handle("what time is it", None, dispatch_state)
    assert len(time_called) == 1

    # Medium-risk action: SYSTEM_LOCK
    lock_intent = REGISTRY.get("SYSTEM_LOCK")
    assert lock_intent is not None
    assert lock_intent.risk == Risk.MEDIUM


def test_mute_and_unmute_highest_priority(dispatch_state):
    """Mute and unmute are handled with highest priority."""
    assert not dispatch_state.muted

    # Say mute
    commands.handle("nikki please go to sleep", None, dispatch_state)
    assert dispatch_state.muted is True

    # Say wake while muted
    commands.handle("wake up nikki", None, dispatch_state)
    assert dispatch_state.muted is False
