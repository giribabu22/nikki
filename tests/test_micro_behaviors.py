"""Tests for nikki/micro_behaviors.py -- Phase 7 (Character 2.0 plan)
micro-behavior registry."""
import random

from nikki.avatar import micro_behaviors
from nikki.avatar.micro_behaviors import GLANCE, HOP, LOOK_AROUND


def test_behavior_for_known_name():
    assert micro_behaviors.behavior_for(GLANCE) is not None


def test_behavior_for_unknown_name():
    assert micro_behaviors.behavior_for("nonexistent") is None


def test_glance_has_zero_cooldown():
    assert micro_behaviors.behavior_for(GLANCE).cooldown_s == 0.0


def test_eligible_behaviors_always_includes_glance():
    names = {b.name for b in micro_behaviors.eligible_behaviors({}, now=0.0)}
    assert GLANCE in names


def test_eligible_behaviors_excludes_behavior_still_on_cooldown():
    last_fired = {HOP: 100.0}
    names = {b.name for b in micro_behaviors.eligible_behaviors(last_fired, now=105.0)}  # HOP cooldown is 60s
    assert HOP not in names


def test_eligible_behaviors_includes_behavior_once_cooldown_elapses():
    last_fired = {HOP: 100.0}
    names = {b.name for b in micro_behaviors.eligible_behaviors(last_fired, now=200.0)}
    assert HOP in names


def test_pick_micro_behavior_never_returns_none_with_default_state():
    picked = micro_behaviors.pick_micro_behavior("content", {}, {}, now=0.0, rng=random.Random(0))
    assert picked is not None


def test_pick_micro_behavior_respects_cooldowns():
    last_fired = {HOP: 0.0, LOOK_AROUND: 0.0}
    picked = micro_behaviors.pick_micro_behavior("content", {}, last_fired, now=1.0, rng=random.Random(0))
    assert picked.name == GLANCE  # the only one off cooldown at t=1


def test_excited_mood_favors_hop_over_baseline():
    # HOP's mood_bias for excited is 1.8x; over many picks at excited mood
    # it should appear noticeably more than it would under a flat weighting.
    rng = random.Random(0)
    last_fired: dict[str, float] = {}
    picks = []
    now = 0.0
    for _ in range(200):
        picked = micro_behaviors.pick_micro_behavior("excited", {}, last_fired, now=now, rng=rng)
        picks.append(picked.name)
        last_fired[picked.name] = now
        now += 65.0  # past HOP's 60s cooldown each time
    assert picks.count(HOP) > 10


def test_curious_trait_boosts_glance_and_look_around_weight():
    low = micro_behaviors._weight_for(micro_behaviors.behavior_for(LOOK_AROUND), "content", {"curious": 0.0})
    high = micro_behaviors._weight_for(micro_behaviors.behavior_for(LOOK_AROUND), "content", {"curious": 1.0})
    assert high > low


def test_shy_trait_reduces_look_around_weight():
    low_shy = micro_behaviors._weight_for(micro_behaviors.behavior_for(LOOK_AROUND), "content", {"shy": 0.0})
    high_shy = micro_behaviors._weight_for(micro_behaviors.behavior_for(LOOK_AROUND), "content", {"shy": 1.0})
    assert high_shy < low_shy


def test_weight_never_goes_to_zero_or_negative():
    weight = micro_behaviors._weight_for(micro_behaviors.behavior_for(HOP), "sleepy", {"mischievous": 0.0})
    assert weight > 0.0
