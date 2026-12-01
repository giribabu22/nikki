"""Temporal Wink, Double-Blink, and Eye-Closure gesture detection for hands-free control.

Distinguishes:
1. Intentional Right Wink (0.16s - 0.65s) -> Left Click
2. Sustained Right Wink (> 0.70s) -> Click & Drag (release when eye opens)
3. Intentional Left Wink (0.16s - 0.65s) -> Right Click
4. Double Blink (two quick intentional blinks within 0.45s) -> Double Click
5. Emergency Pause (both eyes closed continuously for >= 1.5s) -> Pause tracking

Normal involuntary blinks (~0.1s single blink) do not trigger actions.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from nikki.perception.aircursor_settings import AirCursorSettings
from nikki.perception.eyes.eye_state import EyeState
from nikki.perception.gesture_event import (
    GESTURE_DOUBLE_BLINK,
    GESTURE_DRAG_END,
    GESTURE_DRAG_START,
    GESTURE_EMERGENCY_PAUSE,
    GESTURE_WINK_LEFT,
    GESTURE_WINK_RIGHT,
)


@dataclass(frozen=True)
class WinkEvent:
    action: str  # "left_click", "right_click", "double_click", "drag_start", "drag_end", "emergency_pause"
    gesture: str  # GESTURE_*
    duration_s: float
    timestamp: float
    confidence: float


class WinkBlinkDetector:
    """Evaluates temporal eye openness state to detect deliberate winks and blinks."""

    def __init__(self, settings: Optional[AirCursorSettings] = None):
        self.settings = settings or AirCursorSettings()
        self.reset()

    def reset(self) -> None:
        self._right_closed_since: Optional[float] = None
        self._left_closed_since: Optional[float] = None
        self._both_closed_since: Optional[float] = None
        self._last_blink_end: Optional[float] = None
        self._drag_active: bool = False
        self._emergency_pause_fired: bool = False

    def update(self, state: EyeState, now: Optional[float] = None) -> List[WinkEvent]:
        timestamp = state.timestamp if now is None else now
        events: List[WinkEvent] = []

        if not self.settings.hands_free_enabled:
            return events

        # Confidence margin filter: avoid borderline noisy frames
        if state.confidence < 0.20:
            return events

        left_open = state.left_open
        right_open = state.right_open

        # Both eyes closed (Blink or Emergency Pause)
        if not left_open and not right_open:
            # If not in drag, cancel single-eye winks
            if not self._drag_active:
                self._right_closed_since = None
                self._left_closed_since = None

            if self._both_closed_since is None:
                self._both_closed_since = timestamp

            both_duration = timestamp - self._both_closed_since
            if (
                self.settings.emergency_pause_enabled
                and both_duration >= self.settings.emergency_pause_s
                and not self._emergency_pause_fired
            ):
                self._emergency_pause_fired = True
                events.append(
                    WinkEvent(
                        action="emergency_pause",
                        gesture=GESTURE_EMERGENCY_PAUSE,
                        duration_s=both_duration,
                        timestamp=timestamp,
                        confidence=state.confidence,
                    )
                )
            return events

        # If both eyes were closed and are now open (or at least one opened)
        if self._both_closed_since is not None:
            both_duration = timestamp - self._both_closed_since
            self._both_closed_since = None
            self._emergency_pause_fired = False

            if (
                self.settings.double_blink_enabled
                and self.settings.blink_min_s <= both_duration <= self.settings.blink_max_s
            ):
                if (
                    self._last_blink_end is not None
                    and (timestamp - self._last_blink_end) <= self.settings.double_blink_window_s
                ):
                    events.append(
                        WinkEvent(
                            action="double_click",
                            gesture=GESTURE_DOUBLE_BLINK,
                            duration_s=both_duration,
                            timestamp=timestamp,
                            confidence=state.confidence,
                        )
                    )
                    self._last_blink_end = None  # Consume double blink
                else:
                    self._last_blink_end = timestamp

        # Right eye closed, Left eye open (Right Wink / Drag)
        if not right_open and left_open:
            self._left_closed_since = None
            if self._right_closed_since is None:
                self._right_closed_since = timestamp

            duration = timestamp - self._right_closed_since

            # Drag start threshold
            if (
                self.settings.wink_click_enabled
                and duration >= self.settings.wink_drag_hold_s
                and not self._drag_active
            ):
                self._drag_active = True
                events.append(
                    WinkEvent(
                        action="drag_start",
                        gesture=GESTURE_DRAG_START,
                        duration_s=duration,
                        timestamp=timestamp,
                        confidence=state.confidence,
                    )
                )

        # Right eye re-opened
        elif right_open and (self._right_closed_since is not None or self._drag_active):
            duration = (
                timestamp - self._right_closed_since
                if self._right_closed_since is not None
                else 0.0
            )
            self._right_closed_since = None

            if self._drag_active:
                self._drag_active = False
                events.append(
                    WinkEvent(
                        action="drag_end",
                        gesture=GESTURE_DRAG_END,
                        duration_s=duration,
                        timestamp=timestamp,
                        confidence=state.confidence,
                    )
                )
            elif (
                self.settings.wink_click_enabled
                and self.settings.wink_min_s <= duration <= self.settings.wink_max_s
            ):
                events.append(
                    WinkEvent(
                        action=self.settings.right_wink_action,
                        gesture=GESTURE_WINK_RIGHT,
                        duration_s=duration,
                        timestamp=timestamp,
                        confidence=state.confidence,
                    )
                )

        # Left eye closed, Right eye open (Left Wink)
        if not left_open and right_open:
            if not self._drag_active:
                self._right_closed_since = None
            if self._left_closed_since is None:
                self._left_closed_since = timestamp

        # Left eye re-opened
        elif left_open and self._left_closed_since is not None:
            duration = timestamp - self._left_closed_since
            self._left_closed_since = None

            if (
                self.settings.wink_click_enabled
                and self.settings.wink_min_s <= duration <= self.settings.wink_max_s
            ):
                events.append(
                    WinkEvent(
                        action=self.settings.left_wink_action,
                        gesture=GESTURE_WINK_LEFT,
                        duration_s=duration,
                        timestamp=timestamp,
                        confidence=state.confidence,
                    )
                )

        return events
