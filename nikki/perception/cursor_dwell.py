"""Dwell click controller for head-steered OS mouse cursor.

When the user moves the cursor over an element and holds steady:
- Tracks distance from anchor point (default radius 26px).
- Generates dwell progress from 0.0 to 1.0 (for circular progress indicators).
- When progress reaches 1.0 (dwell duration satisfied), triggers an automatic left click.
- Enforces a post-click cooldown until the user moves outside the anchor radius.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from nikki.perception.aircursor_settings import AirCursorSettings


@dataclass(frozen=True)
class CursorDwellEvent:
    event_type: str  # "progress", "click", "reset"
    progress: float  # 0.0 to 1.0
    position: tuple[int, int]
    duration_s: float
    timestamp: float


class CursorDwellController:
    """Monitors cursor stability and triggers automatic dwell clicks with progress feedback."""

    def __init__(self, settings: Optional[AirCursorSettings] = None):
        self.settings = settings or AirCursorSettings()
        self.reset()

    def reset(self) -> None:
        self._anchor_pos: Optional[tuple[int, int]] = None
        self._start_time: Optional[float] = None
        self._click_fired: bool = False
        self._last_progress: float = 0.0

    def update(self, pos: tuple[int, int], now: float) -> Optional[CursorDwellEvent]:
        """Call every frame with current cursor position (x, y) and monotonic timestamp."""
        if not self.settings.hands_free_enabled or not self.settings.dwell_click_enabled:
            if self._anchor_pos is not None:
                self.reset()
            return None

        px, py = pos

        # First sample
        if self._anchor_pos is None:
            self._anchor_pos = (px, py)
            self._start_time = now
            self._click_fired = False
            self._last_progress = 0.0
            return CursorDwellEvent(
                event_type="progress",
                progress=0.0,
                position=(px, py),
                duration_s=0.0,
                timestamp=now,
            )

        # Measure displacement from anchor
        dx = px - self._anchor_pos[0]
        dy = py - self._anchor_pos[1]
        dist = math.hypot(dx, dy)

        # Cursor moved outside the steady tolerance radius
        if dist > self.settings.dwell_radius_px:
            self._anchor_pos = (px, py)
            self._start_time = now
            self._click_fired = False
            self._last_progress = 0.0
            return CursorDwellEvent(
                event_type="reset",
                progress=0.0,
                position=(px, py),
                duration_s=0.0,
                timestamp=now,
            )

        # Cursor is steady inside radius
        elapsed = now - (self._start_time or now)
        dwell_time = max(0.2, self.settings.dwell_duration_s)
        progress = min(1.0, elapsed / dwell_time)
        self._last_progress = progress

        # Trigger dwell click once progress hits 1.0
        if progress >= 1.0:
            if not self._click_fired:
                self._click_fired = True
                return CursorDwellEvent(
                    event_type="click",
                    progress=1.0,
                    position=(px, py),
                    duration_s=elapsed,
                    timestamp=now,
                )
            # Already clicked, waiting for cursor to leave radius
            return None

        return CursorDwellEvent(
            event_type="progress",
            progress=progress,
            position=(px, py),
            duration_s=elapsed,
            timestamp=now,
        )
