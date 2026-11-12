"""nikki/avatar/motion.py: the rules for following the cursor and hopping onto
a window ledge. Before: one fixed walking speed, clamped to the screen-edge
zones (so a cursor mid-screen was never reached), and a diagonal walk up to
a window's top edge."""
import pytest

from nikki.avatar import motion


# -- speed and gait -----------------------------------------------------------------


def test_she_is_still_once_she_is_at_the_standoff():
    assert motion.follow_speed(motion.STANDOFF_PX, 2.2) == 0.0
    assert motion.follow_speed(motion.STANDOFF_PX - 30, 2.2) == 0.0


def test_she_eases_down_as_she_arrives():
    near = motion.follow_speed(motion.STANDOFF_PX + 40, 2.2)
    mid = motion.follow_speed(motion.STANDOFF_PX + 160, 2.2)
    assert 0 < near < mid <= 2.2


def test_she_hurries_when_you_are_far_away():
    assert motion.follow_speed(300, 2.2) == pytest.approx(2.2)  # her mood's own pace
    far = motion.follow_speed(1500, 2.2)
    assert far > 2.2 * 2  # more than twice as fast, never the old fixed crawl
    assert far <= 2.2 * motion.MAX_SPEED_MULT + 1e-9


def test_a_run_is_never_slower_than_a_brisk_walk():
    assert motion.follow_speed(430, 2.2, gait="run") >= 2.2 * motion.RUN_MIN_MULT


def test_gait_switches_with_hysteresis():
    assert motion.gait_for(700, "walk") == "run"
    assert motion.gait_for(400, "walk") == "walk"
    assert motion.gait_for(300, "run") == "run"  # between the thresholds: keeps what she's doing
    assert motion.gait_for(200, "run") == "walk"


def test_speed_ramps_up_and_down_instead_of_starting_dead():
    speed = 0.0
    for _ in range(6):
        speed = motion.ramp(speed, 2.0)
    assert 0.9 < speed < 2.0  # nearly there after six ticks (~0.2 s)
    for _ in range(80):
        speed = motion.ramp(speed, 0.0)
    assert speed == 0.0


# -- where she stands ----------------------------------------------------------------


def test_she_stops_beside_the_cursor_on_the_side_she_came_from():
    target, side = motion.standoff_target(cursor_x=1000, me_cx=300, side=0, x_min_cx=0, x_max_cx=1900)
    assert side == -1 and target == 1000 - motion.STANDOFF_PX
    target, side = motion.standoff_target(cursor_x=500, me_cx=1500, side=0, x_min_cx=0, x_max_cx=1900)
    assert side == 1 and target == 500 + motion.STANDOFF_PX


def test_she_does_not_switch_sides_every_time_the_cursor_wobbles_past():
    side = -1
    for cursor_x in (1000, 1010, 960, 1005):  # cursor jitters around her centre at 1000
        _target, side = motion.standoff_target(cursor_x, me_cx=1000 - motion.STANDOFF_PX, side=side,
                                              x_min_cx=0, x_max_cx=1900)
        assert side == -1
    # ...but if she has been left far behind on the wrong side, she crosses.
    _target, side = motion.standoff_target(300, me_cx=900, side=-1, x_min_cx=0, x_max_cx=1900)
    assert side == 1


def test_the_standoff_point_stays_on_screen():
    target, side = motion.standoff_target(cursor_x=40, me_cx=500, side=-1, x_min_cx=0, x_max_cx=1900)
    assert side == 1 and target == 40 + motion.STANDOFF_PX  # no room on its left: the other side
    target, _ = motion.standoff_target(cursor_x=1990, me_cx=500, side=-1, x_min_cx=0, x_max_cx=1900)
    assert target <= 1900


def test_waiting_beside_you_she_moves_again_only_once_you_are_clearly_away():
    assert not motion.should_move_again(me_cx=870, cursor_x=1000)
    assert not motion.should_move_again(me_cx=730, cursor_x=1000)  # 270 away: still within her slack
    assert motion.should_move_again(me_cx=600, cursor_x=1000)  # 400 away: time to follow
    assert motion.should_move_again(me_cx=300, cursor_x=1000)


def test_she_faces_the_cursor():
    assert motion.facing_toward(100, 900) == 1
    assert motion.facing_toward(900, 100) == -1
    assert motion.facing_toward(500, 502, current=-1) == -1  # dead ahead: keeps her facing


# -- hopping --------------------------------------------------------------------------


def test_a_hop_starts_and_ends_exactly_where_asked():
    assert motion.hop_point((100, 800), (400, 300), 0.0, 90) == (100, 800)
    assert motion.hop_point((100, 800), (400, 300), 1.0, 90) == (400, 300)


def test_a_hop_rises_above_the_straight_line_in_the_middle():
    _x, y_mid = motion.hop_point((100, 800), (400, 300), 0.5, 90)
    assert y_mid == pytest.approx(550 - 90)  # halfway up, plus the arc's 90 px of lift


def test_hops_are_eased_at_both_ends():
    early = motion.hop_point((0, 0), (1000, 0), 0.1, 0)[0]
    assert early < 100  # slower than a straight line at the start
    late = motion.hop_point((0, 0), (1000, 0), 0.9, 0)[0]
    assert late > 900


def test_longer_hops_take_longer_within_limits():
    assert motion.hop_duration(50) == motion.HOP_MIN_S
    assert motion.hop_duration(500) > motion.hop_duration(200)
    assert motion.hop_duration(9000) == motion.HOP_MAX_S


def test_jumping_up_peaks_higher_than_stepping_down():
    assert motion.hop_height(800, 300, 400) > motion.hop_height(300, 800, 400)


def test_riding_along_with_a_dragged_window_is_smooth_then_snaps():
    x = 0.0
    for _ in range(4):
        x = motion.ease_toward(x, 100.0)
    assert 0 < x < 100  # closing in, not teleporting
    assert motion.ease_toward(99.0, 100.0) == 100.0  # within 1.5 px: exact


# -- perching ---------------------------------------------------------------------------


def test_the_seat_line_sits_on_the_windows_top_edge():
    rect = (400, 300, 1200, 900)
    # No dangling legs: her feet rest on the edge, so her bottom is the window top.
    assert motion.perch_position(rect, 200, 300, 0.0, x_hint=500) == (500, 0)
    # Dangling legs: the lowest 35% of her hangs down over the window.
    x, y = motion.perch_position(rect, 200, 300, 0.35, x_hint=500)
    assert (x, y) == (500, 300 - round(0.65 * 300))
    assert y + 300 > 300  # her feet are below the window's top edge


def test_the_seat_stays_inside_the_windows_width():
    rect = (400, 300, 1200, 900)
    assert motion.perch_position(rect, 200, 300, 0.0, x_hint=-50)[0] == 400
    assert motion.perch_position(rect, 200, 300, 0.0, x_hint=5000)[0] == 1000


def test_she_will_not_perch_on_what_she_cannot_sit_on():
    ok = (400, 600, 1200, 900)
    assert motion.can_perch(ok, 200, 300, 0.35, screen_top=0, screen_width=1920)
    assert not motion.can_perch(ok, 200, 300, 0.35, 0, 1920, maximized=True)
    assert not motion.can_perch((400, 600, 560, 900), 200, 300, 0.35, 0, 1920)  # narrower than she is
    assert not motion.can_perch((400, 50, 1200, 900), 200, 300, 0.35, 0, 1920)  # no room above it
    assert not motion.can_perch((0, 0, 1920, 1000), 200, 300, 0.35, 0, 1920)  # a full-screen window
