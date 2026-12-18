"""Always-on, size-capped application log (data/nikki.log).

debug_log is opt-in tracing; this is the operational record that is there
when something goes wrong without anyone having enabled anything. WARNING and
above from the "nikki" logger tree, plus uncaught exceptions (the crash
reporter writes through it), 5 files x 512 KB at most. Nothing is sent
anywhere. Conversation text is not logged here.
"""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.redact import redact_data, redact_text

LOG_FILE = DATA_DIR / "nikki.log"
MAX_BYTES = 512 * 1024
BACKUPS = 4
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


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
