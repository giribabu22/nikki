"""Gaze smoothing with OneEuroFilter and rolling history buffer (G006).

Smooths normalized GazeEstimate coordinates (x, y) across irregular timestamps (real dt),
rejects high-frequency ocular jitter, and tracks velocity/delta.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Optional

from nikki.perception.eyes.gaze_estimator import GazeEstimate


class _LowPassFilter:
    def __init__(self, alpha: float = 1.0):
        self._alpha = alpha
        self._last_val: Optional[float] = None

    def filter(self, val: float, alpha: Optional[float] = None) -> float:
        if alpha is not None:
            self._alpha = alpha
        if self._last_val is None:
            self._last_val = val
            return val
        out = self._alpha * val + (1.0 - self._alpha) * self._last_val
        self._last_val = out
        return out

    def reset(self) -> None:
        self._last_val = None


class GazeOneEuroFilter:
    """Adaptive low-pass filter for gaze coordinates.

    Low speed (fixation) -> high smoothing to reject jitter.
    High speed (saccade) -> low smoothing to minimize tracking latency.
    """

    def __init__(
        self,
        freq: float = 30.0,
        min_cutoff: float = 1.0,
        beta: float = 0.4,
        d_cutoff: float = 1.0,
    ):
        self.freq = max(1e-4, freq)
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff

        self._x_filter = _LowPassFilter()
        self._dx_filter = _LowPassFilter()
        self._last_time: Optional[float] = None
        self._last_raw_val: Optional[float] = None

    def _alpha(self, cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def filter(self, val: float, timestamp: Optional[float] = None) -> float:
        if self._last_time is None or timestamp is None or timestamp <= self._last_time:
            dt = 1.0 / self.freq
        else:
            dt = max(1e-4, timestamp - self._last_time)
        self._last_time = timestamp

        # Derivative
        if self._last_raw_val is None:
            d_val = 0.0
        else:
            d_val = (val - self._last_raw_val) / dt
        self._last_raw_val = val

        alpha_d = self._alpha(self.d_cutoff, dt)
        filtered_d_val = self._dx_filter.filter(d_val, alpha_d)

        cutoff = self.min_cutoff + self.beta * abs(filtered_d_val)
        alpha = self._alpha(cutoff, dt)
        return self._x_filter.filter(val, alpha)

    def reset(self) -> None:
        self._x_filter.reset()
        self._dx_filter.reset()
        self._last_time = None
        self._last_raw_val = None


@dataclass(frozen=True)
class GazeSnapshot:
    """Read-only summary of the smoothed gaze position and motion dynamics."""
    x: float
    y: float
    raw_x: float
    raw_y: float
    velocity_x: float  # units / sec
    velocity_y: float  # units / sec
    velocity: float    # Euclidean velocity (units / sec)
    confidence: float
    timestamp: float
    sample_count: int


class GazeSmoother:
    """Maintains rolling gaze history and applies 2D OneEuro filtering."""

    def __init__(
        self,
        window_size: int = 15,
        min_cutoff: float = 1.2,
        beta: float = 0.5,
    ):
        self.window_size = max(2, window_size)
        self.filter_x = GazeOneEuroFilter(min_cutoff=min_cutoff, beta=beta)
        self.filter_y = GazeOneEuroFilter(min_cutoff=min_cutoff, beta=beta)
        self.history: deque[GazeEstimate] = deque(maxlen=self.window_size)
        self._last_snapshot: Optional[GazeSnapshot] = None

    def update(self, estimate: GazeEstimate) -> GazeSnapshot:
        """Processes an incoming raw GazeEstimate and returns a smoothed GazeSnapshot."""
        # Low confidence estimate (e.g. blink) does not corrupt the filter state
        if estimate.confidence < 0.1:
            # When eyes close / confidence zero, return position frozen with 0 velocity & degraded confidence
            last_x = self._last_snapshot.x if self._last_snapshot else estimate.x
            last_y = self._last_snapshot.y if self._last_snapshot else estimate.y
            snap = GazeSnapshot(
                x=last_x,
                y=last_y,
                raw_x=estimate.x,
                raw_y=estimate.y,
                velocity_x=0.0,
                velocity_y=0.0,
                velocity=0.0,
                confidence=estimate.confidence,
                timestamp=estimate.timestamp,
                sample_count=len(self.history),
            )
            self._last_snapshot = snap
            return snap

        smoothed_x = self.filter_x.filter(estimate.x, estimate.timestamp)
        smoothed_y = self.filter_y.filter(estimate.y, estimate.timestamp)

        # Compute velocity relative to previous estimate if available
        if self.history:
            prev = self.history[-1]
            dt = max(1e-4, estimate.timestamp - prev.timestamp)
            vx = (smoothed_x - (self._last_snapshot.x if self._last_snapshot else prev.x)) / dt
            vy = (smoothed_y - (self._last_snapshot.y if self._last_snapshot else prev.y)) / dt
        else:
            vx, vy = 0.0, 0.0

        v_mag = math.hypot(vx, vy)

        self.history.append(estimate)

        snap = GazeSnapshot(
            x=max(0.0, min(1.0, smoothed_x)),
            y=max(0.0, min(1.0, smoothed_y)),
            raw_x=estimate.x,
            raw_y=estimate.y,
            velocity_x=vx,
            velocity_y=vy,
            velocity=v_mag,
            confidence=estimate.confidence,
            timestamp=estimate.timestamp,
            sample_count=len(self.history),
        )
        self._last_snapshot = snap
        return snap

    def reset(self) -> None:
        self.filter_x.reset()
        self.filter_y.reset()
        self.history.clear()
        self._last_snapshot = None
