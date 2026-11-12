"""nikki/perception/dpi.py: Windows' physical-pixel rectangles in Qt's logical
coordinates. This machine runs at 125% scaling (Qt sees 1536x864 where Windows
sees 1920x1080), so window-relative placement was 25% off."""
from nikki.perception import dpi

ONE_SCREEN_125 = [(0.0, 0.0, 1536.0, 864.0, 1.25)]
# A 125% laptop panel with a 100% monitor to its right (native x starts at 1920).
MIXED = [(0.0, 0.0, 1536.0, 864.0, 1.25), (1920.0, 0.0, 1920.0, 1080.0, 1.0)]


def test_a_point_scales_by_the_display_scale():
    assert dpi.native_to_logical(1920, 1080, ONE_SCREEN_125) == (1536.0, 864.0)
    assert dpi.native_to_logical(1000, 500, ONE_SCREEN_125) == (800.0, 400.0)
    assert dpi.native_to_logical(0, 0, ONE_SCREEN_125) == (0.0, 0.0)


def test_a_window_rect_lands_where_qt_expects_it():
    # A window whose top edge Windows puts at y=300 is at y=240 to a Qt widget.
    assert dpi.rect_to_logical((500, 300, 1500, 900), ONE_SCREEN_125) == (400, 240, 1200, 720)


def test_at_100_percent_nothing_changes():
    assert dpi.rect_to_logical((500, 300, 1500, 900), [(0.0, 0.0, 1920.0, 1080.0, 1.0)]) == (500, 300, 1500, 900)
    assert dpi.native_to_logical(123, 456, []) == (123, 456)  # no screens known: unchanged


def test_each_screen_scales_about_its_own_origin():
    assert dpi.native_to_logical(2020, 100, MIXED) == (2020.0, 100.0)  # the 100% monitor: identical
    assert dpi.rect_to_logical((2100, 200, 2900, 800), MIXED) == (2100, 200, 2900, 800)
    # A window whose centre is on the scaled laptop panel scales about (0, 0).
    assert dpi.rect_to_logical((100, 100, 900, 700), MIXED) == (80, 80, 720, 560)


def test_a_point_off_every_screen_uses_the_nearest():
    assert dpi.native_to_logical(-50, 100, ONE_SCREEN_125)[0] == -40.0


def test_the_inverse_round_trips():
    for point in ((100, 200), (1000, 500), (1800, 1000)):
        logical = dpi.native_to_logical(*point, ONE_SCREEN_125)
        assert dpi.point_to_native(*logical, ONE_SCREEN_125) == point
