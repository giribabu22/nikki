"""Context-driven mood engine (Phase 3 of the living-companion roadmap).

moods.py's pick_mood() has always drawn from a single hour-of-day table.
This module assembles a richer weight table from three sources and hands it
to the *unchanged* moods.pick_mood()/startup_mood() via their optional
`weights` argument (their signature shape is untouched -- they just get a
richer table as input):

  hour   -- moods.weights_for_hour(), the baseline, kept whole
  needs  -- the Phase 1 vector: sleepiness raises "sleepy", stress raises
            "nervous"/"grumpy", low energy raises "sleepy", etc.
  events -- Phase 0 sensor events *already published on the bus*: music
            playing, a notification arrived, the battery running low.
            RecentEvents tracks when each last fired and active() reports
            which are still inside their recency window.

This is pure consumption: no new sensor code, no polling added to ui.py.
The coarse needs->mood nudge from Phase 2b (nikki/ai/mood_bias.py) was the
earlier single-override take on the same idea; mood_bias still owns the glow
tint, while mood *choice* now goes through this module.
"""
from __future__ import annotations

import random
import threading
import time

from nikki.ai import moods
from nikki.ai.needs import Needs, _RESTING

_NEED_WEIGHT = 0.10

_NEED_MOODS = {
    "sleepiness": [("sleepy", 1.0), ("excited", -0.6), ("playful", -0.5)],
    "stress": [("nervous", 1.0), ("grumpy", 0.8), ("playful", -0.6), ("excited", -0.5)],
    "energy": [("sleepy", -1.0), ("excited", 0.6)],
    "excitement": [("excited", 1.0), ("playful", 0.6), ("sleepy", -0.5)],
    "playfulness": [("playful", 1.0)],
    "curiosity": [("curious", 1.0)],
    "confidence": [("proud", 1.0)],
}

_EVENT_MOODS = {
    "music": [("playful", 0.08), ("excited", 0.08)],
    "notification": [("curious", 0.06), ("shocked", 0.04)],
    "battery_low": [("nervous", 0.08), ("sleepy", 0.04)],
}

_EVENT_WINDOW_S = {"music": 600, "notification": 300, "battery_low": 1800}


def needs_adjustments(needs: Needs) -> dict[str, float]:
    """Additive mood weight shifts from the needs vector. A need at its
    resting level contributes nothing (returned dict omits zero shifts);
    deviations push the moods that naturally go with it up or down by at
    most _NEED_WEIGHT each."""
    v = needs.snapshot()
    adj: dict[str, float] = {}
    for need, moods_ in _NEED_MOODS.items():
        dev = max(-1.0, min(1.0, (v[need] - _RESTING[need]) / 30.0))
        if dev == 0.0:
            continue
        for mood, direction in moods_:
            adj[mood] = adj.get(mood, 0.0) + direction * dev * _NEED_WEIGHT
    return {mood: delta for mood, delta in adj.items() if abs(delta) > 1e-9}


def event_adjustments(active_events: set[str]) -> dict[str, float]:
    """Additive mood weight shifts for sensor events that fired recently."""
    adj: dict[str, float] = {}
    for event in active_events:
        for mood, amount in _EVENT_MOODS.get(event, ()):
            adj[mood] = adj.get(mood, 0.0) + amount
    return adj


CAUSED_MOODS = frozenset({"grumpy", "nervous", "shocked", "proud", "grateful"})

MOOD_INERTIA = 0.6


def assemble_weights(
    hour: int,
    needs: Needs,
    active_events: set[str],
    extra_bias: dict[str, float] | None = None,
    caused_need_a_reason: bool = False,
) -> dict[str, float]:
    """The Phase 3 weight table: the hour baseline plus needs and event
    shifts, clamped to non-negative. moods.pick_mood normalizes internally,
    so the table needn't sum to exactly 1.

    `extra_bias` (Character 2.0 Phase 2): an optional mood->weight dict from
    nikki/ai/emotional_events.py's EmotionalEventTracker.bias_weights() --
    discrete interaction events (tap, praise, game_win, teased, ...) tilting
    the pick, on top of the ambient hour/needs/sensor shifts above. Additive
    and optional so every existing caller/test keeps working unchanged.

    `caused_need_a_reason` zeroes CAUSED_MOODS' hour baseline, so they only
    carry weight the needs/events/bias added -- drift_mood/wake_mood's
    table."""
    weights = dict(moods.weights_for_hour(hour))
    if caused_need_a_reason:
        weights.update({mood: 0.0 for mood in CAUSED_MOODS})
    for mood, delta in needs_adjustments(needs).items():
        weights[mood] = weights.get(mood, 0.05) + delta
    for mood, delta in event_adjustments(active_events).items():
        weights[mood] = weights.get(mood, 0.05) + delta
    for mood, delta in (extra_bias or {}).items():
        weights[mood] = weights.get(mood, 0.05) + delta
    return {mood: max(0.0, weight) for mood, weight in weights.items()}


def pick_mood(
    current: str | None,
    hour: int,
    needs: Needs,
    active_events: set[str],
    rng=None,
    extra_bias: dict[str, float] | None = None,
) -> str:
    """Context-weighted drift choice, excluding the current mood -- same
    contract as moods.pick_mood, with a richer weight table behind it."""
    return moods.pick_mood(current, hour, rng=rng, weights=assemble_weights(hour, needs, active_events, extra_bias))


def drift_mood(
    current: str | None,
    hour: int,
    needs: Needs,
    active_events: set[str],
    rng=None,
    extra_bias: dict[str, float] | None = None,
) -> str:
    """The mood timer's pick: an ordinary mood usually holds (MOOD_INERTIA),
    a caused one always resolves, and the next mood is never a caused one
    without a cause behind it."""
    rng = rng or random
    if current and current not in CAUSED_MOODS and rng.random() < MOOD_INERTIA:
        return current
    weights = assemble_weights(hour, needs, active_events, extra_bias, caused_need_a_reason=True)
    return moods.pick_mood(current, hour, rng=rng, weights=weights)


def wake_mood(
    hour: int, needs: Needs, active_events: set[str], rng=None, extra_bias: dict[str, float] | None = None
) -> str:
    """startup_mood without uncaused grumpy/nervous/... -- what she wakes in."""
    weights = assemble_weights(hour, needs, active_events, extra_bias, caused_need_a_reason=True)
    return moods.startup_mood(hour, rng=rng, weights=weights)


def startup_mood(
    hour: int, needs: Needs, active_events: set[str], rng=None, extra_bias: dict[str, float] | None = None
) -> str:
    """Context-weighted wake-up mood, same contract as moods.startup_mood."""
    return moods.startup_mood(hour, rng=rng, weights=assemble_weights(hour, needs, active_events, extra_bias))


class RecentEvents:
    """Rolling record of when each Phase 0 sensor event last fired, so the
    mood engine can weigh moods by recent context. Subscribes to the bus;
    Qt's queued delivery runs the callbacks on the bus's owning (Qt) thread,
    the same thread _change_mood reads them from."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._times: dict[str, float] = {}

    def subscribe_to(self, bus) -> None:
        bus.subscribe("music_state", lambda playing=False, **_ignored: self._note_music(playing))
        for event in ("notification", "battery_low"):
            bus.subscribe(event, lambda _e=event, **_ignored: self._note(_e))

    def _note_music(self, playing: bool) -> None:
        """Record the music sensor state. Only `playing=True` starts the
        mood-relevant window; a stopped song leaves the last window to
        expire naturally (same recency semantics as the other events)."""
        if playing:
            self._note("music")

    def _note(self, event: str) -> None:
        with self._lock:
            self._times[event] = time.monotonic()

    def active(self) -> set[str]:
        """The events still inside their recency windows."""
        now = time.monotonic()
        with self._lock:
            return {e for e, ts in self._times.items() if now - ts <= _EVENT_WINDOW_S[e]}


_CONTEXT_LABELS = {
    "music": "music",
    "notification": "notification",
    "battery_low": "battery low",
}

_CONTEXT_PHRASES = {
    "music": "there's some music playing",
    "notification": "a notification just came in",
    "battery_low": "your battery's running low",
}


def context_summary(events: RecentEvents) -> str:
    """Compact labels of the recent sensor events for the tray tooltip --
    e.g. 'music, battery low' -- or '' when nothing is recent."""
    return ", ".join(_CONTEXT_LABELS.get(event, event) for event in sorted(events.active()))


def describe_context(events: RecentEvents) -> str | None:
    """A short spoken sentence about the recent sensor context, or None when
    nothing notable happened recently (callers skip it)."""
    bits = [_CONTEXT_PHRASES[event] for event in sorted(events.active()) if event in _CONTEXT_PHRASES]
    if not bits:
        return None
    return " and ".join(bits)
