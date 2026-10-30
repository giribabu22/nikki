"""Gaze dwell detection ("Look and Hold") (G013).

Tracks how long gaze dwells on a target or steady region.
Emits:
- GAZE_ENTER: when gaze enters a new target or region.
- GAZE_STABLE: when gaze stays inside the target boundary for min fixation frames.
- GAZE_DWELL: when gaze remains on the target for GAZE_DWELL_SECONDS ("look and hold").
- GAZE_EXIT: when gaze moves away from the target.

Strictly observational: emits events, does NOT execute OS mouse clicks on its own.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from nikki.core.config import GAZE_DWELL_SECONDS
from nikki.perception.eyes.gaze_target import GazeCursorPosition, GazeTarget

GAZE_ENTER = "gaze_enter"
GAZE_STABLE = "gaze_stable"
GAZE_DWELL = "gaze_dwell"
GAZE_EXIT = "gaze_exit"


@dataclass(frozen=True)
class DwellEvent:
    event_type: str  # GAZE_ENTER, GAZE_STABLE, GAZE_DWELL, GAZE_EXIT
    target_name: Optional[str]
    duration_s: float
    timestamp: float
    position: tuple[int, int]


class GazeDwellDetector:
    """Monitors continuous fixation on targets and emits dwell progression events."""

    def __init__(
        self,
        dwell_time_s: float = GAZE_DWELL_SECONDS,
        stable_time_s: float = 0.25,
        radius_px: int = 40,
    ):
        self.dwell_time_s = dwell_time_s
        self.stable_time_s = stable_time_s
        self.radius_px = radius_px

        self._active_target_name: Optional[str] = None
        self._anchor_pos: Optional[tuple[int, int]] = None
        self._enter_time: Optional[float] = None
        self._stable_fired: bool = False
        self._dwell_fired: bool = False

    def update(self, cursor: GazeCursorPosition) -> List[DwellEvent]:
        """Evaluates current gaze position against active dwell state."""
        events: List[DwellEvent] = []
        now = cursor.timestamp
        current_target_name = cursor.target.name if cursor.target else None

        # Check if cursor is still within the active target or radius anchor
        same_target = False
        if current_target_name is not None and current_target_name == self._active_target_name:
            same_target = True
        elif current_target_name is None and self._active_target_name is None and self._anchor_pos is not None:
            # Free-space dwell: check distance to initial anchor point
            dx = cursor.x - self._anchor_pos[0]
            dy = cursor.y - self._anchor_pos[1]
            if (dx * dx + dy * dy) <= (self.radius_px * self.radius_px):
                same_target = True

        if not same_target:
            # Gaze moved to a different target or outside tolerance
            if self._active_target_name is not None or self._anchor_pos is not None:
                duration = (now - self._enter_time) if self._enter_time is not None else 0.0
                events.append(
                    DwellEvent(
                        event_type=GAZE_EXIT,
                        target_name=self._active_target_name,
                        duration_s=duration,
                        timestamp=now,
                        position=(cursor.x, cursor.y),
                    )
                )

            # Start tracking new target / fixation region
            self._active_target_name = current_target_name
            self._anchor_pos = (cursor.x, cursor.y)
            self._enter_time = now
            self._stable_fired = False
            self._dwell_fired = False

            events.append(
                DwellEvent(
                    event_type=GAZE_ENTER,
                    target_name=self._active_target_name,
                    duration_s=0.0,
                    timestamp=now,
                    position=(cursor.x, cursor.y),
                )
            )
            return events

        # Continuation of existing fixation
        if self._enter_time is None:
            self._enter_time = now

        duration = now - self._enter_time

        if not self._stable_fired and duration >= self.stable_time_s:
            self._stable_fired = True
            events.append(
                DwellEvent(
                    event_type=GAZE_STABLE,
                    target_name=self._active_target_name,
                    duration_s=duration,
                    timestamp=now,
                    position=(cursor.x, cursor.y),
                )
            )

        if not self._dwell_fired and duration >= self.dwell_time_s:
            self._dwell_fired = True
            events.append(
                DwellEvent(
                    event_type=GAZE_DWELL,
                    target_name=self._active_target_name,
                    duration_s=duration,
                    timestamp=now,
                    position=(cursor.x, cursor.y),
                )
            )

        return events

    def reset(self) -> None:
        self._active_target_name = None
        self._anchor_pos = None
        self._enter_time = None
        self._stable_fired = False
        self._dwell_fired = False
