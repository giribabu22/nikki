"""Tests for action speed tuning and movement synchronization."""
from PySide6.QtCore import QPoint
import pytest

from nikki.ai import moods
from nikki.avatar.ui_animation import _ACTION_FRAME_MS


def test_action_speeds_are_paced_naturally():
    # Walk should be paced calmly (>= 120ms per frame, not 90ms)
    assert _ACTION_FRAME_MS["walk"] >= 120
    # Run should be faster than walk but readable (>= 80ms, not 55ms)
    assert _ACTION_FRAME_MS["run"] < _ACTION_FRAME_MS["walk"]
    assert _ACTION_FRAME_MS["run"] >= 80
    # Dance and cheer should be smooth and rhythmic
    assert _ACTION_FRAME_MS["dance"] >= 100
    assert _ACTION_FRAME_MS["cheer"] >= 110


def test_walk_speed_px_is_gentle():
    for mood, speed in moods.WALK_SPEED_PX.items():
        assert 0.5 <= speed <= 3.5, f"Mood {mood} speed {speed} is out of gentle range"


def test_excited_mood_does_not_force_walk_at_rest():
    # Base clip for excited should not be 'walk' while standing still
    assert moods.BASE_CLIP["excited"] != "walk"
