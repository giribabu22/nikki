"""Persistent relationship memory: an affection score that changes with how
the user treats the pet and survives restarts (stored in
data/affection.json). It only ever affects *flavor* -- greetings, a mood
weighting nudge, and what the pet says about you -- never access control or
behavioral locks, so it stays a pet, not a parent.

The score is clamped to [0, 100] and changes in small steps per event; the
"ignored" decay only fires from a long gap without interaction, so leaving
the pet alone for a while slowly cools it down rather than resetting it.
"""
from __future__ import annotations

import threading
from datetime import date

from nikki.core import debug_log
from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

AFFECTION_FILE = DATA_DIR / "affection.json"

# (score floor, level name). Level is the highest entry whose floor the
# score meets; "best friend" is 80+.
_LEVELS = [
    (0, "stranger"),
    (20, "acquaintance"),
    (40, "friend"),
    (60, "close friend"),
    (80, "best friend"),
]

# Per-event score deltas. Keep these small: affection is a slow burn, not
# a high score to farm.
_EVENT_DELTAS = {
    "tap": 0.5,           # every tap on the bubble
    "conversation": 2.0,  # a finished listen -> respond cycle
    "praise": 5.0,        # "good job" / "well done" / "proud of you"
    "game_win": 4.0,      # beat the pet at a mini-game
    "birthday": 10.0,     # it's your birthday
    "holiday": 3.0,       # a holiday Nikki celebrates
    "teased": -3.0,       # picked up and dragged around repeatedly
    "ignored": -1.0,      # long stretches with no interaction at all
}

_GREETINGS = {
    "stranger": ["Oh, hello!", "Hi there."],
    "acquaintance": ["Hey, good to see you!", "Hi! Nice to see you again."],
    "friend": ["Hey friend!", "There's my favorite person."],
    "close friend": ["Hey, you're back!", "So glad you're here."],
    "best friend": ["Best friend alert!", "There you are, my best friend!"],
}

# Phase 6: a small set of pet-names Nikki can call you -- but only at the
# top tier, so the nickname is a Best-Friend reward, not a default.
_NICKNAMES = ["champ", "chief", "sunshine", "pal", "buddy", "legend"]

# Character 2.0 Phase 5: declarative behavioral differences per tier (plan
# section 9) -- formality, how often she teases *you* (distinct from the
# existing "teased" event, which is you dragging/picking *her* up
# repeatedly), whether personal callbacks are in-bounds, and how big a
# celebration/reunion reads. A reference layer other phases can consult
# (dialogue selection, the Character Brain's intensity choices) -- same
# "documented now, consumed later" seam character.py's identity took in
# Phase 1. Not consumed by any dialogue logic yet.
RELATIONSHIP_STYLE = {
    "stranger": {
        "formality": "formal",
        "teasing_chance": 0.0,
        "personal_references": False,
        "celebration_intensity": "mild",
    },
    "acquaintance": {
        "formality": "friendly",
        "teasing_chance": 0.05,
        "personal_references": False,
        "celebration_intensity": "mild",
    },
    "friend": {
        "formality": "casual",
        "teasing_chance": 0.15,
        "personal_references": True,
        "celebration_intensity": "normal",
    },
    "close friend": {
        "formality": "casual",
        "teasing_chance": 0.25,
        "personal_references": True,
        "celebration_intensity": "strong",
    },
    "best friend": {
        "formality": "warm",
        "teasing_chance": 0.3,
        "personal_references": True,
        "celebration_intensity": "strongest",
    },
}


def style_for(level: str) -> dict:
    """A copy of `level`'s behavioral-style entry, falling back to
    "stranger" for an unrecognized level so callers never index a missing
    key."""
    return dict(RELATIONSHIP_STYLE.get(level, RELATIONSHIP_STYLE["stranger"]))


def event_delta(event: str) -> float:
    """The score delta `record(event)` applies (0.0 for an unknown/amount-
    only event), without applying it -- same explain-without-reimplement
    seam as needs.event_delta."""
    return _EVENT_DELTAS.get(event, 0.0)


class Affection:
    def __init__(self, path=AFFECTION_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self.score = 30.0  # start as a friendly acquaintance, not a stranger
        self.last_seen = date.today()
        self._load()

    def _load(self) -> None:
        # Phase 13: the unified save helper returns {} on missing/corrupt
        # files, so the same default-keeping fallback applies.
        data = load_json(self._path, {})
        try:
            self.score = float(data.get("score", self.score))
            self.last_seen = date.fromisoformat(data.get("last_seen", self.last_seen.isoformat()))
        except (ValueError, TypeError):
            pass  # malformed values -> keep defaults (.get() can't raise KeyError)

    def _save(self) -> None:
        save_json_atomic(
            self._path,
            {"score": round(self.score, 1), "last_seen": self.last_seen.isoformat()},
        )

    def record(self, event: str, amount: float | None = None) -> None:
        """Apply an event's delta (or an explicit amount) and persist."""
        delta = amount if amount is not None else _EVENT_DELTAS.get(event, 0.0)
        with self._lock:
            before = self.score
            self.score = max(0.0, min(100.0, self.score + delta))
            self.last_seen = date.today()
            self._save()
        debug_log.log(
            "affection", event=event, delta=delta, old=round(before, 1), new=round(self.score, 1), level=self.level
        )

    def decay_if_ignored(self, grace_days: int = 3) -> None:
        """Apply a small "ignored" decay once per day-gap when the pet has
        gone more than `grace_days` without any interaction. Called from
        the periodic background tick."""
        gap = (date.today() - self.last_seen).days
        if gap > grace_days:
            for _ in range(gap - grace_days):
                self.record("ignored")

    @property
    def level(self) -> str:
        name = _LEVELS[0][1]
        for floor, label in _LEVELS:
            if self.score >= floor:
                name = label
        return name

    def greeting(self) -> str:
        import random

        return random.choice(_GREETINGS[self.level])

    def unlocked_for(self, tier: str) -> bool:
        """Whether the current relationship level meets or beats `tier`
        (e.g. unlocked_for("friend") is True once score >= 40). The gate
        behind Phase 6's content unlocks -- habit-line flavor, nicknames,
        and later phases' rosters. Flavor-only by design: it unlocks nicer
        *content*, never access control, so the pet stays a pet."""
        floor = {name: f for f, name in _LEVELS}.get(tier)
        return floor is not None and self.score >= floor

    def nickname(self) -> str | None:
        """A pet-name Nikki calls you, but only once you're Best Friends
        (score >= 80). None below that tier, so the nickname lands exactly
        at the documented threshold and not a point before."""
        import random

        if self.level != "best friend":
            return None
        return random.choice(_NICKNAMES)


# -- helpers for voice commands --------------------------------------------

def describe_score(affection: Affection) -> str:
    """A short spoken summary of where the relationship stands."""
    score = affection.score
    if score >= 80:
        return "We're basically best friends."
    if score >= 60:
        return "We're close. I really like spending time with you."
    if score >= 40:
        return "We're friends. Keep hanging out with me."
    if score >= 20:
        return "We're getting to know each other."
    return "We're still just getting acquainted."
