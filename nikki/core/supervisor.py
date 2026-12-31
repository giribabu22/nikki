from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

ENV_PARENT = "NIKKI_SUPERVISED_BY"
ENV_SWITCH = "NIKKI_AUTO_RESTART"
ENV_RESTARTS = "NIKKI_RESTART_COUNT"
ENV_QUIT_MARKER = "NIKKI_QUIT_MARKER"
MAX_RESTARTS = 5
WINDOW_S = 30 * 60
PAUSE_S = 3.0
_ABORT_CODES = {3}
_ENDED_FROM_OUTSIDE = {0xFFFFFFFF, 0xCFFFFFFF, 0xC000013A}


def is_crash(code: int) -> bool:
    if code in _ABORT_CODES:
        return True
    status = code & 0xFFFFFFFF
    return status >= 0xC0000000 and status not in _ENDED_FROM_OUTSIDE


def describe(code: int) -> str:
    return f"0x{code & 0xFFFFFFFF:08X}" if is_crash(code) and code not in _ABORT_CODES else str(code)


def _switched_on() -> bool:
    return os.getenv(ENV_SWITCH, "1").strip().lower() not in ("0", "false", "off", "no")


def _another_instance_running() -> bool:
    try:
        from nikki.core import single_instance

        pid = int(single_instance.LOCK_FILE.read_text(encoding="utf-8").strip())
        return pid != os.getpid() and single_instance._pid_is_this_app(pid)
    except FileNotFoundError:
        return False
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.supervisor:43", _nikki_exc)
        return False


def is_child() -> bool:
    raw = os.getenv(ENV_PARENT, "")
    if not raw.isdigit():
        return False
    try:
        import psutil

        return any(p.pid == int(raw) for p in psutil.Process().parents()[:4])
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.supervisor:55", _nikki_exc)
        return raw == str(os.getppid())


def wanted() -> bool:
    if not _switched_on() or is_child() or os.getenv("PYTEST_CURRENT_TEST"):
        return False
    return not _another_instance_running()


def note_quit() -> None:
    path = os.getenv(ENV_QUIT_MARKER, "")
    if not path:
        return
    try:
        Path(path).write_text("quit", encoding="utf-8")
    except OSError:
        pass


def arm_quit_marker(app=None) -> bool:
    if not os.getenv(ENV_QUIT_MARKER):
        return False
    if app is None:
        from PySide6.QtCore import QCoreApplication

        app = QCoreApplication.instance()
    if app is None:
        return False
    app.aboutToQuit.connect(note_quit)
    return True


def _quit_was_requested(marker: Path) -> bool:
    try:
        if marker.exists():
            marker.unlink()
            return True
    except OSError:
        return True
    return False


def child_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    return [sys.executable, *sys.argv]


def run(
    spawn: Callable[[list[str], dict], int] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    from nikki.core import app_log

    app_log.setup()
    log = app_log.get("supervisor")
    spawn = spawn or (lambda cmd, env: subprocess.call(cmd, env=env))
    restarts: list[float] = []
    marker = Path(tempfile.gettempdir()) / f"nikki-quit-{os.getpid()}.flag"
    while True:
        _quit_was_requested(marker)
        env = dict(os.environ, **{
            ENV_PARENT: str(os.getpid()), ENV_RESTARTS: str(len(restarts)), ENV_QUIT_MARKER: str(marker),
        })
        started = clock()
        code = spawn(child_command(), env)
        ran_min = (clock() - started) / 60
        quitting = _quit_was_requested(marker)
        if not is_crash(code):
            return code
        if quitting:
            log.warning("Nikki crashed while quitting (%s) after %.1f min; not restarting", describe(code), ran_min)
            return code
        now = clock()
        restarts = [t for t in restarts if now - t < WINDOW_S]
        if len(restarts) >= MAX_RESTARTS:
            log.error("Nikki crashed (%s) after %.1f min; %d restarts in %d min, giving up",
                      describe(code), ran_min, len(restarts), WINDOW_S // 60)
            return code
        restarts.append(now)
        log.error("Nikki crashed (%s) after %.1f min; restarting (%d/%d)",
                  describe(code), ran_min, len(restarts), MAX_RESTARTS)
        sleep(PAUSE_S)
