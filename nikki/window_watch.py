"""Window-move detection (Phase 12 of the living-companion roadmap).

A small background watcher, same style as window_avoid.py: lazy win32gui
import, available() gate, and it degrades to inert off-Windows. Every
couple of seconds it snapshots the visible top-level windows and, when a
window's rect changes, publishes a "window_moved" bus event with the
window's title -- the pet subscribes and does a lose-balance/slide
flourish (see reactions.py's window_moved entry). Nothing here knows about
the pet; it's pure detection.

The diff logic (moved_windows) is separated from the win32 polling so
tests can drive it with fake snapshots.
"""
from __future__ import annotations

import os
import threading

_POLL_S = 2.0


def available() -> bool:
    return os.name == "nt"


def _snapshot() -> dict[str, tuple[int, int, int, int]]:
    """{title: (left, top, right, bottom)} for visible, non-minimized
    top-level windows -- the same filters window_avoid.py uses (our own
    process and the desktop/taskbar shell excluded). Empty off-Windows or
    when win32 isn't importable, so callers just see \"no windows\"."""
    if not available():
        return {}
    try:
        import win32gui
        import win32process  # GetWindowThreadProcessId lives here, not in win32gui
    except ImportError:
        return {}
    import ctypes

    self_pid = ctypes.windll.kernel32.GetCurrentProcessId()  # noqa: PLW1508
    out: dict[str, tuple[int, int, int, int]] = {}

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
            out[title] = win32gui.GetWindowRect(hwnd)
        except Exception:
            pass

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        return {}
    return out


def moved_windows(before: dict, after: dict) -> list[str]:
    """Titles of windows whose rect changed between two snapshots (pure --
    tests drive this directly). A window that disappears is *not* reported;
    only an actual move/resize (or a window that just appeared) is."""
    return [title for title, rect in after.items() if before.get(title) != rect]


class WindowMoveWatcher:
    """Background thread publishing "window_moved" (payload {"title"})
    whenever a visible window moves or resizes. The first poll seeds the
    baseline silently, so a restart never fires a false burst of moves."""

    def __init__(self, bus=None, poll_s: float = _POLL_S, snap_fn=_snapshot):
        self._bus = bus
        self._poll_s = poll_s
        self._snap_fn = snap_fn
        self._last: dict[str, tuple[int, int, int, int]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def subscribe_to(self, bus) -> None:
        self._bus = bus

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def check(self) -> None:
        """One poll: compare the current snapshot to the last one and
        publish an event per moved window. First poll seeds silently."""
        snap = self._snap_fn()
        if not self._last:
            self._last = snap
            return
        moved = moved_windows(self._last, snap)
        self._last = snap
        if self._bus is not None:
            for title in moved:
                self._bus.publish("window_moved", title=title)

    def _run(self) -> None:
        while not self._stop.wait(self._poll_s):
            try:
                self.check()
            except Exception:
                pass  # one bad poll must never kill the watcher thread
