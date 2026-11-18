"""Body log (E0 of docs/NIKKI_EMBODIMENT_PLAN.md): what her body actually did,
so "does she feel alive?" can be measured instead of guessed.

The session journal records what she said and felt; this records what her
body played, one line per *change*: the action the pet asked for, the clip
the 3D model really played for it (several actions can share one clip --
that sharing is one of the things we measure), her mood, whether she was
speaking, and her behaviour mode. scripts/liveliness_report.py joins it with
the journal.

Only animation names and timestamps -- never speech, screen or audio.
One JSONL file per day under data/body/, kept RETENTION_DAYS, cleared by
"clear all Nikki memory".
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from nikki.core.config import DATA_DIR

BODY_DIR = DATA_DIR / "body"
RETENTION_DAYS = 3


class BodyLog:
    def __init__(self, directory: Path = BODY_DIR) -> None:
        self.directory = Path(directory)
        self._lock = threading.Lock()
        self._last: tuple | None = None
        self._pruned_for: date | None = None

    def tick(self, *, action: str, clip: str, mood: str, talking: bool, model: str, mode: str = "",
             gesturing: bool = False, now: float | None = None) -> bool:
        """Called every animation tick; writes only when something changed.
        Returns whether a line was written."""
        key = (action, clip, mood, bool(talking), mode, model, bool(gesturing))
        if key == self._last:
            return False
        self._last = key
        entry = {
            "ts": round(time.time() if now is None else now, 3),
            "action": action, "clip": clip, "mood": mood,
            "talking": bool(talking), "mode": mode, "model": model,
            "gesturing": bool(gesturing),
        }
        self._append(entry)
        return True

    def _path(self, day: date) -> Path:
        return self.directory / f"{day.isoformat()}.jsonl"

    def _append(self, entry: dict) -> None:
        day = datetime.fromtimestamp(entry["ts"]).date()
        try:
            with self._lock:
                self.directory.mkdir(parents=True, exist_ok=True)
                with open(self._path(day), "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")
                if self._pruned_for != day:
                    self._prune(day)
                    self._pruned_for = day
        except OSError:
            pass  # measuring must never break her

    def _prune(self, today: date) -> None:
        cutoff = today - timedelta(days=RETENTION_DAYS)
        for p in self.directory.glob("*.jsonl"):
            try:
                if date.fromisoformat(p.stem) < cutoff:
                    p.unlink()
            except (ValueError, OSError):
                continue

    def forget_all(self) -> int:
        removed = 0
        with self._lock:
            for p in self.directory.glob("*.jsonl"):
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
            self._last = None
        return removed


def load(day: date, directory: Path = BODY_DIR) -> list[dict]:
    path = Path(directory) / f"{day.isoformat()}.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


_shared: BodyLog | None = None


def shared() -> BodyLog:
    global _shared
    if _shared is None:
        _shared = BodyLog()
    return _shared
