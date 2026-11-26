"""Following the cursor, next level. Before: one fixed walking speed, a target
clamped into the two screen-edge zones (so a cursor in the middle of the
screen was never reached and she never sat "beside" it), no way to ask for it,
and a random 4-14 s session. Now: speed follows the distance (a run when you
are far), she stops a stand-off from the cursor on the side she came from,
and "follow me" keeps her with the cursor until told to stop.

Same "construct via __new__, no real Qt widgets" approach as the other
ui_*.py wiring tests, with a scripted cursor and a stubbed screen."""
import time
from types import SimpleNamespace

from PySide6.QtCore import QPoint

from nikki.avatar import motion
from nikki.ui import bubble as ui
from nikki.ui import ui_wander

WIDTH, HEIGHT = 220, 300
SCREEN_W = 1920
MAX_X = SCREEN_W - WIDTH
BAND = (700, 780)  # follow band (top, bottom) for the widget's y


class _Cursor:
    def __init__(self, x=0, y=900):
        self.x, self.y = x, y

    def pos(self):
        return QPoint(self.x, self.y)


def _bare_bubble(monkeypatch, start_x=100, cursor_x=1500, mood="happy"):
    cursor = _Cursor(cursor_x)
    monkeypatch.setattr(ui_wander, "QCursor", cursor)
    monkeypatch.setattr(ui_wander, "QGuiApplication", SimpleNamespace(screenAt=lambda point: None))
    b = ui.Bubble.__new__(ui.Bubble)
    pos = {"x": start_x, "y": BAND[1]}
    b.x = lambda: pos["x"]
    b.y = lambda: pos["y"]
    b.width = lambda: WIDTH
    b.height = lambda: HEIGHT
    b.pos = lambda: QPoint(pos["x"], pos["y"])

    def move(*args):
        if len(args) == 1:
            pos["x"], pos["y"] = args[0].x(), args[0].y()
        else:
            pos["x"], pos["y"] = args[0], args[1]

    b.move = move
    b._pos = pos
    b.status = "idle"
    b.mood = mood
    b._drag_offset = None
    b._facing = 1
    b._turning = False
    b._is_wandering = True
    b._following = True
    b._cursor_mode = "follow"
    b._follow_until = time.monotonic() + 30
    b._wander_target = QPoint(start_x, BAND[1])
    b._patrol_facing = None
    b._walk_origin = None
    b._reversed = True
    b._reverse_roll = None
    b._sitting_on_window = False
    b._pending_window_sit = b._pending_window_peek = b._pending_quiet_sit = False
    b._sitting = b._sitting_quiet = False
    b._forced_action = None
    b._cancel_forced_pose = lambda: None
    b.worker = SimpleNamespace(state=SimpleNamespace(appearance=SimpleNamespace(speed_scale=1.0)))
    b._screen_zones = lambda screen=None: {
        "origin_x": 0, "max_x": MAX_X, "follow_band": BAND, "bottom_band": BAND,
        "left_zone": (0, 400), "right_zone": (MAX_X - 400, MAX_X),
        "screen_width": SCREEN_W, "screen_height": 1080, "origin_y": 0, "top_margin": 30,
    }
    timers = []
    b._wander_timer = SimpleNamespace(start=lambda ms: timers.append(ms))
    b._timers = timers
    events = []
    b._set_action = lambda name, clip, on_done=None: events.append(("action", name))
    b._events = events
    b._settle_beside_cursor = lambda: events.append("settle")
    b._finish_wander = lambda: events.append("finish")
    b._cursor = cursor
    return b


def _walk(b, ticks=1200):
    """Tick the follow until it settles or stops; returns the x per tick."""
    xs = []
    for _ in range(ticks):
        if not b._following or not b._is_wandering:
            break
        before = len(b._events)
        b._step_wander()
        xs.append(b._pos["x"])
        if len(b._events) > before and ("settle" in b._events[before:] or "finish" in b._events[before:]):
            break
    return xs


def _center(b):
    return b._pos["x"] + WIDTH / 2


# -- speed follows the distance -------------------------------------------------------


def test_she_starts_slowly_and_speeds_up(monkeypatch):
    b = _bare_bubble(monkeypatch)
    xs = _walk(b, ticks=12)
    steps = [b2 - a for a, b2 in zip([100] + xs, xs)]
    assert steps[0] < steps[-1]  # eases in instead of starting at full pace
    assert all(step >= 0 for step in steps)


def test_far_from_you_she_breaks_into_a_run_and_walks_when_close(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=100, cursor_x=1700)
    _walk(b, ticks=3)
    assert b._gait == "run"  # 1,400 px away
    assert ("action", "run") in b._events
    run_step = b._pos["x"]
    b._pos["x"] = 1700 - motion.STANDOFF_PX - WIDTH / 2 - 200  # now 200 px short of her spot
    b._walk_ticks = _walk(b, ticks=3)
    assert b._gait == "walk"
    assert ("action", "walk") in b._events
    assert run_step > 0


def test_she_covers_a_wide_screen_much_faster_than_the_old_fixed_pace(monkeypatch):
    # Old: 2.2 px/tick (happy) -> ~600 ticks (20 s) for 1,300 px. Now well under half that.
    b = _bare_bubble(monkeypatch, start_x=100, cursor_x=1500)
    xs = _walk(b)
    assert len(xs) < 300


# -- where she stops --------------------------------------------------------------------


def test_she_reaches_a_cursor_in_the_middle_of_the_screen(monkeypatch):
    # The old target was clamped into the edge zones, so she stalled at the
    # zone boundary (x = 400) and never got near a cursor at 960.
    b = _bare_bubble(monkeypatch, start_x=50, cursor_x=960)
    _walk(b)
    assert "settle" in b._events
    assert abs(_center(b) - (960 - motion.STANDOFF_PX)) <= motion.ARRIVE_TOL_PX + 1


def test_she_stops_on_the_side_she_came_from(monkeypatch):
    left = _bare_bubble(monkeypatch, start_x=50, cursor_x=960)
    _walk(left)
    assert _center(left) < 960
    right = _bare_bubble(monkeypatch, start_x=1600, cursor_x=960)
    _walk(right)
    assert _center(right) > 960


def test_a_chase_closes_to_pouncing_range(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=50, cursor_x=960)
    b._cursor_mode = "chase"
    _walk(b)
    assert abs(_center(b) - 960) <= motion.CATCH_PX + motion.ARRIVE_TOL_PX + 1


def test_she_stands_in_the_follow_band_not_under_the_cursor(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._cursor.y = 200  # the cursor is high on the screen
    b._update_follow_target()
    assert BAND[0] <= b._wander_target.y() <= BAND[1]


# -- "follow me" ---------------------------------------------------------------------------


def test_follow_me_arrives_and_waits_instead_of_sitting(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=50, cursor_x=960)
    b._companion_until = time.monotonic() + 600
    b._companion_arrive = lambda: b._events.append("companion_wait")
    _walk(b)
    assert "companion_wait" in b._events and "settle" not in b._events


def test_follow_me_session_does_not_time_out(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=50, cursor_x=1700)
    b._companion_until = time.monotonic() + 600
    b._follow_until = time.monotonic() - 1  # an ordinary session would be over
    b._companion_arrive = lambda: b._events.append("companion_wait")
    b._step_wander()
    assert "finish" not in b._events  # renewed, not finished


def test_companion_waits_beside_the_cursor_and_faces_it(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=960 - motion.STANDOFF_PX - WIDTH // 2, cursor_x=960)
    b._following = b._is_wandering = False
    b._facing = -1
    b.start_companion = ui_wander.WanderMixin.start_companion.__get__(b)
    b._companion_until = time.monotonic() + 600
    b._companion_step()
    assert b._companion_waiting is True
    assert b._facing == 1  # turned toward the cursor
    assert b._timers[-1] == ui_wander._COMPANION_RECHECK_MS  # checks again shortly


def test_companion_follows_again_once_the_cursor_is_clearly_away(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=300, cursor_x=300 + WIDTH // 2)
    b._following = b._is_wandering = False
    b._companion_until = time.monotonic() + 600
    b._companion_waiting = True
    b._begin_walk = lambda facing, allow_reverse=True: b._events.append(("walk", facing))
    b._companion_step()  # cursor right beside her
    assert b._companion_waiting is True and not b._following
    b._cursor.x = 1500  # it moves a long way off
    b._companion_step()
    assert b._following is True and b._cursor_mode == "follow"
    assert ("walk", 1) in b._events


def test_companion_ends_quietly_once_the_cursor_has_been_still_for_long(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=300, cursor_x=300 + WIDTH // 2)
    b._following = b._is_wandering = False
    b._companion_until = time.monotonic() + 600
    b._companion_step()  # the cursor "moved" (first sighting): the clock is renewed
    renewed = b._companion_until
    assert renewed >= time.monotonic() + ui_wander._COMPANION_IDLE_S - 1
    b._companion_step()  # same place: not renewed
    assert b._companion_until == renewed


def test_start_and_stop_follow_me(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._following = b._is_wandering = False
    b._finish_follow = lambda: b._events.append("finish_follow")
    b.start_companion()
    assert b._companion_active() and b._timers[-1] == 200  # sets off right away
    b._following = True
    b.stop_companion()
    assert not b._companion_active() and "finish_follow" in b._events


def test_voice_request_events_start_and_stop_it(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._following = b._is_wandering = False
    b._on_companion_request(mode="follow")
    assert b._companion_active()
    b._on_companion_request(mode="stop")
    assert not b._companion_active()


def test_the_follow_me_gates_are_bypassed_but_a_fullscreen_app_still_wins(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._following = b._is_wandering = False
    b._companion_until = time.monotonic() + 600
    b._playing_dead = lambda: False
    b._falling = False
    b.isVisible = lambda: True
    b._os_idle_napping = False
    b._director = SimpleNamespace(may_wander=lambda: False)  # attentive after a chat
    b._activity_style = lambda: SimpleNamespace(stay=True, sit=True)  # resting
    b._sitting_quiet = False
    began = []
    b._begin_walk_to_new_target = lambda: began.append(True)
    for mode, expect in (("music", True), ("normal", True), ("fullscreen", False)):
        began.clear()
        b.worker.context = SimpleNamespace(focus_mode=mode)
        b._start_new_wander()
        assert bool(began) is expect, mode


def test_cursor_chase_mode_engages_running_gait_and_sim_run(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=100, cursor_x=600)
    b._cursor_mode = "chase"
    b._step_wander()
    assert b._gait == "run"
    assert ("action", "run") in b._events


def test_cursor_run_away_mode_engages_running_gait(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=500, cursor_x=400)
    b._cursor_mode = "run_away"
    b._step_wander()
    assert b._gait == "run"
    assert ("action", "run") in b._events


def test_catching_chase_resets_action_to_idle(monkeypatch):
    b = _bare_bubble(monkeypatch, start_x=500, cursor_x=500)
    b._cursor_mode = "chase"
    b._action = "run"
    published = []
    b.worker = SimpleNamespace(bus=SimpleNamespace(publish=lambda name, **kw: published.append(name)))
    ui_wander.WanderMixin._settle_beside_cursor(b)
    assert ("action", "idle") in b._events
    assert "chase_caught" in published

