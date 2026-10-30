"""User Experience Controls (Phase 13 of the Character 2.0 plan): "the
character should remain configurable." A persisted preference store (same
JSON pattern as appearance.py/personality.py) for the three continuous
knobs the plan names -- speech frequency, interaction (fidget) frequency,
autonomous-behavior duration -- plus four named presets (Quiet/Balanced/
Playful/Very Social Nikki) that set all three together.

"Presets should modify behavior weights rather than replace the core
character" (plan's own rule): a preset only sets these three multipliers.
It never touches personality.py's birth chart, character.py's identity, or
any content pool -- a Quiet Nikki and a Very Social Nikki with the same
birth chart are still recognizably the same pet, just paced differently.

Follow-cursor, camera features, notifications, presence scanning, and
voice are deliberately not duplicated here -- they already have their own
working controls (ui_menu.py's toggles, the NIKKI_* env vars) and
duplicating them behind a second settings object would just be two sources
of truth for the same switch.
"""
from __future__ import annotations

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

USER_CONTROLS_FILE = DATA_DIR / "user_controls.json"

# factor semantics match personality.py's convention throughout this
# codebase: for a *frequency* factor, LOWER means MORE OFTEN (it multiplies
# a delay/interval), matching e.g. personality.talkative_quip_interval_
# factor(). autonomous_behavior instead multiplies a *duration* directly
# (how long an autonomous goal holds), so higher there means MORE
# autonomous activity, not less -- same direction the plan's "autonomous
# behavior" slider implies.
PRESETS: dict[str, dict[str, float]] = {
    "quiet": {"speech_frequency": 1.6, "interaction_frequency": 0.5, "autonomous_behavior": 0.7},
    "balanced": {"speech_frequency": 1.0, "interaction_frequency": 1.0, "autonomous_behavior": 1.0},
    "playful": {"speech_frequency": 0.75, "interaction_frequency": 1.4, "autonomous_behavior": 1.3},
    "very_social": {"speech_frequency": 0.55, "interaction_frequency": 1.8, "autonomous_behavior": 1.5},
}

_DEFAULTS = dict(PRESETS["balanced"])
_MIN, _MAX = 0.2, 3.0


def _clamp(value: float) -> float:
    return max(_MIN, min(_MAX, value))


class UserControls:
    __slots__ = ("_path", "_data")

    def __init__(self, path=USER_CONTROLS_FILE) -> None:
        self._path = path
        data = load_json(path, {})
        self._data = dict(_DEFAULTS)
        if isinstance(data, dict):
            for key in _DEFAULTS:
                try:
                    if key in data:
                        self._data[key] = _clamp(float(data[key]))
                except (TypeError, ValueError):
                    pass  # one bad value shouldn't poison the rest
        self._save()

    def _save(self) -> None:
        save_json_atomic(self._path, self._data)

    def apply_preset(self, name: str) -> bool:
        preset = PRESETS.get(name)
        if preset is None:
            return False
        self._data.update(preset)
        self._save()
        return True

    def set_speech_frequency(self, value: float) -> None:
        self._data["speech_frequency"] = _clamp(value)
        self._save()

    def set_interaction_frequency(self, value: float) -> None:
        self._data["interaction_frequency"] = _clamp(value)
        self._save()

    def set_autonomous_behavior(self, value: float) -> None:
        self._data["autonomous_behavior"] = _clamp(value)
        self._save()

    # -- knob multipliers (read-only; applied where the knobs are read) --

    def quip_interval_factor(self) -> float:
        """Multiplies the idle-quip delay -- lower means Nikki speaks up
        unprompted more often."""
        return self._data["speech_frequency"]

    def fidget_chance_factor(self) -> float:
        """Multiplies _FIDGET_CHANCE -- higher means more micro-behaviors."""
        return self._data["interaction_frequency"]

    def autonomous_duration_factor(self) -> float:
        """Multiplies an autonomous goal's picked duration -- higher means
        Nikki commits to her own activities (explore/play/...) longer and
        more assertively before the next re-evaluation can interrupt."""
        return self._data["autonomous_behavior"]

    def current_preset(self) -> str | None:
        """The preset name matching the current values exactly, or None
        once any knob has been hand-tuned away from a preset."""
        for name, values in PRESETS.items():
            if all(abs(self._data[k] - v) < 1e-9 for k, v in values.items()):
                return name
        return None
