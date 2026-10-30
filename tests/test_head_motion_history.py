import pytest

from nikki.perception.head_motion_history import (
    DIRECTION_DOWN,
    DIRECTION_LEFT,
    DIRECTION_NEUTRAL,
    DIRECTION_RIGHT,
    DIRECTION_UP,
    HeadMotionHistory,
)


def test_snapshot_is_none_before_any_update():
    history = HeadMotionHistory()
    assert history.snapshot() is None


def test_single_sample_has_no_false_velocity():
    history = HeadMotionHistory()
    snap = history.update(yaw=10.0, pitch=5.0, roll=0.0, timestamp=1.0)
    assert snap.yaw_velocity == 0.0
    assert snap.pitch_velocity == 0.0
    assert snap.roll_velocity == 0.0
    assert snap.sample_count == 1
    assert snap.yaw_direction == DIRECTION_NEUTRAL
    assert snap.pitch_direction == DIRECTION_NEUTRAL


def test_stationary_head_is_near_zero_velocity():
    history = HeadMotionHistory()
    for t in range(10):
        snap = history.update(yaw=1.0, pitch=2.0, roll=0.0, timestamp=t * 0.1)
    assert snap.yaw_velocity == pytest.approx(0.0)
    assert snap.pitch_velocity == pytest.approx(0.0)
    assert snap.yaw_direction == DIRECTION_NEUTRAL
    assert snap.pitch_direction == DIRECTION_NEUTRAL


def test_constant_yaw_movement_reports_correct_velocity():
    history = HeadMotionHistory(direction_deadzone_deg_per_s=1.0)
    # yaw goes 0 -> 10 degrees over 1 second (10 samples, 0.1s apart)
    snap = None
    for i in range(11):
        snap = history.update(yaw=i * 1.0, pitch=0.0, roll=0.0, timestamp=i * 0.1)
    assert snap.yaw_velocity == pytest.approx(10.0, abs=0.01)  # 10 deg / 1.0s
    assert snap.yaw_direction == DIRECTION_RIGHT


def test_constant_pitch_movement_reports_correct_velocity():
    history = HeadMotionHistory(direction_deadzone_deg_per_s=1.0)
    snap = None
    for i in range(11):
        snap = history.update(yaw=0.0, pitch=i * 1.0, roll=0.0, timestamp=i * 0.1)
    assert snap.pitch_velocity == pytest.approx(10.0, abs=0.01)
    assert snap.pitch_direction == DIRECTION_UP


def test_left_then_right_direction_changes_correctly():
    history = HeadMotionHistory(window_size=3, direction_deadzone_deg_per_s=1.0)
    history.update(yaw=0.0, pitch=0.0, roll=0.0, timestamp=0.0)
    history.update(yaw=-10.0, pitch=0.0, roll=0.0, timestamp=0.1)
    snap = history.update(yaw=-20.0, pitch=0.0, roll=0.0, timestamp=0.2)
    assert snap.yaw_direction == DIRECTION_LEFT

    # window_size=3 means the buffer now rolls forward -- feed a sustained
    # rightward swing so the window's oldest->newest span reads as RIGHT.
    history.update(yaw=-10.0, pitch=0.0, roll=0.0, timestamp=0.3)
    snap = history.update(yaw=0.0, pitch=0.0, roll=0.0, timestamp=0.4)
    assert snap.yaw_direction == DIRECTION_RIGHT


def test_up_then_down_direction_changes_correctly():
    history = HeadMotionHistory(window_size=3, direction_deadzone_deg_per_s=1.0)
    history.update(yaw=0.0, pitch=0.0, roll=0.0, timestamp=0.0)
    history.update(yaw=0.0, pitch=10.0, roll=0.0, timestamp=0.1)
    snap = history.update(yaw=0.0, pitch=20.0, roll=0.0, timestamp=0.2)
    assert snap.pitch_direction == DIRECTION_UP

    history.update(yaw=0.0, pitch=10.0, roll=0.0, timestamp=0.3)
    snap = history.update(yaw=0.0, pitch=0.0, roll=0.0, timestamp=0.4)
    assert snap.pitch_direction == DIRECTION_DOWN


def test_irregular_timestamps_still_produce_correct_velocity():
    history = HeadMotionHistory()
    history.update(yaw=0.0, pitch=0.0, roll=0.0, timestamp=0.0)
    history.update(yaw=3.0, pitch=0.0, roll=0.0, timestamp=0.03)  # uneven step
    snap = history.update(yaw=10.0, pitch=0.0, roll=0.0, timestamp=0.5)  # big gap
    # velocity is measured oldest->latest in the window: 10 deg over 0.5s
    assert snap.yaw_velocity == pytest.approx(20.0, abs=0.01)
    assert snap.duration == pytest.approx(0.5)


def test_buffer_never_exceeds_configured_window_size():
    history = HeadMotionHistory(window_size=5)
    for i in range(50):
        snap = history.update(yaw=float(i), pitch=0.0, roll=0.0, timestamp=i * 0.033)
    assert snap.sample_count == 5


def test_old_samples_are_discarded_once_the_window_is_full():
    history = HeadMotionHistory(window_size=3)
    history.update(yaw=0.0, pitch=0.0, roll=0.0, timestamp=0.0)
    history.update(yaw=1.0, pitch=0.0, roll=0.0, timestamp=0.1)
    history.update(yaw=2.0, pitch=0.0, roll=0.0, timestamp=0.2)
    # sample at t=0.0 should now be evicted -- oldest in window is t=0.1
    snap = history.update(yaw=3.0, pitch=0.0, roll=0.0, timestamp=0.3)
    assert snap.duration == pytest.approx(0.2)  # 0.3 - 0.1, not 0.3 - 0.0
    assert snap.yaw_delta == pytest.approx(2.0)  # 3.0 - 1.0


def test_reset_clears_history():
    history = HeadMotionHistory()
    history.update(yaw=10.0, pitch=5.0, roll=0.0, timestamp=1.0)
    history.update(yaw=20.0, pitch=5.0, roll=0.0, timestamp=1.1)
    history.reset()
    assert history.snapshot() is None
    # a fresh sample after reset must not compute velocity against pre-reset data
    snap = history.update(yaw=100.0, pitch=100.0, roll=0.0, timestamp=99.0)
    assert snap.yaw_velocity == 0.0
    assert snap.sample_count == 1


def test_insufficient_samples_report_zero_velocity_not_a_false_reading():
    history = HeadMotionHistory()
    snap = history.update(yaw=45.0, pitch=-30.0, roll=0.0, timestamp=5.0)
    assert snap.yaw_velocity == 0.0
    assert snap.pitch_velocity == 0.0
    assert snap.yaw_amplitude == 0.0
    assert snap.pitch_amplitude == 0.0


def test_duplicate_timestamp_does_not_divide_by_zero():
    history = HeadMotionHistory()
    history.update(yaw=0.0, pitch=0.0, roll=0.0, timestamp=1.0)
    snap = history.update(yaw=50.0, pitch=0.0, roll=0.0, timestamp=1.0)  # zero-time duplicate frame
    assert snap.yaw_velocity == 0.0
    assert snap.duration == 0.0


def test_zero_timestamp_is_valid():
    history = HeadMotionHistory()
    snap = history.update(yaw=1.0, pitch=1.0, roll=0.0, timestamp=0.0)
    assert snap.sample_count == 1
    snap = history.update(yaw=2.0, pitch=1.0, roll=0.0, timestamp=0.1)
    assert snap.yaw_velocity == pytest.approx(10.0)


def test_noisy_pose_is_smoothed_when_alpha_below_one():
    history = HeadMotionHistory(smoothing_alpha=0.3, direction_deadzone_deg_per_s=1.0)
    snap = None
    for i in range(20):
        # steady drift with a spike every other frame
        noisy_yaw = i * 1.0 + (5.0 if i % 2 == 0 else -5.0)
        snap = history.update(yaw=noisy_yaw, pitch=0.0, roll=0.0, timestamp=i * 0.1)
    # smoothed velocity should reflect the underlying ~1 deg/0.1s drift,
    # not the spike-to-spike swing a raw signal would show
    assert snap.yaw_velocity == pytest.approx(10.0, abs=8.0)
    assert snap.yaw_velocity > 0


def test_amplitude_captures_peak_to_peak_range_within_window():
    history = HeadMotionHistory(window_size=5)
    for yaw in (0.0, 10.0, -5.0, 8.0, 2.0):
        snap = history.update(yaw=yaw, pitch=0.0, roll=0.0, timestamp=yaw)
    assert snap.yaw_amplitude == pytest.approx(15.0)  # max(10) - min(-5)


def test_window_size_must_be_at_least_one():
    with pytest.raises(ValueError):
        HeadMotionHistory(window_size=0)


def test_update_returns_the_same_object_snapshot_would():
    history = HeadMotionHistory()
    history.update(yaw=1.0, pitch=1.0, roll=1.0, timestamp=0.0)
    returned = history.update(yaw=2.0, pitch=2.0, roll=2.0, timestamp=0.1)
    assert returned == history.snapshot()
