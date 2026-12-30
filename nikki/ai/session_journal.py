"""Session journal (M1 of docs/NIKKI_MASTER_PLAN.md): one timeline of what
was said, done and noticed, so later behavior can build on what happened
earlier in the session instead of starting from zero every time.

The four memory stores each keep one *kind* of thing -- habit patterns
(memory.py), facts (semantic_memory.py), notable episodes
(episodic_memory.py), milestones (relationship_memory.py). The journal keeps
the *sequence*: both sides of every exchange (user_said, and nikki_said for
every spoken line including ambient remarks and reminders, via tts's
said-listener), what Nikki did (action_done), and the context that frames it
(app focus, screen lock/idle, meetings, goals, open questions).

Fed entirely from the bus through one declarative table (_EVENTS, same shape
as reactions.py's REACTIONS), so no feature needs to know the journal
exists. Entries are short summaries -- spoken text, app names, intents --
never keystrokes, screen content or audio. Persisted as one JSONL file per
calendar day under data/journal/, kept RETENTION_DAYS, and covered by the
"forget today" / "clear all Nikki memory" commands.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from nikki.ai.context import CODING_APPS
from nikki.core.config import DATA_DIR
from nikki.core.redact import redact_sensitive, redact_sensitive_values
from nikki.core.save import append_jsonl, load_jsonl, save_jsonl_atomic

JOURNAL_DIR = DATA_DIR / "journal"

RETENTION_DAYS = 14
_LOAD_DAYS = 2
_MAX_IN_MEMORY = 2000


@dataclass(frozen=True)
class JournalEntry:
    ts: float
    kind: str
    summary: str
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        entry = {"ts": self.ts, "kind": self.kind, "summary": self.summary}
        if self.data:
            entry["data"] = self.data
        return entry

    @classmethod
    def from_dict(cls, raw) -> JournalEntry | None:
        if not isinstance(raw, dict):
            return None
        try:
            return cls(float(raw["ts"]), str(raw["kind"]), str(raw["summary"]), dict(raw.get("data") or {}))
        except (KeyError, TypeError, ValueError):
            return None


def _scalars(payload: dict, skip: tuple[str, ...] = ("text",)) -> dict:
    """The JSON-safe scalar fields of a bus payload -- enough to filter and
    count by later, without dragging whole analysis/record objects along."""
    return {
        k: v
        for k, v in payload.items()
        if k not in skip and (v is None or isinstance(v, (str, int, float, bool)))
    }


def _action_summary(p: dict) -> str | None:
    intent = p.get("intent")
    if not intent:
        return None
    detail = p.get("detail")
    summary = f"{intent}: {detail}" if detail else str(intent)
    return summary if p.get("ok", True) else f"{summary} (failed)"


def _interview_summary(p: dict) -> str | None:
    record = p.get("record") or {}
    topic = record.get("topic") or "general"
    score = record.get("score")
    return f"{topic} interview" + (f", scored {score}/100" if score is not None else "")


def _interview_data(p: dict) -> dict:
    record = p.get("record") or {}
    return {k: record.get(k) for k in ("topic", "level", "score")}


def _gold_summary(p: dict) -> str:
    alerts = p.get("alerts") or []
    first = alerts[0] if alerts and isinstance(alerts[0], str) else None
    return f"gold alert: {first}" if first else "gold buying alert"


def _feeling_summary(p: dict) -> str | None:
    """A fresh reaction the emotion engine had to something (emotion_update):
    what she felt and why. Settling down, a cue that didn't change the
    feeling, and the tone of her own reply aren't moments worth keeping."""
    cause = p.get("cause")
    if not cause or cause == "conversation" or p.get("settling") or p.get("acknowledged") or not p.get("new"):
        return None
    return f"felt {p['new']}: {p.get('reason') or cause}"


_EVENTS: dict[str, tuple[str, Callable[[dict], str | None], Callable[[dict], dict]]] = {
    "user_said": ("user_said", lambda p: p.get("text"), _scalars),
    "nikki_said": ("nikki_said", lambda p: p.get("text"), _scalars),
    "action_done": ("action", _action_summary, _scalars),
    "app_focused": ("context", lambda p: f"focused {p['app']}" if p.get("app") else None, _scalars),
    "project_focused": (
        "context",
        lambda p: f"working on {p['project']}" if p.get("project") and p.get("app") else None,
        _scalars,
    ),
    "session_locked": ("segment", lambda p: "screen locked" if p.get("locked") else "screen unlocked", _scalars),
    "session_woke": ("segment", lambda p: "woke from sleep", _scalars),
    "idle_state": ("segment", lambda p: "went idle" if p.get("idle") else "back from idle", _scalars),
    "meeting_started": ("event", lambda p: f"meeting started: {p.get('text') or 'a meeting'}", _scalars),
    "interview_ended": ("episode", _interview_summary, _interview_data),
    "game_win": ("episode", lambda p: f"won {p.get('game') or 'a game'}", _scalars),
    "game_loss": ("episode", lambda p: f"played {p.get('game') or 'a game'}", _scalars),
    "goal_changed": ("goal", lambda p: f"goal: {p['new']}" if p.get("new") else None, _scalars),
    "gold_alert": ("event", _gold_summary, lambda p: {}),
    "reminder_fired": ("reminder", lambda p: f"reminder due: {p['what']}" if p.get("what") else None, _scalars),
    "meeting_ended": ("event", lambda p: f"meeting ended: {p.get('text') or 'a meeting'}", _scalars),
    "thread_opened": ("thread", lambda p: f"asked: {p.get('question') or p.get('thread')}", _scalars),
    "thread_closed": ("thread", lambda p: f"{p.get('thread')}: {p.get('outcome')}", _scalars),
    "build_failure": ("event", lambda p: "build failed", _scalars),
    "build_success": ("event", lambda p: "build passed", _scalars),
    "emotion_update": ("feeling", _feeling_summary, lambda p: {"mood": p.get("new"), "cause": p.get("cause")}),
}


class SessionJournal:
    def __init__(self, directory: Path = JOURNAL_DIR, now: float | None = None) -> None:
        self._dir = Path(directory)
        self._lock = threading.Lock()
        self._entries: deque[JournalEntry] = deque(maxlen=_MAX_IN_MEMORY)
        self._load_recent(time.time() if now is None else now)

    def _path_for(self, day: date) -> Path:
        return self._dir / f"{day.isoformat()}.jsonl"

    def _load_recent(self, now: float) -> None:
        today = datetime.fromtimestamp(now).date()
        for offset in range(_LOAD_DAYS - 1, -1, -1):
            for raw in load_jsonl(self._path_for(today - timedelta(days=offset)), []):
                entry = JournalEntry.from_dict(raw)
                if entry is not None:
                    self._entries.append(entry)

    def record(self, kind: str, summary: str, data: dict | None = None, now: float | None = None) -> JournalEntry:
        entry = JournalEntry(time.time() if now is None else now, kind, redact_sensitive(summary),
                             redact_sensitive_values(dict(data or {})))
        with self._lock:
            self._entries.append(entry)
            append_jsonl(self._path_for(datetime.fromtimestamp(entry.ts).date()), entry.to_dict())
        return entry

    def recent(self, n: int = 20, kinds: tuple[str, ...] | None = None) -> list[JournalEntry]:
        with self._lock:
            entries = [e for e in self._entries if kinds is None or e.kind in kinds]
        return entries[-n:]

    def since(
    self,
    seconds: float,
    now: float | None = None,
    kinds: tuple[str, ...] | None = None,
) -> list[JournalEntry]:
        cutoff = (time.time() if now is None else now) - seconds
        with self._lock:
            return [e for e in self._entries if e.ts >= cutoff and (kinds is None or e.kind in kinds)]

    def last(self, kind: str) -> JournalEntry | None:
        with self._lock:
            for entry in reversed(self._entries):
                if entry.kind == kind:
                    return entry
        return None

    def forget_today(self, now: float | None = None) -> int:
        today = datetime.fromtimestamp(time.time() if now is None else now).date()
        with self._lock:
            kept = [e for e in self._entries if datetime.fromtimestamp(e.ts).date() != today]
            removed = len(self._entries) - len(kept)
            self._entries = deque(kept, maxlen=_MAX_IN_MEMORY)
            self._path_for(today).unlink(missing_ok=True)
        return removed

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        if not needle:
            return 0

        def mentions(raw) -> bool:
            return needle in json.dumps(raw, ensure_ascii=False, default=str).lower()

        removed = 0
        with self._lock:
            kept = [e for e in self._entries if not mentions(e.to_dict())]
            self._entries = deque(kept, maxlen=_MAX_IN_MEMORY)
            for path in sorted(self._dir.glob("*.jsonl")):
                rows = load_jsonl(path, [])
                survivors = [r for r in rows if not mentions(r)]
                if len(survivors) != len(rows):
                    removed += len(rows) - len(survivors)
                    save_jsonl_atomic(path, survivors)
        return removed

    def forget_all(self) -> int:
        with self._lock:
            removed = len(self._entries)
            self._entries.clear()
            for path in self._dir.glob("*.jsonl"):
                path.unlink(missing_ok=True)
        return removed

    def prune_old(self, now: float | None = None, retention_days: int = RETENTION_DAYS) -> int:
        """Deletes day files (and drops in-memory entries) older than the
        retention window. Called on the 60s tick, so it's cheap when there's
        nothing to do: one directory listing."""
        now = time.time() if now is None else now
        cutoff_day = datetime.fromtimestamp(now).date() - timedelta(days=retention_days)
        removed = 0
        with self._lock:
            for path in self._dir.glob("*.jsonl"):
                try:
                    day = date.fromisoformat(path.stem)
                except ValueError:
                    continue
                if day < cutoff_day:
                    path.unlink(missing_ok=True)
                    removed += 1
            cutoff_ts = datetime.combine(cutoff_day, datetime.min.time()).timestamp()
            if self._entries and self._entries[0].ts < cutoff_ts:
                self._entries = deque((e for e in self._entries if e.ts >= cutoff_ts), maxlen=_MAX_IN_MEMORY)
        return removed

    def _on_event(self, event: str, payload: dict) -> None:
        kind, summarize, extract = _EVENTS[event]
        summary = summarize(payload)
        if summary:
            self.record(kind, summary, {"event": event, **extract(payload)})

    def today_summary(self, now: float | None = None) -> dict:
        return day_summary(self, day=None, now=now)

    def subscribe_to(self, bus) -> None:
        for event in _EVENTS:
            bus.subscribe(event, lambda _e=event, **payload: self._on_event(_e, payload))


_STRETCH_ENDERS = ("context", "segment")

_CODING_APPS = CODING_APPS


def summarize_day(entries: list[JournalEntry], until: float | None = None) -> dict:
    """What a day's entries add up to, for the evening recap, the next
    morning's briefing and welcome-back lines. Only facts the journal
    actually holds -- nothing is guessed."""
    entries = sorted(entries, key=lambda e: e.ts)
    summary = {
        "plan": None,
        "app_minutes": {},
        "apps": {},
        "coding_minutes": 0.0,
        "meetings": [],
        "interviews": [],
        "games_won": 0,
        "games_played": 0,
        "games": {"won": 0, "played": 0},
        "reminders_due": [],
        "reminders_done": [],
        "reminders_snoozed": [],
        "reminders": {"due": [], "done": [], "snoozed": []},
        "breaks": 0,
        "exchanges": 0,
        "conversations": 0,
        "feelings": [],
    }
    from nikki.mind import activity

    summary["app_minutes"] = activity.minutes_by(activity.segments_from_journal(entries, until=until))
    for e in entries:
        if e.kind == "user_said":
            summary["exchanges"] += 1
        elif e.kind == "action":
            intent, detail = e.data.get("intent"), e.data.get("detail") or ""
            if intent == "plan_today" and detail:
                summary["plan"] = detail
            elif intent == "reminder_done":
                summary["reminders_done"].append(detail)
            elif intent == "snooze_reminder":
                summary["reminders_snoozed"].append(detail)
            elif intent == "took_break":
                summary["breaks"] += 1
        elif e.kind == "feeling":
            summary["feelings"].append({"mood": e.data.get("mood"), "cause": e.data.get("cause")})
        elif e.kind == "reminder" and e.data.get("what"):
            summary["reminders_due"].append(e.data["what"])
        elif e.kind == "event" and e.summary.startswith("meeting started: "):
            summary["meetings"].append(e.summary[len("meeting started: "):])
        elif e.kind == "episode":
            if e.data.get("event") == "interview_ended":
                summary["interviews"].append({"topic": e.data.get("topic"), "score": e.data.get("score")})
            elif e.data.get("event") in ("game_win", "game_loss"):
                summary["games_played"] += 1
                summary["games_won"] += e.data.get("event") == "game_win"

    summary["apps"] = dict(summary["app_minutes"])
    summary["conversations"] = summary["exchanges"]
    summary["games"] = {"won": summary["games_won"], "played": summary["games_played"]}
    summary["reminders"] = {
        "due": list(summary["reminders_due"]),
        "done": list(summary["reminders_done"]),
        "snoozed": list(summary["reminders_snoozed"]),
    }
    coding = sum(
        mins
        for app_name, mins in summary["app_minutes"].items()
        if any(c in app_name.lower() for c in _CODING_APPS)
    )
    summary["coding_minutes"] = round(coding, 1)
    return summary


def _day_of(ts: float) -> date:
    return datetime.fromtimestamp(ts).date()


def _entries_for_day(journal: "SessionJournal", day: date) -> list[JournalEntry]:
    with journal._lock:
        loaded = [e for e in journal._entries if _day_of(e.ts) == day]
    if loaded or day == date.today():
        return loaded
    raw = load_jsonl(journal._path_for(day), [])
    return [e for e in (JournalEntry.from_dict(r) for r in raw) if e is not None]


def day_summary(journal: "SessionJournal", day: date | None = None, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    day = day or _day_of(now)
    until = now if day == _day_of(now) else None
    return summarize_day(_entries_for_day(journal, day), until=until)


def top_app(summary: dict) -> tuple[str, float] | None:
    apps = summary["app_minutes"]
    if not apps:
        return None
    name = max(apps, key=apps.get)
    return name, apps[name]


def describe_minutes(minutes: float) -> str:
    if minutes < 50:
        return f"about {max(5, round(minutes / 5) * 5)} minutes"
    hours = round(minutes / 30) / 2
    return f"about {hours:g} hour{'s' if hours != 1 else ''}"
