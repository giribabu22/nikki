"""Settings and interaction parameters for Camera-based AirCursor hands-free control.

Supports:
- Head steering cursor sensitivity and deadzones
- Dwell clicking (dwell time, acquisition radius, auto-click)
- Eye wink left/right clicking and hold-to-drag
- Double blink double-clicking
- Head tilt continuous scrolling
- Head shake tracking pause/resume
- Emergency eye-closure pause
- Optional smile/mouth triggers
- Audio and visual feedback toggles
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class AirCursorSettings:
    hands_free_enabled: bool = True

    dwell_click_enabled: bool = True
    dwell_duration_s: float = float(os.getenv("NIKKI_AIRCURSOR_DWELL_SECONDS", "1.0"))
    dwell_radius_px: int = int(os.getenv("NIKKI_AIRCURSOR_DWELL_RADIUS", "26"))
    dwell_cooldown_s: float = 0.8

    wink_click_enabled: bool = True
    wink_min_s: float = 0.16
    wink_max_s: float = 0.65
    wink_drag_hold_s: float = 0.70
    right_wink_action: str = "left_click"
    left_wink_action: str = "right_click"

    double_blink_enabled: bool = True
    blink_min_s: float = 0.06
    blink_max_s: float = 0.32
    double_blink_window_s: float = 0.45

    emergency_pause_enabled: bool = True
    emergency_pause_s: float = 1.5

    tilt_scroll_enabled: bool = True
    tilt_scroll_pitch_deg: float = 12.0
    tilt_scroll_deadzone_deg: float = 3.0
    tilt_scroll_interval_s: float = 0.08
    tilt_scroll_speed: float = 1.0

    shake_pause_enabled: bool = True

    smile_click_enabled: bool = False
    smile_hold_s: float = 0.6
    mouth_click_enabled: bool = False
    mouth_open_threshold: float = 0.28
    mouth_hold_s: float = 0.3

    sound_feedback: bool = True
    visual_feedback: bool = True

    cursor_sensitivity: str = os.getenv("NIKKI_AIRCURSOR_SENSITIVITY", "medium").lower()

    @property
    def speed_multiplier(self) -> float:
        if self.cursor_sensitivity == "low":
            return 0.65
        elif self.cursor_sensitivity == "high":
            return 1.45
        return 1.0
