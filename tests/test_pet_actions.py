"""Tests for pet movement, dance, sleep, wait, and corner intents + wander dispatch."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from nikki.automation import command_intents, commands
from nikki.core.intents import REGISTRY
from nikki.ui.ui_wander import WanderMixin


@pytest.fixture(autouse=True)
def _ensure_intents_registered():
    if REGISTRY.get("PET_DANCE") is None:
        command_intents.register(commands)


def _make_state():
    bus = MagicMock()
    return SimpleNamespace(bus=bus, context=SimpleNamespace(current_window_rect=None), muted=False)


@pytest.mark.parametrize(
    ("phrase", "expected_intent", "expected_mode"),
    [
        ("Can you do dance, Nikki?", "PET_DANCE", "dance"),
        ("dance for me", "PET_DANCE", "dance"),
        ("Can you move right side?", "PET_MOVE_RIGHT", "move_right"),
        ("move to the right", "PET_MOVE_RIGHT", "move_right"),
        ("And you move left side", "PET_MOVE_LEFT", "move_left"),
        ("go to the left side", "PET_MOVE_LEFT", "move_left"),
        ("Can you sleep?", "PET_SLEEP", "sleep"),
        ("take a nap", "PET_SLEEP", "sleep"),
        ("Can you wait for me?", "PET_WAIT", "wait"),
        ("wait here for 10 minutes", "PET_WAIT", "wait"),
    ],
)
def test_pet_action_intents_match_and_publish(phrase, expected_intent, expected_mode, monkeypatch):
    monkeypatch.setattr("nikki.interaction.tts.say", lambda *a, **kw: None)
    state = _make_state()
    result = REGISTRY.dispatch(state, phrase)
    assert result is not None
    assert result.intent == expected_intent
    assert result.is_action is True
    companion_calls = [c for c in state.bus.publish.call_args_list if c.args == ("companion_request",)]
    assert len(companion_calls) == 1
    assert companion_calls[0].kwargs["mode"] == expected_mode


def test_corner_intent_parses_side_sit_and_duration(monkeypatch):
    monkeypatch.setattr("nikki.interaction.tts.say", lambda *a, **kw: None)
    state = _make_state()
    result = REGISTRY.dispatch(
        state,
        "Can you sit there in the corner, left side corner for 40 minutes?",
    )
    assert result is not None
    assert result.intent == "PET_MOVE_CORNER"
    state.bus.publish.assert_any_call(
        "companion_request",
        mode="move_corner",
        corner="bottom_left",
        sit=True,
        duration_s=2400.0,
    )


def test_wander_on_companion_request_routes_new_modes():
    class DummyPet(WanderMixin):
        def __init__(self):
            self.forced_calls = []
            self.moved_calls = []

        def _start_forced_pose(self, name, duration_s=None, speak=True):
            self.forced_calls.append((name, duration_s, speak))

        def move_to_spot(self, spot, *, sit=False, duration_s=None):
            self.moved_calls.append((spot, sit, duration_s))

    pet = DummyPet()
    pet._on_companion_request(mode="dance", duration_s=30.0)
    pet._on_companion_request(mode="wait", duration_s=60.0)
    pet._on_companion_request(mode="sleep", duration_s=120.0)
    pet._on_companion_request(mode="move_right")
    pet._on_companion_request(mode="move_left")
    pet._on_companion_request(mode="move_corner", corner="bottom_left", sit=True, duration_s=2400.0)

    assert pet.forced_calls == [
        ("dance", 30.0, False),
        ("wait", 60.0, False),
        ("sleep", 120.0, False),
    ]
    assert pet.moved_calls == [
        ("right", False, None),
        ("left", False, None),
        ("bottom_left", True, 2400.0),
    ]
