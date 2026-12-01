"""Birth-chart personality (Phase 2 of the living-companion roadmap).

Ten fixed traits -- Shy, Funny, Lazy, Explorer, Curious, Talkative, Smart,
Mischievous, Helpful, Competitive -- rolled once at first run (a seeded RNG),
persisted to data/personality.json, and effectively immutable afterward: a
birth chart, not a need. Needs (Phase 1) drift over time; Personality is the
pet's baseline character and never changes.

Personality deliberately adds no new animations and no new state machine. It
is a read-only multiplier layer: each trait-derived factor scales an
*existing* behavior knob (SIT_CHANCE, WANDER_PAUSE_MS, REVERSAL_CHANCE from
moods.py, plus ui_drag.py's drag-annoy threshold and cursor-follow frequency),
e.g. sit_chance * (1 + Lazy). moods.py itself is untouched -- the factors
are applied where ui.py reads the knobs.

Talkative (quip-timer interval), Funny (idle-antic joke chance), Helpful
(break-nudge interval), Competitive (reaction-time threshold), Shy
(cursor-follow frequency and drag-annoy tolerance, both combined with their
existing trait), and Smart (app-focus reaction cooldown) were rolled from
the start but had no consumers until a later audit wired them up the same
way -- scaling an existing knob, no new mechanism.
"""
from __future__ import annotations

import os
import random

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

PERSONALITY_FILE = DATA_DIR / "personality.json"

# The full birth-chart vocabulary.
TRAITS = (
    "shy",
    "funny",
    "lazy",
    "explorer",
    "curious",
    "talkative",
    "smart",
    "mischievous",
    "helpful",
    "competitive",
)

# User customization (NIKKI_PERSONALITY_PRESET): a named preset only pins
# the traits that define it -- everything else still rolls randomly, so two
# pets sharing a preset are recognizably the same "type" without being
# identical. Only takes effect for traits not already present in an
# existing personality.json (see _load_or_generate) -- an already-rolled
# pet's chart never changes, presets only steer a *new* one.
PRESETS: dict[str, dict[str, float]] = {
    "calm": {"lazy": 0.7, "mischievous": 0.1, "competitive": 0.2},
    "curious": {"curious": 0.9, "explorer": 0.8},
    "funny": {"funny": 0.9, "talkative": 0.7},
    "lazy": {"lazy": 0.9, "explorer": 0.1},
    "active": {"explorer": 0.9, "lazy": 0.1, "competitive": 0.7},
    "helpful": {"helpful": 0.9},
    "mischievous": {"mischievous": 0.9, "shy": 0.1},
    "quiet": {"talkative": 0.1, "shy": 0.7},
    "talkative": {"talkative": 0.9, "shy": 0.1},
}


def preset_name() -> str | None:
    """NIKKI_PERSONALITY_PRESET, lowercased -- None (pure random chart) if
    unset or not a recognized preset name."""
    name = os.getenv("NIKKI_PERSONALITY_PRESET", "").strip().lower()
    return name if name in PRESETS else None


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def factor(trait: float, boost: bool) -> float:
    """Map a trait in [0, 1] to a knob multiplier. A boost trait scales a
    behavior from 1.0x (trait 0) up to 2.0x (trait 1); a reduce trait scales
    it from 1.0x down to 0.5x -- the extremes the tests check."""
    value = _clamp01(trait)
    return 1.0 + value if boost else 1.0 - 0.5 * value


class Personality:
    """The pet's immutable birth chart. Constructed once at startup (owned
    by NikkiState); traits are loaded from data/personality.json when
    present, or rolled fresh from `seed` (None = system-seeded, so every
    install rolls its own character) and persisted. There are no public
    mutators -- a personality is for life, and __slots__ keeps accidental
    attribute writes from sneaking in either."""

    __slots__ = ("_path", "_traits")

    def __init__(self, path=PERSONALITY_FILE, seed: int | None = None) -> None:
        self._path = path
        self._traits = self._load_or_generate(seed)

    def _load_or_generate(self, seed: int | None) -> dict[str, float]:
        rng = random.Random(seed)
        # Phase 13: unified save helper returns {} on missing/corrupt files.
        data = load_json(self._path, {})
        loaded: dict[str, float] = {}
        if isinstance(data, dict):
            for t in TRAITS:
                try:
                    if t in data:
                        loaded[t] = _clamp01(float(data[t]))
                except (TypeError, ValueError):
                    pass  # one bad trait shouldn't poison the whole chart
        preset = PRESETS.get(preset_name(), {})
        traits = {t: loaded.get(t, preset.get(t, round(rng.random(), 3))) for t in TRAITS}
        if len(loaded) != len(TRAITS):
            # First run (or a missing/incomplete/corrupt file): persist the
            # full chart now so it's the same pet on every later launch. Note
            # this makes Personality the one store that writes at construction
            # time (Affection/Needs save lazily on mutation) -- by design,
            # since a birth chart must exist before the pet starts acting.
            self._save(traits)
        return traits

    def _save(self, traits: dict[str, float]) -> None:
        save_json_atomic(self._path, traits)  # Phase 13: atomic write


    def traits(self) -> dict[str, float]:
        """A copy of the birth chart -- never the internal dict, so callers
        can't mutate the pet's personality by accident."""
        return dict(self._traits)

    # -- Knob multipliers (read-only; applied where ui.py reads the knobs) --

    def sit_chance_factor(self) -> float:
        """Lazy pets sit more often: SIT_CHANCE * this."""
        return factor(self._traits["lazy"], boost=True)

    def wander_pause_factor(self) -> float:
        """Explorers pause less between walks, lazy pets longer -- the product
        of both traits' factors, applied to WANDER_PAUSE_MS."""
        return factor(self._traits["explorer"], boost=False) * factor(self._traits["lazy"], boost=True)

    def reversal_chance_factor(self) -> float:
        """Mischievous pets change their mind mid-walk more often:
        REVERSAL_CHANCE * this."""
        return factor(self._traits["mischievous"], boost=True)

    def drag_annoy_factor(self) -> float:
        """Mischievous pets enjoy being picked up and tolerate more drags
        before the annoyed reaction; shy pets fluster sooner and tolerate
        fewer -- the product of both traits' factors, same combine pattern
        as wander_pause_factor, applied to _DRAG_ANNOY_THRESHOLD."""
        return factor(self._traits["mischievous"], boost=True) * factor(self._traits["shy"], boost=False)

    def follow_frequency_factor(self) -> float:
        """Curious pets shadow the cursor more often, shy pets less --
        the product of both traits' factors, applied to _FOLLOW_CHANCE."""
        return factor(self._traits["curious"], boost=True) * factor(self._traits["shy"], boost=False)

    # -- Previously-reserved traits (now wired; shy/smart remain reserved) --

    def talkative_quip_interval_factor(self) -> float:
        """Talkative pets wait less between unprompted idle remarks: the
        random quip-timer interval (nikki/ui/ui_speech.py's _QUIP_MS) * this -- down
        to half the wait at max talkative."""
        return factor(self._traits["talkative"], boost=False)

    def funny_joke_chance(self) -> float:
        """How often an idle "antic" moment becomes an actual joke
        (jokes.random_joke()) instead of a stretch/yawn/activity line --
        15% at Funny=0 up to 50% at Funny=1."""
        return 0.15 + 0.35 * _clamp01(self._traits["funny"])

    def helpful_break_interval_factor(self) -> float:
        """Helpful pets suggest a break sooner: config.BREAK_INTERVAL_MIN *
        this -- down to half the wait (nagging about breaks twice as often)
        at max Helpful."""
        return factor(self._traits["helpful"], boost=False)

    def competitive_threshold_factor(self) -> float:
        """Competitive pets run a tighter reaction-time game: the
        threshold games.reaction_time compares against * this -- down to
        half (harder to beat) at max Competitive."""
        return factor(self._traits["competitive"], boost=False)

    def app_reaction_cooldown_factor(self) -> float:
        """Smart pets notice and comment on a newly-focused app sooner:
        _APP_REACTION_COOLDOWN_S * this -- down to half the wait (twice as
        observant) at max Smart."""
        return factor(self._traits["smart"], boost=False)
