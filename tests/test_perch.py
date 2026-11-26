"""Sitting on a window, next level (nikki/ui/ui_perch.py). Before: a diagonal
walk up to the FOREGROUND window's edge, teleporting to whichever window was in
front, the ground-sit pose on a ledge, a diagonal walk back down, and
rectangles 25% off at 125% display scaling. Now she is attached to one window
by handle: she hops up and down in arcs, rides its edge smoothly, falls if it
vanishes and hops down on purpose when it stops being a seat.

Same "construct via __new__, no real Qt widgets" approach as the other
ui_*.py wiring tests, with a scripted window and a fake timer."""
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint

from nikki.avatar import motion
from nikki.perception.win32_windows import WindowGeometry
from nikki.ui import bubble as ui
from nikki.ui import ui_perch

WIDTH, HEIGHT = 200, 300
DANGLE = 0.30
FLOOR_Y = 564  # the widget's top y when she stands on the floor of a 864-high screen
HWND = 4242
WINDOW = (400, 300, 1200, 800)  # logical: left, top, right, bottom


class _FakeTimer:
    singles: list = []

    def __init__(self, *_a):
        self.interval = None
        self.running = False
        self.timeout = SimpleNamespace(connect=lambda fn: setattr(self, "_fn", fn))

    def start(self, ms=None):
        self.running = True
        self.interval = ms

    def stop(self):
        self.running = False

    def setInterval(self, ms):  # noqa: N802 (Qt name)
        self.interval = ms

    @staticmethod
    def singleShot(ms, fn):  # noqa: N802
        _FakeTimer.singles.append((ms, fn))


class _Screen:
    def availableGeometry(self):  # noqa: N802
        return SimpleNamespace(y=lambda: 0, x=lambda: 0, width=lambda: 1536, height=lambda: 864)


def _bare_bubble(monkeypatch, rect=WINDOW, geometry=None, dangle=DANGLE):
    _FakeTimer.singles = []
    monkeypatch.setattr(ui_perch, "QTimer", _FakeTimer)
    monkeypatch.setattr(ui_perch, "QGuiApplication", SimpleNamespace(screenAt=lambda p: _Screen()))
    monkeypatch.setattr(ui_perch, "QCursor", SimpleNamespace(pos=lambda: QPoint(700, 500)))
    state = {"geo": geometry or WindowGeometry(rect, True, False, False), "rect": rect, "covered": None}
    monkeypatch.setattr(ui_perch.win32_windows, "window_geometry", lambda hwnd: state["geo"] if hwnd == HWND else None)
    monkeypatch.setattr(ui_perch.dpi, "rect_to_logical", lambda r, screens=None: tuple(r))  # already logical here
    monkeypatch.setattr(ui_perch.dpi, "point_to_native", lambda x, y, screens=None: (round(x), round(y)))
    monkeypatch.setattr(ui_perch.win32_windows, "root_window_at", lambda x, y: state["covered"])

    b = ui.Bubble.__new__(ui.Bubble)
    pos = {"x": 700, "y": FLOOR_Y}
    b.x, b.y = (lambda: pos["x"]), (lambda: pos["y"])
    b.width, b.height = (lambda: WIDTH), (lambda: HEIGHT)
    b.screen = lambda: _Screen()
    b.winId = lambda: 999

    def move(*args):
        if len(args) == 1:
            pos["x"], pos["y"] = args[0].x(), args[0].y()
        else:
            pos["x"], pos["y"] = args[0], args[1]

    b.move = move
    b._pos, b._state = pos, state
    b._drag_offset = None
    b._facing = 1
    b._sitting = b._sitting_on_window = False
    b._pending_window_sit = False
    b._companion_until = 0.0
    b._patrol_facing = None
    b._stood_up_at = 0.0
    b._bounce_start = 0.0
    b.perch_dangle = lambda: dangle
    events, said = [], []
    b._events, b._said = events, said
    b._say_ambient = lambda text: said.append(text) or True
    b._set_action = lambda name, clip, on_done=None: events.append(("action", name)) or setattr(b, "_on_done", on_done)
    b._screen_zones = lambda screen=None: {"origin_x": 0, "max_x": 1536 - WIDTH, "max_y": FLOOR_Y}
    b._begin_walk = lambda facing, allow_reverse=True: events.append(("walk", facing, b._wander_target.x(), b._wander_target.y()))
    b._start_fall = lambda zones: events.append("fall")
    b._pause_before_wandering = lambda: events.append("pause")
    b._finish_wander = lambda: events.append("finish")
    b._window_follow_timer = _FakeTimer()
    b.worker = SimpleNamespace(context=SimpleNamespace(current_hwnd=HWND))
    return b


def _finish_hop(b):
    b._hop["t0"] -= 10
    b._tick_hop()


def _seated(monkeypatch, **kw):
    b = _bare_bubble(monkeypatch, **kw)
    b.perch_on_window()
    b._pending_window_sit = False
    b._pos["x"] = 700
    assert b._hop_onto_window()
    _finish_hop(b)
    return b


# -- going up --------------------------------------------------------------------------------


def test_sit_on_my_window_walks_to_the_floor_under_it_not_diagonally_up(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b.perch_on_window()
    assert b._pending_window_sit and b._perch_hwnd == HWND
    walk = next(e for e in b._events if isinstance(e, tuple) and e[0] == "walk")
    assert walk[3] == FLOOR_Y  # along the floor...
    assert WINDOW[0] <= walk[2] <= WINDOW[2] - WIDTH  # ...to a spot under the window


def test_she_hops_up_to_the_seat_in_an_arc(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b.perch_on_window()
    b._pending_window_sit = False
    assert b._hop_onto_window()
    seat_x, seat_y = motion.perch_position(WINDOW, WIDTH, HEIGHT, DANGLE, x_hint=b._hop["start"][0])
    assert b._hop["end"] == (seat_x, seat_y)
    b._hop["t0"] -= b._hop["dur"] / 2  # halfway through
    b._tick_hop()
    line_y = (b._hop["start"][1] + seat_y) / 2
    assert b._pos["y"] < line_y  # above the straight line: it is a jump, not a walk
    _finish_hop(b)
    assert (b._pos["x"], b._pos["y"]) == (seat_x, seat_y)
    assert b._sitting and b._sitting_on_window and ("action", "sitting") in b._events


def test_her_legs_hang_over_the_title_bar(monkeypatch):
    b = _seated(monkeypatch)
    assert b._pos["y"] + HEIGHT > WINDOW[1]  # her feet are below the window's top edge
    assert b._pos["y"] + round((1 - DANGLE) * HEIGHT) == WINDOW[1]  # the seat line IS the edge


def test_a_model_that_just_sits_on_the_edge_has_its_feet_on_it(monkeypatch):
    b = _seated(monkeypatch, dangle=0.0)
    assert b._pos["y"] + HEIGHT == WINDOW[1]


@pytest.mark.parametrize("geo, reason", [
    (WindowGeometry((0, 0, 1536, 864), True, False, True), "fills the screen"),
    (WindowGeometry((400, 300, 560, 800), True, False, False), "too narrow"),
    (WindowGeometry((400, 40, 1200, 800), True, False, False), "no room above"),
])
def test_she_says_why_a_window_will_not_do(monkeypatch, geo, reason):
    b = _bare_bubble(monkeypatch, rect=geo.rect, geometry=geo)
    b.perch_on_window()
    assert reason in b._said[0]
    assert not b._pending_window_sit


def test_no_window_to_sit_on(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b.worker.context.current_hwnd = None
    b.perch_on_window()
    assert "can't see a window" in b._said[0]


def test_already_up_there(monkeypatch):
    b = _seated(monkeypatch)
    b._said.clear()
    b.perch_on_window()
    assert b._said == ["I'm already up here!"]


# -- staying on THE window ---------------------------------------------------------------------


def test_switching_to_another_window_does_not_move_her(monkeypatch):
    b = _seated(monkeypatch)
    here = (b._pos["x"], b._pos["y"])
    b.worker.context.current_hwnd = 7777  # you alt-tabbed somewhere else
    for _ in range(10):
        b._reposition_on_window()
    assert (b._pos["x"], b._pos["y"]) == here  # she stays with hers


def test_she_rides_a_dragged_window_smoothly(monkeypatch):
    b = _seated(monkeypatch)
    start_x = b._pos["x"]
    moved = (WINDOW[0] + 300, WINDOW[1] + 100, WINDOW[2] + 300, WINDOW[3] + 100)
    b._state["geo"] = WindowGeometry(moved, True, False, False)
    b._reposition_on_window()
    first = b._pos["x"]
    assert start_x < first < start_x + 300  # moving, not teleported
    for _ in range(60):
        b._reposition_on_window()
    assert b._pos["x"] == start_x + 300
    assert b._pos["y"] + round((1 - DANGLE) * HEIGHT) == moved[1]


def test_her_seat_stays_inside_a_shrinking_window(monkeypatch):
    b = _seated(monkeypatch)
    narrower = (WINDOW[0], WINDOW[1], WINDOW[0] + 500, WINDOW[3])
    b._state["geo"] = WindowGeometry(narrower, True, False, False)
    for _ in range(40):
        b._reposition_on_window()
    assert b._pos["x"] <= narrower[2] - WIDTH


# -- the window going away ------------------------------------------------------------------------


def test_a_closed_window_drops_her_and_she_falls(monkeypatch):
    b = _seated(monkeypatch)
    b._state["geo"] = None
    b._reposition_on_window()
    assert "fall" in b._events and not b._sitting_on_window and not b._sitting


def test_a_minimized_window_drops_her_too(monkeypatch):
    b = _seated(monkeypatch)
    b._state["geo"] = WindowGeometry(WINDOW, False, True, False)
    b._reposition_on_window()
    assert "fall" in b._events


def test_a_window_maximized_under_her_sends_her_down_on_purpose(monkeypatch):
    b = _seated(monkeypatch)
    b._events.clear()
    b._state["geo"] = WindowGeometry((0, 0, 1536, 864), True, False, True)
    b._reposition_on_window()
    assert "fall" not in b._events  # no tumble: she stands and hops down
    assert ("action", "stand_up") in b._events
    b._on_done()  # the stand-up clip ends
    assert b._hop is not None and b._hop["end"][1] == FLOOR_Y
    _finish_hop(b)
    assert b._pos["y"] == FLOOR_Y and not b._sitting and "pause" in b._events


def test_a_window_on_top_of_hers_sends_her_down_after_a_few_checks(monkeypatch):
    b = _seated(monkeypatch)
    b._state["covered"] = 31337  # some other window is over the title bar
    for _ in range(ui_perch._COVERED_STRIKES - 1):
        b._perch_next_check = 0
        b._reposition_on_window()
    assert b._sitting_on_window  # not yet: one flicker isn't enough
    b._perch_next_check = 0
    b._reposition_on_window()
    assert not b._sitting_on_window
    b2 = _seated(monkeypatch)
    for _ in range(10):  # her own pet window over the spot is not "covered"
        b2._state["covered"] = 999
        b2._perch_next_check = 0
        b2._reposition_on_window()
    assert b2._sitting_on_window


# -- coming down -----------------------------------------------------------------------------------


def test_get_down_stands_up_and_hops_to_the_floor(monkeypatch):
    b = _seated(monkeypatch)
    b._events.clear()
    b.get_down_from_window()
    assert not b._sitting_on_window and b._perch_hwnd is None
    assert ("action", "stand_up") in b._events
    b._on_done()
    _finish_hop(b)
    assert b._pos["y"] == FLOOR_Y and "fall" not in b._events


def test_get_down_calls_off_a_climb_she_has_not_made_yet(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b.perch_on_window()
    b.get_down_from_window()
    assert not b._pending_window_sit and b._perch_hwnd is None and "finish" in b._events


def test_get_down_when_she_is_not_up_says_so(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b.get_down_from_window()
    assert b._said == ["I'm not up on a window."]


def test_an_old_stay_timer_cannot_end_a_newer_seat(monkeypatch):
    b = _seated(monkeypatch)
    stale_token = b._perch_token - 1
    b._stay_over(stale_token)
    assert b._sitting_on_window
    b._stay_over(b._perch_token)
    assert not b._sitting_on_window


def test_a_perch_she_was_asked_for_outlasts_one_she_chose(monkeypatch):
    b = _seated(monkeypatch)
    asked_ms = _FakeTimer.singles[-1][0]
    assert asked_ms == int(ui_perch._ASKED_STAY_S * 1000)
    assert _FakeTimer.singles[-1][0] > ui_perch._STAY_S[1] * 1000


def test_her_seat_is_followed_quickly_only_while_she_is_up_there(monkeypatch):
    b = _seated(monkeypatch)
    assert b._window_follow_timer.interval == ui_perch._FOLLOW_FAST_MS
    b.get_down_from_window()
    assert b._window_follow_timer.interval == ui_perch._FOLLOW_IDLE_MS


# -- being picked up, hops ---------------------------------------------------------------------------


def test_picking_her_up_mid_hop_cancels_it_and_the_plan(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b.perch_on_window()
    b._pending_window_sit = False
    b._hop_onto_window()
    assert b._hop is not None
    b._cancel_hop()
    b._perch_hwnd = None
    b._tick_hop()  # a stray tick after the cancel must do nothing
    assert b._hop is None


def test_a_hop_ends_exactly_on_its_target_and_calls_back(monkeypatch):
    b = _bare_bubble(monkeypatch)
    called = []
    b._start_hop(QPoint(900, 200), lambda: called.append(True))
    assert not called
    _finish_hop(b)
    assert (b._pos["x"], b._pos["y"]) == (900, 200) and called == [True]


def test_the_window_vanishing_before_she_reaches_it_just_cancels(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b.perch_on_window()
    b._state["geo"] = None  # closed while she walked over
    assert b._hop_onto_window() is False
    assert b._perch_hwnd is None


def test_hop_triggers_jump_in_3d(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._avatar_3d = True
    actions = []
    b._set_action = lambda action, frames=None, on_done=None: actions.append(action)
    b._start_hop(QPoint(900, 200))
    assert "jump" in actions


def test_window_closed_while_perched_triggers_unexpected_fall(monkeypatch):
    b = _seated(monkeypatch)
    assert b._sitting_on_window is True
    # Window closes under her
    b._state["geo"] = None
    b._reposition_on_window()
    # Loss of support triggers fall to the floor
    assert b._sitting_on_window is False
    assert b._sitting is False
    assert "fall" in b._events


def test_window_minimized_while_perched_triggers_unexpected_fall(monkeypatch):
    b = _seated(monkeypatch)
    assert b._sitting_on_window is True
    # Window minimizes
    b._state["geo"] = WindowGeometry(WINDOW, True, True, False)
    b._reposition_on_window()
    assert b._sitting_on_window is False
    assert "fall" in b._events


def test_window_maximized_while_perched_triggers_intentional_hop_down(monkeypatch):
    b = _seated(monkeypatch)
    assert b._sitting_on_window is True
    # Window is maximized -> no top edge remains
    b._state["geo"] = WindowGeometry(WINDOW, True, False, True)
    b._reposition_on_window()
    # Instead of freefalling, she stands up to hop down intentionally
    assert b._sitting_on_window is False
    assert "fall" not in b._events
    assert ("action", "stand_up") in b._events
    b._on_done()
    assert b._hop is not None  # hop down in progress


def test_hop_down_triggers_soft_landing_in_3d(monkeypatch):
    b = _seated(monkeypatch)
    b._avatar_3d = True
    actions = []
    orig_set = b._set_action

    def mock_set(name, clip, on_done=None):
        actions.append(name)
        orig_set(name, clip, on_done)

    b._set_action = mock_set
    b.get_down_from_window()
    b._on_done()
    # Finish the hop down to floor
    _finish_hop(b)
    assert "land_soft" in actions


def test_perch_problem_rejects_narrow_window(monkeypatch):
    b = _bare_bubble(monkeypatch)
    # Window narrower than 1.2 * avatar width (WIDTH = 200 -> 240)
    narrow = (100, 100, 250, 500)
    reason = b._perch_problem(narrow)
    assert reason == "That window's too narrow for me."


def test_perch_problem_rejects_maximized_window(monkeypatch):
    b = _bare_bubble(monkeypatch)
    reason = b._perch_problem(WINDOW, maximized=True)
    assert reason == "That window fills the screen, so there's no edge to sit on."


