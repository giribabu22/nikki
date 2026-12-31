"""Smooth, speed-configurable cursor motion with physical mouse override detection."""
from __future__ import annotations

import math
import time
from typing import Any, Callable, Optional

_SPEED_PRESETS: dict[str, float] = {
    "slow": 1.8,
    "normal": 1.0,
    "fast": 0.35,
}
_MIN_FACTOR = 0.15
_MAX_FACTOR = 5.0
_MIN_DURATION_S = 0.04
_MAX_DURATION_S = 1.8
_DEFAULT_OVERRIDE_PX = 14.0


class MouseOverrideError(RuntimeError):
    """Raised when unexpected physical cursor movement occurs during agent motion."""

    def __init__(self, x: int = 0, y: int = 0, delta_px: float = 0.0, message: str = "") -> None:
        self.x = int(x)
        self.y = int(y)
        self.delta_px = float(delta_px)
        super().__init__(
            message or f"User moved the mouse to ({self.x}, {self.y}) (delta {self.delta_px:.1f}px)."
        )


def _configured_speed() -> str:
    try:
        from nikki.core import settings

        return settings.get_str("NIKKI_AGENT_CURSOR_SPEED")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.mouse_motion:37", _nikki_exc)
        return "normal"


def speed_factor(speed: Any = None) -> float:
    """Resolve cursor speed preset ('slow'|'normal'|'fast') or numeric factor into a clamped duration multiplier."""
    raw = _configured_speed() if speed is None else speed
    if isinstance(raw, bool):
        return 1.0
    if isinstance(raw, (int, float)):
        val = float(raw)
        return max(_MIN_FACTOR, min(val, _MAX_FACTOR)) if math.isfinite(val) and val > 0 else 1.0
    text = str(raw or "").strip().lower()
    if not text:
        return 1.0
    if text in _SPEED_PRESETS:
        return _SPEED_PRESETS[text]
    try:
        val = float(text)
    except ValueError:
        return 1.0
    if not math.isfinite(val) or val <= 0:
        return 1.0
    return max(_MIN_FACTOR, min(val, _MAX_FACTOR))


def speed_duration(distance_px: float, speed: Any = None) -> float:
    """Compute bounded cursor travel duration in seconds for a pixel distance and speed setting."""
    try:
        dist = float(distance_px)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(dist) or dist <= 0.0:
        return 0.0
    base = 0.06 + (dist / 2200.0)
    dur = base * speed_factor(speed)
    return max(_MIN_DURATION_S, min(dur, _MAX_DURATION_S))


def _read_position(pag: Any) -> Optional[tuple[int, int]]:
    pos_fn = getattr(pag, "position", None)
    if not callable(pos_fn):
        return None
    try:
        pos = pos_fn()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.mouse_motion:82", _nikki_exc)
        return None
    if not isinstance(pos, (tuple, list)) or len(pos) < 2:
        return None
    try:
        px = int(round(float(pos[0])))
        py = int(round(float(pos[1])))
    except (TypeError, ValueError):
        return None
    return px, py


def current_position(pag: Any, fallback_x: int = 0, fallback_y: int = 0) -> tuple[int, int]:
    """Return current cursor coordinates via `pag.position()`, or fallback coordinates."""
    pos = _read_position(pag)
    return pos if pos is not None else (int(round(fallback_x)), int(round(fallback_y)))


def smooth_move(
    pag: Any,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    speed: Any = None,
    override_px: float = _DEFAULT_OVERRIDE_PX,
    cancel_ev: Any = None,
    sleep_fn: Optional[Callable[[float], Any]] = None,
) -> bool:
    """Move cursor smoothly from (x1, y1) to (x2, y2), raising MouseOverrideError on physical drift."""
    if cancel_ev is not None and cancel_ev.is_set():
        return False

    sx = int(round(float(x1)))
    sy = int(round(float(y1)))
    tx = int(round(float(x2)))
    ty = int(round(float(y2)))
    threshold = max(1.0, float(override_px))

    cur = _read_position(pag)
    if cur is not None:
        drift0 = math.hypot(cur[0] - sx, cur[1] - sy)
        if drift0 > threshold:
            raise MouseOverrideError(cur[0], cur[1], drift0)

    dx = tx - sx
    dy = ty - sy
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        pag.moveTo(tx, ty)
        cur = _read_position(pag)
        if cur is not None:
            drift = math.hypot(cur[0] - tx, cur[1] - ty)
            if drift > threshold:
                raise MouseOverrideError(cur[0], cur[1], drift)
        return True

    duration = speed_duration(dist, speed=speed)
    steps = max(3, min(28, int(round(max(dist / 24.0, duration / 0.016)))))
    step_delay = duration / steps if steps > 0 else 0.0
    sleeper = sleep_fn or time.sleep

    expected_x, expected_y = sx, sy
    start_pos = (sx, sy)
    saw_motion = False

    for i in range(1, steps + 1):
        if cancel_ev is not None and cancel_ev.is_set():
            return False
        cur = _read_position(pag)
        if cur is not None:
            if cur != start_pos:
                saw_motion = True
            if saw_motion:
                drift = math.hypot(cur[0] - expected_x, cur[1] - expected_y)
                if drift > threshold:
                    raise MouseOverrideError(cur[0], cur[1], drift)

        t = i / steps
        ease = t * t * (3.0 - 2.0 * t)
        nx = int(round(sx + dx * ease))
        ny = int(round(sy + dy * ease))
        pag.moveTo(nx, ny)
        expected_x, expected_y = nx, ny

        if i < steps and step_delay > 0.0:
            if cancel_ev is not None:
                if cancel_ev.wait(step_delay):
                    return False
            else:
                sleeper(step_delay)

    cur = _read_position(pag)
    if cur is not None:
        if cur != start_pos:
            saw_motion = True
        if saw_motion:
            drift = math.hypot(cur[0] - expected_x, cur[1] - expected_y)
            if drift > threshold:
                raise MouseOverrideError(cur[0], cur[1], drift)
    return True
