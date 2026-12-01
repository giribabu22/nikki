"""Daily-life goal scheduler (Phase 3 of the Character 2.0 plan).

Re-evaluates the current autonomous goal (nikki/ai/goals.py) on the *existing*
60s background tick -- no new timer, per the plan's own performance rules
("reuse existing polling infrastructure where possible"). A goal holds for
at least its own randomly-picked duration before the next tick is even
allowed to replace it, so this doesn't flip goals every tick; cooldowns
(goals.py) additionally keep the same goal from repeating too soon after it
ends.

Distinct from nikki/companion/daily.py (DailyAnnouncer/SessionTracker/
LaptopUptimeWatcher -- the morning-briefing/break-nudge daily-help
features): this is about which of the plan's Explore/Observe/Rest/Nap/Play/
... goals Nikki is currently "pursuing", nothing calendar- or
briefing-related.

Pure aside from subscribe_to's bus wiring -- clock-injectable via `now`, so
tests drive it without a real timer.
"""
from __future__ import annotations

import random
import time

from nikki.core import debug_log
from nikki.ai.goals import WANDER, GoalSignals, pick_goal


class DailyLifeScheduler:
    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self._current_goal = WANDER
        self._goal_started_at = 0.0
        self._current_duration = 0.0
        self._last_fired: dict[str, float] = {}
        self._bus = None

    @property
    def current_goal(self) -> str:
        return self._current_goal

    def check(self, signals: GoalSignals, now: float | None = None, duration_factor: float = 1.0) -> str | None:
        """Re-evaluate the current goal. Returns the new goal name if it
        changed, else None (including while busy, or while the current goal
        hasn't held its minimum duration yet). `duration_factor` (Character
        2.0 Phase 13, user_controls.py's autonomous_duration_factor) scales
        how long the newly-picked goal holds -- 1.0 (the default) is the
        old, unscaled behavior."""
        now = time.monotonic() if now is None else now
        if now - self._goal_started_at < self._current_duration:
            return None
        picked = pick_goal(signals, self._last_fired, now, rng=self._rng, incumbent=self._current_goal)
        if picked is None:
            return None
        if picked.name == self._current_goal:
            # Carrying on: a fresh stretch of the same activity, no change event.
            self._goal_started_at = now
            self._current_duration = self._rng.uniform(*picked.duration_s) * duration_factor
            return None
        old = self._current_goal
        self._current_goal = picked.name
        self._goal_started_at = now
        self._current_duration = self._rng.uniform(*picked.duration_s) * duration_factor
        self._last_fired[picked.name] = now
        debug_log.log("goal", old=old, new=picked.name, duration_s=round(self._current_duration, 1))
        if self._bus is not None:
            self._bus.publish("goal_changed", old=old, new=picked.name)
        return picked.name

    def subscribe_to(self, bus) -> None:
        self._bus = bus
