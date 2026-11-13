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

LOG_FILE = DATA_DIR / "nikki.log"
MAX_BYTES = 512 * 1024
BACKUPS = 4
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def setup(path: Path | None = None, level: int = logging.WARNING) -> logging.Logger:
    """Attach the rotating handler to the "nikki" logger once; safe to call twice."""
    log = logging.getLogger("nikki")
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
        return log  # logging must never stop the app from starting
    handler._nikki_app_log = True  # type: ignore[attr-defined]
    handler.setFormatter(logging.Formatter(_FORMAT))
    handler.setLevel(level)
    log.addHandler(handler)
    log.setLevel(min(log.level or level, level) if log.level else level)
    return log


def get(name: str) -> logging.Logger:
    """A child logger: app_log.get("tts").warning("worker restarted")."""
    return logging.getLogger(f"nikki.{name}")
