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


def test_accel_multiplier_is_min_at_and_below_the_low_speed_threshold():
    assert gestures._accel_multiplier(0.0) == pytest.approx(gestures._ACCEL_MIN_MULT)
    assert gestures._accel_multiplier(gestures._ACCEL_SPEED_LOW) == pytest.approx(gestures._ACCEL_MIN_MULT)


def test_accel_multiplier_is_capped_at_and_above_the_high_speed_threshold():
    assert gestures._accel_multiplier(gestures._ACCEL_SPEED_HIGH) == pytest.approx(gestures._ACCEL_MAX_MULT)
    assert gestures._accel_multiplier(10.0) == pytest.approx(gestures._ACCEL_MAX_MULT)  # camera-noise spike, still capped


def test_accel_multiplier_increases_monotonically_between_the_thresholds():
    speeds = [gestures._ACCEL_SPEED_LOW + i * 0.001 for i in range(int((gestures._ACCEL_SPEED_HIGH - gestures._ACCEL_SPEED_LOW) / 0.001))]
    mults = [gestures._accel_multiplier(s) for s in speeds]
    assert mults == sorted(mults)


def test_accel_multiplier_has_no_slope_discontinuity_at_the_thresholds():
    # A jittery frame landing right at either edge shouldn't see a sudden
    # jump in gain -- smoothstep's derivative is 0 at both edges.
    eps = 1e-4
    low, high = gestures._ACCEL_SPEED_LOW, gestures._ACCEL_SPEED_HIGH
    assert gestures._accel_multiplier(low + eps) == pytest.approx(gestures._ACCEL_MIN_MULT, abs=1e-3)
    assert gestures._accel_multiplier(high - eps) == pytest.approx(gestures._ACCEL_MAX_MULT, abs=1e-3)


def test_head_tracking_is_off_by_default():
    # Repeated real-hardware testing found the head/face model hard to use
    # and unreliable -- v5 keeps it in the module as an opt-in (flip
    # HEAD_TRACKING_ENABLED) rather than deleting it, but it must not be
    # active unless explicitly turned back on.
    assert gestures.HEAD_TRACKING_ENABLED is False


def test_click_beep_is_a_noop_without_winsound(monkeypatch):
    monkeypatch.setattr(gestures, "winsound", None)
    gestures._click_beep(880, 40)  # must not raise even with no audio backend


def test_latest_frame_is_none_before_anything_is_captured():
    controller = gestures.GestureController()
    assert controller.latest_frame() is None


def test_latest_frame_returns_a_copy_not_the_cached_object():
    import numpy as np

    controller = gestures.GestureController()
    original = np.zeros((2, 2, 3), dtype="uint8")
    controller._last_frame = original
    returned = controller.latest_frame()
    assert returned is not original
    returned[0, 0, 0] = 255
    assert original[0, 0, 0] == 0  # mutating the returned copy must not affect the cached frame


def test_publish_hand_frame_is_a_noop_with_no_bus_attached():
    controller = gestures.GestureController()
    controller._publish_hand_frame(present=False)  # must not raise


def test_attach_bus_makes_publish_hand_frame_call_bus_publish():
    controller = gestures.GestureController()
    published = []

    class FakeBus:
        def publish(self, event_name, **payload):
            published.append((event_name, payload))

    controller.attach_bus(FakeBus())
    controller._publish_hand_frame(
        present=True, shape="rock", handedness="Right", confidence=0.9, position=(0.5, 0.5), velocity=(0.0, 0.0)
    )

    assert len(published) == 1
    event_name, payload = published[0]
    assert event_name == gestures.HAND_FRAME_EVENT
    frame = payload["frame"]
    assert frame.present is True
    assert frame.shape == "rock"
    assert frame.handedness == "Right"
    assert frame.confidence == 0.9
    assert frame.position == (0.5, 0.5)


def test_publish_hand_frame_present_false_uses_defaults():
    controller = gestures.GestureController()
    published = []

    class FakeBus:
        def publish(self, event_name, **payload):
            published.append(payload["frame"])

    controller.attach_bus(FakeBus())
    controller._publish_hand_frame(present=False)

    frame = published[0]
    assert frame.present is False
    assert frame.landmarks is None
    assert frame.shape is None
    assert frame.position is None


def test_shape_hold_event_fires_once_after_the_debounce_threshold():
    held, streak, announced, event = None, 0, None, None
    for _ in range(gestures._GESTURE_REACTION_FRAMES - 1):
        held, streak, announced, event = gestures._shape_hold_event("rock", held, streak, announced)
        assert event is None  # not yet at threshold
    held, streak, announced, event = gestures._shape_hold_event("rock", held, streak, announced)
    assert event == "gesture_fist"


def test_shape_hold_event_does_not_refire_while_still_held():
    held, streak, announced = None, 0, None
    event = None
    for _ in range(gestures._GESTURE_REACTION_FRAMES + 5):
        held, streak, announced, event = gestures._shape_hold_event("gun", held, streak, announced)
    # Only the one frame that crossed the threshold should have fired --
    # by the time the loop ends (well past threshold), event must be None.
    assert event is None


def test_shape_hold_event_resets_streak_on_a_shape_change():
    held, streak, announced, _ = gestures._shape_hold_event("rock", None, 0, None)
    held, streak, announced, event = gestures._shape_hold_event("paper", held, streak, announced)
    assert streak == 1
    assert event is None  # "paper" has no assigned reaction event


def test_shape_hold_event_paper_and_scissors_never_fire():
    for shape in ("paper", "scissors"):
        held, streak, announced, event = None, 0, None, None
        for _ in range(gestures._GESTURE_REACTION_FRAMES + 2):
            held, streak, announced, event = gestures._shape_hold_event(shape, held, streak, announced)
        assert event is None


def test_shape_hold_event_a_new_shape_after_a_fired_one_can_fire_again():
    held, streak, announced = None, 0, None
    for _ in range(gestures._GESTURE_REACTION_FRAMES):
        held, streak, announced, event = gestures._shape_hold_event("rock", held, streak, announced)
    assert event == "gesture_fist"
    for _ in range(gestures._GESTURE_REACTION_FRAMES):
        held, streak, announced, event = gestures._shape_hold_event("gun", held, streak, announced)
    assert event == "gesture_point"


def test_run_publishes_gesture_events_via_shape_hold_event(monkeypatch):
    # Regression-shape check (same spirit as the FailSafeException pin
    # below): _run's hand-detected branch must route through
    # _shape_hold_event and publish its event when non-None, not
    # reimplement the debounce inline.
    import inspect

    source = inspect.getsource(gestures.GestureController._run)
    assert "_shape_hold_event(" in source
    assert "self.bus.publish(gesture_event)" in source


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
