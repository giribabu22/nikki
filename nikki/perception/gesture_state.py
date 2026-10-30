"""Generic gesture lifecycle state machine:

    IDLE -> TRACKING -> TARGETING -> READY -> ACTION -> COOLDOWN -> IDLE

This is deliberately NOT wired into GestureController's existing hand-pinch
pipeline (see gestures.py) -- that pipeline already has its own proven
hysteresis/debounce/cooldown machinery (_pinch_active's Schmitt trigger,
frame-count streaks, _CLICK_COOLDOWN) tuned specifically for pinch geometry,
and duplicating it here would just be a second, less-tested mechanism doing
the same job (see docs/gesture-system-audit.md section 7). This module is
the generic engine the audit's section 8 flagged as a real, non-duplicative
gap: a single confidence-tier-driven lifecycle any FUTURE gesture source
(head nod/shake, eye gaze, or a later hand-gesture rewrite) can drive off a
single 0-1 confidence score, without each source reinventing its own
debounce/cooldown scheme from scratch.

State meanings:
    IDLE      no input present.
    TRACKING  input present, but recognition confidence is still low
              (< CONFIDENCE_OBSERVE) -- e.g. a hand is visible but not yet
              holding a recognizable shape.
    TARGETING confidence has risen into the "candidate" band
              (OBSERVE <= confidence < CANDIDATE) -- something gesture-like
              is happening but isn't yet trustworthy enough to act on.
    READY     confidence is in the "candidate" band proper
              (CANDIDATE <= confidence < EXECUTE) -- a strong candidate, one
              step short of firing.
    ACTION    confidence has crossed EXECUTE -- the action fires this step.
    COOLDOWN  the step(s) immediately after ACTION, during which a new
              action cannot fire even at high confidence -- this is what
              stops a single sustained high-confidence gesture from firing
              on every consecutive step (see module docstring on
              _CLICK_COOLDOWN in gestures.py for the same idea applied to
              pinch clicks specifically).

Thresholds follow the plan's confidence bands: <60% ignore (stays
IDLE/TRACKING), 60-80% observe (TARGETING), 80-90% candidate (READY),
>90% execute (ACTION).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class GestureState(str, Enum):
    IDLE = "IDLE"
    TRACKING = "TRACKING"
    TARGETING = "TARGETING"
    READY = "READY"
    ACTION = "ACTION"
    COOLDOWN = "COOLDOWN"


CONFIDENCE_OBSERVE = 0.6
CONFIDENCE_CANDIDATE = 0.8
CONFIDENCE_EXECUTE = 0.9

DEFAULT_COOLDOWN_STEPS = 12  # ~0.4s at a 30fps step rate, matching gestures.py's _CLICK_COOLDOWN in spirit


def _tier_for(confidence: float) -> GestureState:
    """Confidence -> the tracking/targeting/ready/action tier it maps to,
    ignoring cooldown -- a pure lookup, split out from GestureStateMachine.step
    so the confidence-band boundaries are unit-testable on their own."""
    if confidence >= CONFIDENCE_EXECUTE:
        return GestureState.ACTION
    if confidence >= CONFIDENCE_CANDIDATE:
        return GestureState.READY
    if confidence >= CONFIDENCE_OBSERVE:
        return GestureState.TARGETING
    return GestureState.TRACKING


@dataclass
class GestureStateMachine:
    """One instance per gesture "channel" you want a lifecycle for (e.g. one
    per hand, or one per gaze target) -- state is per-instance, not global.

    cooldown_steps: how many step() calls after an ACTION before a new
        action can fire again, even if confidence stays at/above
        CONFIDENCE_EXECUTE the whole time. Configurable per channel since
        different gesture types may want different cooldown lengths (a
        drag-hold shouldn't necessarily cool down the same as a discrete
        click) -- callers needing that today should still prefer
        gestures.py's existing per-gesture cooldowns until this module is
        actually wired to a real source (see module docstring)."""

    cooldown_steps: int = DEFAULT_COOLDOWN_STEPS
    state: GestureState = GestureState.IDLE
    _cooldown_remaining: int = 0

    def step(self, present: bool, confidence: float) -> GestureState:
        """Advance the machine by one input sample (e.g. one processed
        camera frame) and return the resulting state. `present` takes
        priority over `confidence` -- a lost input resets to IDLE
        immediately regardless of any in-progress cooldown, same reasoning
        as gestures.py's hand-loss branch resetting every streak/active flag
        at once rather than letting stale state linger."""
        if not present:
            self.state = GestureState.IDLE
            self._cooldown_remaining = 0
            return self.state

        if self._cooldown_remaining > 0:
            self._cooldown_remaining -= 1
            self.state = GestureState.COOLDOWN if self._cooldown_remaining > 0 else GestureState.TRACKING
            return self.state

        self.state = _tier_for(confidence)
        if self.state is GestureState.ACTION:
            self._cooldown_remaining = self.cooldown_steps
        return self.state
