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
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QTransform

from nikki.core.config import PROJECT_ROOT

ASSETS_DIR = PROJECT_ROOT / "nikki" / "assets" / "sprites"
SKINS_DIR = PROJECT_ROOT / "nikki" / "assets" / "skins"
MANIFEST_FILE = ASSETS_DIR / "manifest.json"
FRAME_SIZE = (96, 104)

BUILTIN_SKIN = "nikki"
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
        row_files.sort()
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
    WALK = WALK_RIGHT + WALK_LEFT
    TURN = _ROWS.get(3, [])
    SIT = _ROWS.get(4, [])
    SLEEPY = _ROWS.get(5, []) + _ROWS.get(6, [])
    BOW = _ROWS.get(7, [])
    DANCE = _ROWS.get(8, [])
    CHEER = _ROWS.get(9, [])
    WAVE = _ROWS.get(10, [])
    GRUMPY = _ROWS.get(11, [])
    SAD = _ROWS.get(12, [])
    THANK_YOU = _ROWS.get(13, [])
    TEASE = _ROWS.get(14, [])
    APOLOGY = _ROWS.get(15, [])
    STRETCH = _ROWS.get(16, [])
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
WALK_RIGHT = _ROWS.get(1, [])
WALK_LEFT = _ROWS.get(2, [])
WALK = WALK_RIGHT + WALK_LEFT
TURN = _ROWS.get(3, [])
SIT = _ROWS.get(4, [])
SLEEPY = _ROWS.get(5, []) + _ROWS.get(6, [])
BOW = _ROWS.get(7, [])
DANCE = _ROWS.get(8, [])
CHEER = _ROWS.get(9, [])
WAVE = _ROWS.get(10, [])
GRUMPY = _ROWS.get(11, [])
SAD = _ROWS.get(12, [])
THANK_YOU = _ROWS.get(13, [])
TEASE = _ROWS.get(14, [])
APOLOGY = _ROWS.get(15, [])
STRETCH = _ROWS.get(16, [])
HAPPY = _ROWS.get(17, [])
CURIOUS = _ROWS.get(18, [])
PLAYFUL = _ROWS.get(19, [])
SILLY = _ROWS.get(20, [])
NERVOUS = _ROWS.get(21, [])
PROUD = _ROWS.get(22, [])
GRATEFUL = _ROWS.get(23, [])
SHOCKED = _ROWS.get(24, [])


STAND_INS: dict[str, str] = {
    "WAVE": "BOW",
    "THANK_YOU": "BOW",
    "APOLOGY": "BOW",
    "SAD": "BOW",
    "GRATEFUL": "BOW",
    "TEASE": "TURN",
}


def gesture_clip(attr: str) -> list[str]:
    frames = globals().get(attr) or []
    if frames:
        return frames
    stand_in = STAND_INS.get(attr)
    return (globals().get(stand_in) or []) if stand_in else []


@dataclass(frozen=True)
class FaceLayout:
    head_top: float
    eye_y: float
    mouth_y: float
    sit_mouth_y: float
    neck_y: float
    feature: float
    hold_x: float
    hold_y: float
    mood_mouth: bool
    mouth_rgb: tuple[int, int, int]


GENERATED_FACE = FaceLayout(head_top=0.20, eye_y=0.60, mouth_y=0.685, sit_mouth_y=0.78, neck_y=0.78, feature=1.0, hold_x=0.30, hold_y=0.74, mood_mouth=True, mouth_rgb=(20, 20, 20))
CLASSIC_FACE = FaceLayout(head_top=0.06, eye_y=0.29, mouth_y=0.365, sit_mouth_y=0.43, neck_y=0.44, feature=0.7, hold_x=0.42, hold_y=0.50, mood_mouth=False, mouth_rgb=(150, 70, 80))


def face_layout() -> FaceLayout:
    return CLASSIC_FACE if _skin == BUILTIN_SKIN else GENERATED_FACE


def pixmap(file_name: str, flipped: bool = False) -> QPixmap:
    key = f"{file_name}|flipped" if flipped else file_name
    if key not in _pixmap_cache:
        base = QPixmap(str(_skin_dir(_skin) / file_name))
        _pixmap_cache[key] = base.transformed(QTransform().scale(-1, 1), Qt.SmoothTransformation) if flipped else base
    return _pixmap_cache[key]
