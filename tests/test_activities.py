"""Tests for nikki/companion/activities.py -- the Phase 8 idle activities library."""
import random

from nikki.companion.activities import ACTIVITIES, activity_weights, pick_activity
from nikki.ai.needs import Needs


class _FixedRng:
    """Deterministic rng stub for the weighted pick (choices-style)."""

    def __init__(self, index=0):
        self.index = index

    def choices(self, population, weights, k=1):
        assert k == 1
        return [population[self.index]]


def _needs_with(**overrides):
    n = Needs.__new__(Needs)
    n._values = dict({name: 50.0 for name in ("energy", "curiosity", "confidence", "stress", "playfulness", "sleepiness", "excitement")}, **overrides)
    n._lock = __import__("threading").Lock()
    return n


def _traits(**overrides):
    names = ("shy", "funny", "lazy", "explorer", "curious", "talkative",
             "smart", "mischievous", "helpful", "competitive")
    return dict.fromkeys(names, 0.5, **overrides) if False else {**dict.fromkeys(names, 0.5), **overrides}


def test_registry_has_three_activities():
    assert {a["name"] for a in ACTIVITIES} == {"reading", "light exercise", "drawing"}
    for a in ACTIVITIES:
        assert a["lines"]
        assert isinstance(a["duration_s"], tuple) and len(a["duration_s"]) == 2
        assert a["base_weight"] > 0


def test_explorer_picks_reading_less():
    w_low = activity_weights(_traits(explorer=0.0), _needs_with())
    w_high = activity_weights(_traits(explorer=1.0), _needs_with())
    assert w_high["reading"] < w_low["reading"]


def test_curious_picks_reading_more():
    w_low = activity_weights(_traits(curious=0.0), _needs_with())
    w_high = activity_weights(_traits(curious=1.0), _needs_with())
    assert w_high["reading"] > w_low["reading"]


def test_low_energy_makes_exercise_unlikely():
    w_low = activity_weights(_traits(), _needs_with(energy=0.0))
    w_high = activity_weights(_traits(), _needs_with(energy=100.0))
    assert w_low["light exercise"] < w_high["light exercise"]
    assert w_low["light exercise"] < 0.4
    assert w_high["light exercise"] > 0.9


def test_weights_are_positive():
    for traits in ({}, _traits(explorer=1.0, curious=0.0), _traits(lazy=1.0)):
        weights = activity_weights(traits, _needs_with(energy=0.0))
        assert all(w > 0 for w in weights.values())


def test_pick_is_deterministic_under_fixed_rng():
    picked = pick_activity(_traits(), _needs_with(), rng=_FixedRng(0))
    assert picked["name"] == ACTIVITIES[0]["name"]
    picked2 = pick_activity(_traits(), _needs_with(), rng=_FixedRng(2))
    assert picked2["name"] == ACTIVITIES[2]["name"]


def test_pick_respects_extreme_weights():
    traits = _traits(explorer=0.0, curious=1.0)
    needs = _needs_with(energy=100.0)
    weights = activity_weights(traits, needs)
    assert weights["reading"] > weights["drawing"]
    assert weights["light exercise"] > weights["drawing"]


def test_pick_default_rng_is_global_random():
    picked = pick_activity(_traits(), _needs_with(), rng=random)
    assert picked["name"] in {a["name"] for a in ACTIVITIES}
