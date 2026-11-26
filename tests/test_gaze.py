"""Comprehensive test suite for eye tracking and gaze interaction (G015).

Tests:
1. Gaze smoothing (OneEuroFilter jitter rejection at rest, fast movement latency).
2. Rolling history buffer and velocity calculation.
3. Gaze confidence scoring (blinks, monocular, disparity, velocity penalty).
4. Gaze state machine transitions (IDLE -> TRACKING -> CANDIDATE -> STABLE -> LOST -> IDLE).
5. 5-point calibration fitting, screen mapping, and serialization.
6. Virtual gaze cursor target hit-testing (contains vs outside).
7. Dwell detection ("look and hold" selection, GAZE_ENTER, GAZE_STABLE, GAZE_DWELL, GAZE_EXIT).
8. Blinking suppression (confidence zero on blink, no jump in position).
9. Integration with GestureController (face landmarks update gaze cursor & publish dwell events).
"""
import time
from types import SimpleNamespace

import pytest

from nikki.core.config import GAZE_DWELL_SECONDS
from nikki.perception.eyes import (
    GAZE_DWELL,
    GAZE_ENTER,
    GAZE_EXIT,
    GAZE_STABLE,
    CalibrationPoint,
    EyeState,
    GazeCalibration,
    GazeCursorPosition,
    GazeDwellDetector,
    GazeEstimate,
    GazeOneEuroFilter,
    GazeSmoother,
    GazeState,
    GazeStateMachine,
    GazeTarget,
    IrisFeatures,
    VirtualGazeCursor,
    compute_gaze_confidence,
)
from nikki.perception.eyes.eye_landmarks import (
    LEFT_EYE_EAR_POINTS,
    LEFT_IRIS_CENTER,
    REFINED_LANDMARK_COUNT,
    RIGHT_EYE_EAR_POINTS,
    RIGHT_IRIS_CENTER,
)
from nikki.perception.gesture_event import GESTURE_EVENT, GESTURE_GAZE_DWELL, SOURCE_EYE
from nikki.perception.gestures import GestureController
from tests.test_eye_state import _landmarks


# --- 1. Gaze Smoothing & Filter Tests ---

def test_one_euro_filter_reduces_stationary_jitter():
    filt = GazeOneEuroFilter(freq=30.0, min_cutoff=1.0, beta=0.2)
    val = 0.5
    for i in range(10):
        filt.filter(val, timestamp=i * 0.033)

    # Spike
    spiked = filt.filter(0.7, timestamp=10 * 0.033)
    # The output should absorb the spike rather than leaping to 0.7
    assert spiked < 0.6


def test_one_euro_filter_follows_sustained_movement():
    filt = GazeOneEuroFilter(freq=30.0, min_cutoff=1.0, beta=1.0)
    filt.filter(0.0, timestamp=0.0)
    for i in range(1, 10):
        out = filt.filter(1.0, timestamp=i * 0.033)
    assert out > 0.85


def test_gaze_smoother_computes_velocity_and_smooths():
    smoother = GazeSmoother(window_size=10)
    snap1 = smoother.update(GazeEstimate(x=0.5, y=0.5, confidence=0.9, timestamp=0.0))
    assert snap1.x == 0.5
    assert snap1.velocity == 0.0

    snap2 = smoother.update(GazeEstimate(x=0.6, y=0.5, confidence=0.9, timestamp=0.1))
    assert snap2.velocity > 0.0
    assert snap2.sample_count == 2


def test_gaze_smoother_preserves_position_during_blink():
    smoother = GazeSmoother()
    smoother.update(GazeEstimate(x=0.4, y=0.4, confidence=0.9, timestamp=1.0))
    # Eye blinks: confidence drops to 0
    blink_snap = smoother.update(GazeEstimate(x=0.9, y=0.9, confidence=0.0, timestamp=1.033))
    # Coordinates must stay frozen near 0.4, ignoring raw jump
    assert blink_snap.x == pytest.approx(0.4, abs=0.05)
    assert blink_snap.confidence == 0.0


# --- 2. Gaze Confidence Tests ---

def test_gaze_confidence_zero_on_blink():
    iris = IrisFeatures(0.5, 0.5, 0.5, 0.5, confidence=1.0)
    eyes = EyeState(left_open=False, right_open=False, blink=True, confidence=1.0, timestamp=1.0)
    assert compute_gaze_confidence(iris, eyes) == 0.0


def test_gaze_confidence_high_when_open_and_aligned():
    iris = IrisFeatures(0.5, 0.5, 0.5, 0.5, confidence=1.0)
    eyes = EyeState(left_open=True, right_open=True, blink=False, confidence=1.0, timestamp=1.0)
    conf = compute_gaze_confidence(iris, eyes, velocity=0.1)
    assert conf > 0.85


def test_gaze_confidence_degrades_with_iris_disparity():
    # Eyes looking in contradictory directions
    iris_divergent = IrisFeatures(0.2, 0.5, 0.8, 0.5, confidence=1.0)
    eyes = EyeState(left_open=True, right_open=True, blink=False, confidence=1.0, timestamp=1.0)
    conf = compute_gaze_confidence(iris_divergent, eyes)
    assert conf < 0.7


def test_gaze_confidence_penalizes_high_velocity_instability():
    iris = IrisFeatures(0.5, 0.5, 0.5, 0.5, confidence=1.0)
    eyes = EyeState(left_open=True, right_open=True, blink=False, confidence=1.0, timestamp=1.0)
    calm = compute_gaze_confidence(iris, eyes, velocity=0.5)
    wild = compute_gaze_confidence(iris, eyes, velocity=5.0)
    assert wild < calm


# --- 3. Gaze State Machine Tests ---

def test_gaze_state_machine_lifecycle():
    sm = GazeStateMachine(candidate_streak_frames=3, stable_streak_frames=6, lost_grace_frames=3)
    assert sm.state == GazeState.IDLE

    # Frame 1: tracking begins
    assert sm.step(present=True, confidence=0.8) == GazeState.TRACKING
    # Frame 2:
    assert sm.step(present=True, confidence=0.8) == GazeState.TRACKING
    # Frame 3: candidate reached
    assert sm.step(present=True, confidence=0.8) == GazeState.CANDIDATE
    # Frame 4-5:
    sm.step(present=True, confidence=0.8)
    sm.step(present=True, confidence=0.8)
    # Frame 6: stable reached
    assert sm.step(present=True, confidence=0.8) == GazeState.STABLE

    # Tracking drops: enters LOST state for grace duration
    assert sm.step(present=False) == GazeState.LOST
    assert sm.step(present=False) == GazeState.LOST
    # Exceeds grace frames -> falls back to IDLE
    assert sm.step(present=False) == GazeState.IDLE


# --- 4. Calibration Tests ---

def test_gaze_calibration_uncalibrated_maps_linearly():
    calib = GazeCalibration()
    assert calib.is_calibrated is False
    x, y = calib.map_to_screen(0.5, 0.5, screen_width=1920, screen_height=1080)
    assert x == 960
    assert y == 540


def test_gaze_calibration_fitting_and_mapping():
    calib = GazeCalibration()
    # Feed 5 calibration points with slight offset and scale
    # Raw gaze [0.4 to 0.6] -> Screen targets [0.1 to 0.9]
    calib.add_point(target_x=0.5, target_y=0.5, gaze_x=0.5, gaze_y=0.5)
    calib.add_point(target_x=0.1, target_y=0.1, gaze_x=0.3, gaze_y=0.3)
    calib.add_point(target_x=0.9, target_y=0.1, gaze_x=0.7, gaze_y=0.3)
    calib.add_point(target_x=0.1, target_y=0.9, gaze_x=0.3, gaze_y=0.7)
    calib.add_point(target_x=0.9, target_y=0.9, gaze_x=0.7, gaze_y=0.7)

    assert calib.is_calibrated is True
    # Center gaze should map to screen center
    sx, sy = calib.map_to_screen(0.5, 0.5, 1000, 1000)
    assert sx == pytest.approx(500, abs=10)
    assert sy == pytest.approx(500, abs=10)


def test_gaze_calibration_serialization():
    calib = GazeCalibration()
    calib.add_point(0.5, 0.5, 0.5, 0.5)
    calib.add_point(0.1, 0.1, 0.2, 0.2)
    calib.add_point(0.9, 0.9, 0.8, 0.8)

    data = calib.to_dict()
    assert data["is_calibrated"] is True
    restored = GazeCalibration.from_dict(data)
    assert restored.is_calibrated is True
    assert len(restored.points) == 3


# --- 5. Virtual Gaze Cursor & Target Detection ---

def test_virtual_gaze_cursor_target_hit():
    cursor = VirtualGazeCursor(screen_width=1920, screen_height=1080)
    target = GazeTarget(name="search_bar", kind="input", x=100, y=100, width=400, height=50)
    cursor.register_target(target)

    # Hit inside
    pos_inside = cursor.update(pixel_x=200, pixel_y=120, norm_x=0.2, norm_y=0.12, confidence=0.9, timestamp=1.0)
    assert pos_inside.target is not None
    assert pos_inside.target.name == "search_bar"

    # Miss outside
    pos_outside = cursor.update(pixel_x=600, pixel_y=120, norm_x=0.6, norm_y=0.12, confidence=0.9, timestamp=1.1)
    assert pos_outside.target is None


# --- 6. Gaze Dwell Detection ("Look and Hold") ---

def test_gaze_dwell_detector_full_lifecycle():
    detector = GazeDwellDetector(dwell_time_s=1.0, stable_time_s=0.2, radius_px=30)
    target = GazeTarget(name="btn_ok", kind="button", x=200, y=200, width=100, height=50)

    # 1. Enter target at t=0.0
    p1 = GazeCursorPosition(x=220, y=220, norm_x=0.22, norm_y=0.22, confidence=0.9, timestamp=0.0, target=target)
    events = detector.update(p1)
    assert len(events) == 1
    assert events[0].event_type == GAZE_ENTER
    assert events[0].target_name == "btn_ok"

    # 2. Advance to t=0.25 -> GAZE_STABLE
    p2 = GazeCursorPosition(x=225, y=225, norm_x=0.22, norm_y=0.22, confidence=0.9, timestamp=0.25, target=target)
    events = detector.update(p2)
    assert len(events) == 1
    assert events[0].event_type == GAZE_STABLE

    # 3. Advance to t=1.05 -> GAZE_DWELL triggered!
    p3 = GazeCursorPosition(x=225, y=225, norm_x=0.22, norm_y=0.22, confidence=0.9, timestamp=1.05, target=target)
    events = detector.update(p3)
    assert len(events) == 1
    assert events[0].event_type == GAZE_DWELL
    assert events[0].duration_s >= 1.0

    # 4. Move gaze away at t=1.2 -> GAZE_EXIT + new GAZE_ENTER
    p4 = GazeCursorPosition(x=800, y=800, norm_x=0.8, norm_y=0.8, confidence=0.9, timestamp=1.2, target=None)
    events = detector.update(p4)
    types = [e.event_type for e in events]
    assert GAZE_EXIT in types
    assert GAZE_ENTER in types


# --- 7. End-to-End GestureController Integration ---

def test_gesture_controller_gaze_step_integration():
    ctrl = GestureController()
    bus_events = []

    class MockBus:
        def publish(self, event_name, **payload):
            bus_events.append((event_name, payload))

    ctrl.bus = MockBus()

    # Register target first
    cx = int(ctrl._virtual_gaze_cursor.screen_width * 0.5)
    cy = int(ctrl._virtual_gaze_cursor.screen_height * 0.5)
    dwell_target = GazeTarget("submit", "button", cx - 30, cy - 30, 60, 60)
    ctrl._virtual_gaze_cursor.register_target(dwell_target)

    # Create synthetic refined FaceMesh landmarks with eyes open and centered irises
    lm = _landmarks(left_height=0.03, right_height=0.03, width=0.10)
    lm[LEFT_IRIS_CENTER] = SimpleNamespace(x=0.35, y=0.5)
    lm[RIGHT_IRIS_CENTER] = SimpleNamespace(x=0.65, y=0.5)

    # Step gaze tracking
    ctrl._update_gaze(lm, now=10.0)

    # Check that cursor and state updated
    assert ctrl.gaze_cursor is not None
    assert ctrl.gaze_state in (GazeState.TRACKING, GazeState.CANDIDATE, GazeState.STABLE)
    assert 0 <= ctrl.gaze_cursor.x <= 1920
    assert 0 <= ctrl.gaze_cursor.y <= 1080
    assert ctrl.gaze_cursor.target is not None
    assert ctrl.gaze_cursor.target.name == "submit"

    # Step across dwell time
    ctrl._update_gaze(lm, now=10.0 + GAZE_DWELL_SECONDS + 0.1)

    # Check for GESTURE_GAZE_DWELL event publication
    gesture_events = [p["event"] for name, p in bus_events if name == GESTURE_EVENT]
    assert any(ge.gesture == GESTURE_GAZE_DWELL and ge.source == SOURCE_EYE for ge in gesture_events)
