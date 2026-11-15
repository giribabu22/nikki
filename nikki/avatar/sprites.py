"""Sprite-based character animation, loaded from nikki/assets/sprites/ --
individual PNG frames sliced out of the 8x8 grid in preview.png (see the
slicing done during development; empty grid cells were dropped, 51 of 64
cells had content). Each saved frame is the full, untrimmed 96x104 grid
cell rather than cropped to its own content -- cropping per-frame would
make the character visually jitter between frames, since a pose leaning
left and a pose leaning right would each re-center independently. Keeping
every frame on an identical, aligned canvas is what makes the animation
read as smooth motion instead of a slideshow of separately-positioned cutouts.

Row-to-action mapping below is a best-effort classification from visually
inspecting each row (there was no animation-definition file bundled with
the sheet) -- if a specific action looks like the wrong pose once it's
running, that's why; each is just a list of filenames, easy to re-map.

Alternate avatars ("skins"): the built-in sheet is one fixed hand-drawn
character, but the pet can wear any of the procedurally-generated character
sheets under nikki/assets/skins/ instead (make_avatar.py generates them in
the same 96x104 / same-row-layout format, so all the clip constants below
resolve identically no matter which skin is active). set_skin() swaps the
module-level clip lists and clears the pixmap cache -- every call site in
the UI reads these constants at call time (never caching the list object),
so the swap takes effect on the next animation tick. The default skin is
"nikki" (the built-in hand-drawn art); NIKKI_SKIN in .env sets a different
startup default and the right-click Appearance > Avatar menu switches live.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QTransform

from nikki.core.config import PROJECT_ROOT

ASSETS_DIR = PROJECT_ROOT / "nikki" / "assets" / "sprites"
SKINS_DIR = PROJECT_ROOT / "nikki" / "assets" / "skins"
MANIFEST_FILE = ASSETS_DIR / "manifest.json"
FRAME_SIZE = (96, 104)

BUILTIN_SKIN = "nikki"  # the hand-drawn sheet in assets/sprites, always available
_skin = BUILTIN_SKIN

_pixmap_cache: dict[str, QPixmap] = {}


def available_skins() -> list[str]:
    """Every avatar the pet can wear: the built-in sheet plus each folder in
    assets/skins/ whose manifest actually loads non-empty rows (a corrupt or
    truncated manifest must not surface a menu entry that then silently does
    nothing on switch). The built-in is always first."""
    names = [BUILTIN_SKIN]
    if SKINS_DIR.is_dir():
        for folder in sorted(SKINS_DIR.iterdir()):
            if folder.is_dir() and _load_rows(folder):
                names.append(folder.name)
    return names


def current_skin() -> str:
    return _skin


def _skin_dir(skin: str) -> Path:
    return ASSETS_DIR if skin == BUILTIN_SKIN else SKINS_DIR / skin


def _load_rows(dir_path: Path) -> dict[int, list[str]]:
    """Best-effort load, same "never raise on bad data" convention as
    save.py: a missing, unreadable, or corrupt manifest returns {} (an empty
    skin) rather than crashing whatever scanned it -- set_skin rejects empty
    rows and available_skins simply omits the folder."""
    manifest_file = dir_path / "manifest.json"
    if not manifest_file.exists():
        return {}
    try:
        with manifest_file.open() as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return {}
    rows: dict[int, list[str]] = {}
    for entry in manifest:
        rows.setdefault(entry["row"], []).append(entry["file"])
    for row_files in rows.values():
        row_files.sort()  # "r{row}_c{col}.png" sorts correctly by column
    return rows


def set_skin(name: str) -> bool:
    """Switch the pet to another avatar, live. Returns False (and leaves the
    current skin untouched) if the name isn't a generated skin. Replaces the
    module-level clip constants with the new sheet's frames and clears the
    pixmap cache; because _set_action compares frame-list *identity* to
    detect repeated calls, the new list objects make the next same-named
    _set_action call restart with the new frames -- which is exactly the
    restart we want on a skin change."""
    global _skin, _ROWS, AVAILABLE, IDLE, WALK_RIGHT, WALK_LEFT, WALK, TURN, SIT, SLEEPY, BOW, DANCE, CHEER, WAVE, GRUMPY, SAD, THANK_YOU, TEASE, APOLOGY, STRETCH, HAPPY, CURIOUS, PLAYFUL, SILLY, NERVOUS, PROUD, GRATEFUL, SHOCKED
    name = (name or BUILTIN_SKIN).strip().lower()
    if name not in available_skins():
        return False
    rows = _load_rows(_skin_dir(name))
    if not rows:
        return False
    _skin = name
    _ROWS = rows
    AVAILABLE = bool(_ROWS)
    IDLE = _ROWS.get(0, [])
    WALK_RIGHT = _ROWS.get(1, [])
    WALK_LEFT = _ROWS.get(2, [])
    WALK = WALK_RIGHT + WALK_LEFT  # kept for anything that just wants "a walk cycle", direction-agnostic
    TURN = _ROWS.get(3, [])
    SIT = _ROWS.get(4, [])
    SLEEPY = _ROWS.get(5, []) + _ROWS.get(6, [])
    BOW = _ROWS.get(7, [])
    # New poses the generated sheets ship (rows 8-11); empty on the built-in
    # sheet, where callers fall back to the walk clip / no flourish.
    DANCE = _ROWS.get(8, [])
    CHEER = _ROWS.get(9, [])
    WAVE = _ROWS.get(10, [])
    GRUMPY = _ROWS.get(11, [])
    # Character 2.0 Phase 12 gap-fill (rows 12-16): also generated-skins-only
    # for now -- the built-in hand-drawn sheet still needs an artist (see
    # ANIMATION_ART_SPEC.md); every call site already falls back when these
    # resolve empty, same as DANCE/CHEER/WAVE/GRUMPY above.
    SAD = _ROWS.get(12, [])
    THANK_YOU = _ROWS.get(13, [])
    TEASE = _ROWS.get(14, [])
    APOLOGY = _ROWS.get(15, [])
    STRETCH = _ROWS.get(16, [])
    # Mood-idle poses (rows 17-24): closes the mood/animation mismatch --
    # every mood now has a dedicated resting pose instead of 8 of the 12
    # sharing plain idle. Empty (falls back to IDLE) on any skin that
    # hasn't been regenerated with these rows yet.
    HAPPY = _ROWS.get(17, [])
    CURIOUS = _ROWS.get(18, [])
    PLAYFUL = _ROWS.get(19, [])
    SILLY = _ROWS.get(20, [])
    NERVOUS = _ROWS.get(21, [])
    PROUD = _ROWS.get(22, [])
    GRATEFUL = _ROWS.get(23, [])
    SHOCKED = _ROWS.get(24, [])
    _pixmap_cache.clear()
    return True


_ROWS = _load_rows(ASSETS_DIR)
AVAILABLE = bool(_ROWS)

IDLE = _ROWS.get(0, [])
# Rows 1 and 2 are each a complete walk cycle, not two halves of one cycle --
# treating them as separately-drawn right-facing and left-facing art (rather
# than combining both into one 16-frame clip and mirror-flipping the whole
# thing for the other direction) is what actually makes the walk read as
# continuous leg motion instead of a static-looking pose that occasionally
# jumps. See _paint_sprite in ui.py: WALK_RIGHT/WALK_LEFT are drawn as-is,
# never flipped -- only the non-directional clips (idle, sit, etc.) still
# get mirrored based on facing.
WALK_RIGHT = _ROWS.get(1, [])
WALK_LEFT = _ROWS.get(2, [])
WALK = WALK_RIGHT + WALK_LEFT  # kept for anything that just wants "a walk cycle", direction-agnostic
TURN = _ROWS.get(3, [])
SIT = _ROWS.get(4, [])
SLEEPY = _ROWS.get(5, []) + _ROWS.get(6, [])
BOW = _ROWS.get(7, [])
# New poses the generated sheets ship (rows 8-11); empty on the built-in
# sheet, where callers fall back to the walk clip / no flourish.
DANCE = _ROWS.get(8, [])
CHEER = _ROWS.get(9, [])
WAVE = _ROWS.get(10, [])
GRUMPY = _ROWS.get(11, [])
# Character 2.0 Phase 12 gap-fill (rows 12-16): sad/thank_you/tease/apology/
# stretch -- generated-skins-only, same fallback contract as DANCE/CHEER/
# WAVE/GRUMPY above (empty on the built-in sheet).
SAD = _ROWS.get(12, [])
THANK_YOU = _ROWS.get(13, [])
TEASE = _ROWS.get(14, [])
APOLOGY = _ROWS.get(15, [])
STRETCH = _ROWS.get(16, [])
# Mood-idle poses (rows 17-24) -- see set_skin()'s comment.
HAPPY = _ROWS.get(17, [])
CURIOUS = _ROWS.get(18, [])
PLAYFUL = _ROWS.get(19, [])
SILLY = _ROWS.get(20, [])
NERVOUS = _ROWS.get(21, [])
PROUD = _ROWS.get(22, [])
GRATEFUL = _ROWS.get(23, [])
SHOCKED = _ROWS.get(24, [])


def pixmap(file_name: str, flipped: bool = False) -> QPixmap:
    key = f"{file_name}|flipped" if flipped else file_name
    if key not in _pixmap_cache:
        base = QPixmap(str(_skin_dir(_skin) / file_name))
        _pixmap_cache[key] = base.transformed(QTransform().scale(-1, 1), Qt.SmoothTransformation) if flipped else base
    return _pixmap_cache[key]
