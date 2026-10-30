"""Trajectory-based nod detection:

    HeadMotionHistory.samples (a pitch/yaw/roll trajectory over time)
        |
        v
    evaluate_nod() -- hard gates, then a blended confidence score
        |
        v
    detect_nod() -- GestureEvent(source="head", gesture="NOD", ...) or None

A nod is a SHAPE over time (down, turning point, up, return toward
baseline) -- not a single-frame or single-snapshot threshold like
"pitch_velocity > X". head_motion_history.HeadMotionSnapshot only reports
the window's NET motion (oldest sample vs newest), which can't distinguish
a real nod from someone slowly looking down and back up, or from talking
(small mixed pitch/yaw/roll jitter that nets out near zero but never traces
a clean down-turn-up shape). This module reads the window's raw sample
sequence instead (HeadMotionHistory.samples) specifically to find that
shape.

Stateless and pure (evaluate_nod takes a sample sequence, returns a
verdict) -- no cooldown/edge-triggering here. That belongs to whatever
drives this off a live HeadMotionHistory stream later (Day 10 integration,
via gesture_state.GestureStateMachine or an equivalent), same reasoning
gesture_state.py's own docstring gives for staying decoupled from
gestures.py's proven pinch pipeline: a detector's job is "does this
trajectory look like a nod", not "should an action fire right now".

Confidence blending reuses gesture_confidence.weighted_blend() -- the exact
mechanism gesture_confidence.gesture_confidence() itself is built on --
rather than a second, independent scoring formula. It's used with nod-
specific sub-scores (amplitude/duration/symmetry/baseline-return) instead
of gesture_confidence()'s fixed (detection, stability, velocity_stability)
triple: that fixed signature is aimed at hand-gesture-style debounce
(streak frames, 2D velocity) and doesn't have a slot for "did the trajectory
reverse direction", so calling it directly for a nod would mean forcing
nod-shaped evidence through a differently-shaped API. Sharing weighted_blend
(normalize-weights, multiply, sum, clamp) keeps the actual blending logic
single-sourced instead.
"""
from __future__ import annotations

from nikki.core.config import HEAD_NOD_CONFIDENCE_THRESHOLD
from dataclasses import dataclass
from typing import Sequence

from nikki.perception.gesture_confidence import clamp01, weighted_blend
from nikki.perception.gesture_event import GESTURE_NOD, SOURCE_HEAD, GestureEvent
from nikki.perception.gesture_state import CONFIDENCE_CANDIDATE
from nikki.perception.head_motion_history import HeadMotionSample

# A nod must clear this confidence to count as detected -- reusing
# gesture_state's own CONFIDENCE_CANDIDATE tier (0.8, the plan's "candidate"
# confidence band) rather than picking a new, unrelated number, so nod
# detection sits at the same trust level the rest of this architecture
# already treats as "strong candidate."
NOD_CONFIDENCE_THRESHOLD = HEAD_NOD_CONFIDENCE_THRESHOLD  # config, default CONFIDENCE_CANDIDATE (0.8)

# Soft-score blend weights (amplitude, duration, symmetry, baseline_return)
# -- see NodConfig fields below for what each measures. Amplitude weighted
# highest (the most direct "did the head actually move enough" signal),
# baseline-return next (a real nod comes back to neutral), duration and
# symmetry as secondary shape checks.
DEFAULT_WEIGHTS = (0.35, 0.15, 0.2, 0.3)


@dataclass(frozen=True)
class NodConfig:
    """Every threshold nod detection uses. All in degrees / seconds /
    degrees-per-second, matching head_pose.py's units. Defaults are starting
    points (like gesture_confidence.DEFAULT_WEIGHTS), not device-calibrated
    constants -- expect these to need real-world tuning once this is wired
    to a live camera (see module docstring on Day 10 integration)."""

    min_samples: int = 4
    min_duration_s: float = 0.15
    max_duration_s: float = 2.0
    ideal_duration_s: float = 0.5
    # A down-then-up excursion smaller than this is treated as noise/
    # jitter, not a deliberate nod.
    min_excursion_deg: float = 6.0
    ideal_excursion_deg: float = 15.0
    # The head must have moved at least this fast (peak instantaneous
    # degrees/second, anywhere in the window) at some point -- filters out
    # a slow, deliberate "look down at your phone, look back up", which can
    # otherwise satisfy every other gate.
    min_peak_velocity_deg_per_s: float = 20.0
    # Pitch motion must dominate yaw/roll motion by at least this multiple,
    # so a head shake or head-tilt-while-turning isn't misread as a nod.
    purity_margin: float = 1.3
    weights: tuple[float, float, float, float] = DEFAULT_WEIGHTS


DEFAULT_CONFIG = NodConfig()


@dataclass(frozen=True)
class NodEvaluation:
    """The full verdict, including WHY a rejection happened -- useful for
    tuning/debugging and for the "reject" tests this module's trajectory
    logic exists to satisfy (downward-only, too slow, mostly horizontal,
    etc.), not just a bare bool."""

    is_nod: bool
    confidence: float
    reason: str  # "" when is_nod is True; a short machine-readable tag otherwise
    duration: float
    pitch_amplitude: float
    peak_velocity: float


def _peak_velocity(samples: Sequence[HeadMotionSample], axis: str) -> float:
    """Max instantaneous |Δangle/Δt| between any two consecutive samples --
    deliberately NOT oldest-to-newest like HeadMotionSnapshot's velocity
    (that would average away a brief fast dip inside a slow-looking overall
    window). Zero-or-negative Δt pairs (duplicate/out-of-order timestamps)
    are skipped rather than raising, same defensive stance
    head_motion_history.py takes."""
    peak = 0.0
    for prev, curr in zip(samples, samples[1:]):
        dt = curr.timestamp - prev.timestamp
        if dt <= 0:
            continue
        peak = max(peak, abs(getattr(curr, axis) - getattr(prev, axis)) / dt)
    return peak


def evaluate_nod(samples: Sequence[HeadMotionSample], config: NodConfig = DEFAULT_CONFIG) -> NodEvaluation:
    """The pure trajectory analysis at the heart of this module. Hard gates
    run first (each an outright reject, not a low score) -- see the module
    docstring's reasoning on why a nod needs a real down/up shape, not just
    a confidence number that happens to be low."""
    if len(samples) < config.min_samples:
        return NodEvaluation(False, 0.0, "insufficient_samples", 0.0, 0.0, 0.0)

    duration = samples[-1].timestamp - samples[0].timestamp
    if not (config.min_duration_s <= duration <= config.max_duration_s):
        return NodEvaluation(False, 0.0, "duration_out_of_range", duration, 0.0, 0.0)

    pitches = [s.pitch for s in samples]
    yaws = [s.yaw for s in samples]
    rolls = [s.roll for s in samples]
    pitch_amplitude = max(pitches) - min(pitches)
    yaw_amplitude = max(yaws) - min(yaws)
    roll_amplitude = max(rolls) - min(rolls)

    baseline = pitches[0]
    min_idx = min(range(len(pitches)), key=lambda i: pitches[i])
    min_pitch = pitches[min_idx]
    down_excursion = baseline - min_pitch
    up_excursion = max(pitches[min_idx:]) - min_pitch
    final_pitch = pitches[-1]

    peak_velocity = _peak_velocity(samples, "pitch")

    # The turning point (deepest dip) must be strictly interior -- if it's
    # at the very first or last sample, pitch only ever moved one way
    # (monotonic down-only or up-only), not down-then-up.
    if min_idx == 0 or min_idx == len(pitches) - 1:
        return NodEvaluation(False, 0.0, "no_reversal", duration, pitch_amplitude, peak_velocity)

    if down_excursion < config.min_excursion_deg or up_excursion < config.min_excursion_deg:
        return NodEvaluation(False, 0.0, "insufficient_excursion", duration, pitch_amplitude, peak_velocity)

    if peak_velocity < config.min_peak_velocity_deg_per_s:
        return NodEvaluation(False, 0.0, "too_slow", duration, pitch_amplitude, peak_velocity)

    if pitch_amplitude <= config.purity_margin * yaw_amplitude or pitch_amplitude <= config.purity_margin * roll_amplitude:
        return NodEvaluation(False, 0.0, "not_vertical_dominant", duration, pitch_amplitude, peak_velocity)

    avg_excursion = (down_excursion + up_excursion) / 2.0
    amplitude_score = clamp01(
        (avg_excursion - config.min_excursion_deg) / (config.ideal_excursion_deg - config.min_excursion_deg)
    )
    duration_score = clamp01(
        1.0 - abs(duration - config.ideal_duration_s) / (config.max_duration_s - config.min_duration_s)
    )
    symmetry_score = clamp01(min(down_excursion, up_excursion) / max(down_excursion, up_excursion))
    baseline_gap = abs(final_pitch - baseline)
    baseline_return_score = clamp01(1.0 - baseline_gap / down_excursion)

    confidence = weighted_blend(
        (amplitude_score, duration_score, symmetry_score, baseline_return_score), config.weights
    )
    is_nod = confidence >= NOD_CONFIDENCE_THRESHOLD
    reason = "" if is_nod else "low_confidence"
    return NodEvaluation(is_nod, confidence, reason, duration, pitch_amplitude, peak_velocity)


def detect_nod(
    samples: Sequence[HeadMotionSample], config: NodConfig = DEFAULT_CONFIG, timestamp: float | None = None
) -> GestureEvent | None:
    """evaluate_nod(), reduced to this module's public contract: a
    GestureEvent if the trajectory is a nod, None otherwise -- see the
    module docstring's pipeline diagram. `timestamp` defaults to the
    latest sample's own timestamp (when the nod's up-phase completed), not
    time.monotonic() at call time, so a caller re-evaluating the same
    window later gets a stable, reproducible event timestamp."""
    evaluation = evaluate_nod(samples, config)
    if not evaluation.is_nod:
        return None
    return GestureEvent(
        source=SOURCE_HEAD,
        gesture=GESTURE_NOD,
        timestamp=timestamp if timestamp is not None else samples[-1].timestamp,
        confidence=evaluation.confidence,
    )
