"""Tests for nikki/avatar/signature_behaviors.py -- Phase 9 (Character 2.0 plan)
signature character behaviors."""
import random

from nikki.ai import character
from nikki.avatar import signature_behaviors


def test_unknown_category_returns_none():
    assert signature_behaviors.maybe_signature_line("not_a_category", {}) is None


def test_roll_above_chance_returns_none():
    rng = random.Random()
    rng.random = lambda: 0.999  # always fails, regardless of category/traits
    assert signature_behaviors.maybe_signature_line("greeting", {}, rng=rng) is None


def test_roll_below_chance_returns_a_real_signature_phrase():
    rng = random.Random()
    rng.random = lambda: 0.0  # always passes
    line = signature_behaviors.maybe_signature_line("greeting", {}, rng=rng)
    assert line in character.NIKKI.signature_phrases["greeting"]


def test_every_wired_category_can_return_a_line():
    rng = random.Random()
    rng.random = lambda: 0.0
    for category in ("greeting", "goodbye", "thinking", "surprise", "curiosity"):
        assert signature_behaviors.maybe_signature_line(category, {}, rng=rng) is not None


def test_talkative_trait_boosts_greeting_chance():
    low = signature_behaviors._chance("greeting", {"talkative": 0.0})
    high = signature_behaviors._chance("greeting", {"talkative": 1.0})
    assert high > low


def test_chance_is_clamped_to_one():
    # talkative=1.0 doubles the base 0.35 chance to 0.7 -- still comfortably
    # under 1.0, but the clamp itself is worth pinning directly.
    assert signature_behaviors._chance("greeting", {"talkative": 100.0}) <= 1.0


def test_chance_never_negative():
    assert signature_behaviors._chance("curiosity", {"curious": -100.0}) >= 0.0


def test_category_without_trait_bias_uses_flat_base_chance():
    # every currently-defined category has a trait bias, but an unmapped
    # one (if a future category is added without one) should still work.
    assert signature_behaviors._chance("unmapped_category", {}) == 0.3
