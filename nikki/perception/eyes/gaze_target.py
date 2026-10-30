"""Virtual gaze cursor and UI hit target detection (G011, G012).

Defines:
- GazeTarget: target rectangle on screen with metadata (name, kind, bbox).
- VirtualGazeCursor: coordinates (x, y) with target hit testing, strictly no auto-clicking.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class GazeTarget:
    name: str
    kind: str  # "window", "button", "screen_region"
    x: int
    y: int
    width: int
    height: int

    def contains(self, px: int, py: int) -> bool:
        return self.x <= px <= self.x + self.width and self.y <= py <= self.y + self.height


@dataclass(frozen=True)
class GazeCursorPosition:
    x: int
    y: int
    norm_x: float
    norm_y: float
    confidence: float
    timestamp: float
    target: Optional[GazeTarget] = None


class VirtualGazeCursor:
    """Manages virtual gaze cursor position and target hit testing without moving OS mouse."""

    def __init__(self, screen_width: int = 1920, screen_height: int = 1080):
        self.screen_width = screen_width
        self.screen_height = screen_height
        self._targets: List[GazeTarget] = []
        self._current_pos: Optional[GazeCursorPosition] = None

    def register_target(self, target: GazeTarget) -> None:
        self._targets.append(target)

    def clear_targets(self) -> None:
        self._targets.clear()

    def update(
        self,
        pixel_x: int,
        pixel_y: int,
        norm_x: float,
        norm_y: float,
        confidence: float,
        timestamp: float,
    ) -> GazeCursorPosition:
        """Updates virtual gaze cursor position and resolves any overlapping target."""
        # Find topmost or matching target
        hit_target: Optional[GazeTarget] = None
        for target in reversed(self._targets):
            if target.contains(pixel_x, pixel_y):
                hit_target = target
                break

        pos = GazeCursorPosition(
            x=pixel_x,
            y=pixel_y,
            norm_x=norm_x,
            norm_y=norm_y,
            confidence=confidence,
            timestamp=timestamp,
            target=hit_target,
        )
        self._current_pos = pos
        return pos

    @property
    def current_position(self) -> Optional[GazeCursorPosition]:
        return self._current_pos
