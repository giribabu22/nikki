"""Tests for the Character 2.0 Phase 12 gap-fill: "run" (_sync_action picks
a faster-cycling action during a chase session, reusing the exact same
WALK_RIGHT/WALK_LEFT frames) and "look_at_window" (_window_gaze_target /
_paint_face's pupil-offset math, pointed at the active window instead of
the cursor while pursuing goals.OBSERVE). Same "construct via __new__, no
real Qt widgets" approach as the other ui_*.py regression tests --
_set_action is the real bound method here (pure attribute assignment, no
Qt needed), not a stub."""
from types import SimpleNamespace

from nikki.ai import goals
from nikki.avatar import sprites
from nikki.ui import bubble as ui


def _bare_bubble(**overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b._drag_offset = None
    b._action = "idle"
    b._action_frames = []
    b._frame_index = 0
    b._frame_elapsed_ms = 0.0
    b._on_action_done = None
    b._forced_action = None
    b._dying_until = 0.0
    b._dancing_until = 0.0
    b._is_wandering = True
    b._sitting = False
    b.mood = "content"
    b._following = False
    b._cursor_mode = None
    b._facing = 1
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


# -- "run" ------------------------------------------------------------------


def test_sync_action_plain_wander_uses_walk():
    b = _bare_bubble()
    b._sync_action()
    assert b._action == "walk"
    assert b._action_frames is (sprites.WALK_RIGHT if b._facing >= 0 else sprites.WALK_LEFT)


def test_sync_action_chase_uses_run_with_the_same_walk_frames():
    b = _bare_bubble(_following=True, _cursor_mode="chase")
    b._sync_action()
    assert b._action == "run"
    assert b._action_frames is (sprites.WALK_RIGHT if b._facing >= 0 else sprites.WALK_LEFT)


def test_sync_action_following_but_not_chasing_still_uses_walk():
    # A plain "follow" (not "chase") session shadows the cursor at normal
    # speed -- only chase gets the faster run cycle.
    b = _bare_bubble(_following=True, _cursor_mode="follow")
    b._sync_action()
    assert b._action == "walk"


def test_run_has_a_faster_frame_interval_than_walk():
    from nikki.avatar.ui_animation import _ACTION_FRAME_MS

    assert _ACTION_FRAME_MS["run"] < _ACTION_FRAME_MS["walk"]


# -- "look_at_window" --------------------------------------------------------


def _bubble_for_gaze(current_goal, window_rect):
    b = ui.Bubble.__new__(ui.Bubble)
    b.worker = SimpleNamespace(
        state=SimpleNamespace(daily_life=SimpleNamespace(current_goal=current_goal)),
        context=SimpleNamespace(current_window_rect=window_rect),
    )
    return b


def test_window_gaze_target_none_when_not_observing():
    b = _bubble_for_gaze(current_goal=goals.EXPLORE, window_rect=(0, 0, 200, 200))
    assert b._window_gaze_target() is None


def test_window_gaze_target_none_when_observing_but_no_window_rect():
    b = _bubble_for_gaze(current_goal=goals.OBSERVE, window_rect=None)
    assert b._window_gaze_target() is None


def test_window_gaze_target_returns_the_rect_while_observing():
    rect = (10, 20, 300, 400)
    b = _bubble_for_gaze(current_goal=goals.OBSERVE, window_rect=rect)
    assert b._window_gaze_target() == rect
