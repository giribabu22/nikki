"""Your facial expression, from the FaceMesh landmarks the camera loop
already computes every frame (gestures.py) -- no extra camera, model or
cost. Learns your neutral face first (everyone's resting mouth and eye
openness are different), then recognizes:
  - "user_smiled": widened/lifted mouth corners held for SMILE_HOLD_S
  - "user_sad": sustained downturned mouth corners while not talking
  - "user_tired": sustained droopy/narrowed eyelids longer than a blink

Only runs while hand/head control has the camera on; nothing is stored, and
nothing leaves the machine.
"""
from __future__ import annotations

from dataclasses import dataclass

MOUTH_LEFT, MOUTH_RIGHT = 61, 291
UPPER_LIP, LOWER_LIP = 13, 14
EYE_LEFT_OUTER, EYE_RIGHT_OUTER = 33, 263
LEFT_EYE_INNER, RIGHT_EYE_INNER = 133, 362
LEFT_EYE_TOP, LEFT_EYE_BOTTOM = 159, 145
RIGHT_EYE_TOP, RIGHT_EYE_BOTTOM = 386, 374

SMILE_HOLD_S = 0.7
SMILE_COOLDOWN_S = 120.0
SAD_HOLD_S = 1.2
TIRED_HOLD_S = 1.6
EXPRESSION_COOLDOWN_S = 180.0
_LEARN_FRAMES = 45
_BASELINE_ALPHA = 0.02
_WIDTH_GAIN = 0.10
_LIFT_GAIN = 0.03
_SAD_LIFT_DROP = 0.018
_TALK_GAP_MAX = 0.12
_TIRED_EAR_RATIO = 0.65
_EAR_RECOVER_RATIO = 0.78
_MIN_VALID_EAR = 0.08
_SCORE_ON = 1.0
_SCORE_OFF = 0.6


@dataclass(frozen=True)
class MouthShape:
    width: float
    lift: float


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
    return MouthShape(width=width, lift=(uy - corners_y) / eyes)


def lip_gap(landmarks) -> float | None:
    """Vertical inner-lip gap normalized by inter-ocular distance."""
    try:
        uy = landmarks[UPPER_LIP].y
        dy = landmarks[LOWER_LIP].y
        ex1, ey1 = landmarks[EYE_LEFT_OUTER].x, landmarks[EYE_LEFT_OUTER].y
        ex2, ey2 = landmarks[EYE_RIGHT_OUTER].x, landmarks[EYE_RIGHT_OUTER].y
    except (IndexError, AttributeError, TypeError):
        return None
    eyes = ((ex2 - ex1) ** 2 + (ey2 - ey1) ** 2) ** 0.5
    if eyes <= 1e-6:
        return None
    return max(0.0, (dy - uy) / eyes)


def eye_openness(landmarks) -> float | None:
    """Mean eye aspect ratio (vertical lid opening / horizontal span) across
    both eyes, or None if eye landmarks aren't populated (e.g. minimal mocks)."""
    try:
        ratios = []
        for outer_i, inner_i, top_i, bot_i in (
            (EYE_LEFT_OUTER, LEFT_EYE_INNER, LEFT_EYE_TOP, LEFT_EYE_BOTTOM),
            (EYE_RIGHT_OUTER, RIGHT_EYE_INNER, RIGHT_EYE_TOP, RIGHT_EYE_BOTTOM),
        ):
            ox, oy = landmarks[outer_i].x, landmarks[outer_i].y
            ix, iy = landmarks[inner_i].x, landmarks[inner_i].y
            tx, ty = landmarks[top_i].x, landmarks[top_i].y
            bx, by = landmarks[bot_i].x, landmarks[bot_i].y
            span = ((ix - ox) ** 2 + (iy - oy) ** 2) ** 0.5
            open_h = ((bx - tx) ** 2 + (by - ty) ** 2) ** 0.5
            if span > 1e-6:
                ratios.append(open_h / span)
        if not ratios:
            return None
        ear = sum(ratios) / len(ratios)
        return ear if ear > 0.0 else None
    except (IndexError, AttributeError, TypeError):
        return None


class ExpressionTracker:
    """Feed it every frame's landmarks (update); it returns the events to
    publish. One instance per camera session."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._frames = 0
        self._neutral: MouthShape | None = None
        self._neutral_ear: float | None = None
        self._smiling = False
        self._sad = False
        self._tired = False
        self._smile_since: float | None = None
        self._sad_since: float | None = None
        self._tired_since: float | None = None
        self._last_event_at = float("-inf")
        self._last_sad_at = float("-inf")
        self._last_tired_at = float("-inf")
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
            self._sad_since = None
            self._tired_since = None
            return []
        ear = eye_openness(landmarks)
        gap = lip_gap(landmarks)

        self._frames += 1
        if self._neutral is None:
            self._neutral = shape
        if ear is not None and self._neutral_ear is None:
            self._neutral_ear = ear

        if self._frames <= _LEARN_FRAMES:
            self._learn(shape, alpha=1.0 / self._frames)
            if ear is not None and self._neutral_ear is not None:
                self._neutral_ear += (1.0 / self._frames) * (ear - self._neutral_ear)
            return []

        events: list[str] = []
        self.score = self._score(shape)
        if self._smiling:
            if self.score < _SCORE_OFF:
                self._smiling = False
                self._smile_since = None
        elif self.score >= _SCORE_ON:
            if self._smile_since is None:
                self._smile_since = now
            if now - self._smile_since >= SMILE_HOLD_S:
                self._smiling = True
                if now - self._last_event_at >= SMILE_COOLDOWN_S:
                    self._last_event_at = now
                    events.append("user_smiled")
        else:
            self._smile_since = None

        # Sad expression: sustained corner drop while mouth stays mostly closed
        is_downturned = (
            self.score < _SCORE_OFF
            and (self._neutral.lift - shape.lift) >= _SAD_LIFT_DROP
            and (gap is None or gap < _TALK_GAP_MAX)
        )
        if self._sad:
            if not is_downturned:
                self._sad = False
                self._sad_since = None
        elif is_downturned:
            if self._sad_since is None:
                self._sad_since = now
            elif now - self._sad_since >= SAD_HOLD_S:
                self._sad = True
                if now - self._last_sad_at >= EXPRESSION_COOLDOWN_S:
                    self._last_sad_at = now
                    events.append("user_sad")
        else:
            self._sad_since = None

        # Tired expression: sustained heavy eyelids longer than a blink
        if ear is not None and self._neutral_ear is not None and self._neutral_ear >= _MIN_VALID_EAR:
            if self._tired:
                if ear >= _EAR_RECOVER_RATIO * self._neutral_ear:
                    self._tired = False
                    self._tired_since = None
            elif ear <= _TIRED_EAR_RATIO * self._neutral_ear:
                if self._tired_since is None:
                    self._tired_since = now
                elif now - self._tired_since >= TIRED_HOLD_S:
                    self._tired = True
                    if now - self._last_tired_at >= EXPRESSION_COOLDOWN_S:
                        self._last_tired_at = now
                        events.append("user_tired")
            else:
                self._tired_since = None
                self._neutral_ear += _BASELINE_ALPHA * (ear - self._neutral_ear)

        if self.score < _SCORE_OFF and not is_downturned:
            self._learn(shape, alpha=_BASELINE_ALPHA)
        return events

    def _learn(self, shape: MouthShape, alpha: float) -> None:
        n = self._neutral
        self._neutral = MouthShape(
            width=n.width + alpha * (shape.width - n.width),
            lift=n.lift + alpha * (shape.lift - n.lift),
        )
