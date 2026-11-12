"""Telling playing-with-her apart from the cursor just passing by.

The proximity check (ui_reactions.py's _publish_proximity) only knows the
cursor is close. Waving it around her -- staying near and moving a lot --
is an invitation to play; parking it there or crossing on the way to
something else isn't. Fed one sample per anim tick; fires once per
invitation (then waits out a cooldown) so the reaction isn't re-triggered
every frame of the same game.
"""
from __future__ import annotations

import math
from collections import deque

WINDOW_S = 2.0  # how far back the movement is measured
MIN_NEAR_S = 1.2  # must stay near at least this long within the window
MIN_TRAVEL_PX = 300.0  # and move at least this far while near
COOLDOWN_S = 45.0


class CursorPlayDetector:
    def __init__(self) -> None:
        self._samples: deque[tuple[float, float, float]] = deque()  # (t, x, y) while near
        self._last_fired = float("-inf")

    def reset(self) -> None:
        """Forget the movement so far (the cursor was busy carrying her,
        not playing) without touching the cooldown."""
        self._samples.clear()

    def feed(self, now: float, x: float, y: float, near: bool) -> bool:
        """One cursor sample. True exactly when an invitation to play is
        recognized."""
        if not near:
            self._samples.clear()
            return False
        self._samples.append((now, x, y))
        while self._samples and now - self._samples[0][0] > WINDOW_S:
            self._samples.popleft()
        if now - self._last_fired < COOLDOWN_S or len(self._samples) < 2:
            return False
        if self._samples[-1][0] - self._samples[0][0] < MIN_NEAR_S:
            return False
        points = list(self._samples)
        travel = sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(points, points[1:]))
        if travel < MIN_TRAVEL_PX:
            return False
        self._last_fired = now
        self._samples.clear()
        return True
