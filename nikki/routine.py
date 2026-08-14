"""Daily routine scheduler (Phase 7 of the living-companion roadmap).

Autonomous time-of-day behavior blocks -- wake/work/lunch/evening/night --
distinct from the manual "start my routine" voice command in commands.py
(which stays as-is; it opens apps on request, this phase is about
unprompted behavior).

RoutineScheduler reuses moods.py's *existing* hour buckets -- night,
morning, midday, evening, late_evening -- exactly the groups
moods.weights_for_hour() already draws from (same boundaries, no new
buckets invented; tests/test_routine.py pins the two partitions to each
other). On a bucket transition it publishes a "routine_transition" bus
event exactly once per boundary crossing (never per tick); subscribers
from earlier phases react -- the mood weighting already follows the hour
table, and ui.py speaks a one-line wake/sleep quip via the same
text+audio flourish as _IDLE_ANTICS. No new animation code.

Debug hook for the manual test: NIKKI_FAKE_HOUR pins the clock to a fixed
hour so mood weighting visibly shifts (and boundaries can be crossed)
without waiting for the real clock.
"""
from __future__ import annotations

import os
from datetime import datetime

# One-line wake/sleep remarks for the routine bucket just entered,
# reusing the _IDLE_ANTICS text+audio flourish mechanism in ui.py (no new
# art). Keyed by the exact bucket names moods.py uses.
_QUIPS = {
    "morning": ["Good morning!", "*stretches* Morning!", "Rise and shine!"],
    "midday": ["Lunchtime-ish, huh?", "Midday already.", "Keeping busy?"],
    "evening": ["Evening! Cozy hours ahead.", "*settles in* Evening time."],
    "late_evening": ["Getting late...", "*yawns* Winding down.", "Late-night hours now."],
    "night": ["Time for bed...", "*yawns* Good night.", "Nighty night!"],
}


def bucket_for_hour(hour: int) -> str:
    """The routine bucket for an hour of day -- the *same* boundaries as
    moods.weights_for_hour(): night 23:00-05:59, morning 06:00-10:59,
    midday 11:00-16:59, evening 17:00-20:59, late_evening 21:00-22:59.
    Deliberately mirrors moods.py rather than inventing its own buckets."""
    if hour >= 23 or hour < 6:
        return "night"
    if hour < 11:
        return "morning"
    if hour < 17:
        return "midday"
    if hour < 21:
        return "evening"
    return "late_evening"


def _fake_hour() -> int | None:
    """NIKKI_FAKE_HOUR debug override for the manual test: pins the clock
    to a fixed hour so mood weighting visibly shifts (and a boundary can
    be crossed on demand) instead of waiting for the real clock. Read per
    check so it can't go stale. Invalid/empty values are ignored."""
    raw = os.getenv("NIKKI_FAKE_HOUR")
    if not raw:
        return None
    try:
        return max(0, min(23, int(raw)))
    except ValueError:
        return None


def transition_quip(bucket: str) -> str:
    """A one-line wake/sleep remark for the routine bucket just entered
    (random pick). Pure so tests can drive it."""
    import random

    return random.choice(_QUIPS.get(bucket, ["*hmm*"]))


class RoutineScheduler:
    """Tracks which routine bucket the pet is in and fires one
    "routine_transition" event per boundary crossing.

    check() runs on the existing 60s background tick (no second timer).
    The first check seeds the baseline silently -- the pet simply starts
    in whatever bucket it's in -- and only real crossings publish, so a
    test feeding synthetic clock times gets exactly one event per
    boundary, never one per tick.
    """

    def __init__(self, bus=None, now_fn=None) -> None:
        self._bus = bus
        self._now_fn = now_fn  # debug/test clock: () -> int hour
        self._last_bucket: str | None = None

    def subscribe_to(self, bus) -> None:
        """Attach the bus (called by ui.py at startup, same as the other
        stores). RoutineScheduler only *publishes* -- no subscriptions of
        its own -- but keeps the uniform attach pattern."""
        self._bus = bus

    def _hour(self) -> int:
        if self._now_fn is not None:
            return self._now_fn()
        fake = _fake_hour()
        return fake if fake is not None else datetime.now().hour

    def check(self) -> str | None:
        """One tick's worth of routine logic: returns the current bucket
        and, if it changed since the last tick, publishes exactly one
        routine_transition event (payload: from_bucket/to_bucket)."""
        bucket = bucket_for_hour(self._hour())
        if bucket == self._last_bucket:
            return bucket
        previous, self._last_bucket = self._last_bucket, bucket
        if previous is not None and self._bus is not None:
            self._bus.publish("routine_transition", from_bucket=previous, to_bucket=bucket)
        return bucket
