"""User-customizable appearance (avatar/skin, outfit accessory, size, walking
speed).

The sprite sheet (nikki/avatar/sprites.py) is one fixed, hand-drawn character with
no accessory-layer art -- adding a real wardrobe (hats/clothes/seasonal
outfits as actual art) is an art task, out of scope here. What this module
gives instead is the real, working plumbing: a persisted preference store
(same JSON pattern as personality.py/needs.py) plus a couple of simple
accessories drawn procedurally with QPainter primitives directly over the
sprite frame (see ui_animation.py's _paint_accessories) rather than new PNGs, so
"appearance customization" is a real, visible, user-controlled feature
today instead of a config field nothing reads.

Two kinds of accessory:
  - manual (this module): picked from the right-click menu, persists across
    restarts, always drawn while set.
  - contextual (not stored here -- computed live in ui.py from
    worker.context/weather state): e.g. headphones while music is playing,
    sunglasses on a sunny day. Layered on top of whatever manual accessory
    is set, not a replacement for it.

Avatars (skins) are a third, bigger axis: swapping the entire character for
one of the procedurally-generated sheets under assets/skins/ (make_avatar.py
writes them; sprites.set_skin() swaps them at runtime). The selected skin is
persisted here like everything else, so the menu and the store agree.
"""
from __future__ import annotations

from nikki.avatar import sprites
from nikki.core.config import DATA_DIR, SKIN as DEFAULT_SKIN
from nikki.core.save import load_json, save_json_atomic

APPEARANCE_FILE = DATA_DIR / "appearance.json"

ACCESSORIES = (None, "hat", "bowtie")
SIZE_SCALES = {"small": 0.75, "normal": 1.0, "large": 1.35}
SPEED_SCALES = {"slow": 0.7, "normal": 1.0, "fast": 1.5}
AVATAR_MODES = ("3d", "2d")
# Keys of avatar_3d.MODELS -- repeated here (a test keeps them in step) so
# loading preferences never imports QtQuick.
AVATAR_3D_MODELS = ("michelle", "human", "girl", "robot")
# Hand play's two-hand pinch resize (ui_hand_play.py) lands on any size in
# this range, not just a menu preset -- stored as size "custom" plus the
# exact scale.
CUSTOM_SIZE = "custom"
CUSTOM_SCALE_RANGE = (0.5, 2.0)

_DEFAULTS = {"accessory": None, "size": "normal", "speed": "normal", "skin": DEFAULT_SKIN, "custom_scale": 1.0, "avatar_mode": "3d", "avatar_3d_model": AVATAR_3D_MODELS[0]}


class Appearance:
    """Persisted user preferences, loaded once at startup and mutated only
    through the setters below (each writes through immediately, same as
    Affection's lazy-save pattern -- there's no batch/flush step)."""

    __slots__ = ("_path", "_data")

    def __init__(self, path=APPEARANCE_FILE) -> None:
        self._path = path
        data = load_json(path, {})
        self._data = dict(_DEFAULTS)
        if not (isinstance(data, dict) and "avatar_mode" in data):
            # No saved choice yet: a 4 GB machine starts with the 2D avatar
            # (the 3D scene and its models are hundreds of MB); she can still
            # be switched to 3D from the menu, and that choice is kept.
            from nikki.core import resources

            if resources.tiny_machine():
                self._data["avatar_mode"] = "2d"
        if isinstance(data, dict):
            for key in _DEFAULTS:
                if key in data:
                    self._data[key] = data[key]
        self._validate()

    def _validate(self) -> None:
        """A corrupt/stale value (e.g. an accessory name from a build that
        removed it, or a skin whose generated assets were deleted) falls back
        to the default rather than propagating a bad value into the lookups
        below."""
        if self._data.get("accessory") not in ACCESSORIES:
            self._data["accessory"] = None
        custom = self._data.get("custom_scale")
        low, high = CUSTOM_SCALE_RANGE
        if isinstance(custom, bool) or not isinstance(custom, (int, float)) or not low <= custom <= high:
            self._data["custom_scale"] = 1.0
            if self._data.get("size") == CUSTOM_SIZE:
                self._data["size"] = "normal"
        if self._data.get("size") not in SIZE_SCALES and self._data.get("size") != CUSTOM_SIZE:
            self._data["size"] = "normal"
        if self._data.get("speed") not in SPEED_SCALES:
            self._data["speed"] = "normal"
        if self._data.get("avatar_mode") not in AVATAR_MODES:
            self._data["avatar_mode"] = "3d"
        if self._data.get("avatar_3d_model") not in AVATAR_3D_MODELS:
            self._data["avatar_3d_model"] = AVATAR_3D_MODELS[0]
        if self._data.get("skin") not in sprites.available_skins():
            self._data["skin"] = DEFAULT_SKIN if DEFAULT_SKIN in sprites.available_skins() else sprites.BUILTIN_SKIN

    @property
    def accessory(self) -> str | None:
        return self._data["accessory"]

    @property
    def size_name(self) -> str:
        return self._data["size"]

    @property
    def speed_name(self) -> str:
        return self._data["speed"]

    @property
    def skin_name(self) -> str:
        return self._data["skin"]

    @skin_name.setter
    def skin_name(self, skin: str) -> None:
        self.set_skin(skin)

    @property
    def size_scale(self) -> float:
        if self._data["size"] == CUSTOM_SIZE:
            return float(self._data["custom_scale"])
        return SIZE_SCALES[self._data["size"]]

    @size_scale.setter
    def size_scale(self, scale: float) -> None:
        self.set_custom_size(scale)

    def save(self) -> None:
        self._save()

    @property
    def speed_scale(self) -> float:
        return SPEED_SCALES[self._data["speed"]]

    def set_accessory(self, accessory: str | None) -> None:
        if accessory not in ACCESSORIES:
            return
        self._data["accessory"] = accessory
        self._save()

    def set_size(self, size: str) -> None:
        if size not in SIZE_SCALES:
            return
        self._data["size"] = size
        self._save()

    def set_custom_size(self, scale: float) -> None:
        """Any scale, clamped to CUSTOM_SCALE_RANGE."""
        low, high = CUSTOM_SCALE_RANGE
        self._data["size"] = CUSTOM_SIZE
        self._data["custom_scale"] = round(min(max(float(scale), low), high), 3)
        self._save()

    def set_speed(self, speed: str) -> None:
        if speed not in SPEED_SCALES:
            return
        self._data["speed"] = speed
        self._save()

    def set_skin(self, skin: str) -> None:
        if skin not in sprites.available_skins():
            return
        self._data["skin"] = skin
        self._save()

    @property
    def avatar_mode(self) -> str:
        return self._data.get("avatar_mode", "3d")

    @avatar_mode.setter
    def avatar_mode(self, mode: str) -> None:
        self.set_avatar_mode(mode)

    def set_avatar_mode(self, mode: str) -> None:
        if mode not in AVATAR_MODES:
            return
        self._data["avatar_mode"] = mode
        self._save()

    @property
    def avatar_3d_model(self) -> str:
        return self._data["avatar_3d_model"]

    @avatar_3d_model.setter
    def avatar_3d_model(self, model: str) -> None:
        self.set_avatar_3d_model(model)

    def set_avatar_3d_model(self, model: str) -> None:
        if model not in AVATAR_3D_MODELS:
            return
        self._data["avatar_3d_model"] = model
        self._save()

    def _save(self) -> None:
        save_json_atomic(self._path, self._data)
