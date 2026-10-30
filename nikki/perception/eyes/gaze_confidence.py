"""Gaze confidence scoring (G007).

Combines:
1. Iris detection quality (iris_features.confidence).
2. Eye openness / EAR confidence (eye_state.confidence).
3. Left-vs-right iris position agreement (parallax consistency).
4. Velocity stability (rapid wild jumps degrade confidence).
"""
from __future__ import annotations

import math

from nikki.perception.eyes.eye_state import EyeState
from nikki.perception.eyes.iris_features import IrisFeatures

_MAX_NORMAL_VELOCITY = 2.0  # Normalized screen units per second
_MAX_ACCEPTABLE_DISPARITY = 0.25  # Left vs right iris delta


def compute_gaze_confidence(
    iris: IrisFeatures,
    eyes: EyeState,
    velocity: float = 0.0,
) -> float:
    """Computes a unified confidence score [0.0, 1.0] for the gaze measurement."""
    # If both eyes are closed / blink, confidence is 0.0
    if eyes.blink or (not eyes.left_open and not eyes.right_open):
        return 0.0

    # 1. Eye openness factor [0.0 - 1.0]
    open_count = (1.0 if eyes.left_open else 0.0) + (1.0 if eyes.right_open else 0.0)
    openness_factor = (open_count / 2.0) * eyes.confidence

    # 2. Iris detection factor [0.0 - 1.0]
    iris_factor = iris.confidence

    # 3. Binocular agreement factor [0.0 - 1.0]
    if eyes.left_open and eyes.right_open:
        dx = abs(iris.left_x - iris.right_x)
        dy = abs(iris.left_y - iris.right_y)
        disparity = math.hypot(dx, dy)
        if disparity <= _MAX_ACCEPTABLE_DISPARITY:
            agreement_factor = 1.0 - (disparity / _MAX_ACCEPTABLE_DISPARITY) * 0.6
        else:
            agreement_factor = max(0.0, 0.4 - (disparity - _MAX_ACCEPTABLE_DISPARITY))
    else:
        # Monocular tracking has slight penalty
        agreement_factor = 0.65

    # 4. Velocity stability factor [0.0 - 1.0]
    if velocity <= _MAX_NORMAL_VELOCITY:
        stability_factor = 1.0
    else:
        excess = velocity - _MAX_NORMAL_VELOCITY
        stability_factor = max(0.1, 1.0 - (excess / 3.0))

    # Multiplicative penalty for binocular discordance: if both eyes disagree, overall confidence caps
    base_score = (
        openness_factor * 0.40
        + iris_factor * 0.30
        + agreement_factor * 0.20
        + stability_factor * 0.10
    )
    score = base_score * (0.4 + 0.6 * agreement_factor)
    return max(0.0, min(1.0, score))
