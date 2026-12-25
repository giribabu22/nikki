"""Playwright's own Chromium, downloaded when Nikki needs it: Edge is the
browser she drives on Windows, and this build is the fallback when Edge
won't start. Nothing is downloaded while Edge works."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from nikki.core import debug_log
from nikki.core.child_env import child_env
from nikki.core.redact import redact_text

_INSTALL_TIMEOUT_S = 1200
_lock = threading.Lock()


def _driver_command() -> list[str]:
    from playwright._impl._driver import compute_driver_executable

    found = compute_driver_executable()
    return [*found] if isinstance(found, (tuple, list)) else [str(found)]


def _driver_env() -> dict:
    try:
        from playwright._impl._driver import get_driver_env

        raw = get_driver_env()
        pw_extra = {k: v for k, v in raw.items() if str(k).upper().startswith("PW_")}
        return child_env(nikki_settings=False, extra=pw_extra, environ=raw)
    except Exception:
        return child_env(nikki_settings=False)


def chromium_ready(executable_path: str | os.PathLike | None) -> bool:
    return bool(executable_path) and Path(executable_path).is_file()


def install_chromium(run=subprocess.run) -> tuple[bool, str]:
    """Run Playwright's installer for its Chromium build (and the headless
    shell). Returns (ok, message); never raises."""
    with _lock:
        try:
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            result = run(
                [*_driver_command(), "install", "chromium"],
                env=_driver_env(),
                capture_output=True,
                text=True,
                timeout=_INSTALL_TIMEOUT_S,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired:
            return False, "the Chromium download took too long"
        except Exception as exc:
            return False, f"{type(exc).__name__}: {redact_text(str(exc))}"
        if result.returncode != 0:
            tail = (result.stderr or result.stdout or "").strip().splitlines()[-1:]
            detail = redact_text(" ".join(tail))
            return False, f"Playwright install exited with code {result.returncode} {detail}".strip()
        debug_log.log("browser_install", action="chromium", status="installed")
        return True, "Chromium installed"


def ensure_chromium(executable_path: str | os.PathLike | None, run=subprocess.run) -> bool:
    """True when Playwright's Chromium is there, downloading it first if it
    isn't. An unknown path (None) is left to the launch to sort out."""
    if executable_path is None or chromium_ready(executable_path):
        return True
    print("Nikki: downloading Playwright's Chromium so I can still use a browser...", flush=True)
    ok, msg = install_chromium(run)
    if not ok:
        print(f"Nikki: couldn't download Chromium ({msg})", flush=True)
    return ok and chromium_ready(executable_path)
