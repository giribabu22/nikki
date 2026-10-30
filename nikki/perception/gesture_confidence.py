"""Unified 0-1 gesture confidence score, blending three signals that today
are each handled ad hoc, per gesture type, in gestures.py:

  - detection: the underlying model/geometry's own confidence that a
    gesture is happening at all (e.g. MediaPipe's handedness score, or a
    pinch-distance-derived score).
  - stability: how long the same recognized gesture has been held,
    relative to how long it needs to be held to be trustworthy -- the same
    idea as _DEBOUNCE_FRAMES/_GESTURE_REACTION_FRAMES in gestures.py, but
    expressed as a continuous 0-1 contribution instead of a hard streak
    threshold.
  - velocity_stability: how still the tracked point is -- a fast-moving
    fingertip/landmark is more likely mid-transition (about to become a
    different gesture, or noise) than a genuinely held pose.

docs/gesture-system-audit.md section 8 flagged the lack of a shared score
like this as the one real, non-duplicative gap in the existing confidence
handling: each gesture in gestures.py has its own hand-tuned ratio/frame-
count pair rather than one blended metric. This module is that shared
metric, built standalone (see gesture_state.py's docstring for the same
reasoning) rather than retrofitted into gestures.py's already-hardened
pinch pipeline -- it's meant for gesture sources that don't have their own
proven debounce yet (a future head-nod/gaze layer, or a later hand-gesture
rewrite), not a replacement for _pinch_active's Schmitt trigger today.
"""
from __future__ import annotations

import math

# Default blend weights -- detection weighted highest since it's the most
# direct signal, stability next (a debounce proxy), velocity least (a
# secondary tie-breaker for "is this pose settled or transitional").
# Callers can override per gesture type via gesture_confidence()'s weights
# argument; these are a starting point, not a tuned constant like
# gestures.py's pinch ratios.
DEFAULT_WEIGHTS = (0.5, 0.3, 0.2)  # (detection, stability, velocity_stability)


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


# Backward-compatible private alias -- this module's own callers below
# already used the underscore name before it was made public for reuse by
# other confidence-scoring modules (see weighted_blend()).
_clamp01 = clamp01


def weighted_blend(scores: tuple[float, ...], weights: tuple[float, ...]) -> float:
    """Normalize-and-blend N already-0-1 sub-scores into one 0-1 confidence
    number: each score times its weight, divided by the sum of weights (so
    callers don't have to pre-normalize), clamped defensively. This is the
    actual blending mechanism gesture_confidence() below uses for its three
    fixed signals -- pulled out so OTHER confidence scorers with a different
    number/kind of sub-scores (e.g. head_gestures/nod.py's amplitude/
    duration/symmetry/baseline-return scores) reuse the same mechanism
    instead of each hand-rolling their own weighted-average-then-clamp
    logic."""
    total_weight = sum(weights)
    if total_weight <= 0:
        return 0.0
    return clamp01(sum(s * w for s, w in zip(scores, weights)) / total_weight)


def stability_score(streak_frames: int, target_frames: int) -> float:
    """0-1: how far a held streak is toward its debounce target. 0 streak ->
    0.0, streak >= target -> 1.0 (fully stable), linear in between. Pure so
    it's testable without a camera, same reasoning as gestures.py's pure
    helpers (_pinch_active, _smooth_delta, etc.)."""
    if target_frames <= 0:
        return 1.0
    return _clamp01(streak_frames / target_frames)


def velocity_stability_score(velocity: tuple[float, float], max_velocity: float) -> float:
    """0-1: inverse of how fast the tracked point is moving, relative to
    max_velocity (the speed at/beyond which motion is considered too fast to
    trust as a held, deliberate pose). Zero velocity -> 1.0 (fully still),
    at/beyond max_velocity -> 0.0."""
    if max_velocity <= 0:
        return 1.0
    magnitude = math.hypot(velocity[0], velocity[1])
    return _clamp01(1.0 - magnitude / max_velocity)


def gesture_confidence(
    detection: float,
    streak_frames: int,
    target_frames: int,
    velocity: tuple[float, float],
    max_velocity: float,
    weights: tuple[float, float, float] = DEFAULT_WEIGHTS,
) -> float:
    """Blend detection/stability/velocity-stability into one 0-1 confidence
    score, meant to feed a GestureStateMachine.step() confidence argument
    (see gesture_state.py) or any other consumer that wants a single number
    rather than three separate signals. `detection` is clamped to [0, 1]
    defensively (an upstream score like MediaPipe's is already 0-1, but
    isn't guaranteed to be for every future source). Weights are normalized
    internally so callers don't have to ensure they already sum to 1."""
    stability = stability_score(streak_frames, target_frames)
    velocity_stability = velocity_stability_score(velocity, max_velocity)
    detection = clamp01(detection)
    return weighted_blend((detection, stability, velocity_stability), weights)
