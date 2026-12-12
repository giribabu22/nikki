"""Accessibility Mode settings, large-target scaling, and cursor/web helpers (Phase 3).

Accessibility Mode is a named, persisted feature (`data/accessibility.json`)
built for hands-free desktop & web use:
  - Large-Target Mode: enlarges UI targets, speech/calibration overlays, and
    clickable links/buttons in the active Playwright browsing page.
  - Head/Gaze Calibration Wizard (`ui_accessibility_wizard.py`): guides the user
    through recentering, sensitivity presets, large-target hit verification, and
    5-point eye calibration.
  - Hands-free browsing integration (`web_actions.py` + `command_intents.py`):
    open pages, search, scroll, read links/page text, click links, and go back
    with voice/head/eye controls and no hands on the mouse.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

ACCESSIBILITY_FILE = DATA_DIR / "accessibility.json"
LARGE_TARGET_SCALE = 1.5
NORMAL_TARGET_SCALE = 1.0


def scale_px(px: int | float, large_target: bool) -> int:
    return round(px * (LARGE_TARGET_SCALE if large_target else NORMAL_TARGET_SCALE))


def target_hit_radius_px(large_target: bool) -> int:
    """Acquisition radius for large-target cursor/gaze assistance."""
    return 56 if large_target else 24


def ui_font_point_size(base_pt: int, large_target: bool) -> int:
    return round(base_pt * 1.35) if large_target else base_pt


def large_target_css() -> str:
    """CSS injected into Playwright browsing pages when Large-Target Mode is on."""
    return """
    a, button, input[type="button"], input[type="submit"], [role="button"], [role="link"] {
        min-height: 44px !important;
        padding: 8px 12px !important;
        line-height: 1.4 !important;
        border-radius: 6px !important;
    }
    a:focus, button:focus, input:focus, [role="button"]:focus, [role="link"]:focus {
        outline: 3px solid #ff8c00 !important;
        outline-offset: 2px !important;
    }
    """.strip()


class AccessibilitySettings:
    """Thread-safe persisted state for Accessibility Mode and Large-Target Mode."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else ACCESSIBILITY_FILE
        self._lock = threading.Lock()
        self._bus = None

        env_a11y = os.getenv("NIKKI_ACCESSIBILITY_MODE", "").strip().lower()
        env_large = os.getenv("NIKKI_LARGE_TARGET_MODE", "").strip().lower()

        data = load_json(self._path, {})
        data = data if isinstance(data, dict) else {}

        self.enabled: bool = (
            env_a11y == "true" if env_a11y in ("true", "false") else bool(data.get("enabled", False))
        )
        self.large_target: bool = (
            env_large == "true"
            if env_large in ("true", "false")
            else bool(data.get("large_target", self.enabled))
        )
        self.calibrated_at: str | None = data.get("calibrated_at")

    def attach_bus(self, bus) -> None:
        self._bus = bus

    @property
    def target_scale(self) -> float:
        return LARGE_TARGET_SCALE if self.large_target else NORMAL_TARGET_SCALE

    def _save_and_publish(self) -> None:
        save_json_atomic(
            self._path,
            {
                "enabled": self.enabled,
                "large_target": self.large_target,
                "calibrated_at": self.calibrated_at,
            },
        )
        if self._bus is not None:
            self._bus.publish(
                "accessibility_changed",
                enabled=self.enabled,
                large_target=self.large_target,
                target_scale=self.target_scale,
            )

    def enable(self, *, large_target: bool | None = True) -> dict:
        with self._lock:
            self.enabled = True
            if large_target is not None:
                self.large_target = bool(large_target)
            self._save_and_publish()
        return self.snapshot()

    def disable(self) -> dict:
        with self._lock:
            self.enabled = False
            self.large_target = False
            self._save_and_publish()
        return self.snapshot()

    def set_large_target(self, on: bool) -> dict:
        with self._lock:
            self.large_target = bool(on)
            self._save_and_publish()
        return self.snapshot()

    def record_calibrated(self) -> dict:
        with self._lock:
            self.calibrated_at = datetime.now().isoformat(timespec="seconds")
            self._save_and_publish()
        return self.snapshot()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "enabled": self.enabled,
                "large_target": self.large_target,
                "target_scale": self.target_scale,
                "calibrated_at": self.calibrated_at,
            }
