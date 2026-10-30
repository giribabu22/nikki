"""OS session awareness: screen lock/unlock, waking from sleep, and
input-idle time -- the "PC locked", "PC wakes from sleep", and "whether the
PC is idle" user-facing behaviors. Same shape as window_watch.py/
window_avoid.py: lazy win32 imports, available() gate, degrades to inert
off-Windows, a background thread on its own poll cadence publishing bus
events, with the polling separated from the pure classification logic so
tests can drive it with fake inputs.

Detection strategy (deliberately polling-based, not a native
WM_WTSSESSION_CHANGE/WM_POWERBROADCAST hook, to match every other sensor in
this codebase):
  - locked/unlocked: the foreground window's owning process is
    LogonUI.exe/LockApp.exe while the lock screen is up -- a plain
    GetForegroundWindow + GetWindowThreadProcessId read, the same call
    window_avoid.py and context.py already make.
  - woke from sleep: the gap between two polls is much larger than the
    configured poll interval -- while suspended, no thread runs, so the
    next poll after resume always sees an oversized gap. A cheap, reliable
    heuristic that needs no power-event registration.
  - idle time: GetLastInputInfo (user32), the standard "seconds since any
    keyboard/mouse input" call -- distinct from the camera-based
    PresenceMonitor (presence.py), which answers "is a face in frame" and
    is opt-in/privacy-sensitive; idle time is neither.

Events published:
  - "session_locked"   {"locked": bool}   on each locked/unlocked transition
  - "session_woke"      no payload         once per detected sleep gap
  - "idle_state"        {"idle": bool}     crossing the idle-minutes threshold
"""
from __future__ import annotations

import os
import threading
import time

_POLL_S = 2.0
_SLEEP_GAP_FACTOR = 3.0  # a poll gap this many times the interval counts as "the PC was asleep"
_LOCK_PROCESSES = ("logonui.exe", "lockapp.exe")


def available() -> bool:
    return os.name == "nt"


def idle_minutes() -> float:
    return float(os.getenv("NIKKI_IDLE_MINUTES", "5"))


def _win32():
    try:
        import win32gui
        import win32process

        return win32gui, win32process
    except ImportError:
        return None, None


def _foreground_process_name() -> str | None:
    """Lowercased process name (e.g. "logonui.exe") owning the current
    foreground window, or None on any problem/no window."""
    gui, process = _win32()
    if gui is None:
        return None
    try:
        hwnd = gui.GetForegroundWindow()
        if not hwnd:
            return None
        _, pid = process.GetWindowThreadProcessId(hwnd)
        import psutil

        return psutil.Process(pid).name().lower()
    except Exception:
        return None


def _idle_seconds() -> float | None:
    """Seconds since the last keyboard/mouse input system-wide, via
    user32's GetLastInputInfo -- None off-Windows or on any problem."""
    if not available():
        return None
    try:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        millis_since = ctypes.windll.kernel32.GetTickCount() - info.dwTime
        return max(0.0, millis_since / 1000.0)
    except Exception:
        return None


def is_locked(process_name: str | None) -> bool:
    """Pure classification so tests can drive it directly without win32."""
    return (process_name or "").lower() in _LOCK_PROCESSES


class SessionWatcher:
    """Background thread publishing session_locked/session_woke/idle_state.
    All three states are pre-seeded on the first poll (no false event on
    startup); the poll functions are injectable for tests."""

    def __init__(
        self,
        bus=None,
        poll_s: float = _POLL_S,
        process_fn=_foreground_process_name,
        idle_fn=_idle_seconds,
        clock=time.monotonic,
    ):
        self._bus = bus
        self._poll_s = poll_s
        self._process_fn = process_fn
        self._idle_fn = idle_fn
        self._clock = clock
        self._locked: bool | None = None
        self._idle: bool | None = None
        self._last_poll: float | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def subscribe_to(self, bus) -> None:
        self._bus = bus

    def start(self) -> None:
        if self._thread is not None or not available():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def check(self) -> None:
        """One poll: locked/unlocked transition, a sleep-gap check, and the
        idle-minutes threshold crossing. First call just seeds state --
        locked/idle start as None, so the first real reading never counts
        as a "changed" transition and never fires a startup event."""
        now = self._clock()
        if self._last_poll is not None:
            gap = now - self._last_poll
            if gap > self._poll_s * _SLEEP_GAP_FACTOR and self._bus is not None:
                self._bus.publish("session_woke")
        self._last_poll = now

        locked = is_locked(self._process_fn())
        if locked != self._locked:
            seeded = self._locked is not None
            self._locked = locked
            if seeded and self._bus is not None:
                self._bus.publish("session_locked", locked=locked)

        idle_s = self._idle_fn()
        if idle_s is not None:
            idle = idle_s >= idle_minutes() * 60.0
            if idle != self._idle:
                seeded = self._idle is not None
                self._idle = idle
                if seeded and self._bus is not None:
                    self._bus.publish("idle_state", idle=idle)

    def _run(self) -> None:
        while not self._stop.wait(self._poll_s):
            try:
                self.check()
            except Exception:
                pass  # one bad poll must never kill the watcher thread
