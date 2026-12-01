"""The heavy packages are optional extras now (requirements.txt,
pyproject [project.optional-dependencies]). Each feature that needs one
must say it's off -- not die on an ImportError in a background thread."""
from __future__ import annotations

import pytest

from nikki.perception import gestures, hand_play, vision_games


@pytest.fixture
def no_mediapipe(monkeypatch):
    monkeypatch.setattr(gestures, "mediapipe_installed", lambda: False)

    def _must_not_build(*_args, **_kwargs):
        raise AssertionError("a tracker was built without mediapipe")

    monkeypatch.setattr(gestures, "_make_hands", _must_not_build)
    monkeypatch.setattr(gestures, "_make_face_mesh", _must_not_build)
    monkeypatch.setattr(hand_play, "_make_hands", _must_not_build)
    monkeypatch.setattr(gestures, "open_camera", _must_not_build)
    monkeypatch.setattr(hand_play, "open_camera", _must_not_build)


class _Bus:
    def __init__(self):
        self.published = []

    def publish(self, name, **payload):
        self.published.append((name, payload))


def test_gesture_control_without_mediapipe_says_why_and_never_opens_the_camera(no_mediapipe):
    controller = gestures.GestureController()
    bus = _Bus()
    controller.attach_bus(bus)
    controller._run_camera()
    assert (gestures.GESTURE_CONTROL_STOPPED_EVENT, {"reason": "no_mediapipe"}) in bus.published


def test_hand_play_without_mediapipe_says_why(no_mediapipe):
    controller = hand_play.HandPlayController()
    bus = _Bus()
    controller.attach_bus(bus)
    controller._run_camera()
    assert bus.published == [(hand_play.HAND_PLAY_STOPPED_EVENT, {"reason": "no_mediapipe"})]


def test_camera_games_fall_back_to_voice_without_mediapipe(no_mediapipe, monkeypatch):
    monkeypatch.setattr(vision_games, "_CameraSession", lambda: pytest.fail("camera opened"))
    assert vision_games.read_gesture(timeout_s=5.0) is None
    assert vision_games.watch_for_gesture(max_wait_s=5.0) is None
    assert vision_games.camera_busy is False


def test_the_real_check_follows_the_installed_packages(monkeypatch):
    import importlib.util

    monkeypatch.undo()  # drop conftest's "always installed" stand-in
    monkeypatch.setattr(gestures, "mp", None)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None if name == "mediapipe" else object())
    assert gestures.mediapipe_installed() is False
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    assert gestures.mediapipe_installed() is True


def test_the_menu_has_a_line_for_missing_mediapipe():
    import inspect

    from nikki.ui import ui_menu

    assert "no_mediapipe" in inspect.getsource(ui_menu)
