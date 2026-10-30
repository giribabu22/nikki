"""Gesture-agnostic temporal head-motion tracking: a bounded rolling buffer
of (yaw, pitch, roll, timestamp) samples from head_pose.extract_head_pose(),
answering "how has the head moved over the last N samples?" -- velocity,
delta, amplitude, direction. It does NOT answer "was that a nod/shake?";
that classification is Day 8/9's job (nod/shake detectors consuming a
HeadMotionSnapshot), kept deliberately separate so perception (this module),
temporal features (also this module), and gesture classification (later
modules) don't get tangled into one file that's hard to test or retune in
isolation.

Not wired into gestures.py's _run yet, same reasoning as head_pose.py --
this is a standalone building block until a nod/shake detector actually
consumes it (see docs/gesture-system-audit.md's "don't force integration
prematurely" pattern, already followed for gesture_state.py and
gesture_confidence.py).

Velocity is computed from real timestamps (Δangle / Δtime), never from a
frame count, so it stays correct regardless of camera FPS or irregular
frame timing -- the same reasoning gestures.py's _smooth_delta/EMA
smoothing exists for jitter, applied here to the raw pose angles instead of
a 2D cursor offset.

Sign convention matches head_pose.py: positive yaw = turned right, positive
pitch = looking up. yaw_direction/pitch_direction below are simple sign-vs-
deadzone labels for the CURRENT window's net motion -- not a nod/shake
verdict, just "which way, if any, is the head currently drifting."
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

DIRECTION_NEUTRAL = "neutral"
DIRECTION_LEFT = "left"
DIRECTION_RIGHT = "right"
DIRECTION_UP = "up"
DIRECTION_DOWN = "down"

DEFAULT_WINDOW_SIZE = 30
DEFAULT_SMOOTHING_ALPHA = 1.0  # 1.0 = no smoothing, matches gestures.py's _smooth_delta convention
DEFAULT_DIRECTION_DEADZONE_DEG_PER_S = 5.0


@dataclass(frozen=True)
class HeadMotionSample:
    yaw: float
    pitch: float
    roll: float
    timestamp: float


@dataclass(frozen=True)
class HeadMotionSnapshot:
    """A read-only view of the current window's state, returned by every
    HeadMotionHistory.update() call. All velocity/delta/amplitude fields are
    0.0 (and both direction fields "neutral") when the window doesn't yet
    span any real time -- a single sample, or a first-and-latest sample with
    an identical/invalid timestamp -- rather than raising or dividing by
    zero, since "not enough data yet" is an expected, common state (e.g.
    right after reset() or when tracking just (re)acquired a face)."""

    yaw: float
    pitch: float
    roll: float
    yaw_velocity: float  # degrees/second
    pitch_velocity: float
    roll_velocity: float
    yaw_delta: float  # latest sample - oldest sample currently in the window
    pitch_delta: float
    roll_delta: float
    yaw_amplitude: float  # max - min within the window
    pitch_amplitude: float
    roll_amplitude: float
    duration: float  # seconds spanned by the window (latest.timestamp - oldest.timestamp)
    sample_count: int
    yaw_direction: str  # DIRECTION_LEFT / DIRECTION_RIGHT / DIRECTION_NEUTRAL
    pitch_direction: str  # DIRECTION_UP / DIRECTION_DOWN / DIRECTION_NEUTRAL


def _direction(velocity: float, deadzone: float, positive: str, negative: str) -> str:
    if velocity > deadzone:
        return positive
    if velocity < -deadzone:
        return negative
    return DIRECTION_NEUTRAL


class HeadMotionHistory:
    """window_size: max samples retained (a fixed-size rolling buffer, never
        unbounded growth) -- oldest samples are discarded once full.
    smoothing_alpha: EMA weight applied to each incoming (yaw, pitch, roll)
        before it's stored, same idea/formula as gestures.py's
        _smooth_delta (1.0 = store raw values unchanged). Smooths sensor
        jitter before it ever enters the window, rather than trying to
        filter it back out of derived velocity/amplitude afterward.
    direction_deadzone_deg_per_s: velocity magnitude below this counts as
        DIRECTION_NEUTRAL rather than a real left/right/up/down drift --
        filters ordinary head micro-jitter from being reported as motion.
    """

    def __init__(
        self,
        window_size: int = DEFAULT_WINDOW_SIZE,
        smoothing_alpha: float = DEFAULT_SMOOTHING_ALPHA,
        direction_deadzone_deg_per_s: float = DEFAULT_DIRECTION_DEADZONE_DEG_PER_S,
    ) -> None:
        if window_size < 1:
            raise ValueError("window_size must be >= 1")
        self.window_size = window_size
        self.smoothing_alpha = smoothing_alpha
        self.direction_deadzone_deg_per_s = direction_deadzone_deg_per_s
        self._samples: deque[HeadMotionSample] = deque(maxlen=window_size)
        self._smoothed: tuple[float, float, float] | None = None

    @property
    def samples(self) -> tuple[HeadMotionSample, ...]:
        """The full current window, oldest first, as an immutable snapshot
        copy (not a live view into the internal deque). snapshot() reduces
        the window to aggregate features (velocity/delta/amplitude); a
        trajectory-shaped detector -- e.g. head_gestures/nod.py, which needs
        to find WHERE within the window pitch bottoms out and reverses, not
        just the window's net motion -- reads the raw samples directly
        instead."""
        return tuple(self._samples)

    def reset(self) -> None:
        """Clears the window and smoothing history -- e.g. when a face is
        lost and reacquired, so a stale pre-loss sample can't be treated as
        the "oldest" endpoint of a velocity calculation against a
        post-reacquisition sample."""
        self._samples.clear()
        self._smoothed = None

    def update(self, yaw: float, pitch: float, roll: float, timestamp: float) -> HeadMotionSnapshot:
        """Append one new pose sample and return the resulting snapshot.
        Smoothing (if smoothing_alpha < 1.0) is applied here, before the
        sample is stored -- every derived field in the returned snapshot is
        computed from already-smoothed values."""
        if self._smoothed is None or self.smoothing_alpha >= 1.0:
            smoothed = (yaw, pitch, roll)
        else:
            prev_yaw, prev_pitch, prev_roll = self._smoothed
            a = self.smoothing_alpha
            smoothed = (
                a * yaw + (1 - a) * prev_yaw,
                a * pitch + (1 - a) * prev_pitch,
                a * roll + (1 - a) * prev_roll,
            )
        self._smoothed = smoothed
        self._samples.append(HeadMotionSample(smoothed[0], smoothed[1], smoothed[2], timestamp))
        return self.snapshot()

    def snapshot(self) -> HeadMotionSnapshot | None:
        """The current window's derived state, or None if update() has
        never been called (or reset() was just called) -- distinct from the
        "insufficient time span" case below, which still returns a
        snapshot with zeroed velocity/delta/amplitude rather than None,
        since at least one real sample does exist."""
        if not self._samples:
            return None

        latest = self._samples[-1]
        oldest = self._samples[0]
        duration = latest.timestamp - oldest.timestamp

        if len(self._samples) < 2 or duration <= 0:
            return HeadMotionSnapshot(
                yaw=latest.yaw,
                pitch=latest.pitch,
                roll=latest.roll,
                yaw_velocity=0.0,
                pitch_velocity=0.0,
                roll_velocity=0.0,
                yaw_delta=0.0,
                pitch_delta=0.0,
                roll_delta=0.0,
                yaw_amplitude=0.0,
                pitch_amplitude=0.0,
                roll_amplitude=0.0,
                duration=0.0,
                sample_count=len(self._samples),
                yaw_direction=DIRECTION_NEUTRAL,
                pitch_direction=DIRECTION_NEUTRAL,
            )

        yaw_delta = latest.yaw - oldest.yaw
        pitch_delta = latest.pitch - oldest.pitch
        roll_delta = latest.roll - oldest.roll
        yaw_velocity = yaw_delta / duration
        pitch_velocity = pitch_delta / duration
        roll_velocity = roll_delta / duration

        yaws = [s.yaw for s in self._samples]
        pitches = [s.pitch for s in self._samples]
        rolls = [s.roll for s in self._samples]

        return HeadMotionSnapshot(
            yaw=latest.yaw,
            pitch=latest.pitch,
            roll=latest.roll,
            yaw_velocity=yaw_velocity,
            pitch_velocity=pitch_velocity,
            roll_velocity=roll_velocity,
            yaw_delta=yaw_delta,
            pitch_delta=pitch_delta,
            roll_delta=roll_delta,
            yaw_amplitude=max(yaws) - min(yaws),
            pitch_amplitude=max(pitches) - min(pitches),
            roll_amplitude=max(rolls) - min(rolls),
            duration=duration,
            sample_count=len(self._samples),
            yaw_direction=_direction(yaw_velocity, self.direction_deadzone_deg_per_s, DIRECTION_RIGHT, DIRECTION_LEFT),
            pitch_direction=_direction(pitch_velocity, self.direction_deadzone_deg_per_s, DIRECTION_UP, DIRECTION_DOWN),
        )
