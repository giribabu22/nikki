"""Per-frame iris position, normalized relative to each eye's OWN
bounding box (G004) -- pure, reads the same refine_landmarks=True
FaceMesh landmark list eye_state.py/head_pose.py do (see eyes/__init__.py).
Feeds gaze_estimator.py (G005); this module stops at "where is the iris
within the eye", not yet a combined gaze direction or screen coordinate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from nikki.perception.eyes.eye_landmarks import (
    LEFT_EYE_EAR_POINTS,
    LEFT_IRIS_CENTER,
    RIGHT_EYE_EAR_POINTS,
    RIGHT_IRIS_CENTER,
)
from nikki.perception.eyes.eye_state import EAR_OPEN_THRESHOLD, eye_aspect_ratio

# How far above EAR_OPEN_THRESHOLD an eye needs to be for its iris reading
# to count as fully confident -- narrower than "fully open", so a normally
# relaxed (not wide-open) eye still scores near 1.0; an eye closing toward
# EAR_OPEN_THRESHOLD (where eye_state.py's own openness classification
# itself becomes ambiguous) ramps iris confidence down toward 0 over the
# same range, instead of staying falsely confident until the instant
# eye_state.py calls the eye "closed".
_IRIS_CONFIDENCE_RAMP = 0.08


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _eye_bounds(landmarks: Sequence, points: tuple[int, ...]) -> tuple[float, float, float, float]:
    """(min_x, min_y, max_x, max_y) of the given eye-contour landmark set
    -- the eye's own bounding box, used to normalize iris position
    scale-free (regardless of face distance from the camera), same
    reasoning gestures.py's hand_scale and eye_state.py's EAR ratio both
    use."""
    xs = [landmarks[i].x for i in points]
    ys = [landmarks[i].y for i in points]
    return min(xs), min(ys), max(xs), max(ys)


def normalized_iris_position(landmarks: Sequence, iris_center_index: int, eye_points: tuple[int, ...]) -> tuple[float, float]:
    """0-1 iris center position within its own eye's bounding box -- 0.5,
    0.5 is dead-center (looking straight ahead through that eye). Clamped:
    eyelid/eyebrow motion can occasionally put the iris landmark itself
    fractionally outside the 6-point EAR bounding box. Pure, testable
    without a camera."""
    min_x, min_y, max_x, max_y = _eye_bounds(landmarks, eye_points)
    width = max(max_x - min_x, 1e-4)
    height = max(max_y - min_y, 1e-4)
    iris = landmarks[iris_center_index]
    x = _clamp01((iris.x - min_x) / width)
    y = _clamp01((iris.y - min_y) / height)
    return x, y


def _iris_confidence(landmarks: Sequence, eye_points: tuple[int, ...]) -> float:
    """0-1: an eye more closed than EAR_OPEN_THRESHOLD + the ramp margin
    has an unreliable iris reading (eyelids occluding the iris) -- see
    module docstring on _IRIS_CONFIDENCE_RAMP."""
    ear = eye_aspect_ratio(landmarks, eye_points)
    return _clamp01((ear - EAR_OPEN_THRESHOLD) / _IRIS_CONFIDENCE_RAMP)


@dataclass(frozen=True)
class IrisFeatures:
    left_x: float
    left_y: float
    right_x: float
    right_y: float
    confidence: float


def compute_iris_features(landmarks: Sequence) -> IrisFeatures:
    """landmarks: the full refine_landmarks=True FaceMesh landmark list
    (caller's job to have refine_landmarks enabled -- see
    docs/hci/facemesh-audit.md G002)."""
    left_x, left_y = normalized_iris_position(landmarks, LEFT_IRIS_CENTER, LEFT_EYE_EAR_POINTS)
    right_x, right_y = normalized_iris_position(landmarks, RIGHT_IRIS_CENTER, RIGHT_EYE_EAR_POINTS)
    confidence = (
        _iris_confidence(landmarks, LEFT_EYE_EAR_POINTS) + _iris_confidence(landmarks, RIGHT_EYE_EAR_POINTS)
    ) / 2.0
    return IrisFeatures(left_x=left_x, left_y=left_y, right_x=right_x, right_y=right_y, confidence=confidence)
