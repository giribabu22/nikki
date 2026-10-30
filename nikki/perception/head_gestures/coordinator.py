"""Live orchestration layer, wiring the pure nod.py/shake.py detectors to a
streaming HeadMotionHistory and turning their per-window verdicts into
edge-triggered, cooldown-debounced GestureEvents:

    extract_head_pose() (per frame, caller's job)
        |
        v
    HeadGestureCoordinator.update(yaw, pitch, roll, timestamp)
        |
        v
    HeadMotionHistory.update() -- append the sample, keep the rolling window
        |
        v
    evaluate_nod() / evaluate_shake() -- "does this window's trajectory
        |                                 look like a nod/shake?"
        v
    conflict resolution -- can't both fire from the same window
        |
        v
    GestureStateMachine (one per gesture channel) -- "should this count as
        |                                              a NEW event right now?"
        v
    GestureEvent(s), + semantic debug_log.log(), returned to the caller

This module owns the "should this count as a new gesture right now" policy;
it deliberately does not decide cursor movement or execute any action --
same separation nod.py/shake.py's own docstrings describe (a detector's job
is "does this trajectory look like a nod", not "should an action fire right
now"). It is also not wired into gestures.py's `_run` loop yet -- same
"standalone building block until an actual caller needs it" posture
head_pose.py/head_motion_history.py/nod.py/shake.py already take (see
docs/gesture-system-audit.md's "don't force integration prematurely"
pattern). A caller integrating this into `_run` would call `update()` once
per processed frame with the same FaceMesh-derived pose already being
computed for head-steered cursor control.

Edge-triggering design (why confidence is pinned to 1.0/0.0 rather than
passed through to GestureStateMachine as-is): nod.py/shake.py already do
their own confidence-based accept/reject at NOD_CONFIDENCE_THRESHOLD /
SHAKE_CONFIDENCE_THRESHOLD (both CONFIDENCE_CANDIDATE, 0.8) -- is_nod/
is_shake is already a fully-vetted "yes, count this" decision, not a raw
score that still needs qualifying. GestureStateMachine's own tier
boundaries are fixed module constants (OBSERVE 0.6 / CANDIDATE 0.8 /
EXECUTE 0.9) tuned for a source that reports a single continuously-varying
confidence needing its own tiering (e.g. a hand gesture whose recognition
score climbs as a pose is held); feeding a nod's 0.8-1.0 confidence through
that same EXECUTE=0.9 gate would silently drop every nod the detector
itself already confirmed but scored between 0.8 and 0.9 (most of them,
per nod.py's own DEFAULT_CONFIG weighting -- an "ideal" nod scores well
under 1.0). So `present` (is_nod / is_shake) is treated as the edge signal
GestureStateMachine cares about, and confidence is pinned to 1.0 while
present so the very first present=True step always reaches ACTION
immediately (one clean fire), with cooldown then doing the debounce work
for however many subsequent frames the same physical gesture keeps the
window's shape classified as a candidate. `present=False` (window no
longer classifies as a nod/shake -- the normal, common case once the
gesture's samples age out of the window) resets straight to IDLE per
GestureStateMachine's own "lost input" priority, which is exactly the
"ready for the next gesture" state we want.

Known edge case, left as a tuning knob rather than solved structurally
(matching this codebase's stated posture toward these thresholds --
"defaults are starting points... expect real-world tuning"): if a single
physical gesture's window classification outlives cooldown_steps (e.g. an
unusually slow, near-max-duration nod whose shape stays in the rolling
window across many frames), the state machine can re-fire ACTION a second
time once cooldown expires while `present` is still True. Default cooldown
values below are picked generously relative to each detector's
ideal_duration_s specifically to make this rare in practice.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from nikki.core import debug_log
from nikki.perception.gesture_event import GESTURE_NOD, GESTURE_SHAKE, SOURCE_HEAD, GestureEvent
from nikki.perception.gesture_state import GestureState, GestureStateMachine
from nikki.perception.head_gestures.nod import DEFAULT_CONFIG as DEFAULT_NOD_CONFIG
from nikki.perception.head_gestures.nod import NodConfig, evaluate_nod
from nikki.perception.head_gestures.shake import DEFAULT_CONFIG as DEFAULT_SHAKE_CONFIG
from nikki.perception.head_gestures.shake import ShakeConfig, evaluate_shake
from nikki.perception.head_motion_history import DEFAULT_WINDOW_SIZE, HeadMotionHistory

# ~24 steps at a 30fps step rate covers nod's ideal_duration_s (0.5s) and
# shake's (0.7s) several times over, so a single physical gesture normally
# finishes (and its samples age out of the window) well before cooldown
# would expire and risk a second ACTION -- see module docstring's "known
# edge case" note.
DEFAULT_NOD_COOLDOWN_STEPS = 24
DEFAULT_SHAKE_COOLDOWN_STEPS = 24

# How much higher one gesture's confidence must be than the other's, when a
# single window improbably satisfies both evaluate_nod and evaluate_shake
# (see module docstring section 10.4 / _resolve_conflict below), before
# it's trusted as "clearly the winner" rather than rejected as ambiguous.
DEFAULT_AMBIGUITY_MARGIN = 0.05


@dataclass(frozen=True)
class HeadGestureCoordinatorConfig:
    history_window_size: int = DEFAULT_WINDOW_SIZE
    nod_config: NodConfig = DEFAULT_NOD_CONFIG
    shake_config: ShakeConfig = DEFAULT_SHAKE_CONFIG
    nod_cooldown_steps: int = DEFAULT_NOD_COOLDOWN_STEPS
    shake_cooldown_steps: int = DEFAULT_SHAKE_COOLDOWN_STEPS
    ambiguity_margin: float = DEFAULT_AMBIGUITY_MARGIN


DEFAULT_CONFIG = HeadGestureCoordinatorConfig()


def _resolve_conflict(
    nod_candidate: bool, nod_confidence: float, shake_candidate: bool, shake_confidence: float, margin: float
) -> tuple[bool, bool]:
    """Day 10.4's conflict rule: a single window is not allowed to count as
    both a nod and a shake candidate. In practice evaluate_nod's and
    evaluate_shake's purity gates (pitch must dominate yaw/roll by
    purity_margin, and vice versa) already make both being True
    simultaneously essentially impossible -- pitch > 1.3*yaw and
    yaw > 1.3*pitch can't both hold for non-negative amplitudes -- so this
    is a defensive backstop (e.g. against future config changes that weaken
    those margins), not the primary mechanism. When it does trigger: the
    clearly higher-confidence gesture wins; too close to call is rejected
    outright rather than guessed."""
    if not (nod_candidate and shake_candidate):
        return nod_candidate, shake_candidate
    if abs(nod_confidence - shake_confidence) < margin:
        return False, False
    if nod_confidence > shake_confidence:
        return True, False
    return False, True


@dataclass
class HeadGestureCoordinator:
    """One instance per tracked head (today, always one -- a single-user
    desktop assistant). Owns the rolling HeadMotionHistory window plus one
    GestureStateMachine per gesture channel (nod, shake), so nod and shake
    edge-trigger/cooldown completely independently of each other."""

    config: HeadGestureCoordinatorConfig = field(default_factory=lambda: DEFAULT_CONFIG)
    _history: HeadMotionHistory = field(init=False)
    _nod_machine: GestureStateMachine = field(init=False)
    _shake_machine: GestureStateMachine = field(init=False)

    def __post_init__(self) -> None:
        self._history = HeadMotionHistory(window_size=self.config.history_window_size)
        self._nod_machine = GestureStateMachine(cooldown_steps=self.config.nod_cooldown_steps)
        self._shake_machine = GestureStateMachine(cooldown_steps=self.config.shake_cooldown_steps)

    def reset(self) -> None:
        """Clears all tracked history/state -- e.g. when a face is lost and
        reacquired, so a stale pre-loss trajectory can't blend with
        post-reacquisition samples (same reasoning as
        HeadMotionHistory.reset() itself)."""
        self._history.reset()
        self._nod_machine = GestureStateMachine(cooldown_steps=self.config.nod_cooldown_steps)
        self._shake_machine = GestureStateMachine(cooldown_steps=self.config.shake_cooldown_steps)

    @property
    def nod_state(self) -> GestureState:
        return self._nod_machine.state

    @property
    def shake_state(self) -> GestureState:
        return self._shake_machine.state

    def update(self, yaw: float, pitch: float, roll: float, timestamp: float) -> list[GestureEvent]:
        """Advance by one processed frame's head pose. Returns the
        GestureEvents that fired THIS step (almost always empty; at most one
        NOD or one SHAKE, never both -- see _resolve_conflict). Every fired
        event is also recorded via debug_log.log("gesture", ...), matching
        gestures.py's existing hand-gesture logging: only at the point a
        discrete gesture actually confirms, never once per frame."""
        self._history.update(yaw, pitch, roll, timestamp)
        samples = self._history.samples

        nod_eval = evaluate_nod(samples, self.config.nod_config)
        shake_eval = evaluate_shake(samples, self.config.shake_config)

        nod_candidate, shake_candidate = _resolve_conflict(
            nod_eval.is_nod, nod_eval.confidence, shake_eval.is_shake, shake_eval.confidence, self.config.ambiguity_margin
        )

        events: list[GestureEvent] = []

        nod_state = self._nod_machine.step(present=nod_candidate, confidence=1.0 if nod_candidate else 0.0)
        if nod_state is GestureState.ACTION:
            event = GestureEvent(
                source=SOURCE_HEAD, gesture=GESTURE_NOD, timestamp=timestamp, confidence=nod_eval.confidence
            )
            events.append(event)
            debug_log.log("gesture", source=SOURCE_HEAD, gesture=GESTURE_NOD, confidence=round(nod_eval.confidence, 2))

        shake_state = self._shake_machine.step(present=shake_candidate, confidence=1.0 if shake_candidate else 0.0)
        if shake_state is GestureState.ACTION:
            event = GestureEvent(
                source=SOURCE_HEAD, gesture=GESTURE_SHAKE, timestamp=timestamp, confidence=shake_eval.confidence
            )
            events.append(event)
            debug_log.log(
                "gesture", source=SOURCE_HEAD, gesture=GESTURE_SHAKE, confidence=round(shake_eval.confidence, 2)
            )

        return events
