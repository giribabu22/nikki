"""Tests for nikki/ai/moods.py -- the 12-mood vocabulary."""
from nikki.ai import moods


def test_twelve_moods():
    assert len(moods.MOODS) == 12
    for original in ("happy", "curious", "sleepy", "playful"):
        assert original in moods.MOODS


def test_every_mood_has_all_data():
    tables = {
        "base_clip": {
            "idle", "walk", "sleepy", "grumpy", "happy", "curious", "playful",
            "silly", "nervous", "proud", "grateful", "shocked",
        },
        "sit_chance": None,
        "reversal_chance": None,
        "wander_pause_ms": None,
        "walk_speed_px": None,
        "glow": None,
        "face_mouth": {"smile", "neutral", "frown", "o"},
    }
    for mood in moods.MOODS:
        assert moods.BASE_CLIP[mood] in tables["base_clip"]
        assert 0.0 <= moods.SIT_CHANCE[mood] <= 1.0
        assert 0.0 <= moods.REVERSAL_CHANCE[mood] <= 1.0
        lo, hi = moods.WANDER_PAUSE_MS[mood]
        assert 0 < lo < hi
        assert moods.WALK_SPEED_PX[mood] > 0
        r, g, b = moods.GLOW[mood]
        assert all(0 <= c <= 255 for c in (r, g, b))
        assert moods.FACE_MOUTH[mood] in tables["face_mouth"]
        assert moods.QUIPS[mood]  # non-empty


def test_hour_weights_sum_to_one():
    for hour in range(24):
        weights = moods.weights_for_hour(hour)
        assert sum(weights.values()) == pytest_approx(1.0)
        assert len(weights) == 12


def pytest_approx(value, tol=1e-6):
    import pytest

    return pytest.approx(value, abs=tol)


def test_pick_mood_excludes_current_and_returns_valid():
    for hour in range(24):
        for current in moods.MOODS:
            picked = moods.pick_mood(current, hour)
            assert picked in moods.MOODS
            assert picked != current


def test_startup_mood_is_valid():
    for hour in range(24):
        assert moods.startup_mood(hour) in moods.MOODS


def test_base_clip_new_moods_reuse_existing_clips():
    # Every mood must map to a clip name sprites.py actually exposes as a
    # module attribute (existence, not non-emptiness -- an unregenerated
    # skin legitimately resolves a mood-idle row empty and the UI falls
    # back to idle, same contract as grumpy/GRUMPY always had).
    from nikki.avatar import sprites

    clip_to_frames = {
        "idle": sprites.IDLE,
        "walk": sprites.WALK,
        "sleepy": sprites.SLEEPY,
        "grumpy": sprites.GRUMPY,
        "happy": sprites.HAPPY,
        "curious": sprites.CURIOUS,
        "playful": sprites.PLAYFUL,
        "silly": sprites.SILLY,
        "nervous": sprites.NERVOUS,
        "proud": sprites.PROUD,
        "grateful": sprites.GRATEFUL,
        "shocked": sprites.SHOCKED,
    }
    for mood in moods.MOODS:
        assert moods.BASE_CLIP[mood] in clip_to_frames
