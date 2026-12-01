
from nikki.perception.aircursor_settings import AirCursorSettings
from nikki.perception.head_gestures.tilt_scroll import HeadTiltScrollController


def test_neutral_pitch_does_not_scroll():
    controller = HeadTiltScrollController()
    # Neutral pitch (0 degrees or small wobble)
    assert controller.update(0.0, now=1.0) is None
    assert controller.update(5.0, now=1.1) is None
    assert controller.update(-6.0, now=1.2) is None


def test_tilt_head_up_scrolls_up():
    settings = AirCursorSettings(tilt_scroll_pitch_deg=10.0, tilt_scroll_interval_s=0.05)
    controller = HeadTiltScrollController(settings)

    # Pitch +15 deg (looking UP)
    ev = controller.update(15.0, now=1.0)
    assert ev is not None
    assert ev.units > 0  # positive units scroll up
    assert ev.pitch_deg == 15.0


def test_tilt_head_down_scrolls_down():
    settings = AirCursorSettings(tilt_scroll_pitch_deg=10.0, tilt_scroll_interval_s=0.05)
    controller = HeadTiltScrollController(settings)

    # Pitch -15 deg (looking DOWN)
    ev = controller.update(-15.0, now=1.0)
    assert ev is not None
    assert ev.units < 0  # negative units scroll down
    assert ev.pitch_deg == -15.0


def test_tilt_scroll_speed_scales_with_angle():
    settings = AirCursorSettings(tilt_scroll_pitch_deg=10.0, tilt_scroll_interval_s=0.05)
    controller = HeadTiltScrollController(settings)

    ev_mild = controller.update(12.0, now=1.0)
    assert ev_mild is not None

    ev_steep = controller.update(24.0, now=1.1)
    assert ev_steep is not None

    assert abs(ev_steep.units) > abs(ev_mild.units)
