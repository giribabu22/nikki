import pytest

from nikki.perception.gesture_confidence import (
    DEFAULT_WEIGHTS,
    gesture_confidence,
    stability_score,
    velocity_stability_score,
)


# -- stability_score ------------------------------------------------------


def test_stability_score_zero_streak_is_zero():
    assert stability_score(0, 10) == 0.0


def test_stability_score_at_target_is_one():
    assert stability_score(10, 10) == 1.0


def test_stability_score_past_target_is_capped_at_one():
    assert stability_score(20, 10) == 1.0


def test_stability_score_is_linear_between_zero_and_target():
    assert stability_score(5, 10) == pytest.approx(0.5)


def test_stability_score_with_zero_target_is_always_fully_stable():
    assert stability_score(0, 0) == 1.0


# -- velocity_stability_score ----------------------------------------------


def test_velocity_stability_zero_velocity_is_fully_stable():
    assert velocity_stability_score((0.0, 0.0), max_velocity=1.0) == 1.0


def test_velocity_stability_at_max_velocity_is_zero():
    assert velocity_stability_score((1.0, 0.0), max_velocity=1.0) == pytest.approx(0.0)


def test_velocity_stability_past_max_velocity_is_capped_at_zero():
    assert velocity_stability_score((5.0, 0.0), max_velocity=1.0) == 0.0


def test_velocity_stability_uses_euclidean_magnitude():
    # 3-4-5 triangle -- magnitude 5, half of a max_velocity=10 budget
    assert velocity_stability_score((3.0, 4.0), max_velocity=10.0) == pytest.approx(0.5)


def test_velocity_stability_with_zero_max_velocity_is_always_fully_stable():
    assert velocity_stability_score((0.5, 0.5), max_velocity=0.0) == 1.0


# -- gesture_confidence -----------------------------------------------------


def test_gesture_confidence_perfect_signals_is_one():
    score = gesture_confidence(
        detection=1.0, streak_frames=10, target_frames=10, velocity=(0.0, 0.0), max_velocity=1.0
    )
    assert score == pytest.approx(1.0)


def test_gesture_confidence_worst_signals_is_zero():
    score = gesture_confidence(
        detection=0.0, streak_frames=0, target_frames=10, velocity=(5.0, 0.0), max_velocity=1.0
    )
    assert score == pytest.approx(0.0)


def test_gesture_confidence_detection_is_clamped_into_zero_one():
    over = gesture_confidence(detection=5.0, streak_frames=10, target_frames=10, velocity=(0.0, 0.0), max_velocity=1.0)
    under = gesture_confidence(detection=-5.0, streak_frames=10, target_frames=10, velocity=(0.0, 0.0), max_velocity=1.0)
    assert over == pytest.approx(1.0)
    assert under < 1.0


def test_gesture_confidence_weights_are_normalized():
    # Doubling every weight (same ratios) must produce the same score as
    # the default weights -- callers shouldn't have to pre-normalize.
    score_default = gesture_confidence(
        detection=0.8, streak_frames=5, target_frames=10, velocity=(0.2, 0.0), max_velocity=1.0
    )
    doubled = tuple(w * 2 for w in DEFAULT_WEIGHTS)
    score_doubled = gesture_confidence(
        detection=0.8, streak_frames=5, target_frames=10, velocity=(0.2, 0.0), max_velocity=1.0, weights=doubled
    )
    assert score_default == pytest.approx(score_doubled)


def test_gesture_confidence_detection_only_weighting():
    # Weighting entirely on detection should ignore stability/velocity.
    score = gesture_confidence(
        detection=0.7,
        streak_frames=0,
        target_frames=10,
        velocity=(999.0, 999.0),
        max_velocity=1.0,
        weights=(1.0, 0.0, 0.0),
    )
    assert score == pytest.approx(0.7)


def test_gesture_confidence_zero_total_weight_is_zero():
    score = gesture_confidence(
        detection=1.0, streak_frames=10, target_frames=10, velocity=(0.0, 0.0), max_velocity=1.0, weights=(0, 0, 0)
    )
    assert score == 0.0
