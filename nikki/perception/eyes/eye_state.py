"""Per-frame eye openness/blink perception (G003). EyeState is a flat,
stateless SNAPSHOT -- "are the eyes open THIS frame" -- not an
edge-triggered blink EVENT the way head_gestures/nod.py's GestureEvent is
for a nod. Deliberate scope limit: distinguishing an intentional blink
gesture from ordinary blinking (people blink every few seconds
unconsciously) needs a temporal debounce layer this module doesn't build
yet -- that's later, more advanced eye-interaction work (see
docs/hci/backlog.md Phase 15, T092 "blink detection"/T093 "double
blink"). `blink` here just means "both eyes read as closed this exact
frame" -- perception only, no state, no cooldown, same "perception only"
scope G003's own brief specifies.

Reads the SAME refine_landmarks=True FaceMesh landmark list gestures.py's
_run already computes (see eyes/__init__.py) -- pure, no camera/FaceMesh
session of its own, same contract head_pose.extract_head_pose() has.

Eye openness is estimated via EAR (eye aspect ratio): vertical
eye-opening distance over horizontal eye-corner distance, scale-free
(works regardless of face distance from the camera) -- the same
normalize-by-a-rigid-reference-distance idea gestures.py's hand_scale
uses for pinch detection, applied to an eye's own geometry instead of a
hand's.
"""
from __future__ import annotations

from nikki.core.config import EYE_OPEN_THRESHOLD
import math
from dataclasses import dataclass
from typing import Sequence

from nikki.perception.eyes.eye_landmarks import LEFT_EYE_EAR_POINTS, RIGHT_EYE_EAR_POINTS

# Typical open-eye EAR sits ~0.25-0.35, closed drops toward ~0.1-0.15 --
# a starting point (see head_gestures modules' own "defaults are starting
# points, not device-calibrated constants" stance), not derived from any
# specific user's face geometry yet; expect real-world tuning once this is
# wired to a live camera.
EAR_OPEN_THRESHOLD = EYE_OPEN_THRESHOLD  # config, default 0.2
# How far from the threshold EAR must sit to count as fully confident
# (clamped) -- EAR values within this margin of the threshold are
# ambiguous (an eye mid-blink, or borderline-narrow eyes), scored lower.
EAR_CONFIDENCE_MARGIN = 0.08


def _dist(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def eye_aspect_ratio(landmarks: Sequence, points: tuple[int, int, int, int, int, int]) -> float:
    """Standard EAR: (||p2-p6|| + ||p3-p5||) / (2 * ||p1-p4||), where
    `points` is (outer corner, upper-outer, upper-inner, inner corner,
    lower-inner, lower-outer) -- see eye_landmarks.py's *_EYE_EAR_POINTS.
    Pure, testable without a camera."""
    outer, upper_outer, upper_inner, inner, lower_inner, lower_outer = (landmarks[i] for i in points)
    horizontal = _dist(outer, inner)
    if horizontal <= 0:
        return 0.0
    vertical = _dist(upper_outer, lower_outer) + _dist(upper_inner, lower_inner)
    return vertical / (2.0 * horizontal)


def _openness_confidence(
    ear: float, threshold: float = EAR_OPEN_THRESHOLD, margin: float = EAR_CONFIDENCE_MARGIN
) -> float:
    """0-1: how far EAR sits from the open/closed threshold, relative to
    `margin` -- an EAR right at the threshold is maximally ambiguous
    (0.0), one `margin` or further away is fully confident (1.0)."""
    if margin <= 0:
        return 1.0
    return _clamp01(abs(ear - threshold) / margin)


@dataclass(frozen=True)
class EyeState:
    left_open: bool
    right_open: bool
    blink: bool
    confidence: float
    timestamp: float


def compute_eye_state(landmarks: Sequence, timestamp: float, threshold: float = EAR_OPEN_THRESHOLD) -> EyeState:
    """landmarks: the full refine_landmarks=True FaceMesh landmark list
    (caller's job to have refine_landmarks enabled and pass the right
    list -- same contract head_pose.extract_head_pose() has)."""
    left_ear = eye_aspect_ratio(landmarks, LEFT_EYE_EAR_POINTS)
    right_ear = eye_aspect_ratio(landmarks, RIGHT_EYE_EAR_POINTS)
    left_open = left_ear > threshold
    right_open = right_ear > threshold
    confidence = (_openness_confidence(left_ear, threshold) + _openness_confidence(right_ear, threshold)) / 2.0
    return EyeState(
        left_open=left_open,
        right_open=right_open,
        blink=not left_open and not right_open,
        confidence=confidence,
        timestamp=timestamp,
    )
