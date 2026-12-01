"""Mouth opening gesture detector for hands-free computer control.

Measures vertical lip separation relative to eye-corner distance:
- Deliberate mouth opening (vertical separation exceeds threshold) held for >0.25s.
- When mouth closes, emits mouth click event.
- Prevents normal speech/talking twitches from false-triggering by requiring deliberate opening width/gap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from nikki.perception.aircursor_settings import AirCursorSettings
from nikki.perception.gesture_event import GESTURE_MOUTH_OPEN


# FaceMesh landmarks
UPPER_LIP = 13
LOWER_LIP = 14
EYE_LEFT_OUTER = 33
EYE_RIGHT_OUTER = 263


@dataclass(frozen=True)
class MouthEvent:
    action: str  # "click"
    gesture: str  # GESTURE_MOUTH_OPEN
    duration_s: float
    timestamp: float
    confidence: float


class MouthGestureDetector:
    """Detects deliberate mouth open-and-close actions."""

    def __init__(self, settings: Optional[AirCursorSettings] = None):
        self.settings = settings or AirCursorSettings()
        self.reset()

    def reset(self) -> None:
        self._open_since: Optional[float] = None
        self._max_ratio: float = 0.0

    def update(self, landmarks, now: float) -> Optional[MouthEvent]:
        if not self.settings.hands_free_enabled or not self.settings.mouth_click_enabled:
            return None

        if landmarks is None:
            self._open_since = None
            return None

        try:
            ux, uy = landmarks[UPPER_LIP].x, landmarks[UPPER_LIP].y
            lx, ly = landmarks[LOWER_LIP].x, landmarks[LOWER_LIP].y
            e1x, e1y = landmarks[EYE_LEFT_OUTER].x, landmarks[EYE_LEFT_OUTER].y
            e2x, e2y = landmarks[EYE_RIGHT_OUTER].x, landmarks[EYE_RIGHT_OUTER].y
        except (IndexError, AttributeError, TypeError):
            return None

        eye_dist = math.hypot(e2x - e1x, e2y - e1y)
        if eye_dist <= 1e-5:
            return None

        lip_dist = math.hypot(lx - ux, ly - uy)
        ratio = lip_dist / eye_dist

        threshold = self.settings.mouth_open_threshold

        # Mouth is open
        if ratio >= threshold:
            if self._open_since is None:
                self._open_since = now
                self._max_ratio = ratio
            else:
                self._max_ratio = max(self._max_ratio, ratio)
            return None

        # Mouth just closed after being open
        if self._open_since is not None:
            duration = now - self._open_since
            self._open_since = None

            # Deliberate hold duration: longer than a speech syllable twitch, shorter than yawning
            if self.settings.mouth_hold_s <= duration <= 1.2:
                confidence = min(1.0, self._max_ratio / (threshold * 1.5))
                return MouthEvent(
                    action="left_click",
                    gesture=GESTURE_MOUTH_OPEN,
                    duration_s=duration,
                    timestamp=now,
                    confidence=confidence,
                )

        return None
