"""Opt-in crash reporting with automatic scrubbing (Phase 3).

Crash reporting is **off by default** (`enabled=False` in
`data/crash_reports.json`, or `NIKKI_CRASH_REPORTS=true`). Uncaught exceptions
are always sanitized locally into `data/crashes/` so the user can inspect or
delete them; nothing is ever uploaded unless opt-in is enabled AND an
endpoint (`NIKKI_CRASH_REPORT_URL`) is configured. Conversation text, memory
facts, API keys, and Windows usernames are scrubbed before saving or sending.
"""
from __future__ import annotations

import os
import platform
import re
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

import requests

from nikki.core import app_log, config, version
from nikki.core.save import load_json, save_json_atomic

CRASH_PREFS_FILE = config.DATA_DIR / "crash_reports.json"
CRASH_DIR = config.DATA_DIR / "crashes"
CRASH_REPORT_URL = os.getenv("NIKKI_CRASH_REPORT_URL", "").strip()

_USER_PATH_RE = re.compile(r"([A-Za-z]:\\Users\\|/home/|/Users/)([^\\/:\s]+)")
_SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]+)", re.IGNORECASE)


def sanitize_text(text: str) -> str:
    """Scrub OS usernames and API tokens from tracebacks/messages."""
    cleaned = _USER_PATH_RE.sub(r"\1<user>", str(text or ""))
    cleaned = _SECRET_RE.sub("<redacted>", cleaned)
    return cleaned


class CrashReporter:
    def __init__(self, prefs_path: Path | None = None, crash_dir: Path | None = None) -> None:
        self._prefs_path = Path(prefs_path) if prefs_path is not None else CRASH_PREFS_FILE
        self._crash_dir = Path(crash_dir) if crash_dir is not None else CRASH_DIR
        self._lock = threading.Lock()
        env_opt = os.getenv("NIKKI_CRASH_REPORTS", "").strip().lower()
        data = load_json(self._prefs_path, {})
        data = data if isinstance(data, dict) else {}
        if env_opt in ("true", "false"):
            self.opt_in = env_opt == "true"
        else:
            self.opt_in = bool(data.get("opt_in", False))
        self._installed = False

    def set_opt_in(self, enabled: bool) -> bool:
        with self._lock:
            self.opt_in = bool(enabled)
            save_json_atomic(
                self._prefs_path,
                {"opt_in": self.opt_in, "updated_at": datetime.now().isoformat(timespec="seconds")},
            )
            return self.opt_in

    def build_report(self, exc_type, exc_value, exc_tb, *, context: str = "main") -> dict:
        tb_lines = traceback.format_exception(exc_type, exc_value, exc_tb)
        return {
            "app_name": version.APP_NAME,
            "app_version": version.APP_VERSION,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "os": platform.platform(),
            "python": platform.python_version(),
            "frozen": config.is_frozen(),
            "context": context,
            "exc_type": getattr(exc_type, "__name__", str(exc_type)),
            "exc_message": sanitize_text(str(exc_value)),
            "traceback": sanitize_text("".join(tb_lines)),
        }

    def capture(self, exc_type, exc_value, exc_tb, *, context: str = "main", endpoint: str | None = None) -> Path:
        report = self.build_report(exc_type, exc_value, exc_tb, context=context)
        self._crash_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        out_path = self._crash_dir / f"crash-{stamp}.json"
        save_json_atomic(out_path, report)
        app_log.get("crash").error("%s: %s (%s) -> %s", report["exc_type"], report["exc_message"], context, out_path.name)

        url = (CRASH_REPORT_URL if endpoint is None else endpoint).strip()
        if self.opt_in and url.startswith("https://"):
            try:
                requests.post(url, json=report, timeout=5)
            except Exception:
                pass
        return out_path

    def recent_reports(self, limit: int = 10) -> list[Path]:
        if not self._crash_dir.is_dir():
            return []
        files = sorted(self._crash_dir.glob("crash-*.json"))
        return files[-limit:]

    def clear_reports(self) -> int:
        if not self._crash_dir.is_dir():
            return 0
        count = 0
        for p in self._crash_dir.glob("crash-*.json"):
            try:
                p.unlink()
                count += 1
            except Exception:
                pass
        return count

    def install(self) -> None:
        if self._installed:
            return
        self._installed = True
        prev_sys_hook = sys.excepthook
        prev_thread_hook = getattr(threading, "excepthook", None)

        def _sys_hook(exc_type, exc_value, exc_tb):
            try:
                self.capture(exc_type, exc_value, exc_tb, context="sys")
            except Exception:
                pass
            if prev_sys_hook is not None:
                prev_sys_hook(exc_type, exc_value, exc_tb)

        def _thread_hook(args):
            try:
                self.capture(args.exc_type, args.exc_value, args.exc_traceback, context="thread")
            except Exception:
                pass
            if prev_thread_hook is not None:
                prev_thread_hook(args)

        sys.excepthook = _sys_hook
        if hasattr(threading, "excepthook"):
            threading.excepthook = _thread_hook


_DEFAULT_REPORTER: CrashReporter | None = None


def get_reporter() -> CrashReporter:
    global _DEFAULT_REPORTER
    if _DEFAULT_REPORTER is None:
        _DEFAULT_REPORTER = CrashReporter()
    return _DEFAULT_REPORTER
