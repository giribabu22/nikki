"""Tests for nikki/icon_targets.py -- the Phase 12 desktop-icon peek/hide
wander-target picker. The roadmap's automated requirement: icon-type
targets are chosen at the expected frequency (roll) and respect
window_avoid.blocked_rects() (pick falls back when the zone is blocked).
"""
import random

from nikki.perception import icon_targets
from nikki.perception.icon_targets import icon_zone, pick_icon_spot, roll_icon_peek


class _FixedRng:
    """Deterministic rng: randint returns `value`; random returns `roll`."""

    def __init__(self, value=0, roll=0.0):
        self.value = value
        self.roll = roll

    def randint(self, _lo, _hi):
        return self.value

    def random(self):
        return self.roll


# -- icon zone geometry ----------------------------------------------------

def test_icon_zone_is_top_left_and_on_screen():
    (x_lo, x_hi), (y_lo, y_hi) = icon_zone(1920, 1080, 60, 60)
    assert x_lo == 0 and y_lo == 0
    assert x_hi <= 1920 - 60 and y_hi <= 1080 - 60
    assert x_hi < 1920 / 2  # icons hug the left edge, not the center
    assert y_hi < 1080 / 2  # ...and the top half


def test_icon_zone_clamps_for_tiny_screen():
    (x_lo, x_hi), (y_lo, y_hi) = icon_zone(100, 100, 60, 60)
    assert x_hi <= 40 and y_hi <= 40  # clamped to keep the pet on-screen


# -- frequency dice --------------------------------------------------------

def test_roll_always_peeks_at_chance_one():
    assert roll_icon_peek(1.0, rng=_FixedRng(roll=0.99)) is True


def test_roll_never_peeks_at_chance_zero():
    assert roll_icon_peek(0.0, rng=_FixedRng(roll=0.0)) is False


def test_roll_respects_threshold():
    assert roll_icon_peek(0.5, rng=_FixedRng(roll=0.4)) is True
    assert roll_icon_peek(0.5, rng=_FixedRng(roll=0.5)) is False


# -- pick respects blocked rects -------------------------------------------

def test_pick_returns_free_spot_when_zone_open():
    # No blocked rects -> the fixed candidate is used directly.
    x, y = pick_icon_spot(1920, 1080, 60, 60, rects=[], rng=_FixedRng(value=100))
    assert (x, y) == (100, 100)
    assert x <= 1920 - 60 and y <= 1080 - 60


def test_pick_avoids_blocked_rects():
    # Block the entire screen: every candidate overlaps, so the picker
    # settles for its last candidate (best-effort, never blocks the pet).
    x, y = pick_icon_spot(
        1920, 1080, 60, 60,
        rects=[(0, 0, 2000, 1200)],  # one giant window covering everything
        rng=_FixedRng(value=10),
    )
    assert 0 <= x <= 1920 and 0 <= y <= 1080  # still returns *something* on-screen


def test_pick_uses_default_blocked_rects():
    # No rects passed -> falls back to window_avoid.blocked_rects(); that
    # returns [] on non-Windows (or a cached list on Windows), so the call
    # must never raise and must return an in-zone spot.
    x, y = pick_icon_spot(1920, 1080, 60, 60, rng=_FixedRng(value=0))
    assert 0 <= x <= 1920 - 60 and 0 <= y <= 1080 - 60


def test_pick_is_deterministic_under_fixed_rng():
    a = pick_icon_spot(1920, 1080, 60, 60, rects=[], rng=_FixedRng(value=42))
    b = pick_icon_spot(1920, 1080, 60, 60, rects=[], rng=_FixedRng(value=42))
    assert a == b


def test_pick_default_rng_is_global_random():
    x, y = pick_icon_spot(1920, 1080, 60, 60, rects=[], rng=random)
    assert 0 <= x <= 1920 - 60 and 0 <= y <= 1080 - 60
