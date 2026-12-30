"""Daily digests (P2.5 of docs/NIKKI_INTELLIGENCE_PLAN.md): one small summary
per day that outlives the 14-day raw journal, so weekly and monthly views
never need longer raw retention.

A digest holds counts and names only -- minutes per app and project, how
often focus switched, meetings, interviews, reminders done, the plan the user
gave -- the same facts summarize_day already derives. Written on the tick
while NIKKI_ACTIVITY_INSIGHTS is on; kept until the user deletes it ("forget
today" / "forget everything"); prune_old on the journal never touches it.
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic
from nikki.ai.session_journal import day_summary, _entries_for_day
from nikki.mind import activity, forgetting

DIGEST_DIR = DATA_DIR / "digests"


_TOUGH_CAUSES = frozenset({
    "user_crisis",
    "user_distress",
    "user_sad",
    "user_tired",
    "user_expressed_sad",
    "user_expressed_tired",
    "user_expressed_stressed",
    "user_expressed_frustrated",
})


def _is_tough_day(feelings: list[dict]) -> bool:
    return any((f.get("cause") or "") in _TOUGH_CAUSES for f in feelings if isinstance(f, dict))


def build_digest(
    journal, day: date, now: float | None = None, *, include_activity: bool | None = None
) -> dict | None:
    """The digest for `day` from the journal, or None when the journal holds
    nothing for it (no empty files)."""
    now = time.time() if now is None else now
    entries = _entries_for_day(journal, day)
    if not entries:
        return None
    if include_activity is None:
        include_activity = True
    until = now if day == datetime.fromtimestamp(now).date() else None
    summary = day_summary(journal, day, now)
    if include_activity:
        segments = activity.segments_from_journal(entries, until=until)
        app_minutes = {k: round(v, 1) for k, v in summary["app_minutes"].items()}
        project_minutes = {k: round(v, 1) for k, v in activity.minutes_by(segments, "project").items()}
        coding_minutes = summary["coding_minutes"]
        segment_count = len(segments)
        switches = sum(1 for a, b in zip(segments, segments[1:]) if a.app != b.app)
    else:
        app_minutes = {}
        project_minutes = {}
        coding_minutes = 0.0
        segment_count = 0
        switches = 0
    return {
        "day": day.isoformat(),
        "app_minutes": app_minutes,
        "project_minutes": project_minutes,
        "coding_minutes": coding_minutes,
        "segments": segment_count,
        "switches": switches,
        "exchanges": summary["exchanges"],
        "meetings": list(summary["meetings"]),
        "interviews": list(summary["interviews"]),
        "reminders_done": list(summary["reminders_done"]),
        "breaks": summary["breaks"],
        "plan": summary["plan"],
        "accomplishments": [],
        "tough_day": _is_tough_day(summary.get("feelings") or []),
    }


class DigestStore:
    def __init__(self, directory: Path = DIGEST_DIR) -> None:
        self._dir = Path(directory)

    def _path(self, day: date) -> Path:
        return self._dir / f"{day.isoformat()}.json"

    def load(self, day: date) -> dict | None:
        data = load_json(self._path(day), None)
        return data if isinstance(data, dict) else None

    def save(self, digest: dict) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        save_json_atomic(self._path(date.fromisoformat(digest["day"])), digest)

    def days(self) -> list[date]:
        found = []
        for path in self._dir.glob("*.json"):
            try:
                found.append(date.fromisoformat(path.stem))
            except ValueError:
                continue
        return sorted(found)

    def refresh(
        self, journal, now: float | None = None, *, include_activity: bool | None = None
    ) -> None:
        """Rewrite today's digest and finalise yesterday's if it is missing
        (the first tick after midnight). Accomplishments the user confirmed
        are kept across a rewrite."""
        now = time.time() if now is None else now
        today = datetime.fromtimestamp(now).date()
        for day in (today - timedelta(days=1), today):
            if day != today and self.load(day) is not None:
                continue
            seen = forgetting.epoch()
            digest = build_digest(journal, day, now, include_activity=include_activity)
            if digest is None:
                continue
            previous = self.load(day)
            if previous:
                digest["accomplishments"] = previous.get("accomplishments", [])
            with forgetting.unless_forgotten(seen) as still_wanted:
                if still_wanted:
                    self.save(digest)

    def add_accomplishment(self, text: str, now: float | None = None) -> bool:
        """Record something the user told her they finished, on today's digest
        (creating a bare one if the activity digest is off). False if it is
        already there."""
        text = " ".join(text.split()).strip(" .")
        if not text:
            return False
        today = datetime.fromtimestamp(time.time() if now is None else now).date()
        digest = self.load(today) or {
            "day": today.isoformat(), "app_minutes": {}, "project_minutes": {}, "coding_minutes": 0, "segments": 0,
            "switches": 0, "exchanges": 0, "meetings": [], "interviews": [], "reminders_done": [], "breaks": 0,
            "plan": None, "accomplishments": [],
        }
        items = digest.setdefault("accomplishments", [])
        if text.lower() in (i.lower() for i in items):
            return False
        items.append(text)
        self.save(digest)
        return True

    def forget_today(self, now: float | None = None) -> int:
        today = datetime.fromtimestamp(time.time() if now is None else now).date()
        path = self._path(today)
        existed = path.exists()
        path.unlink(missing_ok=True)
        return int(existed)

    def forget_matching(self, term: str, replacement: str = "[forgotten]") -> int:
        needle = str(term or "").strip()
        if not needle:
            return 0
        pattern = re.compile(re.escape(needle), re.IGNORECASE)

        def scrub(value):
            if isinstance(value, str):
                return pattern.sub(replacement, value)
            if isinstance(value, list):
                return [scrub(v) for v in value]
            if isinstance(value, dict):
                return {pattern.sub(replacement, k) if isinstance(k, str) else k: scrub(v) for k, v in value.items()}
            return value

        changed = 0
        for path in self._dir.glob("*.json"):
            digest = load_json(path, None)
            if digest is None:
                continue
            cleaned = scrub(digest)
            if cleaned != digest:
                save_json_atomic(path, cleaned)
                changed += 1
        return changed

    def forget_all(self) -> int:
        removed = 0
        for path in self._dir.glob("*.json"):
            path.unlink(missing_ok=True)
            removed += 1
        return removed
