"""Tests for nikki/ai/goals.py -- Phase 3 (Character 2.0 plan) goal registry."""
import random

from nikki.ai import goals
from nikki.ai.goals import GoalSignals


def _signals(**overrides) -> GoalSignals:
    defaults = dict(
        hour=14,
        mood="content",
        energy=55.0,
        sleepiness=50.0,
        curiosity=50.0,
        playfulness=50.0,
        focus_mode="normal",
        affection_level="friend",
        idle_ticks=0,
        status="idle",
        dragging=False,
    )
    defaults.update(overrides)
    return GoalSignals(**defaults)


def test_wander_is_always_eligible_when_not_busy():
    assert goals.goal_for(goals.WANDER).eligible(_signals())


def test_wander_ineligible_while_dragging():
    assert not goals.goal_for(goals.WANDER).eligible(_signals(dragging=True))


def test_wander_ineligible_while_not_idle_status():
    assert not goals.goal_for(goals.WANDER).eligible(_signals(status="reacting"))


def test_nap_eligible_only_at_high_sleepiness():
    assert not goals.goal_for(goals.NAP).eligible(_signals(sleepiness=50.0))
    assert goals.goal_for(goals.NAP).eligible(_signals(sleepiness=80.0))


def test_rest_ineligible_once_sleepiness_crosses_into_nap_territory():
    # REST is for "tired but not that sleepy" -- NAP takes over above 75
    assert goals.goal_for(goals.REST).eligible(_signals(energy=20.0, sleepiness=50.0))
    assert not goals.goal_for(goals.REST).eligible(_signals(energy=20.0, sleepiness=80.0))


def test_get_attention_requires_enough_idle_ticks():
    assert not goals.goal_for(goals.GET_ATTENTION).eligible(_signals(idle_ticks=3))
    assert goals.goal_for(goals.GET_ATTENTION).eligible(_signals(idle_ticks=20))


def test_dance_requires_music_focus_mode_and_playfulness():
    assert not goals.goal_for(goals.DANCE).eligible(_signals(focus_mode="normal", playfulness=90.0))
    assert not goals.goal_for(goals.DANCE).eligible(_signals(focus_mode="music", playfulness=10.0))
    assert goals.goal_for(goals.DANCE).eligible(_signals(focus_mode="music", playfulness=90.0))


def test_stay_near_user_requires_close_relationship():
    assert not goals.goal_for(goals.STAY_NEAR_USER).eligible(_signals(affection_level="friend"))
    assert goals.goal_for(goals.STAY_NEAR_USER).eligible(_signals(affection_level="close friend"))


def test_eligible_goals_always_includes_wander_fallback():
    # No other goal's condition holds at these exact neutral values except
    # WANDER's baseline.
    signals = _signals(energy=55.0, sleepiness=50.0, curiosity=10.0, playfulness=10.0, idle_ticks=0)
    names = {g.name for g in goals.eligible_goals(signals, last_fired={}, now=0.0)}
    assert goals.WANDER in names


def test_eligible_goals_excludes_goal_still_on_cooldown():
    signals = _signals(sleepiness=80.0)
    last_fired = {goals.NAP: 100.0}
    names = {g.name for g in goals.eligible_goals(signals, last_fired, now=105.0)}  # NAP cooldown is 600s
    assert goals.NAP not in names


def test_eligible_goals_includes_goal_once_cooldown_elapses():
    signals = _signals(sleepiness=80.0)
    last_fired = {goals.NAP: 100.0}
    names = {g.name for g in goals.eligible_goals(signals, last_fired, now=1000.0)}
    assert goals.NAP in names


def test_pick_goal_returns_none_while_busy():
    assert goals.pick_goal(_signals(dragging=True), {}, now=0.0) is None


def test_pick_goal_prefers_higher_priority_eligible_goal_deterministically():
    # sleepiness=90 makes both REST-adjacent conditions moot and NAP (priority
    # 3.0) the only high-priority eligible goal alongside WANDER (1.0) --
    # a zero-weighted-toward-WANDER rng should always land on NAP.
    signals = _signals(sleepiness=90.0)
    rng = random.Random(0)
    picks = {goals.pick_goal(signals, {}, now=float(i), rng=rng).name for i in range(50)}
    assert goals.NAP in picks


def test_pick_goal_falls_back_to_wander_when_nothing_else_eligible():
    signals = _signals(energy=55.0, sleepiness=50.0, curiosity=10.0, playfulness=10.0, idle_ticks=0)
    picked = goals.pick_goal(signals, {}, now=0.0, rng=random.Random(0))
    assert picked.name == goals.WANDER
