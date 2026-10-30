import math

from nikki.perception.gesture_event import GESTURE_NOD, GESTURE_SHAKE, SOURCE_HEAD
from nikki.perception.gesture_state import GestureState
from nikki.perception.head_gestures.coordinator import (
    DEFAULT_AMBIGUITY_MARGIN,
    HeadGestureCoordinator,
    HeadGestureCoordinatorConfig,
    _resolve_conflict,
)

_DT = 1 / 30  # one frame at 30fps


def _feed(coordinator: HeadGestureCoordinator, frames, start_t=0.0):
    """Stream (yaw, pitch, roll) tuples into the coordinator at 30fps,
    returning every GestureEvent fired across the whole stream in order."""
    events = []
    for i, (yaw, pitch, roll) in enumerate(frames):
        events.extend(coordinator.update(yaw, pitch, roll, start_t + i * _DT))
    return events


def _neutral_frames(n):
    return [(0.0, 0.0, 0.0)] * n


def _nod_frames(amplitude=18.0, n=16):
    """Same down-then-up pitch shape test_head_nod.py's _nod_samples uses,
    as a plain (yaw, pitch, roll) frame stream."""
    return [(0.0, -amplitude * math.sin(math.pi * i / (n - 1)), 0.0) for i in range(n)]


def _shake_frames(amplitude=18.0, n=16):
    """Same LEFT-RIGHT-LEFT/settle yaw shape test_head_shake.py's
    _shake_samples uses, as a plain (yaw, pitch, roll) frame stream."""
    return [(amplitude * math.sin(2 * math.pi * i / (n - 1)), 0.0, 0.0) for i in range(n)]


def _jitter_frames(n, jitter=1.5):
    return [(jitter if i % 2 == 0 else -jitter, 0.0, 0.0) for i in range(n)]


# -- single gestures ----------------------------------------------------


def test_single_nod_produces_exactly_one_event():
    coordinator = HeadGestureCoordinator()
    events = _feed(coordinator, _nod_frames() + _neutral_frames(20))
    assert len(events) == 1
    assert events[0].source == SOURCE_HEAD
    assert events[0].gesture == GESTURE_NOD


def test_single_shake_produces_exactly_one_event():
    coordinator = HeadGestureCoordinator()
    events = _feed(coordinator, _shake_frames() + _neutral_frames(20))
    assert len(events) == 1
    assert events[0].source == SOURCE_HEAD
    assert events[0].gesture == GESTURE_SHAKE


def test_two_separate_nods_each_produce_one_event():
    coordinator = HeadGestureCoordinator()
    # A long neutral gap (> window_size frames) between the two nods so the
    # first nod's samples are fully evicted from the rolling window before
    # the second one starts -- a genuinely separate gesture, not a lingering
    # classification of the first.
    frames = _nod_frames() + _neutral_frames(40) + _nod_frames() + _neutral_frames(20)
    events = _feed(coordinator, frames)
    assert len(events) == 2
    assert all(e.gesture == GESTURE_NOD for e in events)


# -- no false positives ---------------------------------------------------


def test_random_jitter_produces_no_events():
    coordinator = HeadGestureCoordinator()
    events = _feed(coordinator, _jitter_frames(60))
    assert events == []


def test_neutral_stream_produces_no_events():
    coordinator = HeadGestureCoordinator()
    events = _feed(coordinator, _neutral_frames(60))
    assert events == []


def test_slow_look_around_produces_no_events():
    # Same overall shape as a nod, but too slow -- should never confirm.
    coordinator = HeadGestureCoordinator()
    frames = [(0.0, -10.0 * math.sin(math.pi * i / 29), 0.0) for i in range(30)]
    events = _feed(coordinator, frames, start_t=0.0)
    # 30 frames at 30fps span 1s -- well within evaluate_nod's peak-velocity
    # gate territory for a slow, deliberate look-down-and-up.
    assert events == []


# -- cooldown / edge-triggering -------------------------------------------


def test_sustained_nod_shape_does_not_fire_repeatedly_within_cooldown():
    # Holding the tail of a nod trajectory (near baseline) shouldn't keep
    # firing -- once the gesture confirms, cooldown suppresses immediate
    # repeats even as new frames keep arriving.
    coordinator = HeadGestureCoordinator()
    events = _feed(coordinator, _nod_frames() + _neutral_frames(5))
    assert len(events) == 1


# -- state introspection ---------------------------------------------------


def test_state_is_idle_before_any_input():
    coordinator = HeadGestureCoordinator()
    assert coordinator.nod_state == GestureState.IDLE
    assert coordinator.shake_state == GestureState.IDLE


def test_reset_clears_history_and_state():
    coordinator = HeadGestureCoordinator()
    _feed(coordinator, _nod_frames())
    coordinator.reset()
    assert coordinator.nod_state == GestureState.IDLE
    assert coordinator.shake_state == GestureState.IDLE
    # A fresh nod after reset should still be detectable -- reset must not
    # leave stale cooldown/history behind.
    events = _feed(coordinator, _nod_frames() + _neutral_frames(20))
    assert len(events) == 1


# -- conflict resolution (Day 10.4) ----------------------------------------


def test_resolve_conflict_passes_through_when_only_one_candidate():
    assert _resolve_conflict(True, 0.9, False, 0.0, DEFAULT_AMBIGUITY_MARGIN) == (True, False)
    assert _resolve_conflict(False, 0.0, True, 0.9, DEFAULT_AMBIGUITY_MARGIN) == (False, True)
    assert _resolve_conflict(False, 0.0, False, 0.0, DEFAULT_AMBIGUITY_MARGIN) == (False, False)


def test_resolve_conflict_higher_confidence_wins_when_margin_is_clear():
    assert _resolve_conflict(True, 0.95, True, 0.80, DEFAULT_AMBIGUITY_MARGIN) == (True, False)
    assert _resolve_conflict(True, 0.80, True, 0.95, DEFAULT_AMBIGUITY_MARGIN) == (False, True)


def test_resolve_conflict_rejects_both_when_too_close_to_call():
    assert _resolve_conflict(True, 0.82, True, 0.81, DEFAULT_AMBIGUITY_MARGIN) == (False, False)


def test_custom_config_is_respected():
    config = HeadGestureCoordinatorConfig(nod_cooldown_steps=2, shake_cooldown_steps=2)
    coordinator = HeadGestureCoordinator(config=config)
    assert coordinator.config.nod_cooldown_steps == 2
