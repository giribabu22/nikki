"""Tests for nikki/ai/daily_life.py -- Phase 3 (Character 2.0 plan) goal
scheduler. Clock-injectable, no Qt/timer needed."""
import random

from nikki.ai import goals
from nikki.core import debug_log
from nikki.ai.daily_life import DailyLifeScheduler
from nikki.ai.goals import GoalSignals


class _PreferNapRng:
    """A stub rng that deterministically picks NAP whenever it's among the
    candidates -- avoids flaky weighted-random assertions in tests that
    only care about "did the scheduler switch to NAP", not the odds."""

    def uniform(self, a, b):
        return (a + b) / 2.0

    def choices(self, population, weights=None, k=1):
        for item in population:
            if item.name == goals.NAP:
                return [item]
        return [population[0]]


def _signals(**overrides) -> GoalSignals:
    defaults = dict(
        hour=14,
        mood="content",
        energy=55.0,
        sleepiness=50.0,
        curiosity=10.0,
        playfulness=10.0,
        focus_mode="normal",
        affection_level="friend",
        idle_ticks=0,
        status="idle",
        dragging=False,
    )
    defaults.update(overrides)
    return GoalSignals(**defaults)


def test_scheduler_starts_on_wander():
    scheduler = DailyLifeScheduler()
    assert scheduler.current_goal == goals.WANDER


def test_check_returns_none_while_current_goal_still_holding_duration():
    scheduler = DailyLifeScheduler(rng=random.Random(0))
    # First check picks a goal and sets a duration -- calling again
    # immediately (same `now`) must not re-pick.
    scheduler.check(_signals(), now=0.0)
    assert scheduler.check(_signals(), now=0.01) is None


def test_check_picks_nap_once_sleepy_and_duration_elapses():
    scheduler = DailyLifeScheduler(rng=_PreferNapRng())
    scheduler.check(_signals(), now=0.0)  # seed at WANDER's duration
    # Force past any WANDER duration (max 180s) with a very sleepy signal.
    result = scheduler.check(_signals(sleepiness=90.0), now=1000.0)
    assert result == goals.NAP
    assert scheduler.current_goal == goals.NAP


def test_check_returns_none_while_busy_and_does_not_change_goal():
    scheduler = DailyLifeScheduler(rng=random.Random(0))
    scheduler.check(_signals(), now=0.0)
    before = scheduler.current_goal
    result = scheduler.check(_signals(dragging=True), now=1000.0)
    assert result is None
    assert scheduler.current_goal == before


def test_check_logs_goal_change_to_debug_log():
    debug_log.recent.clear()
    scheduler = DailyLifeScheduler(rng=_PreferNapRng())
    scheduler.check(_signals(sleepiness=90.0), now=0.0)
    entries = [e for e in debug_log.recent if e.get("category") == "goal"]
    assert entries


def test_subscribe_to_publishes_goal_changed_on_bus():
    from PySide6.QtCore import QCoreApplication

    from nikki.core.bus import EventBus

    QCoreApplication.instance() or QCoreApplication([])
    bus = EventBus()
    received = []
    bus.subscribe("goal_changed", lambda **payload: received.append(payload))

    scheduler = DailyLifeScheduler(rng=_PreferNapRng())
    scheduler.subscribe_to(bus)
    scheduler.check(_signals(sleepiness=90.0), now=0.0)

    assert received
    assert received[-1]["new"] == goals.NAP


def test_goal_does_not_flip_every_tick_at_stable_signals():
    scheduler = DailyLifeScheduler(rng=random.Random(0))
    scheduler.check(_signals(), now=0.0)
    first_goal = scheduler.current_goal
    # Ticks 60s apart (background_tick cadence) shouldn't all immediately
    # flip the goal -- it should hold for at least its picked duration.
    changed_immediately = scheduler.check(_signals(), now=60.0)
    assert changed_immediately is None
    assert scheduler.current_goal == first_goal
