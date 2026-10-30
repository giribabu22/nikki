"""Combines left/right IrisFeatures + EyeState into a single GazeEstimate
(G005) -- still normalized EYE-relative coordinates (0.0-1.0), NOT screen
coordinates yet (that's G009's job, gaze-to-screen calibration). Pure,
takes already-computed IrisFeatures/EyeState as input rather than raw
landmarks, so it doesn't need to know any eye/iris landmark indices
itself -- those stay single-sourced in eye_landmarks.py.
"""
from __future__ import annotations

from dataclasses import dataclass

from nikki.perception.eyes.eye_state import EyeState
from nikki.perception.eyes.iris_features import IrisFeatures

# Raw iris-within-eye-bbox ratios only span a narrow band around 0.5 over
# a person's practical gaze range (looking at a monitor's extreme corners
# rarely swings the iris anywhere near the eye's own literal bounding-box
# edges) -- GAZE_GAIN re-centers and expands that narrow raw band toward
# the full 0-1 output range. A tuning starting point (see head_gestures
# modules' own "defaults are starting points" stance), not a calibrated
# constant -- G009's screen calibration is the real per-user fix; this
# just keeps the normalized estimate usable before calibration exists.
GAZE_GAIN = 2.5


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _expand(value: float, gain: float) -> float:
    """Re-center `value` around 0.5 and scale the deviation by `gain`,
    clamped back to 0-1 -- see GAZE_GAIN's docstring. Pure."""
    return _clamp01(0.5 + (value - 0.5) * gain)


@dataclass(frozen=True)
class GazeEstimate:
    x: float
    y: float
    confidence: float
    timestamp: float


def estimate_gaze(iris: IrisFeatures, eyes: EyeState, timestamp: float, gain: float = GAZE_GAIN) -> GazeEstimate:
    """Averages both eyes' normalized iris position, weighted toward
    whichever eye eye_state.py reports as actually open -- a closed eye's
    iris reading is noise (eyelid occlusion), not signal, so it shouldn't
    pull the combined estimate. If BOTH eyes are closed (a blink), falls
    back to the unweighted average so x/y stay well-defined, but
    confidence drops to 0 so callers know not to trust that frame's
    position -- a blink should never be silently misread as a gaze
    target change."""
    left_weight = 1.0 if eyes.left_open else 0.0
    right_weight = 1.0 if eyes.right_open else 0.0
    total_weight = left_weight + right_weight

    if total_weight > 0:
        raw_x = (iris.left_x * left_weight + iris.right_x * right_weight) / total_weight
        raw_y = (iris.left_y * left_weight + iris.right_y * right_weight) / total_weight
    else:
        raw_x = (iris.left_x + iris.right_x) / 2.0
        raw_y = (iris.left_y + iris.right_y) / 2.0

    openness_factor = total_weight / 2.0  # 0.0 both closed, 0.5 one eye, 1.0 both open
    confidence = _clamp01(iris.confidence * openness_factor)

    return GazeEstimate(x=_expand(raw_x, gain), y=_expand(raw_y, gain), confidence=confidence, timestamp=timestamp)
