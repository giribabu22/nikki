"""Phase 0 (Character 2.0 plan) instrumentation: a single, cheap place for
every character-relevant system to record what it just did -- mood changes,
need changes, affection changes, state transitions, reaction selection,
memory writes, speech decisions -- so later phases (Character Identity,
Emotional Cause/Effect, Character Brain, ...) can be compared against this
"before" baseline instead of guessing whether a behavior regressed.

Two independent things happen on every log() call:
  1. The event is always appended to an in-memory ring buffer (`recent`),
     regardless of NIKKI_DEBUG -- cheap (a dict + deque append), and it's
     what powers the live "show internal state" panel (nikki/ui/ui_menu.py)
     without needing a restart or a file tail.
  2. It's only written to data/debug.log when NIKKI_DEBUG=true -- the
     opt-in, same pattern every other feature flag in config.py follows.

Deliberately not a replacement for history.py or memory.py's event log --
this is transient, developer-facing tracing, not a persisted store.
"""
from __future__ import annotations

import atexit
import logging
import logging.handlers
import os
import time
from collections import deque
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.redact import redact_data, redact_text

DEBUG_LOG_FILE = DATA_DIR / "debug.log"
DEBUG_LOG_MAX_BYTES = 1024 * 1024
DEBUG_LOG_BACKUP_COUNT = 3

ENABLED = os.getenv("NIKKI_DEBUG", "false").strip().lower() == "true"

_RECENT_MAXLEN = 200
recent: deque[dict] = deque(maxlen=_RECENT_MAXLEN)

_logger = logging.getLogger("nikki.debug")
_logger.propagate = False


def shutdown() -> None:
    """Flush, close, and detach any debug log file handlers cleanly."""
    for handler in list(_logger.handlers):
        if getattr(handler, "_nikki_debug_log", False):
            try:
                handler.flush()
            except OSError:
                pass
            try:
                handler.close()
            except OSError:
                pass
            _logger.removeHandler(handler)


def _configure_file_handler(
    path: Path | None = None,
    *,
    max_bytes: int = DEBUG_LOG_MAX_BYTES,
    backup_count: int = DEBUG_LOG_BACKUP_COUNT,
) -> logging.Handler | None:
    """Attach a bounded RotatingFileHandler to `nikki.debug`, failing safely on I/O errors."""
    shutdown()
    target = Path(path or DEBUG_LOG_FILE)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            target,
            maxBytes=max(1, int(max_bytes)),
            backupCount=max(0, int(backup_count)),
            encoding="utf-8",
            delay=True,
        )
    except OSError:
        return None
    handler._nikki_debug_log = True  # type: ignore[attr-defined]
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    _logger.addHandler(handler)
    _logger.setLevel(logging.DEBUG)
    return handler


if ENABLED and not _logger.handlers:
    _configure_file_handler()
atexit.register(shutdown)


def log(category: str, **fields) -> None:
    """Record one structured debug event. `category` is one of: mood, need,
    affection, state, reaction, memory, speech -- callers pass whatever
    fields make sense for that category (e.g. old=, new=, reason=)."""
    safe_fields = redact_data(fields)
    entry = {"ts": time.time(), "category": category, **safe_fields}
    recent.append(entry)
    if ENABLED:
        line = redact_text(" ".join(f"{k}={v}" for k, v in entry.items() if k != "ts"))
        try:
            _logger.debug(line)
        except OSError:
            pass


def clear() -> None:
    recent.clear()
    shutdown()
    for path in DEBUG_LOG_FILE.parent.glob(DEBUG_LOG_FILE.name + "*"):
        path.unlink(missing_ok=True)
    if ENABLED:
        _configure_file_handler()


def recent_events(limit: int = 20) -> list[dict]:
    """The most recent `limit` logged events, oldest first."""
    items = list(recent)
    return items[-limit:]


def format_recent(limit: int = 20) -> str:
    """recent_events(), rendered as one line per entry for a debug panel."""
    lines = []
    for entry in recent_events(limit):
        when = time.strftime("%H:%M:%S", time.localtime(entry["ts"]))
        fields = " ".join(f"{k}={v}" for k, v in entry.items() if k not in ("ts", "category"))
        lines.append(f"[{when}] {entry['category']}: {fields}" if fields else f"[{when}] {entry['category']}")
    return "\n".join(lines) if lines else "(no debug events recorded yet)"


def last_event_line() -> str:
    """The single most recent event, one compact line -- Character 2.0
    Phase 14's live HUD "Last Event" field. Same field formatting as
    format_recent, minus the timestamp (the HUD itself is the live view;
    a wall-clock stamp on every one-line refresh isn't worth the noise)."""
    if not recent:
        return "(none yet)"
    entry = recent[-1]
    fields = " ".join(f"{k}={v}" for k, v in entry.items() if k not in ("ts", "category"))
    return f"{entry['category']}: {fields}" if fields else entry["category"]


def last_decision() -> tuple[str, str]:
    """The most recent logged event that carried an explicit `reason` --
    character_brain.py's decide_app_focus and daily_life.py's goal picks
    both log why they fired (or didn't) -- for Phase 14's live HUD
    "Decision"/"Reason" fields. Falls back to ("(none yet)", "") when
    nothing in the ring buffer has a reason yet."""
    for entry in reversed(recent):
        reason = entry.get("reason")
        if reason:
            label = entry.get("event") or entry.get("new") or entry.get("category")
            return str(label), str(reason)
    return "(none yet)", ""
