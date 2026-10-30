import math

import pytest

from nikki.perception.gesture_event import GESTURE_SHAKE, SOURCE_HEAD
from nikki.perception.head_gestures.shake import (
    SHAKE_CONFIDENCE_THRESHOLD,
    ShakeConfig,
    detect_shake,
    evaluate_shake,
)
from nikki.perception.head_motion_history import HeadMotionSample


def _shake_samples(
    amplitude=18.0, duration=0.7, n=16, baseline=0.0, pitch_amplitude=0.0, roll_amplitude=0.0, cycles=1.0, start_t=0.0
):
    """A clean LEFT-RIGHT-LEFT/settle yaw trajectory: a decaying sine that
    starts and ends at baseline, swinging to +amplitude then -amplitude
    (cycles controls how many full oscillations, default 1.0 -> exactly the
    LEFT, RIGHT, LEFT/settle shape the module docstring describes). pitch/
    roll are held flat by default (yaw-dominant, as a real shake should
    be); pitch_amplitude/roll_amplitude let a test inject contaminating
    vertical motion."""
    timestamps = [start_t + i * (duration / (n - 1)) for i in range(n)]
    samples = []
    for i, t in enumerate(timestamps):
        frac = i / (n - 1)
        yaw = baseline + amplitude * math.sin(2 * math.pi * cycles * frac)
        pitch = pitch_amplitude * math.sin(math.pi * frac)
        roll = roll_amplitude * math.sin(math.pi * frac)
        samples.append(HeadMotionSample(yaw=yaw, pitch=pitch, roll=roll, timestamp=t))
    return samples


def _monotonic_samples(direction: str, amplitude=15.0, duration=0.5, n=8):
    timestamps = [i * (duration / (n - 1)) for i in range(n)]
    sign = -1.0 if direction == "left" else 1.0
    return [
        HeadMotionSample(yaw=sign * amplitude * (i / (n - 1)), pitch=0.0, roll=0.0, timestamp=t)
        for i, t in enumerate(timestamps)
    ]


def _single_turn_samples(amplitude=15.0, duration=0.5, n=12):
    """LEFT then RIGHT/settle -- one reversal, not two. Shape-wise this is
    a nod-like trajectory rotated onto the yaw axis, which is exactly what
    the min_direction_changes gate exists to reject."""
    timestamps = [i * (duration / (n - 1)) for i in range(n)]
    samples = []
    for i, t in enumerate(timestamps):
        frac = i / (n - 1)
        yaw = amplitude * math.sin(math.pi * frac)
        samples.append(HeadMotionSample(yaw=yaw, pitch=0.0, roll=0.0, timestamp=t))
    return samples


def _stationary_samples(n=8, duration=0.5, jitter=0.0):
    timestamps = [i * (duration / (n - 1)) for i in range(n)]
    return [
        HeadMotionSample(yaw=jitter if i % 2 == 0 else -jitter, pitch=0.0, roll=0.0, timestamp=t)
        for i, t in enumerate(timestamps)
    ]


# -- accept cases -----------------------------------------------------------


def test_clean_shake_is_detected():
    samples = _shake_samples(amplitude=18.0, duration=0.7)
    result = evaluate_shake(samples)
    assert result.is_shake is True
    assert result.confidence >= SHAKE_CONFIDENCE_THRESHOLD
    assert result.reason == ""


def test_small_shake_is_detected():
    samples = _shake_samples(amplitude=11.0, duration=0.7)
    result = evaluate_shake(samples)
    assert result.is_shake is True


def test_large_shake_is_detected():
    samples = _shake_samples(amplitude=30.0, duration=0.9, n=20)
    result = evaluate_shake(samples)
    assert result.is_shake is True


def test_multi_cycle_shake_is_detected():
    samples = _shake_samples(amplitude=18.0, duration=1.2, n=24, cycles=1.5)
    result = evaluate_shake(samples)
    assert result.is_shake is True
    assert result.direction_changes >= 2


def test_fast_shake_is_detected():
    samples = _shake_samples(amplitude=15.0, duration=0.25, n=10)
    result = evaluate_shake(samples)
    assert result.is_shake is True


def test_detect_shake_returns_a_gesture_event_with_expected_fields():
    samples = _shake_samples(amplitude=18.0, duration=0.7)
    event = detect_shake(samples)
    assert event is not None
    assert event.source == SOURCE_HEAD
    assert event.gesture == GESTURE_SHAKE
    assert event.confidence >= SHAKE_CONFIDENCE_THRESHOLD
    assert event.timestamp == samples[-1].timestamp


# -- reject cases -------------------------------------------------------


def test_single_left_right_turn_is_rejected_as_insufficient_reversals():
    # Only one reversal (LEFT then RIGHT/settle) -- a real shake needs two.
    samples = _single_turn_samples(amplitude=18.0, duration=0.5)
    result = evaluate_shake(samples)
    assert result.is_shake is False
    assert result.reason == "insufficient_reversals"


def test_monotonic_left_only_movement_is_rejected():
    samples = _monotonic_samples("left")
    result = evaluate_shake(samples)
    assert result.is_shake is False
    assert result.reason == "insufficient_reversals"


def test_monotonic_right_only_movement_is_rejected():
    samples = _monotonic_samples("right")
    result = evaluate_shake(samples)
    assert result.is_shake is False
    assert result.reason == "insufficient_reversals"


def test_slow_shake_is_rejected_as_too_slow():
    samples = _shake_samples(amplitude=7.0, duration=2.4, n=30)
    result = evaluate_shake(samples)
    assert result.is_shake is False
    assert result.reason == "too_slow"


def test_vertical_movement_is_rejected_even_with_yaw_shape():
    samples = _shake_samples(amplitude=12.0, duration=0.7, pitch_amplitude=20.0)
    result = evaluate_shake(samples)
    assert result.is_shake is False
    assert result.reason == "not_horizontal_dominant"


def test_noisy_yaw_is_rejected():
    samples = _stationary_samples(jitter=1.5)
    result = evaluate_shake(samples)
    assert result.is_shake is False
    assert result.reason in ("insufficient_excursion", "insufficient_reversals", "too_slow")


def test_stationary_head_is_rejected():
    samples = _stationary_samples(jitter=0.0)
    result = evaluate_shake(samples)
    assert result.is_shake is False


def test_insufficient_history_is_rejected():
    samples = _shake_samples(amplitude=18.0, duration=0.3, n=3)
    result = evaluate_shake(samples, ShakeConfig(min_samples=4))
    assert result.is_shake is False
    assert result.reason == "insufficient_samples"


def test_too_long_duration_is_rejected():
    samples = _shake_samples(amplitude=18.0, duration=3.5, n=30)
    result = evaluate_shake(samples)
    assert result.is_shake is False
    assert result.reason == "duration_out_of_range"


def test_detect_shake_returns_none_for_a_rejected_trajectory():
    samples = _stationary_samples()
    assert detect_shake(samples) is None


# -- repeated / duplicate handling -------------------------------------
#
# Same reasoning as test_head_nod.py: detect_shake/evaluate_shake are pure
# and stateless -- duplicate suppression for a sustained shake is a Day 10
# cooldown/edge-triggering concern, not something this layer tracks.


def test_same_window_evaluated_twice_gives_identical_results():
    samples = _shake_samples(amplitude=18.0, duration=0.7)
    first = evaluate_shake(samples)
    second = evaluate_shake(samples)
    assert first == second


def test_two_separate_shake_windows_each_detected_independently():
    first_shake = _shake_samples(amplitude=18.0, duration=0.7, start_t=0.0)
    second_shake = _shake_samples(amplitude=18.0, duration=0.7, start_t=2.0)
    assert detect_shake(first_shake) is not None
    assert detect_shake(second_shake) is not None


# -- irregular timestamps -------------------------------------------------


def test_irregular_timestamps_are_still_detected_correctly():
    base = _shake_samples(amplitude=18.0, duration=0.7, n=16)
    uneven_fracs = [i / 15 for i in range(16)]
    # perturb spacing without changing first/last -- dense in the middle
    uneven_fracs = sorted(set([0.0] + [f**1.3 for f in uneven_fracs[1:-1]] + [1.0]))
    resampled = [
        HeadMotionSample(yaw=s.yaw, pitch=s.pitch, roll=s.roll, timestamp=frac * 0.7)
        for s, frac in zip(base, uneven_fracs)
    ]
    result = evaluate_shake(resampled)
    assert result.duration == pytest.approx(0.7)


# -- confidence shape -----------------------------------------------------


def test_confidence_increases_monotonically_with_amplitude():
    amplitudes = [6.5, 8.0, 10.0, 12.0, 15.0, 20.0]
    confidences = [evaluate_shake(_shake_samples(amplitude=a, duration=0.7)).confidence for a in amplitudes]
    assert confidences == sorted(confidences)


def test_confidence_is_always_within_zero_one():
    for amplitude in (0.0, 3.0, 6.0, 18.0, 60.0):
        result = evaluate_shake(_shake_samples(amplitude=amplitude, duration=0.7))
        assert 0.0 <= result.confidence <= 1.0
