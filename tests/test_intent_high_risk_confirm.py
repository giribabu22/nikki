from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core.intents import REGISTRY, Risk


@pytest.fixture
def state(monkeypatch):
    from nikki.avatar import body_log

    monkeypatch.setattr(commands.history, "record", Mock())
    monkeypatch.setattr(commands.history, "forget_all", Mock())
    monkeypatch.setattr(body_log, "shared", Mock())
    return SimpleNamespace(
        muted=False, threads=ThreadStore(), bus=None, semantic_memory=Mock(),
        episodic_memory=Mock(), relationship_memory=Mock(), memory=Mock(), journal=Mock(),
    )


def test_every_high_intent_requires_voice_confirmation(state):
    phrases = {
        "FORGET_ALL_MEMORY": "forget everything about me",
        "MCP_KILL_PROCESS": "kill process 1234",
        "MCP_KILL_BY_NAME": "kill python",
    }
    assert set(phrases) == {i.name for i in REGISTRY._intents.values() if i.risk == Risk.HIGH}
    for name, phrase in phrases.items():
        assert REGISTRY.dispatch(state, phrase, source="voice").intent == "CONFIRM_REQUIRED"
        assert state.threads.active().context["pending_intent"] == name


@pytest.mark.parametrize("source", ["voice", "text"])
def test_wipe_requires_its_own_yes_once(state, source):
    commands.handle("forget everything about me", None, state, source=source)
    pending = state.threads.active()
    assert "delete everything" in pending.question and pending.context["source"] == source
    stores = [state.semantic_memory, state.episodic_memory, state.relationship_memory,
              state.memory, state.journal, commands.history]
    for store in stores:
        store.forget_all.assert_not_called()
    commands.handle("yes", None, state, source=source)
    assert state.threads.active() is None
    assert not commands._resolve_open_thread("yes", state)
    for store in stores:
        store.forget_all.assert_called_once_with()


@pytest.mark.parametrize("reply", ["no", "cancel", "please tell me the time", "yes but only today's", "maybe"])
def test_unrelated_or_ambiguous_answer_never_wipes(state, reply):
    result = REGISTRY.dispatch(state, "clear all memory", confirmed=True)
    assert result.intent == "CONFIRM_REQUIRED"
    commands._resolve_open_thread(reply, state)
    state.semantic_memory.forget_all.assert_not_called()


def test_expired_or_changed_request_cannot_wipe(state):
    REGISTRY.dispatch(state, "clear all memory")
    state.threads.active().expires_at = 0
    assert not commands._resolve_open_thread("yes", state)
    REGISTRY.dispatch(state, "clear all memory")
    state.threads.active().context["text"] = "forget this"
    commands._resolve_open_thread("yes", state)
    state.semantic_memory.forget_all.assert_not_called()


def test_no_thread_or_unrelated_confirmation_cannot_wipe(state):
    state.threads.open("confirm", "Open Notepad?", {"pending_intent": "FORGET_ALL_MEMORY", "text": "clear all memory"})
    commands._resolve_open_thread("yes", state)
    state.threads = None
    assert REGISTRY.dispatch(state, "clear all memory").intent == "CONFIRM_REQUIRED"
    state.semantic_memory.forget_all.assert_not_called()
