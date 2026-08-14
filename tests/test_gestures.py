"""Tests for nikki/gestures.py's pure helpers. The tracking loop itself
(_run) owns a live camera + OS cursor and isn't unit-tested, same as the
camera-touching parts of vision_games.py -- only its pure pieces are."""
from types import SimpleNamespace

import pytest

from nikki import gestures


def _face_landmarks(nose=(0.5, 0.5), eye_mid=(0.5, 0.5), left_eye=(0.4, 0.5), right_eye=(0.6, 0.5), chin=(0.5, 0.7)):
    lm = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    lm[gestures._NOSE_TIP] = SimpleNamespace(x=nose[0], y=nose[1])
    lm[gestures._EYE_MID] = SimpleNamespace(x=eye_mid[0], y=eye_mid[1])
    lm[gestures._LEFT_EYE] = SimpleNamespace(x=left_eye[0], y=left_eye[1])
    lm[gestures._RIGHT_EYE] = SimpleNamespace(x=right_eye[0], y=right_eye[1])
    lm[152] = SimpleNamespace(x=chin[0], y=chin[1])  # chin -- present but must NOT affect _head_fracs (see below)
    return lm


def test_head_fracs_nose_at_eye_midpoint_is_zero_zero():
    x_frac, y_frac = gestures._head_fracs(_face_landmarks())
    assert x_frac == pytest.approx(0.0)
    assert y_frac == pytest.approx(0.0)


def test_head_fracs_shifts_toward_the_eye_the_nose_is_closer_to():
    turned = _face_landmarks(nose=(0.55, 0.5))
    x_frac, _ = gestures._head_fracs(turned)
    assert x_frac > 0.0


def test_head_fracs_ignores_chin_movement():
    # v4.1 regression: an earlier version measured pitch against the chin,
    # which moves every time the user talks and corrupted tracking with
    # TTS-timed jitter even while the head held still. The chin landmark
    # must play no role in the result at all now.
    baseline = gestures._head_fracs(_face_landmarks())
    chin_moved = gestures._head_fracs(_face_landmarks(chin=(0.5, 0.9)))
    assert baseline == chin_moved


def test_clamp_bounds_a_value_to_the_given_range():
    assert gestures._clamp(5, 0, 10) == 5
    assert gestures._clamp(-5, 0, 10) == 0
    assert gestures._clamp(15, 0, 10) == 10


def test_head_tracking_is_off_by_default():
    # Repeated real-hardware testing found the head/face model hard to use
    # and unreliable -- v5 keeps it in the module as an opt-in (flip
    # HEAD_TRACKING_ENABLED) rather than deleting it, but it must not be
    # active unless explicitly turned back on.
    assert gestures.HEAD_TRACKING_ENABLED is False


def test_click_beep_is_a_noop_without_winsound(monkeypatch):
    monkeypatch.setattr(gestures, "winsound", None)
    gestures._click_beep(880, 40)  # must not raise even with no audio backend


def test_run_source_catches_failsafeexception_around_the_frame_body():
    # Regression: a FailSafeException from pyautogui (cursor hit a real
    # screen corner) used to be unhandled, killing the whole background
    # thread with a traceback and silently leaving state.gestures.running
    # False. Can't drive the live camera loop in a test, so this pins the
    # source shape instead: _run's frame body must be wrapped in a
    # try/except for pyautogui.FailSafeException.
    import inspect

    source = inspect.getsource(gestures.GestureController._run)
    assert "except pyautogui.FailSafeException" in source
