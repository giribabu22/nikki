from __future__ import annotations

import json
from collections import Counter

import pytest

from nikki.ai.intelligence import VALID_BODY_ACTIONS
from nikki.avatar import sprites
from nikki.ui import bubble as ui


@pytest.fixture
def classic():
    before = sprites.current_skin()
    assert sprites.set_skin(sprites.BUILTIN_SKIN)
    yield
    sprites.set_skin(before)


def _bubble(**overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "speaking"
    b._drag_offset = None
    b._is_wandering = False
    b._dying_until = 0.0
    b._dancing_until = 0.0
    b._action = "idle"
    b._action_frames = sprites.IDLE
    b._frame_index = 0
    b._frame_elapsed_ms = 0.0
    b._on_action_done = None
    b._director = None
    b._sitting = False
    b._avatar_3d = None
    b._bounce_start = None
    b._bounce_intensity = 1.0
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


def _row_counts(manifest_path):
    return Counter(e["row"] for e in json.loads(manifest_path.read_text()))


def test_classic_sheet_has_every_row_with_at_least_the_generated_frame_counts():
    classic_rows = _row_counts(sprites.ASSETS_DIR / "manifest.json")
    assert sorted(classic_rows) == list(range(25))
    generated = [s for s in sprites.available_skins() if s != sprites.BUILTIN_SKIN]
    if generated:
        skin_rows = _row_counts(sprites.SKINS_DIR / generated[0] / "manifest.json")
        assert all(classic_rows[r] >= skin_rows[r] for r in range(8, 25))


def test_classic_hand_drawn_rows_are_untouched():
    rows = _row_counts(sprites.ASSETS_DIR / "manifest.json")
    assert [rows[r] for r in range(8)] == [6, 8, 8, 4, 5, 8, 6, 6]


def test_classic_frames_all_exist(classic):
    for attr in ("DANCE", "CHEER", "WAVE", "GRUMPY", "SAD", "THANK_YOU", "TEASE", "APOLOGY", "STRETCH",
                 "HAPPY", "CURIOUS", "PLAYFUL", "SILLY", "NERVOUS", "PROUD", "GRATEFUL", "SHOCKED"):
        frames = getattr(sprites, attr)
        assert frames, attr
        assert all((sprites.ASSETS_DIR / f).is_file() for f in frames), attr


def test_stand_ins_cover_a_sheet_missing_gesture_rows(monkeypatch):
    monkeypatch.setattr(sprites, "WAVE", [])
    monkeypatch.setattr(sprites, "TEASE", [])
    monkeypatch.setattr(sprites, "BOW", ["r7_c0.png"])
    monkeypatch.setattr(sprites, "TURN", ["r3_c0.png"])
    assert sprites.gesture_clip("WAVE") is sprites.BOW
    assert sprites.gesture_clip("TEASE") is sprites.TURN


def test_real_rows_win_over_stand_ins(classic):
    for attr in sprites.STAND_INS:
        assert sprites.gesture_clip(attr) is getattr(sprites, attr), attr


@pytest.mark.parametrize("body", sorted(VALID_BODY_ACTIONS - {"jump"}))
def test_classic_answers_every_spoken_body_action(classic, body):
    b = _bubble()
    b._play_performance_body(body, intensity=0.7)
    assert b._action != "idle" or b._bounce_start is not None, body


@pytest.mark.parametrize("body,clip", [("wave", "WAVE"), ("cheer", "CHEER"), ("thank_you", "THANK_YOU"),
                                       ("sad", "SAD"), ("dance", "DANCE"), ("surprised", "SHOCKED")])
def test_classic_plays_its_own_clip(classic, body, clip):
    b = _bubble()
    b._play_performance_body(body)
    assert b._action_frames is getattr(sprites, clip)


def test_hop_when_a_sheet_has_no_clip_at_all(monkeypatch):
    monkeypatch.setattr(sprites, "CHEER", [])
    b = _bubble()
    b._play_performance_body("cheer", intensity=0.9)
    assert b._action == "idle"
    assert b._bounce_start is not None
    assert b._bounce_intensity == 0.9


def test_classic_face_overlays_sit_on_her_face(classic):
    face = sprites.face_layout()
    assert face is sprites.CLASSIC_FACE
    assert face.head_top < face.eye_y < face.mouth_y < face.neck_y < 0.5


def test_generated_skins_keep_their_face_layout():
    generated = [s for s in sprites.available_skins() if s != sprites.BUILTIN_SKIN]
    if not generated:
        pytest.skip("no generated skin installed")
    before = sprites.current_skin()
    try:
        sprites.set_skin(generated[0])
        assert sprites.face_layout() is sprites.GENERATED_FACE
    finally:
        sprites.set_skin(before)


@pytest.mark.parametrize("action,clip", [
    ("thank_you", "THANK_YOU"), ("grateful", "GRATEFUL"), ("wave", "WAVE"), ("stretch", "STRETCH"),
    ("ball", "PLAYFUL"), ("sim_balance", "PLAYFUL"), ("sim_land_soft", "HAPPY"), ("curious", "CURIOUS"),
    ("tease", "TEASE"), ("shocked", "SHOCKED"), ("sim_dance", "DANCE"), ("cheer", "CHEER"),
])
def test_classic_routine_steps_use_the_matching_frames(classic, action, clip):
    b = _bubble(_facing=1)
    assert b._frames_for_action(action) is getattr(sprites, clip)


def test_routine_plans_only_use_actions_with_frames(classic):
    from nikki.ai import routine

    b = _bubble(_facing=1)
    for plan in routine.ROUTINE_PLANS.values():
        for step in plan.steps:
            if step.action in ("phone", "check_phone", "sit", "sitting", "idle"):
                continue
            assert b._frames_for_action(step.action) is not sprites.IDLE, step.action


def test_happy_reaction_plays_the_happy_clip(classic):
    b = _bubble()
    assert b._reaction_clip("happy") == ("happy", sprites.HAPPY)


def test_classic_2d_is_the_default_look(tmp_path):
    from nikki.avatar.appearance import Appearance

    a = Appearance(tmp_path / "fresh.json")
    assert a.avatar_mode == "2d"
    assert a.skin_name == sprites.BUILTIN_SKIN


def test_a_saved_3d_choice_is_kept(tmp_path):
    from nikki.avatar.appearance import Appearance

    saved = tmp_path / "saved.json"
    saved.write_text('{"avatar_mode": "3d"}', encoding="utf-8")
    assert Appearance(saved).avatar_mode == "3d"


def test_changing_action_crossfades_from_the_old_frame(classic):
    b = _bubble(_facing=1)
    b._set_action("wave", sprites.WAVE, on_done=lambda: None)
    assert b._fade_from == (sprites.IDLE[0], False)
    assert 0.0 < b._fade_left() <= 1.0


def test_slow_clips_crossfade_between_frames_and_fast_ones_cut(classic):
    b = _bubble(_facing=1)
    b._set_action("idle", sprites.IDLE)
    b._fade_from = None
    b._frame_elapsed_ms = 10_000
    b._advance_animation()
    assert b._fade_from == (sprites.IDLE[0], False)
    b._set_action("dance", sprites.DANCE)
    b._fade_from = None
    b._frame_elapsed_ms = 10_000
    b._advance_animation()
    assert b._fade_from is None


def test_classic_fast_clips_hold_one_drawing():
    import json

    manifest = json.loads((sprites.ASSETS_DIR / "manifest.json").read_text())
    rows = {e["row"] for e in manifest}
    assert {8, 9, 10, 12, 14, 16, 19, 20, 21} <= rows


@pytest.mark.parametrize("action", ["walk", "run", "walk_start", "sim_walk", "sim_run"])
def test_walk_cycle_frames_are_never_mirrored(classic, action):
    b = _bubble(_facing=-1)
    b._set_action(action, b._walk_clip())
    assert b._action_frames is sprites.WALK_LEFT
    assert b._current_frame_key() == (sprites.WALK_LEFT[0], False)


def test_still_poses_mirror_when_she_faces_left(classic):
    b = _bubble(_facing=-1)
    b._set_action("idle", sprites.IDLE)
    assert b._current_frame_key() == (sprites.IDLE[0], True)


def _pixels(path):
    from PySide6.QtGui import QImage

    img = QImage(str(path)).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    return [img.pixelColor(x, y) for y in range(0, img.height(), 2) for x in range(0, img.width(), 2)]


def _same_art(a, b):
    def far(p, q):
        return max(abs(p.alpha() - q.alpha()), abs(p.red() - q.red()), abs(p.green() - q.green()), abs(p.blue() - q.blue())) > 8
    return sum(1 for p, q in zip(a, b) if far(p, q)) < len(a) * 0.01


def test_classic_turn_is_a_turn_and_her_hand_drawn_wave_is_the_wave_row(classic):
    source = sorted((sprites.ASSETS_DIR / "source").glob("hand_wave_c*.png"))
    assert len(source) == 4
    wave_art = [_pixels(p) for p in source]
    for frame in sprites.TURN:
        assert not any(_same_art(_pixels(sprites.ASSETS_DIR / frame), art) for art in wave_art), frame
    assert _same_art(_pixels(sprites.ASSETS_DIR / sprites.WAVE[0]), wave_art[0])


def _frame_changes(b, moved_px, ticks=90):
    changes = 0
    last = b._frame_index
    for _ in range(ticks):
        b._stride_moved_px = moved_px
        b._advance_animation()
        if b._frame_index != last:
            changes += 1
            last = b._frame_index
    return changes


@pytest.mark.parametrize("action,slow,fast", [("walk", 1.0, 4.0), ("run", 2.0, 8.0)])
def test_stride_keeps_pace_with_how_far_she_moves(classic, action, slow, fast):
    counts = {}
    for moved in (0.0, slow, fast):
        b = _bubble(_facing=1)
        b.width = lambda: sprites.FRAME_SIZE[0]
        b._set_action(action, b._walk_clip())
        counts[moved] = _frame_changes(b, moved)
    assert counts[slow] < counts[0.0] < counts[fast]


def test_walk_stride_matches_her_travel(classic):
    b = _bubble(_facing=1)
    b.width = lambda: sprites.FRAME_SIZE[0]
    b._set_action("walk", b._walk_clip())
    changes = _frame_changes(b, 3.0, ticks=300)
    assert abs(changes * 8.0 - 300 * 3.0) <= 8.0 * 6
