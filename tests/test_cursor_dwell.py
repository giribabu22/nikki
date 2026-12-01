import pytest

from nikki.perception.aircursor_settings import AirCursorSettings
from nikki.perception.cursor_dwell import CursorDwellController


def test_cursor_dwell_progress_and_click():
    settings = AirCursorSettings(dwell_duration_s=1.0, dwell_radius_px=25)
    controller = CursorDwellController(settings)

    # First frame establishes anchor
    ev0 = controller.update((500, 500), now=1.0)
    assert ev0 is not None
    assert ev0.progress == 0.0

    # Intermediate steady frames: progress increases
    ev1 = controller.update((502, 501), now=1.5)
    assert ev1 is not None
    assert ev1.event_type == "progress"
    assert ev1.progress == pytest.approx(0.5, abs=0.01)

    # When duration >= 1.0s, click fires!
    ev2 = controller.update((501, 503), now=2.0)
    assert ev2 is not None
    assert ev2.event_type == "click"
    assert ev2.progress == 1.0

    # Subsequent frames within radius: does not re-click (cooldown)
    ev3 = controller.update((501, 503), now=2.2)
    assert ev3 is None


def test_cursor_moving_resets_dwell_progress():
    settings = AirCursorSettings(dwell_duration_s=1.0, dwell_radius_px=25)
    controller = CursorDwellController(settings)

    controller.update((500, 500), now=1.0)
    ev_mid = controller.update((502, 501), now=1.6)  # progress ~0.6
    assert ev_mid is not None
    assert ev_mid.progress > 0.5

    # Move cursor by 50px (> 25px radius)
    ev_moved = controller.update((560, 500), now=1.7)
    assert ev_moved is not None
    assert ev_moved.event_type == "reset"
    assert ev_moved.progress == 0.0
