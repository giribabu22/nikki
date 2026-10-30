from types import SimpleNamespace

import pytest

from nikki.perception.eyes import iris_features
from nikki.perception.eyes.eye_landmarks import (
    LEFT_EYE_EAR_POINTS,
    LEFT_IRIS_CENTER,
    REFINED_LANDMARK_COUNT,
    RIGHT_EYE_EAR_POINTS,
    RIGHT_IRIS_CENTER,
)

_EYE_WIDTH = 0.10
_EYE_HEIGHT = 0.05  # open eye -- EAR = 0.05/0.10 = 0.5, well above threshold


def _eye_coords(points, cx, cy, width=_EYE_WIDTH, height=_EYE_HEIGHT):
    outer, upper_outer, upper_inner, inner, lower_inner, lower_outer = points
    return {
        outer: (cx - width / 2, cy),
        inner: (cx + width / 2, cy),
        upper_outer: (cx - width / 4, cy - height / 2),
        lower_outer: (cx - width / 4, cy + height / 2),
        upper_inner: (cx + width / 4, cy - height / 2),
        lower_inner: (cx + width / 4, cy + height / 2),
    }


def _landmarks(left_norm=(0.5, 0.5), right_norm=(0.5, 0.5), left_open=True, right_open=True):
    """A synthetic landmark list with both eyes at a fixed bounding box
    (cx=0.35 left eye, cx=0.65 right eye, width=_EYE_WIDTH) and iris
    centers placed at `left_norm`/`right_norm` normalized (0-1) positions
    within that box -- e.g. (0.5, 0.5) is dead-center, (0.0, 0.5) is the
    outer edge, (1.0, 0.5) is the inner edge."""
    lm = [SimpleNamespace(x=0.5, y=0.5) for _ in range(REFINED_LANDMARK_COUNT)]
    height = _EYE_HEIGHT if left_open else 0.001
    coords = _eye_coords(LEFT_EYE_EAR_POINTS, 0.35, 0.5, height=height)
    height = _EYE_HEIGHT if right_open else 0.001
    coords.update(_eye_coords(RIGHT_EYE_EAR_POINTS, 0.65, 0.5, height=height))
    for idx, (x, y) in coords.items():
        lm[idx] = SimpleNamespace(x=x, y=y)

    left_min_x, left_max_x = 0.35 - _EYE_WIDTH / 2, 0.35 + _EYE_WIDTH / 2
    left_min_y, left_max_y = 0.5 - _EYE_HEIGHT / 2, 0.5 + _EYE_HEIGHT / 2
    lm[LEFT_IRIS_CENTER] = SimpleNamespace(
        x=left_min_x + left_norm[0] * _EYE_WIDTH, y=left_min_y + left_norm[1] * _EYE_HEIGHT
    )
    right_min_x, right_max_x = 0.65 - _EYE_WIDTH / 2, 0.65 + _EYE_WIDTH / 2
    right_min_y, right_max_y = 0.5 - _EYE_HEIGHT / 2, 0.5 + _EYE_HEIGHT / 2
    lm[RIGHT_IRIS_CENTER] = SimpleNamespace(
        x=right_min_x + right_norm[0] * _EYE_WIDTH, y=right_min_y + right_norm[1] * _EYE_HEIGHT
    )
    return lm


def test_normalized_iris_position_center():
    lm = _landmarks(left_norm=(0.5, 0.5))
    x, y = iris_features.normalized_iris_position(lm, LEFT_IRIS_CENTER, LEFT_EYE_EAR_POINTS)
    assert x == pytest.approx(0.5, abs=1e-3)
    assert y == pytest.approx(0.5, abs=1e-3)


def test_normalized_iris_position_looking_toward_outer_edge():
    lm = _landmarks(left_norm=(0.0, 0.5))
    x, _ = iris_features.normalized_iris_position(lm, LEFT_IRIS_CENTER, LEFT_EYE_EAR_POINTS)
    assert x == pytest.approx(0.0, abs=1e-3)


def test_normalized_iris_position_looking_toward_inner_edge():
    lm = _landmarks(left_norm=(1.0, 0.5))
    x, _ = iris_features.normalized_iris_position(lm, LEFT_IRIS_CENTER, LEFT_EYE_EAR_POINTS)
    assert x == pytest.approx(1.0, abs=1e-3)


def test_normalized_iris_position_is_clamped_outside_the_bounding_box():
    lm = _landmarks()
    # Push the iris landmark itself outside the eye's own bbox (eyelid
    # occlusion / tracking noise) -- must clamp, not extrapolate negative.
    lm[LEFT_IRIS_CENTER] = SimpleNamespace(x=0.10, y=0.5)  # well left of the left eye's bbox
    x, _ = iris_features.normalized_iris_position(lm, LEFT_IRIS_CENTER, LEFT_EYE_EAR_POINTS)
    assert x == 0.0


def test_compute_iris_features_returns_both_eyes():
    lm = _landmarks(left_norm=(0.2, 0.5), right_norm=(0.8, 0.5))
    features = iris_features.compute_iris_features(lm)
    assert features.left_x == pytest.approx(0.2, abs=1e-3)
    assert features.right_x == pytest.approx(0.8, abs=1e-3)


def test_compute_iris_features_confidence_high_when_eyes_open():
    lm = _landmarks(left_open=True, right_open=True)
    features = iris_features.compute_iris_features(lm)
    assert features.confidence > 0.9


def test_compute_iris_features_confidence_low_when_eyes_closed():
    lm = _landmarks(left_open=False, right_open=False)
    features = iris_features.compute_iris_features(lm)
    assert features.confidence < 0.5


def test_compute_iris_features_confidence_is_always_within_zero_one():
    for left_open, right_open in ((True, True), (True, False), (False, True), (False, False)):
        lm = _landmarks(left_open=left_open, right_open=right_open)
        features = iris_features.compute_iris_features(lm)
        assert 0.0 <= features.confidence <= 1.0
