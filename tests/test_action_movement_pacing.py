"""Tests for action speed tuning and movement synchronization."""

from nikki.ai import moods
from nikki.avatar.ui_animation import _ACTION_FRAME_MS


def test_action_speeds_are_paced_naturally():
    assert _ACTION_FRAME_MS["walk"] >= 120
    assert _ACTION_FRAME_MS["run"] < _ACTION_FRAME_MS["walk"]
    assert _ACTION_FRAME_MS["run"] >= 80
    assert _ACTION_FRAME_MS["dance"] >= 100
    assert _ACTION_FRAME_MS["cheer"] >= 110


def test_walk_speed_px_is_gentle():
    for mood, speed in moods.WALK_SPEED_PX.items():
        assert 0.5 <= speed <= 3.5, f"Mood {mood} speed {speed} is out of gentle range"


def test_excited_mood_does_not_force_walk_at_rest():
    assert moods.BASE_CLIP["excited"] != "walk"
