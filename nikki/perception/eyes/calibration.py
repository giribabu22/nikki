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
