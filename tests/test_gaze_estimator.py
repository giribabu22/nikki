import pytest

from nikki.perception.eyes import gaze_estimator
from nikki.perception.eyes.eye_state import EyeState
from nikki.perception.eyes.iris_features import IrisFeatures


def _iris(left_x=0.5, left_y=0.5, right_x=0.5, right_y=0.5, confidence=1.0):
    return IrisFeatures(left_x=left_x, left_y=left_y, right_x=right_x, right_y=right_y, confidence=confidence)


def _eyes(left_open=True, right_open=True, blink=False, confidence=1.0):
    return EyeState(left_open=left_open, right_open=right_open, blink=blink, confidence=confidence, timestamp=1.0)


def test_estimate_gaze_center_stays_center():
    estimate = gaze_estimator.estimate_gaze(_iris(0.5, 0.5, 0.5, 0.5), _eyes(), timestamp=1.0)
    assert estimate.x == pytest.approx(0.5, abs=1e-6)
    assert estimate.y == pytest.approx(0.5, abs=1e-6)
    assert estimate.timestamp == 1.0


def test_estimate_gaze_averages_both_eyes_when_both_open():
    estimate = gaze_estimator.estimate_gaze(_iris(left_x=0.4, right_x=0.6), _eyes(), timestamp=1.0)
    assert estimate.x == pytest.approx(0.5, abs=1e-6)  # (0.4+0.6)/2 = 0.5, unchanged by GAZE_GAIN since already centered


def test_estimate_gaze_gain_expands_deviation_from_center():
    estimate = gaze_estimator.estimate_gaze(_iris(left_x=0.6, right_x=0.6), _eyes(), timestamp=1.0, gain=2.0)
    # raw 0.6 -> 0.5 + (0.6-0.5)*2.0 = 0.7
    assert estimate.x == pytest.approx(0.7, abs=1e-6)


def test_estimate_gaze_is_clamped_to_zero_one():
    estimate = gaze_estimator.estimate_gaze(_iris(left_x=1.0, right_x=1.0), _eyes(), timestamp=1.0, gain=5.0)
    assert estimate.x == 1.0


def test_estimate_gaze_ignores_a_closed_eye():
    # Left eye reads far off-center but is closed (noise, not signal) --
    # only the open right eye should drive the estimate.
    estimate = gaze_estimator.estimate_gaze(
        _iris(left_x=0.9, right_x=0.5), _eyes(left_open=False, right_open=True), timestamp=1.0, gain=1.0
    )
    assert estimate.x == pytest.approx(0.5, abs=1e-6)


def test_estimate_gaze_both_eyes_closed_reports_zero_confidence():
    estimate = gaze_estimator.estimate_gaze(
        _iris(confidence=1.0), _eyes(left_open=False, right_open=False, blink=True), timestamp=1.0
    )
    assert estimate.confidence == 0.0


def test_estimate_gaze_one_eye_closed_lowers_confidence():
    both_open = gaze_estimator.estimate_gaze(_iris(confidence=1.0), _eyes(True, True), timestamp=1.0)
    one_closed = gaze_estimator.estimate_gaze(_iris(confidence=1.0), _eyes(True, False), timestamp=1.0)
    assert one_closed.confidence < both_open.confidence


def test_estimate_gaze_low_iris_confidence_lowers_gaze_confidence():
    high = gaze_estimator.estimate_gaze(_iris(confidence=1.0), _eyes(), timestamp=1.0)
    low = gaze_estimator.estimate_gaze(_iris(confidence=0.2), _eyes(), timestamp=1.0)
    assert low.confidence < high.confidence


def test_estimate_gaze_confidence_is_always_within_zero_one():
    for iris_confidence in (0.0, 0.3, 1.0):
        for left_open, right_open in ((True, True), (True, False), (False, False)):
            estimate = gaze_estimator.estimate_gaze(
                _iris(confidence=iris_confidence), _eyes(left_open, right_open), timestamp=1.0
            )
            assert 0.0 <= estimate.confidence <= 1.0
