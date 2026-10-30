"""Hand gesture regression test suite (HCI backlog T022).

Covers:
1. Single click (pinch down, quick release within _CLICK_DURATION_S).
2. Drag start / drag hold (pinch down, held beyond click duration).
3. Drag release (pinch opens after drag, mouse release is called, transitions to COOLDOWN then IDLE).
4. Accidental/noisy pinch rejection (relaxed hand doesn't trigger pinch).
5. Fast double pinches inside double-click window succeed.
6. Jitter immunity (intermittent open frames mid-drag).
7. Lost tracking mid-drag (grace frames wait, then cleanly releases mouse).
"""
import pytest

from nikki.perception import gestures
from nikki.perception.gesture_event import GESTURE_CLICK, GESTURE_DRAG_END, GESTURE_DRAG_START
from tests.test_gestures import FIST, OPEN, PINCH, RELAXED, _Rig


@pytest.fixture(autouse=True)
def _silent_beeps(monkeypatch):
    monkeypatch.setattr(gestures, "_click_beep", lambda hz, ms: None)


def test_hand_single_click_flow():
    """T022: Quick pinch and release emits drag start, drag end, and click."""
    rig = _Rig()

    # Relaxed warmup
    rig.hand(RELAXED, 2)
    # Engage pinch for debounce duration
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    assert rig.mouse.count("press") == 1
    assert rig.controller.drag_state == gestures.DragState.DRAGGING

    # Release pinch within _CLICK_DURATION_S
    rig.hand(RELAXED, gestures._RELEASE_FRAMES)
    assert rig.mouse.count("release") == 1
    assert rig.controller.drag_state == gestures.DragState.COOLDOWN

    # Wait past cooldown
    rig.hand(RELAXED, int(gestures._CLICK_COOLDOWN * 30) + 1)
    assert rig.controller.drag_state == gestures.DragState.IDLE

    # Click event and drag events were emitted
    events = rig.gestures()
    assert gestures.GESTURE_DRAG_START in events
    assert gestures.GESTURE_DRAG_END in events
    assert gestures.GESTURE_CLICK in events


def test_hand_drag_start_and_hold():
    """T022: Held pinch stays dragging without emitting click upon release."""
    rig = _Rig()

    # Engage pinch
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    assert rig.mouse.count("press") == 1

    # Advance time past _CLICK_DURATION_S while continuing to hold pinch
    hold_frames = int(gestures._CLICK_DURATION_S * 30) + 10
    rig.hand(PINCH, hold_frames)
    assert rig.mouse.count("press") == 1
    assert rig.mouse.count("release") == 0
    assert rig.controller.drag_state == gestures.DragState.DRAGGING

    # Release pinch
    rig.hand(RELAXED, gestures._RELEASE_FRAMES)
    assert rig.mouse.count("release") == 1
    assert rig.controller.drag_state == gestures.DragState.COOLDOWN

    # Held long past _CLICK_DURATION_S -> NO GESTURE_CLICK emitted
    assert gestures.GESTURE_CLICK not in rig.gestures()
    assert gestures.GESTURE_DRAG_END in rig.gestures()


def test_hand_accidental_pinch_ratio_rejected():
    """T022: Hands that do not meet pinch ratio threshold never engage mouse press."""
    rig = _Rig()

    # Relaxed hand (fingers apart)
    rig.hand(RELAXED, 10)
    assert rig.mouse.calls == []
    assert rig.controller.drag_state == gestures.DragState.IDLE

    # Open palm
    rig.hand(OPEN, 10)
    assert rig.mouse.calls == []
    assert rig.controller.drag_state == gestures.DragState.IDLE

    # Fist (curled fingers, guard prevents pinch)
    rig.hand(FIST, 10)
    assert rig.mouse.calls == []
    assert rig.controller.drag_state == gestures.DragState.IDLE


def test_hand_double_pinch_window():
    """T022: Quick repeated pinches within double-click window succeed."""
    rig = _Rig()

    # Pinch 1
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    rig.hand(RELAXED, gestures._RELEASE_FRAMES + 2)
    assert rig.mouse.count("press") == 1
    assert rig.mouse.count("release") == 1

    # Pinch 2
    rig.hand(PINCH, gestures._DEBOUNCE_FRAMES)
    rig.hand(RELAXED, gestures._RELEASE_FRAMES + 2)
    assert rig.mouse.count("press") == 2
    assert rig.mouse.count("release") == 2
    assert rig.gestures().count(gestures.GESTURE_CLICK) == 2


def test_hand_intermittent_jitter_does_not_drop_drag():
    """T022: A single open frame jitter mid-drag does not drop the drag."""
    rig = _Rig()

    rig.hand(PINCH, 10)
    assert rig.mouse.count("press") == 1

    # 1 jitter frame of relaxed hand
    rig.hand(RELAXED, 1)
    # Resumes pinching
    rig.hand(PINCH, 10)
    assert rig.mouse.count("press") == 1
    assert rig.mouse.count("release") == 0


def test_hand_lost_tracking_mid_drag_grace_and_release():
    """T022: If hand vanishes mid-drag, grace frames wait before cleanly releasing mouse."""
    rig = _Rig()

    rig.hand(PINCH, 10)
    assert rig.mouse.count("press") == 1

    # Hand lost briefly within grace window
    rig.hand(None, gestures._HAND_LOSS_GRACE_FRAMES)
    assert rig.mouse.count("release") == 0

    # Hand remains missing past grace window -> cleanly releases
    rig.hand(None, 2)
    assert rig.mouse.count("release") == 1
    assert rig.controller.drag_state == gestures.DragState.IDLE
    assert rig.gestures()[-1] == gestures.GESTURE_DRAG_END
