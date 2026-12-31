"""Single-instance guard.

Without this, launching `python main.py` a second time while an earlier copy
is still alive (e.g. minimized to the system tray, easy to forget about)
silently starts a second bubble and a second CommandWorker thread. Any code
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
    except (psutil.NoSuchProcess, psutil.Error, ValueError):
        return False
    try:
        parts = proc.cmdline()
        exe_name = os.path.basename(parts[0]).lower() if parts else ""
        if exe_name in ("nikki", "nikki.exe"):
            return True
        cmdline = " ".join(parts).lower()
        try:
            cwd = proc.cwd().lower()
        except Exception:
            cwd = ""
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, psutil.Error):
        return False
    return ("main.py" in cmdline or "nikki.exe" in cmdline) and ("nikki" in cmdline or "nikki" in cwd)


def acquire_or_exit() -> None:
    """Exit the process if another Nikki instance already holds the lock,
    otherwise claim it and release it automatically on normal exit."""
    if LOCK_FILE.exists():
        try:
            existing_pid = int(LOCK_FILE.read_text(encoding="utf-8").strip())
        except ValueError:
            existing_pid = -1
        if _pid_is_this_app(existing_pid):
            msg = (
                f"Nikki is already running (PID {existing_pid}). Check your system "
                "tray -- there's almost certainly a bubble already there. Quit it "
                "from the tray menu (or Task Manager) before starting a new one."
            )
            print(msg)
            if os.name == "nt" and getattr(sys, "frozen", False):
                try:
                    import ctypes
                    ctypes.windll.user32.MessageBoxW(0, msg, "Nikki Already Running", 0x40)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("core.single_instance:64", _nikki_exc)
            sys.exit(1)

    LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
    atexit.register(_release)


def _release() -> None:
    try:
        if LOCK_FILE.exists() and LOCK_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            LOCK_FILE.unlink()
    except OSError:
        pass
