"""Gaze-to-screen calibration flow and coordinate mapping (G009, G010).

Uses a 5-point calibration model:
Center, Top-Left, Top-Right, Bottom-Left, Bottom-Right.

Calculates affine / homographic transformation from normalized eye space (0.0-1.0)
to screen pixel coordinates (X, Y).
Persists calibration to/from config dictionary.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Tuple

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic


@dataclass(frozen=True)
class CalibrationPoint:
    target_x: float  # Normalized target position on screen (0.0 to 1.0)
    target_y: float
    gaze_x: float    # Measured raw normalized gaze estimate (0.0 to 1.0)
    gaze_y: float


CALIBRATION_TARGETS = (
    ("center", 0.5, 0.5),
    ("top_left", 0.1, 0.1),
    ("top_right", 0.9, 0.1),
    ("bottom_left", 0.1, 0.9),
    ("bottom_right", 0.9, 0.9),
)


class GazeCalibration:
    """Stores calibration points and performs screen coordinate mapping."""

    def __init__(self, points: Optional[List[CalibrationPoint]] = None):
        self.points: List[CalibrationPoint] = points or []
        self._scale_x = 1.0
        self._scale_y = 1.0
        self._offset_x = 0.0
        self._offset_y = 0.0
        self._is_calibrated = False

        if self.points:
            self._fit()

    @property
    def is_calibrated(self) -> bool:
        return self._is_calibrated

    def add_point(self, target_x: float, target_y: float, gaze_x: float, gaze_y: float) -> None:
        self.points.append(CalibrationPoint(target_x, target_y, gaze_x, gaze_y))
        if len(self.points) >= 3:
            self._fit()

    def _fit(self) -> None:
        """Computes affine scaling and offset from collected calibration points."""
        if len(self.points) < 2:
            return

        # Simple linear regression for x and y axes
        gaze_xs = [p.gaze_x for p in self.points]
        target_xs = [p.target_x for p in self.points]
        gaze_ys = [p.gaze_y for p in self.points]
        target_ys = [p.target_y for p in self.points]

        avg_gx = sum(gaze_xs) / len(gaze_xs)
        avg_tx = sum(target_xs) / len(target_xs)
        avg_gy = sum(gaze_ys) / len(gaze_ys)
        avg_ty = sum(target_ys) / len(target_ys)

        var_gx = sum((gx - avg_gx) ** 2 for gx in gaze_xs)
        var_gy = sum((gy - avg_gy) ** 2 for gy in gaze_ys)

        if var_gx > 1e-6:
            cov_x = sum((gx - avg_gx) * (tx - avg_tx) for gx, tx in zip(gaze_xs, target_xs))
            self._scale_x = cov_x / var_gx
            self._offset_x = avg_tx - self._scale_x * avg_gx
        else:
            self._scale_x = 1.0
            self._offset_x = 0.0

        if var_gy > 1e-6:
            cov_y = sum((gy - avg_gy) * (ty - avg_ty) for gy, ty in zip(gaze_ys, target_ys))
            self._scale_y = cov_y / var_gy
            self._offset_y = avg_ty - self._scale_y * avg_gy
        else:
            self._scale_y = 1.0
            self._offset_y = 0.0

        self._is_calibrated = True

    def map_to_screen(
        self,
        gaze_x: float,
        gaze_y: float,
        screen_width: int = 1920,
        screen_height: int = 1080,
    ) -> Tuple[int, int]:
        """Maps normalized gaze coordinate (0.0 - 1.0) to screen pixel coordinates (x, y)."""
        if not self._is_calibrated:
            # Fallback to direct uncalibrated scaling
            norm_x = max(0.0, min(1.0, gaze_x))
            norm_y = max(0.0, min(1.0, gaze_y))
            return int(norm_x * screen_width), int(norm_y * screen_height)

        mapped_norm_x = self._scale_x * gaze_x + self._offset_x
        mapped_norm_y = self._scale_y * gaze_y + self._offset_y

        clamped_x = max(0.0, min(1.0, mapped_norm_x))
        clamped_y = max(0.0, min(1.0, mapped_norm_y))

        return int(clamped_x * screen_width), int(clamped_y * screen_height)

    def to_dict(self) -> Dict:
        return {
            "is_calibrated": self._is_calibrated,
            "scale_x": self._scale_x,
            "scale_y": self._scale_y,
            "offset_x": self._offset_x,
            "offset_y": self._offset_y,
            "points": [asdict(p) for p in self.points],
        }

    @classmethod
    def from_dict(cls, data: Dict) -> GazeCalibration:
        points = [
            CalibrationPoint(
                target_x=p["target_x"],
                target_y=p["target_y"],
                gaze_x=p["gaze_x"],
                gaze_y=p["gaze_y"],
            )
            for p in data.get("points", [])
        ]
        calib = cls(points)
        calib._scale_x = data.get("scale_x", 1.0)
        calib._scale_y = data.get("scale_y", 1.0)
        calib._offset_x = data.get("offset_x", 0.0)
        calib._offset_y = data.get("offset_y", 0.0)
        calib._is_calibrated = data.get("is_calibrated", False)
        return calib


# -- the calibration session (M5, G010) ---------------------------------------

GAZE_CALIBRATION_FILE = DATA_DIR / "gaze_calibration.json"

_SETTLE_S = 0.8  # eyes travel to the new dot before anything counts
_COLLECT_S = 1.5  # then this long of samples per dot
_MIN_CONFIDENCE = 0.5
_MIN_SAMPLES = 8
# Measured gaze must spread at least this much between the left and right
# dots -- if it doesn't, the camera didn't really see the eyes move and the
# fit would be noise.
_MIN_GAZE_SPAN = 0.02


def _median(values: List[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


class CalibrationSession:
    """Walks the five CALIBRATION_TARGETS. Pure and clock-injected: the
    caller feeds one gaze sample per camera frame (confidence 0 when no
    face is seen, so a missing face still advances the clock) and acts on
    the returned outcome."""

    def __init__(self, targets=CALIBRATION_TARGETS) -> None:
        self.targets = tuple(targets)
        self.index = 0
        self.points: List[CalibrationPoint] = []
        self.failed: Optional[str] = None  # name of the dot that failed, or "no_eye_movement"
        self._target_started: Optional[float] = None
        self._samples: List[Tuple[float, float]] = []
        self._retried: set = set()

    @property
    def current(self) -> Optional[Tuple[str, float, float]]:
        return self.targets[self.index] if not self.finished else None

    @property
    def finished(self) -> bool:
        return self.failed is not None or self.index >= len(self.targets)

    def add_sample(self, gaze_x: float, gaze_y: float, confidence: float, now: float) -> Optional[str]:
        """Returns "next" (moved to the next dot), "retry" (same dot again),
        "done", "failed", or None while still collecting."""
        if self.finished:
            return None
        if self._target_started is None:
            self._target_started = now
        elapsed = now - self._target_started
        if elapsed < _SETTLE_S:
            return None
        if confidence >= _MIN_CONFIDENCE:
            self._samples.append((gaze_x, gaze_y))
        if elapsed < _SETTLE_S + _COLLECT_S:
            return None
        name, target_x, target_y = self.targets[self.index]
        if len(self._samples) < _MIN_SAMPLES:
            if self.index in self._retried:
                self.failed = name
                return "failed"
            self._retried.add(self.index)
            self._restart(now)
            return "retry"
        self.points.append(CalibrationPoint(
            target_x, target_y, _median([s[0] for s in self._samples]), _median([s[1] for s in self._samples])
        ))
        self.index += 1
        self._restart(now)
        if self.index < len(self.targets):
            return "next"
        xs = [p.gaze_x for p in self.points]
        if max(xs) - min(xs) < _MIN_GAZE_SPAN:
            self.failed = "no_eye_movement"
            return "failed"
        return "done"

    def _restart(self, now: float) -> None:
        self._target_started = now
        self._samples = []

    def result(self) -> Optional[GazeCalibration]:
        if self.failed is not None or self.index < len(self.targets):
            return None
        return GazeCalibration(list(self.points))


def load_calibration(path=GAZE_CALIBRATION_FILE) -> GazeCalibration:
    data = load_json(path, None)
    if isinstance(data, dict):
        try:
            return GazeCalibration.from_dict(data)
        except (KeyError, TypeError, ValueError):
            pass
    return GazeCalibration()


def save_calibration(calibration: GazeCalibration, path=GAZE_CALIBRATION_FILE) -> None:
    save_json_atomic(path, calibration.to_dict())
