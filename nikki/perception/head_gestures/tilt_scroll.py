"""Head tilt continuous scrolling controller.

Translates vertical head pitch into smooth, continuous mouse scrolling:
- Tilt head up (positive pitch) -> scroll up.
- Tilt head down (negative pitch) -> scroll down.
- Beyond deadzone/threshold, scrolling speed scales non-linearly with angle.
- Rate-limited to emit smooth scrolling ticks without overloading the OS event queue.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from nikki.perception.aircursor_settings import AirCursorSettings


@dataclass(frozen=True)
class TiltScrollEvent:
    units: int  # Positive for scroll up, negative for scroll down
    pitch_deg: float
    timestamp: float


class HeadTiltScrollController:
    """Computes continuous scrolling units from head pitch angle."""

    def __init__(self, settings: Optional[AirCursorSettings] = None):
        self.settings = settings or AirCursorSettings()
        self._last_scroll_time: float = 0.0

    def reset(self) -> None:
        self._last_scroll_time = 0.0

    def update(self, pitch_deg: float, now: float) -> Optional[TiltScrollEvent]:
        """Evaluates pitch angle and returns scroll event if threshold is exceeded and throttled."""
        if not self.settings.hands_free_enabled or not self.settings.tilt_scroll_enabled:
            return None

        threshold = self.settings.tilt_scroll_pitch_deg
        abs_pitch = abs(pitch_deg)

        if abs_pitch < threshold:
            return None

        # Check throttle interval
        if (now - self._last_scroll_time) < self.settings.tilt_scroll_interval_s:
            return None

        excess = abs_pitch - threshold
        # Scale speed with angle: small excess = 1 unit, large excess = faster continuous scrolling
        multiplier = self.settings.tilt_scroll_speed
        base_units = 1 + int(min(6, excess / 3.0))
        scaled_units = max(1, int(round(base_units * multiplier)))

        # Positive pitch is looking UP (scroll up), negative pitch is looking DOWN (scroll down)
        direction = 1 if pitch_deg > 0 else -1
        units = direction * scaled_units

        self._last_scroll_time = now
        return TiltScrollEvent(units=units, pitch_deg=pitch_deg, timestamp=now)
