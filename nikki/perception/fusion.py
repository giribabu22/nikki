"""Multimodal fusion (M7 of docs/NIKKI_MASTER_PLAN.md): where you look,
combined with a pinch or with what you say.

  - Look, then pinch: hold your gaze on a spot (a dwell) far from the
    cursor and pinch within FUSION_WINDOW_S -> the click lands where you
    looked. A pinch near the cursor is an ordinary head-aimed click, so
    precise clicking is unaffected.
  - Voice + gaze: "click this", "move the cursor here", "switch to this
    window" resolve "this"/"here" to where your gaze last rested steadily
    within DEICTIC_LOOKBACK_S (speech recognition lags the words, so the
    window can't be tiny).

Ambiguity is rejected, not guessed: no calibration, no steady recent gaze,
or low confidence all resolve to None and the caller does nothing (or says
why). Pure and thread-safe; GestureController feeds GazeMemory from the
camera thread, commands read it from the worker thread.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass

FUSION_WINDOW_S = 0.5
DEICTIC_LOOKBACK_S = 4.0
MIN_CONFIDENCE = 0.7
FAR_FROM_CURSOR_PX = 250.0


@dataclass(frozen=True)
class GazeFix:
    x: int
    y: int
    confidence: float
    timestamp: float


class GazeMemory:
    """The latest steady gaze point and the latest dwell."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._steady: GazeFix | None = None
        self._dwell: GazeFix | None = None

    def note_steady(self, x: int, y: int, confidence: float, now: float) -> None:
        if confidence >= MIN_CONFIDENCE:
            with self._lock:
                self._steady = GazeFix(x, y, confidence, now)

    def note_dwell(self, x: int, y: int, confidence: float, now: float) -> None:
        if confidence >= MIN_CONFIDENCE:
            with self._lock:
                self._dwell = GazeFix(x, y, confidence, now)

    def steady_since(self, now: float, lookback_s: float) -> GazeFix | None:
        with self._lock:
            fix = self._steady
        return fix if fix is not None and now - fix.timestamp <= lookback_s else None

    def dwell_since(self, now: float, window_s: float) -> GazeFix | None:
        with self._lock:
            fix = self._dwell
        return fix if fix is not None and now - fix.timestamp <= window_s else None


def pinch_target(memory: GazeMemory, cursor: tuple[int, int] | None, now: float, calibrated: bool) -> tuple[int, int] | None:
    """Where a pinch starting now should click instead of the cursor, or
    None for an ordinary click at the cursor."""
    if not calibrated or cursor is None:
        return None
    dwell = memory.dwell_since(now, FUSION_WINDOW_S)
    if dwell is None:
        return None
    if math.hypot(dwell.x - cursor[0], dwell.y - cursor[1]) < FAR_FROM_CURSOR_PX:
        return None
    return dwell.x, dwell.y


def deictic_point(memory: GazeMemory, now: float, calibrated: bool) -> tuple[int, int] | None:
    """What "this"/"here" refers to in a spoken command, or None."""
    if not calibrated:
        return None
    fix = memory.steady_since(now, DEICTIC_LOOKBACK_S)
    return (fix.x, fix.y) if fix is not None else None
