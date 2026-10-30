"""Trajectory-based shake detection:

    HeadMotionHistory.samples (a yaw/pitch/roll trajectory over time)
        |
        v
    evaluate_shake() -- hard gates, then a blended confidence score
        |
        v
    detect_shake() -- GestureEvent(source="head", gesture="SHAKE", ...) or None

A shake is an OSCILLATION over time (turn one way, reverse, turn the other
way, reverse again toward settle) -- unlike nod.py's single down-turn-up
shape, a shake needs at least two direction reversals (e.g. LEFT, then
RIGHT, then LEFT/settle) or a slow "look left, look right" head turn would
satisfy the same single-reversal gate a nod uses and get misread as a
shake. See nod.py's module docstring for why this reads
HeadMotionHistory.samples directly (the raw trajectory) rather than a
HeadMotionSnapshot (which only reports the window's net motion).

Stateless and pure, same contract as nod.py: evaluate_shake() takes a
sample sequence and returns a verdict, no cooldown/edge-triggering here --
that belongs to the Day 10 integration layer that drives this off a live
HeadMotionHistory stream.

Confidence blending reuses gesture_confidence.weighted_blend(), the same
mechanism nod.py's confidence scoring is built on, with shake-specific
sub-scores (amplitude/duration/oscillation/baseline-return) instead of
nod's (amplitude/duration/symmetry/baseline-return) -- oscillation replaces
symmetry here since a shake's defining shape is "did it reverse enough
times", not "were the two excursions the same size".
"""
from __future__ import annotations

from nikki.core.config import HEAD_SHAKE_CONFIDENCE_THRESHOLD
from dataclasses import dataclass
from statistics import mean
from typing import Sequence

from nikki.perception.gesture_confidence import clamp01, weighted_blend
from nikki.perception.gesture_event import GESTURE_SHAKE, SOURCE_HEAD, GestureEvent
from nikki.perception.gesture_state import CONFIDENCE_CANDIDATE
from nikki.perception.head_motion_history import HeadMotionSample

# A shake must clear this confidence to count as detected -- same tier
# nod.py uses (CONFIDENCE_CANDIDATE), so both head gestures sit at the same
# trust level within this architecture.
SHAKE_CONFIDENCE_THRESHOLD = HEAD_SHAKE_CONFIDENCE_THRESHOLD  # config, default CONFIDENCE_CANDIDATE (0.8)

# Soft-score blend weights (amplitude, duration, oscillation, baseline_return)
# -- see ShakeConfig fields below for what each measures. Amplitude weighted
# highest (the most direct "did the head actually move enough" signal),
# baseline-return next (a real shake settles back toward neutral), duration
# and oscillation as secondary shape checks.
DEFAULT_WEIGHTS = (0.35, 0.15, 0.2, 0.3)


@dataclass(frozen=True)
class ShakeConfig:
    """Every threshold shake detection uses. All in degrees / seconds /
    degrees-per-second, matching head_pose.py's units. Defaults are
    starting points, not device-calibrated constants -- expect these to
    need real-world tuning once this is wired to a live camera (see
    module docstring on Day 10 integration)."""

    min_samples: int = 4
    min_duration_s: float = 0.15
    max_duration_s: float = 2.5
    ideal_duration_s: float = 0.7
    # A single leg (start-to-turn, or turn-to-turn) smaller than this is
    # treated as noise/jitter, not a deliberate directional swing.
    min_excursion_deg: float = 6.0
    ideal_excursion_deg: float = 15.0
    # The head must have moved at least this fast (peak instantaneous
    # degrees/second, anywhere in the window) at some point -- filters out
    # a slow, deliberate "look left, look right", which can otherwise
    # satisfy every other gate.
    min_peak_velocity_deg_per_s: float = 20.0
    # Yaw motion must dominate pitch/roll motion by at least this multiple,
    # so a nod or a head-tilt-while-turning isn't misread as a shake.
    purity_margin: float = 1.3
    # Interior direction reversals required (LEFT, RIGHT, LEFT/settle is 2
    # reversals) -- a single turn-and-return (1 reversal) is a nod-shaped
    # trajectory rotated 90 degrees, not a shake.
    min_direction_changes: int = 2
    ideal_direction_changes: int = 2
    weights: tuple[float, float, float, float] = DEFAULT_WEIGHTS


DEFAULT_CONFIG = ShakeConfig()


@dataclass(frozen=True)
class ShakeEvaluation:
    """The full verdict, including WHY a rejection happened -- same
    reasoning as nod.py's NodEvaluation."""

    is_shake: bool
    confidence: float
    reason: str  # "" when is_shake is True; a short machine-readable tag otherwise
    duration: float
    yaw_amplitude: float
    peak_velocity: float
    direction_changes: int


def _peak_velocity(samples: Sequence[HeadMotionSample], axis: str) -> float:
    """Max instantaneous |Δangle/Δt| between any two consecutive samples --
    same reasoning as nod.py's _peak_velocity: a brief fast swing inside an
    overall slow-looking window shouldn't be averaged away."""
    peak = 0.0
    for prev, curr in zip(samples, samples[1:]):
        dt = curr.timestamp - prev.timestamp
        if dt <= 0:
            continue
        peak = max(peak, abs(getattr(curr, axis) - getattr(prev, axis)) / dt)
    return peak


def _zigzag_extrema(values: Sequence[float], min_swing: float) -> list[float]:
    """Collapse a trajectory into its alternating turning points (a
    standard zigzag filter): consecutive samples moving in the same
    direction are collapsed into a running extremum, and a new turning
    point is only confirmed once the swing away from the last confirmed
    extremum reaches min_swing. This is what lets a jittery near-flat
    trajectory report zero/one turning points (no real oscillation) while
    a genuine LEFT-RIGHT-LEFT shake reports its three (start, left peak,
    right peak, settle)."""
    if not values:
        return []
    extrema = [values[0]]
    direction = 0  # -1, 0, +1: which way the current leg is moving
    for value in values[1:]:
        diff = value - extrema[-1]
        if direction == 0:
            if abs(diff) >= min_swing:
                direction = 1 if diff > 0 else -1
                extrema.append(value)
        elif (direction > 0 and diff > 0) or (direction < 0 and diff < 0):
            # still extending the current leg -- update its endpoint
            extrema[-1] = value
        elif abs(diff) >= min_swing:
            # reversed far enough to confirm a new turning point
            direction = 1 if diff > 0 else -1
            extrema.append(value)
    return extrema


def evaluate_shake(samples: Sequence[HeadMotionSample], config: ShakeConfig = DEFAULT_CONFIG) -> ShakeEvaluation:
    """The pure trajectory analysis at the heart of this module. Hard gates
    run first (each an outright reject, not a low score) -- see the module
    docstring's reasoning on why a shake needs a real multi-reversal shape,
    not just a confidence number that happens to be low."""
    if len(samples) < config.min_samples:
        return ShakeEvaluation(False, 0.0, "insufficient_samples", 0.0, 0.0, 0.0, 0)

    duration = samples[-1].timestamp - samples[0].timestamp
    if not (config.min_duration_s <= duration <= config.max_duration_s):
        return ShakeEvaluation(False, 0.0, "duration_out_of_range", duration, 0.0, 0.0, 0)

    yaws = [s.yaw for s in samples]
    pitches = [s.pitch for s in samples]
    rolls = [s.roll for s in samples]
    yaw_amplitude = max(yaws) - min(yaws)
    pitch_amplitude = max(pitches) - min(pitches)
    roll_amplitude = max(rolls) - min(rolls)

    peak_velocity = _peak_velocity(samples, "yaw")

    if peak_velocity < config.min_peak_velocity_deg_per_s:
        return ShakeEvaluation(False, 0.0, "too_slow", duration, yaw_amplitude, peak_velocity, 0)

    if yaw_amplitude <= config.purity_margin * pitch_amplitude or yaw_amplitude <= config.purity_margin * roll_amplitude:
        return ShakeEvaluation(False, 0.0, "not_horizontal_dominant", duration, yaw_amplitude, peak_velocity, 0)

    extrema = _zigzag_extrema(yaws, config.min_excursion_deg)
    if len(extrema) < 2:
        return ShakeEvaluation(False, 0.0, "insufficient_excursion", duration, yaw_amplitude, peak_velocity, 0)

    direction_changes = len(extrema) - 2
    if direction_changes < config.min_direction_changes:
        return ShakeEvaluation(
            False, 0.0, "insufficient_reversals", duration, yaw_amplitude, peak_velocity, max(direction_changes, 0)
        )

    leg_amplitudes = [abs(b - a) for a, b in zip(extrema, extrema[1:])]
    avg_leg_amplitude = mean(leg_amplitudes)
    final_yaw = yaws[-1]
    baseline = yaws[0]

    amplitude_score = clamp01(
        (avg_leg_amplitude - config.min_excursion_deg) / (config.ideal_excursion_deg - config.min_excursion_deg)
    )
    duration_score = clamp01(
        1.0 - abs(duration - config.ideal_duration_s) / (config.max_duration_s - config.min_duration_s)
    )
    oscillation_score = clamp01(direction_changes / config.ideal_direction_changes)
    baseline_gap = abs(final_yaw - baseline)
    baseline_return_score = clamp01(1.0 - baseline_gap / avg_leg_amplitude)

    confidence = weighted_blend(
        (amplitude_score, duration_score, oscillation_score, baseline_return_score), config.weights
    )
    is_shake = confidence >= SHAKE_CONFIDENCE_THRESHOLD
    reason = "" if is_shake else "low_confidence"
    return ShakeEvaluation(is_shake, confidence, reason, duration, yaw_amplitude, peak_velocity, direction_changes)


def detect_shake(
    samples: Sequence[HeadMotionSample], config: ShakeConfig = DEFAULT_CONFIG, timestamp: float | None = None
) -> GestureEvent | None:
    """evaluate_shake(), reduced to this module's public contract: a
    GestureEvent if the trajectory is a shake, None otherwise -- see the
    module docstring's pipeline diagram. `timestamp` defaults to the
    latest sample's own timestamp, same reasoning as detect_nod()."""
    evaluation = evaluate_shake(samples, config)
    if not evaluation.is_shake:
        return None
    return GestureEvent(
        source=SOURCE_HEAD,
        gesture=GESTURE_SHAKE,
        timestamp=timestamp if timestamp is not None else samples[-1].timestamp,
        confidence=evaluation.confidence,
    )
