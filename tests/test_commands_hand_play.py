"""Tests for hand play's voice commands (commands.py's _handle_hand_play
branch) and its camera hand-offs: gesture control and hand play never run
together, and camera games pause hand play and bring it back in the same
mode."""
from types import SimpleNamespace

from nikki.automation import commands


class _Controller:
    def __init__(self, running=False, mode="drag"):
        self.running = running
        self.mode = mode
        self.calls = []

    def start(self, mode=None):
        self.calls.append(("start", mode))
        self.running = True
        if mode is not None:
            self.mode = mode

    def stop(self):
        self.calls.append(("stop",))
        self.running = False

    def set_mode(self, mode):
        self.calls.append(("set_mode", mode))
        self.mode = mode


def _state(hand_running=False, gestures_running=False):
    return SimpleNamespace(
        muted=False,
        bus=None,
        level_meter=None,
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
        hand_play=_Controller(running=hand_running),
        gestures=_Controller(running=gestures_running),
    )


def _run(monkeypatch, phrase, state):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    commands.handle(phrase, None, state)
    return said


def test_start_hand_play_starts_in_the_last_mode(monkeypatch):
    state = _state()
    _run(monkeypatch, "nikki start hand play", state)
    assert state.hand_play.calls == [("start", None)]
    assert state.gestures.calls == []


def test_a_mode_phrase_starts_hand_play_in_that_mode(monkeypatch):
    state = _state()
    _run(monkeypatch, "rotate mode", state)
    assert state.hand_play.calls == [("start", "rotate")]


def test_a_mode_phrase_while_running_just_switches(monkeypatch):
    state = _state(hand_running=True)
    _run(monkeypatch, "switch to scale mode", state)
    assert state.hand_play.calls == [("set_mode", "scale")]


def test_stop_hand_play(monkeypatch):
    state = _state(hand_running=True)
    said = _run(monkeypatch, "stop hand play", state)
    assert state.hand_play.calls == [("stop",)]
    assert said == ["Hand play off."]


def test_starting_hand_play_turns_gesture_control_off(monkeypatch):
    state = _state(gestures_running=True)
    _run(monkeypatch, "start hand play", state)
    assert state.gestures.calls == [("stop",)]
    assert state.hand_play.calls == [("start", None)]


def test_starting_gesture_control_turns_hand_play_off(monkeypatch):
    state = _state(hand_running=True)
    _run(monkeypatch, "start gesture control", state)
    assert ("stop",) in state.hand_play.calls
    assert state.gestures.calls == [("start", None)]


def test_camera_priority_pauses_and_restores_hand_play_mode():
    state = _state(hand_running=True)
    state.hand_play.mode = "animate"
    with commands._CameraPriority(state):
        assert not state.hand_play.running
    assert state.hand_play.calls == [("stop",), ("start", "animate")]


def test_camera_priority_leaves_hand_play_off_if_it_was_off():
    state = _state()
    with commands._CameraPriority(state):
        pass
    assert state.hand_play.calls == []
