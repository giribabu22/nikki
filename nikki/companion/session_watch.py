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
    window_avoid.py and context.py already make. A lock must last
    LOCK_GRACE_S before it counts; a shorter one publishes nothing.
  - woke from sleep: the gap between two polls is much larger than the
    configured poll interval (and at least _MIN_SLEEP_GAP_S) -- while
    suspended, no thread runs, so the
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

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

_POLL_S = 2.0
_SLEEP_GAP_FACTOR = 3.0  # a poll gap this many times the interval counts as "the PC was asleep"
# ...but never less than this: a busy machine can stall the poll thread for
# several seconds (voice synthesis, a big build), which is not a sleep.
_MIN_SLEEP_GAP_S = 60.0
_LOCK_PROCESSES = ("logonui.exe", "lockapp.exe")
# A lock only counts once it has lasted this long. Locking and unlocking
# again within a few seconds (Win+L then a face unlock) is not leaving the
# desk: nothing is published and the "since you unlocked" clock keeps running.
LOCK_GRACE_S = 30.0
# The watcher stamps "seen_at" into the session file about once a minute.
# At startup a saved unlock is only trusted when Nikki was watching within
# this long (a quick restart); after a longer gap the laptop may have slept
# through the night, so the session starts fresh instead of counting it.
_HEARTBEAT_S = 60.0
_RESUME_GAP_S = 600.0
# Being idle this long is a real break: the session clock starts again.
BREAK_IDLE_S = 15 * 60.0

SCREEN_SESSION_FILE = DATA_DIR / "screen_session.json"

_last_unlocked_at: float | None = None
_is_locked: bool | None = None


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


idle_seconds = _idle_seconds  # the public name: ui_agenda.py waits for a lull in your typing


def is_locked(process_name: str | None) -> bool:
    """Pure classification so tests can drive it directly without win32."""
    return (process_name or "").lower() in _LOCK_PROCESSES


def record_unlock(ts: float | None = None) -> None:
    """Record that the screen was unlocked at timestamp `ts` (default: now)."""
    global _last_unlocked_at, _is_locked
    now = time.time() if ts is None else float(ts)
    _last_unlocked_at = now
    _is_locked = False
    save_json_atomic(SCREEN_SESSION_FILE, {"unlocked_at": now, "locked": False, "seen_at": now})


def record_lock(ts: float | None = None) -> None:
    """Record that the screen was locked."""
    global _last_unlocked_at, _is_locked
    _is_locked = True
    _last_unlocked_at = None
    now = time.time() if ts is None else float(ts)
    save_json_atomic(SCREEN_SESSION_FILE, {"unlocked_at": None, "locked": True, "seen_at": now})


def record_seen(ts: float) -> None:
    """Heartbeat: Nikki was watching at `ts`. Keeps the rest of the file."""
    data = load_json(SCREEN_SESSION_FILE, {})
    data = data if isinstance(data, dict) else {}
    data["seen_at"] = float(ts)
    save_json_atomic(SCREEN_SESSION_FILE, data)


def saved_session_is_fresh(now: float) -> bool:
    """Whether the saved unlock can be trusted at startup: Nikki stamped a
    heartbeat within _RESUME_GAP_S. A file with no heartbeat (older
    versions, or a long sleep with Nikki closed) is not trusted."""
    data = load_json(SCREEN_SESSION_FILE, {})
    seen = data.get("seen_at") if isinstance(data, dict) else None
    return isinstance(seen, (int, float)) and 0.0 <= now - seen <= _RESUME_GAP_S


def is_screen_locked() -> bool:
    """True if the screen is currently locked."""
    global _is_locked
    if _is_locked is not None:
        return _is_locked
    proc = _foreground_process_name()
    if proc is not None:
        return is_locked(proc)
    return False


def get_last_unlocked_time(fallback_fn=None) -> float:
    """Return the timestamp (time.time()) when the screen was last unlocked.
    Falls back to `fallback_fn()` or psutil.boot_time() if no unlock has been recorded."""
    global _last_unlocked_at, _is_locked
    if _last_unlocked_at is not None:
        return _last_unlocked_at

    data = load_json(SCREEN_SESSION_FILE, {})
    if isinstance(data, dict):
        if data.get("locked"):
            _is_locked = True
        else:
            saved_ts = data.get("unlocked_at")
            if isinstance(saved_ts, (int, float)):
                boot_ts = None
                try:
                    fn = fallback_fn
                    if fn is None:
                        import psutil

                        fn = psutil.boot_time
                    boot_ts = fn()
                except Exception:
                    pass
                if boot_ts is None or saved_ts >= boot_ts:
                    _last_unlocked_at = float(saved_ts)
                    _is_locked = False
                    return _last_unlocked_at

    if fallback_fn is not None:
        try:
            return float(fallback_fn())
        except Exception:
            pass
    try:
        import psutil

        return float(psutil.boot_time())
    except Exception:
        return time.time()


def set_last_unlocked_time(ts: float | None) -> None:
    """Set the last unlocked timestamp (useful for testing or overrides)."""
    global _last_unlocked_at, _is_locked
    _last_unlocked_at = ts
    _is_locked = False if ts is not None else True


def reset_screen_session_for_tests() -> None:
    """Reset module-level unlock tracking state for tests."""
    global _last_unlocked_at, _is_locked
    _last_unlocked_at = None
    _is_locked = None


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
        wall_clock=time.time,
    ):
        self._bus = bus
        self._poll_s = poll_s
        self._process_fn = process_fn
        self._idle_fn = idle_fn
        self._clock = clock
        self._wall_clock = wall_clock
        self._locked: bool | None = None
        self._lock_seen_at: float | None = None  # when an unconfirmed lock was first seen
        self._idle: bool | None = None
        self._idle_began_wall: float | None = None  # wall time the current idle stretch began
        self._last_heartbeat: float | None = None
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
        gap_detected = False
        if self._last_poll is not None:
            gap = now - self._last_poll
            if gap > max(self._poll_s * _SLEEP_GAP_FACTOR, _MIN_SLEEP_GAP_S):
                gap_detected = True
                if self._bus is not None:
                    self._bus.publish("session_woke")
        self._last_poll = now

        locked = self._debounced_lock(is_locked(self._process_fn()), now)
        if locked != self._locked:
            seeded = self._locked is not None
            self._locked = locked
            if not seeded:
                if locked:
                    record_lock(self._wall_clock())
                else:
                    if _last_unlocked_at is None:
                        data = load_json(SCREEN_SESSION_FILE, {})
                        saved = data.get("unlocked_at") if isinstance(data, dict) else None
                        # A saved unlock from before a gap Nikki didn't see
                        # (the laptop asleep overnight, say) would count
                        # the sleep as screen time: start fresh instead.
                        if not saved or not saved_session_is_fresh(self._wall_clock()):
                            record_unlock(self._wall_clock())
            else:
                if locked:
                    record_lock(self._wall_clock())
                else:
                    record_unlock(self._wall_clock())
                if self._bus is not None:
                    self._bus.publish("session_locked", locked=locked)
        elif not locked and gap_detected:
            record_unlock(self._wall_clock())

        idle_s = self._idle_fn()
        if idle_s is not None:
            idle = idle_s >= idle_minutes() * 60.0
            if idle and self._idle_began_wall is None:
                self._idle_began_wall = self._wall_clock() - idle_s
            if idle != self._idle:
                seeded = self._idle is not None
                self._idle = idle
                if not idle:
                    began, self._idle_began_wall = self._idle_began_wall, None
                    if seeded and began is not None and not self._locked and self._wall_clock() - began >= BREAK_IDLE_S:
                        record_unlock(self._wall_clock())  # back from a real break: a new session
                if seeded and self._bus is not None:
                    self._bus.publish("idle_state", idle=idle)

        self._heartbeat()

    def _heartbeat(self) -> None:
        wall = self._wall_clock()
        if self._last_heartbeat is not None and wall - self._last_heartbeat < _HEARTBEAT_S:
            return
        self._last_heartbeat = wall
        try:
            record_seen(wall)
        except Exception:
            pass  # a failed stamp only means the next startup starts fresh

    def _debounced_lock(self, raw_locked: bool, now: float) -> bool:
        """The lock state to act on: a lock seen on the very first poll is
        taken as-is (Nikki started on the lock screen); a new lock only
        counts once it has lasted LOCK_GRACE_S, and unlocking before then
        cancels it as if it never happened."""
        if not raw_locked:
            self._lock_seen_at = None
            return False
        if self._locked is None or self._locked:
            return True
        if self._lock_seen_at is None:
            self._lock_seen_at = now
        return now - self._lock_seen_at >= LOCK_GRACE_S

    def _run(self) -> None:
        while not self._stop.wait(self._poll_s):
            try:
                self.check()
            except Exception:
                pass  # one bad poll must never kill the watcher thread
