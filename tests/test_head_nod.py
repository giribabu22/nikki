import math

import pytest

from nikki.perception.gesture_event import GESTURE_NOD, SOURCE_HEAD
from nikki.perception.head_gestures.nod import (
    NOD_CONFIDENCE_THRESHOLD,
    NodConfig,
    detect_nod,
    evaluate_nod,
)
from nikki.perception.head_motion_history import HeadMotionSample


def _nod_samples(amplitude=18.0, duration=0.5, n=12, baseline=0.0, yaw_amplitude=0.0, roll_amplitude=0.0, start_t=0.0):
    """A clean down-then-up pitch trajectory (a sine dip, 0 at both ends,
    -amplitude at the midpoint) -- the canonical shape evaluate_nod's
    reversal/excursion/baseline-return gates are built to accept. yaw/roll
    are held flat by default (pitch-dominant, as a real nod should be);
    yaw_amplitude/roll_amplitude let a test inject contaminating horizontal
    motion."""
    timestamps = [start_t + i * (duration / (n - 1)) for i in range(n)]
    samples = []
    for i, t in enumerate(timestamps):
        frac = i / (n - 1)
        pitch = baseline - amplitude * math.sin(math.pi * frac)
        yaw = yaw_amplitude * math.sin(math.pi * frac)
        roll = roll_amplitude * math.sin(math.pi * frac)
        samples.append(HeadMotionSample(yaw=yaw, pitch=pitch, roll=roll, timestamp=t))
    return samples


def _monotonic_samples(direction: str, amplitude=15.0, duration=0.5, n=8):
    timestamps = [i * (duration / (n - 1)) for i in range(n)]
    sign = -1.0 if direction == "down" else 1.0
    return [
        HeadMotionSample(yaw=0.0, pitch=sign * amplitude * (i / (n - 1)), roll=0.0, timestamp=t)
        for i, t in enumerate(timestamps)
    ]


def _stationary_samples(n=8, duration=0.5, jitter=0.0):
    timestamps = [i * (duration / (n - 1)) for i in range(n)]
    # deterministic small alternating jitter instead of random, so the test is reproducible
    return [
        HeadMotionSample(yaw=0.0, pitch=jitter if i % 2 == 0 else -jitter, roll=0.0, timestamp=t)
        for i, t in enumerate(timestamps)
    ]


# -- accept cases -----------------------------------------------------------


def test_clean_nod_is_detected():
    samples = _nod_samples(amplitude=18.0, duration=0.5)
    result = evaluate_nod(samples)
    assert result.is_nod is True
    assert result.confidence >= NOD_CONFIDENCE_THRESHOLD
    assert result.reason == ""


def test_small_nod_is_detected():
    samples = _nod_samples(amplitude=11.0, duration=0.5)
    result = evaluate_nod(samples)
    assert result.is_nod is True


def test_large_nod_is_detected():
    samples = _nod_samples(amplitude=30.0, duration=0.6)
    result = evaluate_nod(samples)
    assert result.is_nod is True


def test_slow_nod_within_bounds_is_still_detected():
    samples = _nod_samples(amplitude=18.0, duration=1.5, n=20)
    result = evaluate_nod(samples)
    assert result.is_nod is True


def test_fast_nod_is_detected():
    samples = _nod_samples(amplitude=15.0, duration=0.2, n=8)
    result = evaluate_nod(samples)
    assert result.is_nod is True


def test_detect_nod_returns_a_gesture_event_with_expected_fields():
    samples = _nod_samples(amplitude=18.0, duration=0.5)
    event = detect_nod(samples)
    assert event is not None
    assert event.source == SOURCE_HEAD
    assert event.gesture == GESTURE_NOD
    assert event.confidence >= NOD_CONFIDENCE_THRESHOLD
    assert event.timestamp == samples[-1].timestamp


# -- reject cases -------------------------------------------------------


def test_partial_nod_that_does_not_return_to_baseline_is_rejected_or_low_confidence():
    # Down excursion of 18 but only recovers to half-way back -- a real
    # nod returns to neutral; a partial one shouldn't cleanly pass.
    samples = _nod_samples(amplitude=18.0, duration=0.5, n=12)
    # overwrite the tail so it stalls at -9 instead of returning to baseline
    stalled = list(samples[:-3]) + [
        HeadMotionSample(yaw=0.0, pitch=-9.0, roll=0.0, timestamp=samples[-3].timestamp),
        HeadMotionSample(yaw=0.0, pitch=-9.0, roll=0.0, timestamp=samples[-2].timestamp),
        HeadMotionSample(yaw=0.0, pitch=-9.0, roll=0.0, timestamp=samples[-1].timestamp),
    ]
    result = evaluate_nod(stalled)
    assert result.is_nod is False
    assert result.confidence < NOD_CONFIDENCE_THRESHOLD
    assert result.confidence > 0.0  # graceful degradation, not a hard gate rejection


def test_downward_only_movement_is_rejected():
    samples = _monotonic_samples("down")
    result = evaluate_nod(samples)
    assert result.is_nod is False
    assert result.reason == "no_reversal"


def test_upward_only_movement_is_rejected():
    samples = _monotonic_samples("up")
    result = evaluate_nod(samples)
    assert result.is_nod is False
    assert result.reason == "no_reversal"


def test_slow_look_down_and_up_is_rejected_as_too_slow():
    # Same overall shape as a nod, but stretched out slowly -- must fail
    # the peak-velocity gate even though duration is still within bounds.
    samples = _nod_samples(amplitude=10.0, duration=1.8, n=24)
    result = evaluate_nod(samples)
    assert result.is_nod is False
    assert result.reason == "too_slow"


def test_horizontal_movement_is_rejected_even_with_pitch_shape():
    samples = _nod_samples(amplitude=12.0, duration=0.5, yaw_amplitude=20.0)
    result = evaluate_nod(samples)
    assert result.is_nod is False
    assert result.reason == "not_vertical_dominant"


def test_noisy_pitch_is_rejected():
    samples = _stationary_samples(jitter=1.5)
    result = evaluate_nod(samples)
    assert result.is_nod is False
    assert result.reason == "insufficient_excursion"


def test_stationary_head_is_rejected():
    # A perfectly flat trajectory has no interior turning point at all
    # (every sample ties for the minimum), so this hits the reversal gate
    # rather than the excursion gate -- either way, it must be rejected.
    samples = _stationary_samples(jitter=0.0)
    result = evaluate_nod(samples)
    assert result.is_nod is False
    assert result.reason in ("no_reversal", "insufficient_excursion")


def test_insufficient_history_is_rejected():
    samples = _nod_samples(amplitude=18.0, duration=0.3, n=3)
    result = evaluate_nod(samples, NodConfig(min_samples=4))
    assert result.is_nod is False
    assert result.reason == "insufficient_samples"


def test_too_long_duration_is_rejected():
    samples = _nod_samples(amplitude=18.0, duration=3.0, n=30)
    result = evaluate_nod(samples)
    assert result.is_nod is False
    assert result.reason == "duration_out_of_range"


def test_detect_nod_returns_none_for_a_rejected_trajectory():
    samples = _stationary_samples()
    assert detect_nod(samples) is None


# -- repeated / duplicate handling -------------------------------------
#
# detect_nod/evaluate_nod are pure and stateless (see module docstring) --
# NOT firing a duplicate event for the SAME sustained nod, and correctly
# firing again for a genuinely SECOND nod, is a cooldown/edge-triggering
# concern for whatever drives this off a live stream later (Day 10), not
# something this module tracks itself. These tests pin the boundary: this
# layer is deterministic per-window, nothing more.


def test_same_window_evaluated_twice_gives_identical_results():
    samples = _nod_samples(amplitude=18.0, duration=0.5)
    first = evaluate_nod(samples)
    second = evaluate_nod(samples)
    assert first == second


def test_two_separate_nod_windows_each_detected_independently():
    first_nod = _nod_samples(amplitude=18.0, duration=0.5, start_t=0.0)
    second_nod = _nod_samples(amplitude=18.0, duration=0.5, start_t=2.0)
    assert detect_nod(first_nod) is not None
    assert detect_nod(second_nod) is not None


# -- irregular timestamps -------------------------------------------------


def test_irregular_timestamps_are_still_detected_correctly():
    base = _nod_samples(amplitude=18.0, duration=0.5, n=12)
    # re-time the same pitch shape with uneven spacing (dense near the
    # turning point, sparse at the edges) instead of the uniform grid
    # _nod_samples produces by default.
    uneven_fracs = [0.0, 0.02, 0.05, 0.35, 0.45, 0.5, 0.55, 0.65, 0.95, 0.98, 0.99, 1.0]
    resampled = [
        HeadMotionSample(yaw=s.yaw, pitch=s.pitch, roll=s.roll, timestamp=frac * 0.5)
        for s, frac in zip(base, uneven_fracs)
    ]
    result = evaluate_nod(resampled)
    assert result.is_nod is True
    assert result.duration == pytest.approx(0.5)


# -- confidence shape -----------------------------------------------------


def test_confidence_increases_monotonically_with_amplitude():
    amplitudes = [6.5, 8.0, 10.0, 12.0, 15.0, 20.0]
    confidences = [evaluate_nod(_nod_samples(amplitude=a, duration=0.5)).confidence for a in amplitudes]
    assert confidences == sorted(confidences)


def test_confidence_is_always_within_zero_one():
    for amplitude in (0.0, 3.0, 6.0, 18.0, 60.0):
        result = evaluate_nod(_nod_samples(amplitude=amplitude, duration=0.5))
        assert 0.0 <= result.confidence <= 1.0
