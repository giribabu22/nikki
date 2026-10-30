"""EMO-style guard/watch mode.

EMO (the physical desktop robot) can "watch" a room and alert on motion
while you're away. Nikki's software equivalent builds entirely on the
*existing* opt-in ambient presence scan (presence.py, NIKKI_PRESENCE_SCAN) --
this module never starts the camera itself and never adds a second polling
loop. guard_mode is just a flag on NikkiState (see state.py); when the
presence sensor's empty->occupied transition fires while the flag is on,
ui.py publishes a distinct "guard_alert" event (kept separate from the
ordinary "presence" greeting, which still fires independently) and this
module logs the timestamp so "guard log" can read back who showed up and
when. No frames are ever touched here -- same privacy boundary as
presence.py, which never stores anything beyond a boolean.
"""
from __future__ import annotations

from datetime import datetime

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

GUARD_LOG_FILE = DATA_DIR / "guard_log.json"

# Keep only the most recent alerts -- this is a quick "anyone come by?"
# check, not a surveillance archive.
_MAX_LOG_ENTRIES = 20


def log_alert(now: datetime | None = None) -> None:
    now = now or datetime.now()
    entries = load_json(GUARD_LOG_FILE, [])
    if not isinstance(entries, list):
        entries = []
    entries.append(now.isoformat())
    save_json_atomic(GUARD_LOG_FILE, entries[-_MAX_LOG_ENTRIES:])


def recent_alerts() -> list[str]:
    """ISO timestamps, oldest first, most recent _MAX_LOG_ENTRIES only."""
    entries = load_json(GUARD_LOG_FILE, [])
    return entries if isinstance(entries, list) else []


def clear_log() -> None:
    save_json_atomic(GUARD_LOG_FILE, [])
