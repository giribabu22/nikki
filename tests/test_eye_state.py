from types import SimpleNamespace

import pytest

from nikki.perception.eyes import eye_state
from nikki.perception.eyes.eye_landmarks import LEFT_EYE_EAR_POINTS, REFINED_LANDMARK_COUNT, RIGHT_EYE_EAR_POINTS


def _eye_coords(points, cx, cy, width, height):
    """(outer, upper_outer, upper_inner, inner, lower_inner, lower_outer)
    coordinates for one eye's 6-point EAR set, given a horizontal span
    `width` and vertical opening `height` -- EAR works out to
    height/width for these proportions (see eye_state.eye_aspect_ratio)."""
    outer, upper_outer, upper_inner, inner, lower_inner, lower_outer = points
    return {
        outer: (cx - width / 2, cy),
        inner: (cx + width / 2, cy),
        upper_outer: (cx - width / 4, cy - height / 2),
        lower_outer: (cx - width / 4, cy + height / 2),
        upper_inner: (cx + width / 4, cy - height / 2),
        lower_inner: (cx + width / 4, cy + height / 2),
    }


def _landmarks(left_height=0.025, right_height=0.025, width=0.10):
    """A REFINED_LANDMARK_COUNT-length synthetic landmark list with both
    eyes' EAR points set to a given openness -- height=0.025, width=0.10
    yields EAR=0.25 (clearly open); height near 0 yields EAR near 0
    (clearly closed)."""
    lm = [SimpleNamespace(x=0.5, y=0.5) for _ in range(REFINED_LANDMARK_COUNT)]
    coords = {}
    coords.update(_eye_coords(LEFT_EYE_EAR_POINTS, 0.35, 0.5, width, left_height))
    coords.update(_eye_coords(RIGHT_EYE_EAR_POINTS, 0.65, 0.5, width, right_height))
    for idx, (x, y) in coords.items():
        lm[idx] = SimpleNamespace(x=x, y=y)
    return lm


def test_eye_aspect_ratio_matches_height_over_width():
    lm = _landmarks(left_height=0.025, width=0.10)
    ear = eye_state.eye_aspect_ratio(lm, LEFT_EYE_EAR_POINTS)
    assert ear == pytest.approx(0.25, abs=1e-6)


def test_eye_aspect_ratio_zero_width_is_zero_not_a_crash():
    lm = _landmarks()
    # Collapse the left eye's horizontal span to zero.
    outer, _, _, inner, _, _ = LEFT_EYE_EAR_POINTS
    lm[inner] = lm[outer]
    assert eye_state.eye_aspect_ratio(lm, LEFT_EYE_EAR_POINTS) == 0.0


def test_compute_eye_state_open_eyes():
    lm = _landmarks(left_height=0.025, right_height=0.025)
    state = eye_state.compute_eye_state(lm, timestamp=1.0)
    assert state.left_open is True
    assert state.right_open is True
    assert state.blink is False
    assert state.timestamp == 1.0


def test_compute_eye_state_closed_eyes():
    lm = _landmarks(left_height=0.002, right_height=0.002)
    state = eye_state.compute_eye_state(lm, timestamp=2.0)
    assert state.left_open is False
    assert state.right_open is False
    assert state.blink is True


def test_compute_eye_state_one_eye_closed_is_not_a_blink():
    lm = _landmarks(left_height=0.025, right_height=0.002)
    state = eye_state.compute_eye_state(lm, timestamp=1.0)
    assert state.left_open is True
    assert state.right_open is False
    assert state.blink is False


def test_compute_eye_state_confidence_is_high_when_clearly_open_or_closed():
    open_state = eye_state.compute_eye_state(_landmarks(left_height=0.06, right_height=0.06), timestamp=1.0)
    closed_state = eye_state.compute_eye_state(_landmarks(left_height=0.0, right_height=0.0), timestamp=1.0)
    assert open_state.confidence > 0.9
    assert closed_state.confidence > 0.9


def test_compute_eye_state_confidence_is_low_near_the_threshold():
    # width=0.10 (the _landmarks default) -> EAR == height / width, so
    # height=0.02 lands EAR exactly at EAR_OPEN_THRESHOLD (0.2): maximally
    # ambiguous, minimal confidence.
    borderline = eye_state.compute_eye_state(_landmarks(left_height=0.02, right_height=0.02), timestamp=1.0)
    clearly_open = eye_state.compute_eye_state(_landmarks(left_height=0.05, right_height=0.05), timestamp=1.0)
    assert borderline.confidence < clearly_open.confidence


def test_compute_eye_state_is_always_within_zero_one():
    for height in (0.0, 0.005, 0.02, 0.025, 0.1):
        state = eye_state.compute_eye_state(_landmarks(left_height=height, right_height=height), timestamp=1.0)
        assert 0.0 <= state.confidence <= 1.0
