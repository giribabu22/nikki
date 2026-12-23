"""Multi-need pet state (Phase 1 of the living-companion roadmap).

Replaces "nothing but Affection" with a small vector of bounded needs --
Energy, Curiosity, Confidence, Stress, Playfulness, Sleepiness, Excitement
-- that drift toward their natural resting levels over time and react to
how you treat the pet. Persisted to data/needs.json (same plain-JSON,
best-effort-save pattern as affection.py), so a restart keeps the same
mood. Affection is untouched; Needs is additive state alongside it.

Drift happens on the existing 60s background tick (the worker thread's
_background_tick, announced on the bus as "background_tick") rather than a
second timer; interaction events (tap / ignored / drag / teased / game_win)
are subscribed through the Phase 0 event bus, so neither ui.py nor
commands.py had to change to feed this.
"""
from __future__ import annotations

import threading

from nikki.core import debug_log
from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

NEEDS_FILE = DATA_DIR / "needs.json"

NEED_NAMES = (
    "energy",
    "curiosity",
    "confidence",
    "stress",
    "playfulness",
    "sleepiness",
    "excitement",
)

_RESTING = {
    "energy": 55.0,
    "curiosity": 55.0,
    "confidence": 55.0,
    "stress": 30.0,
    "playfulness": 50.0,
    "sleepiness": 70.0,
    "excitement": 45.0,
}

_DRIFT_PER_TICK = 1.0
_MIN, _MAX = 0.0, 100.0

_IDLE_GRACE_TICKS = 10
_SLEEPY_MAX = 95.0

_EVENT_DELTAS = {
    "tap": {"excitement": 10.0, "stress": -5.0},
    "ignored": {"stress": 4.0},
    "drag": {"stress": 2.0},
    "teased": {"stress": 6.0},
    "game_win": {"confidence": 8.0},
    "took_break": {"energy": 15.0, "stress": -10.0, "sleepiness": -10.0},
}


def event_delta(event: str) -> dict[str, float]:
    """The (need -> raw delta) `apply_event(event)` applies, without
    applying it -- lets other modules (emotion_rules.py) describe/explain
    an event's full effect without re-implementing or drifting out of sync
    with this table."""
    return dict(_EVENT_DELTAS.get(event, {}))


def _clamp(value: float) -> float:
    return max(_MIN, min(_MAX, value))


_SPEECH_RULES = [
    ("sleepiness", ">=", 82, "I'm getting sleepy"),
    ("sleepiness", ">=", 74, "a bit sleepy"),
    ("stress", ">=", 55, "a little stressed"),
    ("energy", "<=", 35, "low on energy"),
    ("energy", ">=", 75, "full of energy"),
    ("excitement", ">=", 70, "pretty excited"),
    ("playfulness", ">=", 70, "feeling playful"),
    ("curiosity", ">=", 70, "curious about things"),
    ("confidence", ">=", 70, "feeling confident"),
]


def describe_needs(needs: Needs) -> str:
    """A short spoken summary of the needs vector for the "how do you feel"
    command (and tray tooltip): mentions the needs that have moved off their
    resting level, most extreme first, or a flat line when everything is calm."""
    v = needs.snapshot()
    said: list[str] = []
    seen: set[str] = set()
    for name, op, threshold, phrase in _SPEECH_RULES:
        if name in seen:
            continue
        value = v.get(name, 50.0)
        matches = value >= threshold if op == ">=" else value <= threshold
        if matches:
            said.append(phrase)
            seen.add(name)
    if not said:
        return "Everything feels pretty balanced right now."
    return "I'm " + ", ".join(said) + "."


class Needs:
    def __init__(self, path=NEEDS_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._values = dict(_RESTING)
        self._idle_ticks = 0
        self._load()

    def _load(self) -> None:
        data = load_json(self._path, {})
        for name in NEED_NAMES:
            try:
                if name in data:
                    self._values[name] = _clamp(float(data[name]))
            except (TypeError, ValueError):
                pass

    def _save(self) -> None:
        save_json_atomic(
            self._path,
            {name: round(self._values[name], 1) for name in NEED_NAMES},
        )

    def get(self, name: str) -> float:
        with self._lock:
            return self._values[name]

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            return dict(self._values)

    @property
    def idle_ticks(self) -> int:
        """Consecutive idle 60s ticks since the last interaction event (reset
        by apply_event, incremented by tick()) -- the same clock sleepiness's
        ramp-up already uses, read-only here for other modules (goals.py)
        that want a "how long since anything happened" signal without
        re-implementing this bookkeeping."""
        with self._lock:
            return self._idle_ticks

    def apply_event(self, event: str) -> None:
        """Apply one interaction event's deltas (clamped) and persist. Any real
        interaction also resets the idle clock, waking a sleepy pet back up."""
        deltas = _EVENT_DELTAS.get(event)
        if not deltas:
            return
        with self._lock:
            self._idle_ticks = 0
            changed = {}
            for name, delta in deltas.items():
                before = self._values[name]
                self._values[name] = _clamp(before + delta)
                changed[name] = (before, self._values[name])
            self._save()
        debug_log.log("need", event=event, changed={k: (round(a, 1), round(b, 1)) for k, (a, b) in changed.items()})

    def tick(self) -> None:
        """One 60s drift step: move every need toward its resting level. While
        the pet is left alone for _IDLE_GRACE_TICKS, sleepiness's target is
        _SLEEPY_MAX instead of its resting level -- it genuinely gets sleepy
        -- and any interaction (apply_event) resets that clock, letting it
        drift back down toward rest."""
        with self._lock:
            self._idle_ticks += 1
            idle_long = self._idle_ticks >= _IDLE_GRACE_TICKS
            for name, rest in _RESTING.items():
                if idle_long and name == "sleepiness":
                    rest = _SLEEPY_MAX
                current = self._values[name]
                if current > rest:
                    self._values[name] = max(rest, current - _DRIFT_PER_TICK)
                elif current < rest:
                    self._values[name] = min(rest, current + _DRIFT_PER_TICK)
            self._save()

    def subscribe_to(self, bus) -> None:
        """Wire Needs to the Phase 0 event bus: interaction events nudge the
        vector, and the existing 60s background tick drives the drift."""
        bus.subscribe("tap", lambda **_ignored: self.apply_event("tap"))
        bus.subscribe("ignored", lambda **_ignored: self.apply_event("ignored"))
        bus.subscribe("drag", lambda **_ignored: self.apply_event("drag"))
        bus.subscribe("teased", lambda **_ignored: self.apply_event("teased"))
        bus.subscribe("game_win", lambda **_ignored: self.apply_event("game_win"))
        bus.subscribe("background_tick", lambda **_ignored: self.tick())
