"""Tests for nikki/ai/mood_bias.py -- the needs->listening-glow tint (Phase 2b).

The needs->mood nudge that used to live in this module was superseded by
Phase 3's context-driven mood engine (nikki/ai/mood_weighting.py, tested in
tests/test_mood_weighting.py); only the glow tint remains here.
"""
import pytest

from nikki.ai.mood_bias import glow_tint
from nikki.ai.needs import Needs


@pytest.fixture
def needs(tmp_path):
    return Needs(path=tmp_path / "needs.json")


def test_glow_tint_brightens_with_excitement(needs):
    base = (100, 150, 200)
    needs._values["excitement"] = 90.0
    needs._values["stress"] = 30.0  # resting stress, so no dimming
    tinted = glow_tint(base, needs)
    assert tinted[0] > base[0]
    assert all(0 <= c <= 255 for c in tinted)


def test_glow_tint_dims_with_stress(needs):
    base = (100, 150, 200)
    needs._values["stress"] = 90.0
    needs._values["excitement"] = 45.0
    tinted = glow_tint(base, needs)
    assert tinted[0] < base[0]
    assert all(0 <= c <= 255 for c in tinted)


def test_glow_tint_stays_in_bounds(needs):
    base = (250, 250, 250)
    needs._values["excitement"] = 100.0
    needs._values["stress"] = 0.0
    tinted = glow_tint(base, needs)
    assert all(0 <= c <= 255 for c in tinted)
