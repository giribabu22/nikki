"""Per-user gesture sensitivity (M8): how fast the head-steered cursor moves
and how big the still zone is before it moves at all, adjusted by voice
("cursor faster", "the cursor is too jumpy") and kept across restarts in
data/gesture_tuning.json. Pure store -- GestureController.tune() applies
it to the live controller."""
from __future__ import annotations

from nikki.core.config import DATA_DIR, GESTURE_DEADZONE_DEG
from nikki.core.save import load_json, save_json_atomic

GESTURE_TUNING_FILE = DATA_DIR / "gesture_tuning.json"

SPEED_RANGE = (0.3, 3.0)
DEADZONE_RANGE = (1.0, 6.0)
_SPEED_STEP = 1.25
_DEADZONE_STEP = 0.5

# change -> spoken phrases that ask for it
CHANGES = {
    "faster": ("cursor faster", "faster cursor", "speed up the cursor", "cursor is too slow", "cursor's too slow"),
    "slower": ("cursor slower", "slower cursor", "slow down the cursor", "cursor is too fast", "cursor's too fast"),
    "steadier": (
        "cursor is too jumpy", "cursor's too jumpy", "cursor is jumpy", "cursor is shaky",
        "cursor keeps drifting", "steadier cursor",
    ),
    "more_sensitive": (
        "cursor more sensitive", "cursor is too sticky", "cursor's too sticky", "cursor won't move",
        "more sensitive cursor",
    ),
    "reset": ("reset cursor settings", "reset the cursor settings", "reset gesture settings"),
}


def change_for(text: str) -> str | None:
    text = text.lower()
    for change, phrases in CHANGES.items():
        if any(p in text for p in phrases):
            return change
    return None


def _clamp(value: float, bounds: tuple[float, float]) -> float:
    return max(bounds[0], min(bounds[1], value))


class GestureTuning:
    def __init__(self, path=GESTURE_TUNING_FILE) -> None:
        self._path = path
        data = load_json(path, {})
        data = data if isinstance(data, dict) else {}
        try:
            self.speed_factor = _clamp(float(data.get("speed_factor", 1.0)), SPEED_RANGE)
            self.deadzone_deg = _clamp(float(data.get("deadzone_deg", GESTURE_DEADZONE_DEG)), DEADZONE_RANGE)
        except (TypeError, ValueError):
            self.speed_factor, self.deadzone_deg = 1.0, GESTURE_DEADZONE_DEG

    def adjust(self, change: str) -> str:
        """Applies one step, saves it, and returns the line to say."""
        if change == "faster":
            self.speed_factor = _clamp(self.speed_factor * _SPEED_STEP, SPEED_RANGE)
        elif change == "slower":
            self.speed_factor = _clamp(self.speed_factor / _SPEED_STEP, SPEED_RANGE)
        elif change == "steadier":
            self.deadzone_deg = _clamp(self.deadzone_deg + _DEADZONE_STEP, DEADZONE_RANGE)
        elif change == "more_sensitive":
            self.deadzone_deg = _clamp(self.deadzone_deg - _DEADZONE_STEP, DEADZONE_RANGE)
        elif change == "reset":
            self.speed_factor, self.deadzone_deg = 1.0, GESTURE_DEADZONE_DEG
        save_json_atomic(self._path, {"speed_factor": self.speed_factor, "deadzone_deg": self.deadzone_deg})
        return self.describe(change)

    def describe(self, change: str) -> str:
        if change in ("faster", "slower"):
            at_limit = self.speed_factor in SPEED_RANGE
            return f"The cursor's now at {self.speed_factor:.1f} times normal speed." + (
                " That's as far as it goes." if at_limit else ""
            )
        if change in ("steadier", "more_sensitive"):
            word = "steadier" if change == "steadier" else "more sensitive"
            at_limit = self.deadzone_deg in DEADZONE_RANGE
            return f"Okay, {word}: it now ignores head movements under {self.deadzone_deg:g} degrees." + (
                " That's the limit." if at_limit else ""
            )
        return "Cursor settings are back to normal."
