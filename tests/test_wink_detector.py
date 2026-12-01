import pytest

from nikki.perception.aircursor_settings import AirCursorSettings
from nikki.perception.eyes.eye_state import EyeState
from nikki.perception.eyes.wink_detector import WinkBlinkDetector
from nikki.perception.gesture_event import (
    GESTURE_DOUBLE_BLINK,
    GESTURE_DRAG_END,
    GESTURE_DRAG_START,
    GESTURE_EMERGENCY_PAUSE,
    GESTURE_WINK_LEFT,
    GESTURE_WINK_RIGHT,
)


def _eye_state(left_open: bool, right_open: bool, timestamp: float, confidence: float = 0.9) -> EyeState:
    return EyeState(
        left_open=left_open,
        right_open=right_open,
        blink=(not left_open and not right_open),
        confidence=confidence,
        timestamp=timestamp,
    )


def test_normal_blink_does_not_trigger_action():
    detector = WinkBlinkDetector()
    # Open eyes
    events = detector.update(_eye_state(True, True, 1.0))
    assert events == []

    # Involuntary blink (0.10s)
    events = detector.update(_eye_state(False, False, 1.05))
    assert events == []
    events = detector.update(_eye_state(False, False, 1.10))
    assert events == []

    # Eyes open again
    events = detector.update(_eye_state(True, True, 1.15))
    # Single blink should NOT fire double click or click
    assert events == []


def test_right_eye_wink_triggers_left_click():
    settings = AirCursorSettings(wink_min_s=0.15, wink_max_s=0.60)
    detector = WinkBlinkDetector(settings)

    # Eyes open
    detector.update(_eye_state(True, True, 1.0))

    # Right eye closes (Left eye stays open) for 0.3s
    detector.update(_eye_state(True, False, 1.10))
    detector.update(_eye_state(True, False, 1.25))
    detector.update(_eye_state(True, False, 1.40))

    # Right eye re-opens at 1.40s (duration 0.30s)
    events = detector.update(_eye_state(True, True, 1.40))
    assert len(events) == 1
    assert events[0].action == "left_click"
    assert events[0].gesture == GESTURE_WINK_RIGHT
    assert events[0].duration_s == pytest.approx(0.30, abs=0.01)


def test_left_eye_wink_triggers_right_click():
    settings = AirCursorSettings(wink_min_s=0.15, wink_max_s=0.60)
    detector = WinkBlinkDetector(settings)

    # Eyes open
    detector.update(_eye_state(True, True, 1.0))

    # Left eye closes (Right eye stays open) for 0.25s
    detector.update(_eye_state(False, True, 1.10))
    detector.update(_eye_state(False, True, 1.25))
    detector.update(_eye_state(False, True, 1.35))

    # Left eye re-opens at 1.35s
    events = detector.update(_eye_state(True, True, 1.35))
    assert len(events) == 1
    assert events[0].action == "right_click"
    assert events[0].gesture == GESTURE_WINK_LEFT


def test_sustained_right_wink_triggers_drag_and_drop():
    settings = AirCursorSettings(wink_drag_hold_s=0.70)
    detector = WinkBlinkDetector(settings)

    detector.update(_eye_state(True, True, 1.0))

    # Right eye closes at 1.10
    detector.update(_eye_state(True, False, 1.10))
    detector.update(_eye_state(True, False, 1.50))

    # At 1.85s (held for 0.75s > 0.70s): drag_start must fire
    events = detector.update(_eye_state(True, False, 1.85))
    assert len(events) == 1
    assert events[0].action == "drag_start"
    assert events[0].gesture == GESTURE_DRAG_START

    # Right eye stays closed while moving cursor
    events = detector.update(_eye_state(True, False, 2.00))
    assert events == []

    # User re-opens right eye at 2.30s: drag_end must fire
    events = detector.update(_eye_state(True, True, 2.30))
    assert len(events) == 1
    assert events[0].action == "drag_end"
    assert events[0].gesture == GESTURE_DRAG_END


def test_double_blink_triggers_double_click():
    settings = AirCursorSettings(blink_min_s=0.06, blink_max_s=0.30, double_blink_window_s=0.45)
    detector = WinkBlinkDetector(settings)

    # Blink 1: 1.0 to 1.15 (0.15s)
    detector.update(_eye_state(True, True, 0.9))
    detector.update(_eye_state(False, False, 1.0))
    detector.update(_eye_state(False, False, 1.10))
    events1 = detector.update(_eye_state(True, True, 1.15))
    assert events1 == []  # first blink alone should do nothing

    # Gap of 0.20s: Eyes open 1.15 to 1.35
    detector.update(_eye_state(True, True, 1.25))

    # Blink 2: 1.35 to 1.48 (0.13s)
    detector.update(_eye_state(False, False, 1.35))
    detector.update(_eye_state(False, False, 1.45))
    events2 = detector.update(_eye_state(True, True, 1.48))

    assert len(events2) == 1
    assert events2[0].action == "double_click"
    assert events2[0].gesture == GESTURE_DOUBLE_BLINK


def test_emergency_pause_triggers_on_long_eye_closure():
    settings = AirCursorSettings(emergency_pause_s=1.5)
    detector = WinkBlinkDetector(settings)

    detector.update(_eye_state(True, True, 0.0))

    # Close both eyes starting at 1.0s
    detector.update(_eye_state(False, False, 1.0))
    detector.update(_eye_state(False, False, 2.0))  # 1.0s closed

    # At 2.6s (1.6s closed > 1.5s): emergency pause fires!
    events = detector.update(_eye_state(False, False, 2.6))
    assert len(events) == 1
    assert events[0].action == "emergency_pause"
    assert events[0].gesture == GESTURE_EMERGENCY_PAUSE

    # Subsequent frames while still closed should NOT re-fire duplicate pause events
    events = detector.update(_eye_state(False, False, 2.8))
    assert events == []
