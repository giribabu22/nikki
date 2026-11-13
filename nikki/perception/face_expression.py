"""Your facial expression, from the FaceMesh landmarks the camera loop
already computes every frame (gestures.py) -- no extra camera, model or
cost. For now: a smile. She learns your neutral face first (everyone's
resting mouth is different), then a smile held for SMILE_HOLD_S publishes
"user_smiled" -- at most once per SMILE_COOLDOWN_S -- and she brightens and
does a little happy hop back (emotion_rules / character_brain).

Only runs while hand/head control has the camera on; nothing is stored, and
nothing leaves the machine.

Measures (all scaled by the distance between the outer eye corners, so how
close you sit doesn't matter):
  width -- mouth corner to mouth corner; a smile widens the mouth
  lift  -- how far the corners sit above the upper lip's centre; a smile
           pulls them up, while opening the mouth to talk drops the lower
           lip only (so talking never reads as a smile)
"""
from __future__ import annotations

from dataclasses import dataclass

# FaceMesh indices (same topology gestures.py/head_pose.py use).
MOUTH_LEFT, MOUTH_RIGHT = 61, 291
UPPER_LIP = 13
EYE_LEFT_OUTER, EYE_RIGHT_OUTER = 33, 263

SMILE_HOLD_S = 0.7  # a passing twitch isn't a smile
SMILE_COOLDOWN_S = 120.0  # she smiles back, she doesn't keep reacting
_LEARN_FRAMES = 45  # ~1.5 s of your face before anything counts
_BASELINE_ALPHA = 0.02  # how fast your neutral face is re-learned (lighting, posture)
_WIDTH_GAIN = 0.10  # mouth this much wider than neutral (eye-distance units) ...
_LIFT_GAIN = 0.03  # ... or corners this much higher -- either, strongly enough
_SCORE_ON = 1.0  # combined score that counts as smiling
_SCORE_OFF = 0.6  # and that ends it (hysteresis: no flicker at the edge)


@dataclass(frozen=True)
class MouthShape:
    width: float  # mouth width / eye distance
    lift: float  # corner height above the upper lip's centre / eye distance (up = positive)


def mouth_shape(landmarks) -> MouthShape | None:
    """The mouth's shape from one frame's FaceMesh landmarks, or None if
    they're unusable."""
    try:
        def point(i):
            return landmarks[i].x, landmarks[i].y

        lx, ly = point(MOUTH_LEFT)
        rx, ry = point(MOUTH_RIGHT)
        _ux, uy = point(UPPER_LIP)
        ex1, ey1 = point(EYE_LEFT_OUTER)
        ex2, ey2 = point(EYE_RIGHT_OUTER)
    except (IndexError, AttributeError, TypeError):
        return None
    eyes = ((ex2 - ex1) ** 2 + (ey2 - ey1) ** 2) ** 0.5
    if eyes <= 1e-6:
        return None
    width = ((rx - lx) ** 2 + (ry - ly) ** 2) ** 0.5 / eyes
    corners_y = (ly + ry) / 2
    return MouthShape(width=width, lift=(uy - corners_y) / eyes)  # image y grows downward


class ExpressionTracker:
    """Feed it every frame's landmarks (update); it returns the events to
    publish. One instance per camera session."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._frames = 0
        self._neutral: MouthShape | None = None
        self._smiling = False
        self._smile_since: float | None = None
        self._last_event_at = float("-inf")
        self.score = 0.0

    def _score(self, shape: MouthShape) -> float:
        """1.0 = smiling: a clearly wider mouth, clearly lifted corners, or a
        good share of both."""
        wider = (shape.width - self._neutral.width) / _WIDTH_GAIN
        lifted = (shape.lift - self._neutral.lift) / _LIFT_GAIN
        return max(0.0, wider, lifted, 0.6 * (wider + lifted))

    def update(self, landmarks, now: float) -> list[str]:
        shape = mouth_shape(landmarks) if landmarks is not None else None
        if shape is None:
            self._smile_since = None
            return []
        self._frames += 1
        if self._neutral is None:
            self._neutral = shape
        if self._frames <= _LEARN_FRAMES:
            self._learn(shape, alpha=1.0 / self._frames)
            return []
        self.score = self._score(shape)
        if self._smiling:
            if self.score < _SCORE_OFF:
                self._smiling = False
                self._smile_since = None
            return []
        if self.score >= _SCORE_ON:
            if self._smile_since is None:
                self._smile_since = now
            if now - self._smile_since >= SMILE_HOLD_S:
                self._smiling = True
                if now - self._last_event_at >= SMILE_COOLDOWN_S:
                    self._last_event_at = now
                    return ["user_smiled"]
            return []
        self._smile_since = None
        if self.score < _SCORE_OFF:
            self._learn(shape, alpha=_BASELINE_ALPHA)  # only a resting face teaches "neutral"
        return []

    def _learn(self, shape: MouthShape, alpha: float) -> None:
        n = self._neutral
        self._neutral = MouthShape(
            width=n.width + alpha * (shape.width - n.width),
            lift=n.lift + alpha * (shape.lift - n.lift),
        )
