"""Single-instance guard.

Without this, launching `python main.py` a second time while an earlier copy
is still alive (e.g. minimized to the system tray, easy to forget about)
silently starts a second bubble and a second BrowserWorker thread. Any code
fix you make and then re-run only reaches the *new* process -- if you're
still tapping the old one's bubble, or the old one still has a stray thread
mid-flight, you'll see the old bug again and reasonably conclude the fix
didn't work. This makes a second launch refuse to start and say why, instead
of leaving two Nikkis running side by side.
"""
from __future__ import annotations

import atexit
import os
import sys

import psutil

from nikki.core.config import DATA_DIR

LOCK_FILE = DATA_DIR / "nikki.lock"


def _pid_is_this_app(pid: int) -> bool:
    try:
        proc = psutil.Process(pid)
    except (psutil.NoSuchProcess, ValueError):
        # ValueError: psutil.Process rejects a non-positive pid outright
        # (raised directly, not as NoSuchProcess) -- reachable when the lock
        # file's content isn't a valid pid at all (acquire_or_exit's -1
        # sentinel for unparseable content) or was corrupted to a negative
        # number. Either way this pid can't be a real Nikki process, so
        # treat it the same as "no such process" instead of letting the
        # exception crash startup entirely.
        return False
    try:
        cmdline = " ".join(proc.cmdline()).lower()
    except (psutil.AccessDenied, psutil.ZombieProcess):
        return False
    return "main.py" in cmdline and "nikki" in cmdline


def acquire_or_exit() -> None:
    """Exit the process if another Nikki instance already holds the lock,
    otherwise claim it and release it automatically on normal exit."""
    if LOCK_FILE.exists():
        try:
            existing_pid = int(LOCK_FILE.read_text().strip())
        except ValueError:
            existing_pid = -1
        if _pid_is_this_app(existing_pid):
            print(
                f"Nikki is already running (PID {existing_pid}). Check your system "
                "tray -- there's almost certainly a bubble already there. Quit it "
                "from the tray menu (or Task Manager) before starting a new one."
            )
            sys.exit(1)

    LOCK_FILE.write_text(str(os.getpid()))
    atexit.register(_release)


def _release() -> None:
    try:
        if LOCK_FILE.exists() and LOCK_FILE.read_text().strip() == str(os.getpid()):
            LOCK_FILE.unlink()
    except OSError:
        pass
