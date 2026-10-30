"""Gaze state machine (G008).

Defines lifecycle states of gaze interaction:
IDLE -> TRACKING -> CANDIDATE -> STABLE -> LOST

- IDLE: No face or landmarks present.
- TRACKING: Face/eyes visible and tracked, acquiring stability.
- CANDIDATE: Target or gaze point fixating steadily for a threshold duration.
- STABLE: Confirmed stable fixation ready for dwell or selection.
- LOST: Interrupted tracking (with debounce before falling back to IDLE).
"""
from __future__ import annotations

from enum import Enum
from typing import Optional


class GazeState(str, Enum):
    IDLE = "IDLE"
    TRACKING = "TRACKING"
    CANDIDATE = "CANDIDATE"
    STABLE = "STABLE"
    LOST = "LOST"


class GazeStateMachine:
    """Manages transitions between gaze tracking and stability states."""

    def __init__(
        self,
        candidate_streak_frames: int = 4,
        stable_streak_frames: int = 10,
        lost_grace_frames: int = 5,
        min_tracking_confidence: float = 0.4,
    ):
        self.candidate_streak_frames = candidate_streak_frames
        self.stable_streak_frames = stable_streak_frames
        self.lost_grace_frames = lost_grace_frames
        self.min_tracking_confidence = min_tracking_confidence

        self._state = GazeState.IDLE
        self._tracking_streak = 0
        self._lost_streak = 0

    @property
    def state(self) -> GazeState:
        return self._state

    def step(self, present: bool, confidence: float = 0.0) -> GazeState:
        """Processes one frame observation and advances the state."""
        is_tracking_valid = present and (confidence >= self.min_tracking_confidence)

        if not is_tracking_valid:
            self._tracking_streak = 0
            if self._state == GazeState.IDLE:
                return GazeState.IDLE

            self._lost_streak += 1
            if self._lost_streak >= self.lost_grace_frames:
                self._state = GazeState.IDLE
                self._lost_streak = 0
            else:
                self._state = GazeState.LOST
            return self._state

        # Valid tracking
        self._lost_streak = 0
        self._tracking_streak += 1

        if self._tracking_streak >= self.stable_streak_frames:
            self._state = GazeState.STABLE
        elif self._tracking_streak >= self.candidate_streak_frames:
            self._state = GazeState.CANDIDATE
        else:
            self._state = GazeState.TRACKING

        return self._state

    def reset(self) -> None:
        self._state = GazeState.IDLE
        self._tracking_streak = 0
        self._lost_streak = 0
