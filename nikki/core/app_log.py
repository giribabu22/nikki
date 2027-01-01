"""Always-on, size-capped application log (data/nikki.log).

debug_log is opt-in tracing; this is the operational record that is there
when something goes wrong without anyone having enabled anything. WARNING and
above from the "nikki" logger tree, plus uncaught exceptions (the crash
reporter writes through it), 5 files x 512 KB at most. Nothing is sent
anywhere. Conversation text is not logged here.
"""
from __future__ import annotations

import asyncio
import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.redact import redact_data, redact_exception, redact_text

LOG_FILE = DATA_DIR / "nikki.log"
MAX_BYTES = 512 * 1024
BACKUPS = 4
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_QUIET_VALUES = frozenset({"0", "false", "no", "off"})
_ON_VALUES = frozenset({"1", "true", "yes", "on"})
_tls = threading.local()
_qt_handler_installed = False
_prev_qt_handler = None


def error_prints_enabled() -> bool:
    """True unless NIKKI_ERROR_PRINTS is explicitly set to a falsy value."""
    return os.getenv("NIKKI_ERROR_PRINTS", "true").strip().lower() not in _QUIET_VALUES


def task_trace_enabled() -> bool:
    """True unless NIKKI_TASK_TRACE is explicitly set to a falsy value."""
    return os.getenv("NIKKI_TASK_TRACE", "true").strip().lower() not in _QUIET_VALUES


def step_log_enabled() -> bool:
    """True only when NIKKI_STEP_LOG is explicitly enabled (e.g. NIKKI_STEP_LOG=1)."""
    return os.getenv("NIKKI_STEP_LOG", "").strip().lower() in _ON_VALUES


def step_log(message: str) -> None:
    """Print a [Nikki STEP] diagnostic line when NIKKI_STEP_LOG is enabled. Never raises."""
    if not step_log_enabled():
        return
    try:
        print(f"[Nikki STEP] {message}", flush=True)
    except Exception:
        pass


def task_trace(tag: str, message: str) -> None:
    """Print a redacted live task trace line to stderr (when enabled). Never raises."""
    if not task_trace_enabled() or sys.stderr is None:
        return
    try:
        clean_tag = str(tag or "TASK").strip()
        clean_msg = redact_text(str(message or "")).replace("\r\n", "\n")
        print(f"[Nikki TASK] {clean_tag}: {clean_msg}", file=sys.stderr, flush=True)
    except Exception:
        pass


def report_error(
    where: str,
    exc: BaseException | str,
    *,
    context: str = "",
    level: int = logging.WARNING,
) -> None:
    """Print a redacted error line to stderr (when enabled) and log to data/nikki.log.

    Safe to call from any ``except`` block or global hook: never raises.
    """
    if getattr(_tls, "in_report_error", False):
        return
    _tls.in_report_error = True
    try:
        where_clean = str(where or "nikki").strip()
        if isinstance(exc, BaseException):
            detail = redact_exception(exc)
        else:
            detail = redact_text(str(exc))
        ctx = f" [{redact_text(context)}]" if context else ""
        line = f"[Nikki ERROR] {where_clean}{ctx}: {detail}"

        if error_prints_enabled() and sys.stderr is not None:
            try:
                print(line, file=sys.stderr, flush=True)
            except Exception:
                pass

        logger_name = where_clean.split(":", 1)[0].split(".", 1)[0] or "app"
        try:
            get(logger_name).log(level, "%s%s: %s", where_clean, ctx, detail)
        except Exception:
            pass
    finally:
        _tls.in_report_error = False


def install_qt_message_handler() -> bool:
    """Forward Qt warnings, critical messages, and fatal messages through report_error."""
    global _qt_handler_installed, _prev_qt_handler
    if _qt_handler_installed:
        return True
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except Exception:
        return False

    def _qt_handler(mode, ctx, message) -> None:
        try:
            if mode == QtMsgType.QtFatalMsg:
                lvl = logging.CRITICAL
                kind = "qt.fatal"
            elif mode == QtMsgType.QtCriticalMsg:
                lvl = logging.ERROR
                kind = "qt.critical"
            elif mode == QtMsgType.QtWarningMsg:
                lvl = logging.WARNING
                kind = "qt.warning"
            else:
                return
            loc = ""
            if ctx is not None:
                fname = getattr(ctx, "file", None) or ""
                line = getattr(ctx, "line", None) or 0
                if fname:
                    loc = f"{fname}:{line}"
            report_error(kind, str(message), context=loc, level=lvl)
        except Exception:
            pass

    _prev_qt_handler = qInstallMessageHandler(_qt_handler)
    _qt_handler_installed = True
    return True


def install_asyncio_exception_handler(loop: asyncio.AbstractEventLoop | None = None) -> bool:
    """Attach a redacted exception handler to an asyncio event loop."""
    if loop is None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False

    def _handler(_loop: asyncio.AbstractEventLoop, context: dict) -> None:
        msg = str(context.get("message") or "unhandled asyncio error")
        exc = context.get("exception")
        if exc is not None:
            report_error("asyncio", exc, context=msg, level=logging.ERROR)
        else:
            report_error("asyncio", msg, level=logging.ERROR)

    try:
        loop.set_exception_handler(_handler)
        return True
    except Exception:
        return False


class _RedactingFilter(logging.Filter):
    _nikki_redact_filter = True

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            record.args = redact_data(record.args)
        return True


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def setup(path: Path | None = None, level: int = logging.WARNING) -> logging.Logger:
    """Attach the rotating handler to the "nikki" logger once; safe to call twice."""
    log = logging.getLogger("nikki")
    if not any(getattr(f, "_nikki_redact_filter", False) for f in log.filters):
        log.addFilter(_RedactingFilter())
    target = Path(path or LOG_FILE)
    for h in log.handlers:
        if getattr(h, "_nikki_app_log", False):
            return log
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            target, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8", delay=True
        )
    except OSError:
        return log
    handler._nikki_app_log = True  # type: ignore[attr-defined]
    handler.setFormatter(_RedactingFormatter(_FORMAT))
    handler.setLevel(level)
    log.addHandler(handler)
    log.setLevel(min(log.level or level, level) if log.level else level)
    return log


def get(name: str) -> logging.Logger:
    """A child logger: app_log.get("tts").warning("worker restarted")."""
    return logging.getLogger(f"nikki.{name}")
