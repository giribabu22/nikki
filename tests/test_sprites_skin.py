"""Tests for the avatar/skin system (nikki/avatar/sprites.py set_skin + the
generated assets under nikki/assets/skins/ + appearance.py's skin store).

The generated skins are real files in the repo, produced by
`python -m nikki.avatar.make_avatar`; the per-skin tests skip cleanly if a fresh
checkout doesn't have them (a deleted-assets machine should never fail the
suite).
"""
import json

import pytest

from nikki.avatar import sprites
from nikki.avatar.appearance import Appearance

GENERATED = [n for n in sprites.available_skins() if n != sprites.BUILTIN_SKIN]

# The generated sheets' row layout -- richer than the built-in sheet's
# (more frames per pose = smoother motion), with four extra poses in rows
# 8-11, five more (Phase 12 gap-fill) in rows 12-16, and eight mood-idle
# poses in rows 17-24. sprites.py maps the first 8 rows the same way as the
# built-in sheet and exposes 8-11 as DANCE/CHEER/WAVE/GRUMPY, 12-16 as
# SAD/THANK_YOU/TEASE/APOLOGY/STRETCH, 17-24 as
# HAPPY/CURIOUS/PLAYFUL/SILLY/NERVOUS/PROUD/GRATEFUL/SHOCKED. BUILTIN_SKIN
# ("nikki") stays excluded from GENERATED -- it's the original hand-drawn
# sheet with its own much thinner row layout, not one of these.
EXPECTED_ROW_COUNTS = {
    0: 12, 1: 12, 2: 12, 3: 8, 4: 8, 5: 8, 6: 8, 7: 8, 8: 8, 9: 6, 10: 6, 11: 6,
    12: 8, 13: 6, 14: 6, 15: 8, 16: 8,
    17: 8, 18: 8, 19: 8, 20: 8, 21: 8, 22: 8, 23: 8, 24: 8,
}


@pytest.fixture(autouse=True)
def _restore_builtin_skin():
    """set_skin mutates module-level constants; always hand the module back
    to the built-in sheet so this file never leaks state into other tests."""
    yield
    sprites.set_skin(sprites.BUILTIN_SKIN)


def test_available_skins_always_includes_builtin():
    names = sprites.available_skins()
    assert sprites.BUILTIN_SKIN in names
    assert names[0] == sprites.BUILTIN_SKIN  # built-in intentionally listed first
    assert len(names) == len(set(names))  # no duplicates
    assert names[1:] == sorted(names[1:])  # generated skins come sorted after it


@pytest.mark.skipif(not GENERATED, reason="no generated skins present")
def test_every_generated_skin_has_full_expected_row_layout():
    for name in GENERATED:
        assert sprites.set_skin(name) is True
        assert sprites.current_skin() == name
        for row, count in EXPECTED_ROW_COUNTS.items():
            frames = sprites._ROWS.get(row, [])
            assert len(frames) == count, f"{name} row {row} has {len(frames)} frames, expected {count}"
        assert sprites.AVAILABLE is True
        assert sprites.IDLE == sprites._ROWS.get(0, [])
        assert sprites.SLEEPY == sprites._ROWS.get(5, []) + sprites._ROWS.get(6, [])
        # the four new poses must actually be wired to their clip constants
        assert sprites.DANCE == sprites._ROWS.get(8, [])
        assert sprites.CHEER == sprites._ROWS.get(9, [])
        assert sprites.WAVE == sprites._ROWS.get(10, [])
        assert sprites.GRUMPY == sprites._ROWS.get(11, [])
        assert sprites.SAD == sprites._ROWS.get(12, [])
        assert sprites.THANK_YOU == sprites._ROWS.get(13, [])
        assert sprites.TEASE == sprites._ROWS.get(14, [])
        assert sprites.APOLOGY == sprites._ROWS.get(15, [])
        assert sprites.STRETCH == sprites._ROWS.get(16, [])


@pytest.mark.skipif(not GENERATED, reason="no generated skins present")
def test_new_pose_clips_have_frames():
    sprites.set_skin(GENERATED[0])
    assert sprites.DANCE
    assert sprites.CHEER
    assert sprites.WAVE
    assert sprites.GRUMPY
    assert sprites.SAD
    assert sprites.THANK_YOU
    assert sprites.TEASE
    assert sprites.APOLOGY
    assert sprites.STRETCH


@pytest.mark.skipif(not GENERATED, reason="no generated skins present")
def test_every_frame_is_a_valid_nonempty_96x104_png():
    from PySide6.QtGui import QImage

    for name in GENERATED:
        skin_dir = sprites._skin_dir(name)
        frames = [f for f in skin_dir.glob("r*_c*.png")]
        assert len(frames) == sum(EXPECTED_ROW_COUNTS.values())
        for path in frames:
            img = QImage(str(path))
            assert img.width() == 96 and img.height() == 104, f"{path}: wrong size"
            assert not img.isNull(), f"{path}: unreadable"
            # content must exist and stay inside the canvas (nothing clipped)
            minx, miny, maxx, maxy, n = 10**9, 10**9, -1, -1, 0
            for y in range(img.height()):
                for x in range(img.width()):
                    if img.pixelColor(x, y).alpha() > 0:
                        n += 1
                        minx, miny = min(minx, x), min(miny, y)
                        maxx, maxy = max(maxx, x), max(maxy, y)
            assert n > 0, f"{path}: empty frame"
            assert 0 <= minx and maxx < 96 and 0 <= miny and maxy < 104, f"{path}: clipped content"


@pytest.mark.skipif(not GENERATED, reason="no generated skins present")
def test_manifest_round_trips_with_files_on_disk():
    for name in GENERATED:
        manifest = json.loads((sprites._skin_dir(name) / "manifest.json").read_text())
        on_disk = sorted(p.name for p in sprites._skin_dir(name).glob("r*_c*.png"))
        assert sorted(e["file"] for e in manifest) == on_disk
        for entry in manifest:
            assert entry["content_pixels"] > 0
            assert entry["file"] == f"r{entry['row']}_c{entry['col']}.png"


@pytest.mark.skipif(not GENERATED, reason="no generated skins present")
def test_looping_clips_close_their_animation_loop():
    """Every LOOPING clip must blend its last frame exactly back into its
    first -- a discontinuous loop (frame N-1 != frame 0) reads as a visible
    hitch every cycle. The generator samples looping rows at a half-frame
    offset with even function forms specifically so this holds; one-shot
    rows (turn/sit/bow/cheer) intentionally end in a held pose and are not
    loop-closed by design."""
    from PySide6.QtGui import QImage

    # (row, first_col, last_col) pairs that must be pixel-identical.
    loop_pairs = {
        (0, 0, 11), (1, 0, 11), (2, 0, 11), (8, 0, 7), (10, 0, 5),
        # Mood-idle poses (rows 17-24) -- all continuous ambient loops.
        (17, 0, 7), (18, 0, 7), (19, 0, 7), (20, 0, 7),
        (21, 0, 7), (22, 0, 7), (23, 0, 7), (24, 0, 7),
    }

    def alpha_grid(cell):
        img = QImage(str(sprites._skin_dir(name) / f"r{cell[0]}_c{cell[1]}.png"))
        return [img.pixelColor(x, y).alpha() for y in range(104) for x in range(96)]

    for name in GENERATED:
        assert sprites.set_skin(name)
        # sleep spans rows 5+6 as one 16-frame clip
        assert alpha_grid((5, 0)) == alpha_grid((6, 7)), f"{name}: sleep clip does not loop cleanly"
        for row, c0, cN in loop_pairs:
            assert alpha_grid((row, c0)) == alpha_grid((row, cN)), (
                f"{name}: row {row} does not loop cleanly (frame {cN} != frame {c0})"
            )


@pytest.mark.skipif(not GENERATED, reason="no generated skins present")
def test_walk_left_is_the_mirror_of_walk_right():
    """The generated sheets derive row 2 (walk left) by mirroring row 1, so
    the two clips must be pixel-exact mirror images -- an invariant of the
    generator (the original hand-drawn sheet doesn't hold it, and nothing
    requires it to)."""
    from PySide6.QtGui import QImage, QTransform

    for name in GENERATED:
        assert sprites.set_skin(name)
        skin_dir = sprites._skin_dir(name)
        for col in range(len(sprites.WALK_RIGHT)):
            right = QImage(str(skin_dir / f"r1_c{col}.png"))
            left = QImage(str(skin_dir / f"r2_c{col}.png"))
            mirrored = right.transformed(QTransform().scale(-1, 1))
            for y in range(104):
                for x in range(96):
                    assert mirrored.pixelColor(x, y).alpha() == left.pixelColor(x, y).alpha(), (
                        f"{name} c{col}: walk-left frame is not the mirror of walk-right"
                    )


def test_set_skin_rejects_unknown_name_and_leaves_current_skin():
    before = sprites.current_skin()
    assert sprites.set_skin("definitely-not-a-skin") is False
    assert sprites.current_skin() == before


def test_set_skin_swaps_clip_lists_to_new_objects():
    old_idle = sprites.IDLE
    old_walk_right = sprites.WALK_RIGHT
    if GENERATED:
        assert sprites.set_skin(GENERATED[0])
        assert sprites.IDLE is not old_idle
        assert sprites.WALK_RIGHT is not old_walk_right
        # switching back restores the built-in lists
        assert sprites.set_skin(sprites.BUILTIN_SKIN)
        assert sprites.IDLE == sprites._ROWS.get(0, [])
        assert sprites.current_skin() == sprites.BUILTIN_SKIN


@pytest.mark.skipif(not GENERATED, reason="no generated skins present")
def test_pixmap_cache_is_cleared_on_skin_switch():
    # A real QPixmap needs a QApplication (the suite never instantiates real
    # Qt widgets), so seed the cache with a sentinel -- the behavior under
    # test is that a skin switch drops whatever was cached, so stale frames
    # from the previous skin can't linger. sprites.pixmap() populates this
    # same dict during normal app runtime.
    sprites.set_skin(GENERATED[0])
    sprites._pixmap_cache["stale-frame"] = object()
    assert sprites._pixmap_cache  # populated
    sprites.set_skin(sprites.BUILTIN_SKIN)
    assert not sprites._pixmap_cache  # cleared so stale frames can't linger


def test_appearance_skin_preference_persists(tmp_path):
    path = tmp_path / "appearance.json"
    a = Appearance(path=path)
    assert a.skin_name in sprites.available_skins()
    if GENERATED:
        a.set_skin(GENERATED[0])
        assert a.skin_name == GENERATED[0]
        b = Appearance(path=path)
        assert b.skin_name == GENERATED[0]
        # an unknown skin is rejected, not saved
        a.set_skin("nope")
        assert a.skin_name == GENERATED[0]


def test_appearance_corrupt_stored_skin_falls_back(tmp_path):
    path = tmp_path / "appearance.json"
    path.write_text(json.dumps({"skin": "a-skin-that-was-deleted"}))
    a = Appearance(path=path)
    assert a.skin_name == sprites.BUILTIN_SKIN
