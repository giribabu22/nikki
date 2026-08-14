"""Window-avoidance for wander targeting, via win32gui (Windows only).

The pet prefers to settle somewhere that isn't on top of another app's
window, so instead of only hugging the bottom corners it can also pause
along a screen edge that happens to be free. `blocked_rects()` enumerates
visible, non-minimized top-level windows (excluding our own pet and the
desktop/taskbar shell) and `avoid_overlap()` tells the wander logic whether
a candidate position overlaps any of them.

win32gui is imported lazily so the module (and everything that imports it)
still loads on non-Windows machines -- `blocked_rects()` just returns [].
"""
from __future__ import annotations

import os
import threading

_lock = threading.Lock()
_cache_rects: list[tuple[int, int, int, int]] | None = None
_cache_at = 0.0


def available() -> bool:
    return os.name == "nt"


def _window_rects() -> list[tuple[int, int, int, int]]:
    """Visible, non-minimized top-level window rects, excluding our own
    process, the desktop ("Progman") and the taskbar. (left, top, right,
    bottom) tuples in screen coordinates."""
    if not available():
        return []
    try:
        import win32gui
        import win32process  # GetWindowThreadProcessId lives here, not in win32gui
    except ImportError:
        return []
    import ctypes

    self_pid = ctypes.windll.kernel32.GetCurrentProcessId()  # noqa: PLW1508
    rects: list[tuple[int, int, int, int]] = []

    def _cb(hwnd, _extra):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            if win32gui.IsIconic(hwnd):
                return
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == self_pid:
                return
            title = win32gui.GetWindowText(hwnd)
            if not title:
                return
            cls = win32gui.GetClassName(hwnd)
            if cls in ("Progman", "Shell_TrayWnd", "WorkerW"):
                return
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            w, h = right - left, bottom - top
            if w < 60 or h < 40:  # skip slivers/frames
                return
            rects.append((left, top, right, bottom))
        except Exception:
            pass

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        return []
    return rects


def blocked_rects(use_cache: bool = True) -> list[tuple[int, int, int, int]]:
    """Window rects, cached briefly (the enum walks every top-level window;
    caching a couple of seconds keeps the anim tick cheap)."""
    global _cache_rects, _cache_at
    if use_cache and _cache_rects is not None and time_mono() - _cache_at < 3.0:
        return _cache_rects
    rects = _window_rects()
    with _lock:
        _cache_rects = rects
        _cache_at = time_mono()
    return rects


def time_mono() -> float:
    import time

    return time.monotonic()


def avoid_overlap(
    x: int,
    y: int,
    w: int,
    h: int,
    margin: int = 6,
    rects: list[tuple[int, int, int, int]] | None = None,
) -> bool:
    """True if a w x h widget at (x, y) doesn't overlap any blocked window
    rect (with a small margin so the pet isn't glued to window edges)."""
    rects = rects if rects is not None else blocked_rects()
    if not rects:
        return True
    for left, top, right, bottom in rects:
        overlap_x = x + w > left - margin and x < right + margin
        overlap_y = y + h > top - margin and y < bottom + margin
        if overlap_x and overlap_y:
            return False
    return True
