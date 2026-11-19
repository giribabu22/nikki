"""Tests for nikki/ui/ui_hand_play.py (the pet side of hand play's bus
events) and the reaction animations hand play's held shapes use
(ui_reactions.py's wave/happy/bow/stretch/spin/random). Same "construct via
__new__, no real Qt widgets" approach as the other ui_*.py wiring tests,
with QWidget methods stubbed as plain attributes."""
from types import SimpleNamespace

from PySide6.QtCore import QPoint, QRect

from nikki.avatar import reactions, sprites
from nikki.ui import bubble as ui
from nikki.ui import ui_hand_play, ui_reactions


def _bare_bubble(monkeypatch, **overrides):
    monkeypatch.setattr(ui_hand_play.tts, "say", lambda *_a, **_k: None)
    # No screen: offsets stay 1:1 whatever this machine's display scaling is.
    monkeypatch.setattr(ui_hand_play.QGuiApplication, "primaryScreen", staticmethod(lambda: None))
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "happy"
    b._dancing_until = 0.0
    b._drag_offset = None
    b._facing = 1
    b._turning = False
    b._sitting = False
    b._use_sprites = True
    b._forced_action = None
    b._forced_until = 0.0
    b._is_wandering = False
    b._action = "idle"
    b._bounce_start = None
    calls = []
    b._calls = calls
    b._halt_activity = lambda: calls.append("halt")
    b._pause_before_wandering = lambda: calls.append("pause")
    b._apply_forced_pose = lambda: calls.append(("apply_pose", b._forced_action))
    b._cancel_forced_pose = lambda: calls.append("cancel_pose")
    b._set_action = lambda name, frames, on_done=None: calls.append(("set_action", name, on_done))
    saved_sizes = []
    b.worker = SimpleNamespace(
        state=SimpleNamespace(
            appearance=SimpleNamespace(size_scale=1.0, set_custom_size=saved_sizes.append),
            hand_play=SimpleNamespace(running=False, mode="drag", pointer_target=(False, False, 0.0, 0.0)),
        )
    )
    b._saved_sizes = saved_sizes
    geo = {"x": 100, "y": 500, "w": 96, "h": 104}
    b._geo = geo
    b.x = lambda: geo["x"]
    b.y = lambda: geo["y"]
    b.width = lambda: geo["w"]
    b.height = lambda: geo["h"]
    b.move = lambda x, y: geo.update(x=x, y=y)
    b.resize = lambda w, h: geo.update(w=w, h=h)
    b.update = lambda: None
    b.isVisible = lambda: True
    b.frameGeometry = lambda: QRect(geo["x"], geo["y"], geo["w"], geo["h"])
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


def _set_actions(b):
    return [c for c in b._calls if isinstance(c, tuple) and c[0] == "set_action"]


# -- pointer target ------------------------------------------------------------------


def test_reports_cursor_on_her_with_the_offset_to_her_center(monkeypatch):
    b = _bare_bubble(monkeypatch)  # frame (100, 500, 96x104): center (147, 551)
    monkeypatch.setattr(ui_hand_play.QCursor, "pos", staticmethod(lambda: QPoint(140, 550)))
    b._report_hand_target()
    assert b.worker.state.hand_play.pointer_target == (True, True, 7.0, 1.0)
    assert b._hand_hover is True


def test_reports_near_within_the_grab_assist_margin(monkeypatch):
    b = _bare_bubble(monkeypatch)
    just_outside = QPoint(100 - ui_hand_play._GRAB_ASSIST_PX + 5, 550)
    monkeypatch.setattr(ui_hand_play.QCursor, "pos", staticmethod(lambda: just_outside))
    b._report_hand_target()
    on, near, snap_dx, snap_dy = b.worker.state.hand_play.pointer_target
    assert (on, near) == (False, True)
    assert snap_dx == 147 - just_outside.x()


def test_reports_neither_when_far_or_hidden(monkeypatch):
    b = _bare_bubble(monkeypatch)
    monkeypatch.setattr(ui_hand_play.QCursor, "pos", staticmethod(lambda: QPoint(5, 5)))
    b._report_hand_target()
    assert b.worker.state.hand_play.pointer_target[:2] == (False, False)
    assert b._hand_hover is False
    hidden = _bare_bubble(monkeypatch, isVisible=lambda: False)
    monkeypatch.setattr(ui_hand_play.QCursor, "pos", staticmethod(lambda: QPoint(140, 550)))
    hidden._report_hand_target()
    assert hidden.worker.state.hand_play.pointer_target == (False, False, 0.0, 0.0)


# -- rotate ----------------------------------------------------------------------------


def test_turn_plays_the_turn_clip_then_flips(monkeypatch):
    monkeypatch.setattr(sprites, "TURN", ["t0.png", "t1.png"])
    b = _bare_bubble(monkeypatch)
    b._on_hand_turn(direction=-1)
    turn = _set_actions(b)[0]
    assert turn[1] == "turn"
    assert b._facing == 1  # not until the clip finishes
    turn[2]()
    assert b._facing == -1
    assert b._turning is False


def test_turn_toward_the_current_facing_does_nothing(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._on_hand_turn(direction=1)
    assert b._calls == []


# -- scale -----------------------------------------------------------------------------


def test_scale_resizes_from_her_feet_and_saves_when_done(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._on_hand_scale(factor=1.5)
    assert (b._geo["w"], b._geo["h"]) == (int(sprites.FRAME_SIZE[0] * 1.5), int(sprites.FRAME_SIZE[1] * 1.5))
    assert b._geo["y"] + b._geo["h"] == 500 + 104  # bottom edge didn't move
    assert b._saved_sizes == []
    b._on_hand_scale(factor=1.5, done=True)
    assert b._saved_sizes == [1.5]
    assert b._hand_scale_base is None


def test_scale_is_clamped(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._on_hand_scale(factor=10.0, done=False)
    b._on_hand_scale(factor=10.0, done=True)
    assert b._saved_sizes == [2.0]


def test_scale_done_without_a_resize_keeps_the_preset(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._on_hand_scale(factor=1.0, done=True)
    assert b._saved_sizes == []


# -- animate ---------------------------------------------------------------------------


def test_animate_steps_through_poses_the_skin_has(monkeypatch):
    for _name, attr, _hold in ui_hand_play._HAND_POSES:
        monkeypatch.setattr(sprites, attr, [])
    monkeypatch.setattr(sprites, "IDLE", ["i.png"])
    monkeypatch.setattr(sprites, "HAPPY", ["h.png"])
    monkeypatch.setattr(sprites, "BOW", ["b0.png", "b1.png"])
    b = _bare_bubble(monkeypatch)
    b._on_hand_animate(step=1)
    assert (b._forced_action, b._forced_clip) == ("happy", ["h.png"])
    b._on_hand_animate(step=1)
    assert (b._forced_action, b._forced_clip) == ("bow", ["b1.png"])  # held on its last frame
    b._on_hand_animate(step=1)
    assert b._forced_action == "idle"  # wrapped around
    b._on_hand_animate(step=-1)
    assert b._forced_action == "bow"
    assert ("apply_pose", "bow") in b._calls


# -- lifecycle -------------------------------------------------------------------------


def test_stopping_saves_size_and_ends_the_pose(monkeypatch):
    b = _bare_bubble(monkeypatch)
    b._on_hand_play_mode("animate")
    b._hand_scale_base = 1.0
    b._hand_scale_now = 1.2
    b._forced_clip = ["h.png"]
    b._on_hand_play_stopped()
    assert b._hand_play_mode is None
    assert b._saved_sizes == [1.2]
    assert "cancel_pose" in b._calls


# -- held-shape reactions --------------------------------------------------------------


def test_every_hand_play_shape_has_a_reaction_row():
    from nikki.perception import hand_play

    for event in hand_play.SHAPE_EVENTS.values():
        assert event in reactions.REACTIONS, event


def _react(b, animation):
    b._execute_reaction({"animation": animation, "ambient": False}, {})


def test_clip_animation_plays_the_skin_clip_then_idles(monkeypatch):
    monkeypatch.setattr(sprites, "WAVE", ["w0.png", "w1.png"])
    b = _bare_bubble(monkeypatch)
    _react(b, "wave")
    (wave,) = _set_actions(b)
    assert wave[1] == "wave"
    wave[2]()
    assert _set_actions(b)[-1][1] == "idle"
    assert b._bounce_start is None


def test_clip_animation_hops_when_the_skin_lacks_it(monkeypatch):
    monkeypatch.setattr(sprites, "THANK_YOU", [])
    monkeypatch.setattr(sprites, "HAPPY", [])
    b = _bare_bubble(monkeypatch)
    _react(b, "happy")
    assert _set_actions(b) == []
    assert b._bounce_start is not None


def test_spin_turns_and_faces_the_other_way(monkeypatch):
    monkeypatch.setattr(sprites, "TURN", ["t0.png"])
    b = _bare_bubble(monkeypatch)
    _react(b, "spin")
    (turn,) = _set_actions(b)
    turn[2]()
    assert b._facing == -1


def test_random_only_picks_animations_the_skin_can_show(monkeypatch):
    for _action, attr in (pair for pairs in ui_reactions._CLIP_ANIMATIONS.values() for pair in pairs):
        monkeypatch.setattr(sprites, attr, [])
    picked = []
    monkeypatch.setattr(ui_reactions.random, "choice", lambda options: picked.append(list(options)) or "jump")
    b = _bare_bubble(monkeypatch)
    _react(b, "random")
    assert set(picked[0]) == {"jump", "dance", "celebrate", "spin"}
    assert b._bounce_start is not None
