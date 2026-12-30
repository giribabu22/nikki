"""Tasks (P6.1 of docs/NIKKI_INTELLIGENCE_PLAN.md): the to-do list with the
things a plan needs -- priority, an estimate, a due date, a project, how
often it has slipped. They live in the same data/notes.json entries as
plain to-dos, as optional extra keys, so every older to-do still loads and
the Day View keeps working unchanged.

Pure helpers over those dicts; NotesStore does the persisting.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

HIGH, NORMAL, LOW = 1, 2, 3
DEFAULT_ESTIMATE_MIN = 30

_PRIORITY_RES = (
    (re.compile(r"\b(?:high|top)[- ]priority\b|\burgent(?:ly)?\b|\bimportant\b", re.I), HIGH),
    (re.compile(r"\blow[- ]priority\b|\bwhenever\b|\bno rush\b", re.I), LOW),
)
_ESTIMATE_RES = (
    (re.compile(r"\b(?:about |around |for )?half an hour\b", re.I), 30),
    (re.compile(r"\b(?:about |around |for )?an hour\b", re.I), 60),
    (re.compile(r"\b(?:about |around |for )?(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b", re.I), "h"),
    (re.compile(r"\b(?:about |around |for )?(\d+)\s*(?:minutes?|mins?|m)\b", re.I), "m"),
)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DUE_RE = re.compile(
    r"\b(?:by|due|before|until)\s+(?:end of day\s+)?(today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday|\d{4}-\d{2}-\d{2})\b",
    re.I,
)


def _next_weekday(today: date, name: str) -> date:
    ahead = (_WEEKDAYS.index(name) - today.weekday()) % 7
    return today + timedelta(days=ahead or 7)


def parse_due(word: str, today: date) -> date | None:
    word = word.lower()
    if word in ("today", "tonight"):
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    if word in _WEEKDAYS:
        return _next_weekday(today, word)
    try:
        return date.fromisoformat(word)
    except ValueError:
        return None


def parse_attributes(text: str, today: date | None = None) -> tuple[str, dict]:
    """("write the report, high priority, about an hour, by friday") ->
    ("write the report", {"priority": 1, "estimate_min": 60, "due": "2026-11-13"}).
    Only what was said comes back; the text keeps its wording minus those
    phrases."""
    today = today or date.today()
    attrs: dict = {}
    clean = text
    for pattern, level in _PRIORITY_RES:
        if pattern.search(clean):
            attrs["priority"] = level
            clean = pattern.sub("", clean)
            break
    for pattern, unit in _ESTIMATE_RES:
        match = pattern.search(clean)
        if match:
            minutes = unit if isinstance(unit, int) else float(match.group(1)) * (60 if unit == "h" else 1)
            attrs["estimate_min"] = max(5, min(int(minutes), 8 * 60))
            clean = pattern.sub("", clean, count=1)
            break
    match = _DUE_RE.search(clean)
    if match:
        due = parse_due(match.group(1), today)
        if due is not None:
            attrs["due"] = due.isoformat()
            clean = clean[:match.start()] + clean[match.end():]
    clean = re.sub(r"\s*,\s*(?:,\s*)*", ", ", clean).strip(" ,.")
    clean = re.sub(r"\s{2,}", " ", clean)
    return clean, attrs


@dataclass(frozen=True)
class Task:
    id: str
    text: str
    priority: int = NORMAL
    estimate_min: int = DEFAULT_ESTIMATE_MIN
    due: date | None = None
    project: str | None = None
    carried_over: int = 0
    done: bool = False

    @classmethod
    def from_item(cls, item: dict) -> "Task":
        due = None
        if item.get("due"):
            try:
                due = date.fromisoformat(str(item["due"]))
            except ValueError:
                pass
        return cls(
            id=str(item.get("id", "")),
            text=str(item.get("text", "")),
            priority=int(item.get("priority") or NORMAL),
            estimate_min=int(item.get("estimate_min") or DEFAULT_ESTIMATE_MIN),
            due=due,
            project=item.get("project") or None,
            carried_over=int(item.get("carried_over") or 0),
            done=bool(item.get("done")),
        )


def pending(notes) -> list[Task]:
    return [Task.from_item(i) for i in notes.pending_todos()]


def score(task: Task, today: date, goal_linked: bool = False) -> float:
    """Higher means sooner: overdue and due-today work, high priority, work
    that already slipped, and work tied to a goal."""
    total = {HIGH: 3.0, NORMAL: 1.5, LOW: 0.0}.get(task.priority, 1.5)
    if task.due is not None:
        days = (task.due - today).days
        total += 4.0 if days < 0 else 3.0 if days == 0 else 2.0 if days <= 2 else 1.0 if days <= 7 else 0.0
    total += min(2.0, 0.5 * task.carried_over)
    if goal_linked:
        total += 1.5
    return total


def describe(task: Task, today: date | None = None) -> str:
    """"write the report (high priority, about an hour, due Friday)"."""
    today = today or date.today()
    bits = []
    if task.priority == HIGH:
        bits.append("high priority")
    elif task.priority == LOW:
        bits.append("low priority")
    if task.estimate_min != DEFAULT_ESTIMATE_MIN:
        hours = task.estimate_min / 60
        bits.append(f"{task.estimate_min} minutes" if task.estimate_min < 60 else f"{hours:g} hour{'s' if hours != 1 else ''}")
    if task.due is not None:
        days = (task.due - today).days
        bits.append("overdue" if days < 0 else "due today" if days == 0 else "due tomorrow" if days == 1
                    else f"due {task.due.strftime('%A')}")
    return f"{task.text} ({', '.join(bits)})" if bits else task.text


class ProposedTasks:
    """Tasks Nikki picked up from conversation. They wait here for the user's
    say-so: nothing becomes a to-do until they accept it."""

    def __init__(self, path=None) -> None:
        from nikki.core.config import DATA_DIR

        self._path = path if path is not None else DATA_DIR / "proposed_tasks.json"

    def _load(self) -> list[str]:
        from nikki.core.save import load_json

        data = load_json(self._path, [])
        return [str(t) for t in data if isinstance(t, str)] if isinstance(data, list) else []

    def _save(self, items: list[str]) -> None:
        from nikki.core.save import save_json_atomic

        save_json_atomic(self._path, items)

    def add(self, text: str) -> bool:
        text = " ".join(text.split()).strip()
        items = self._load()
        if not text or text.lower() in (i.lower() for i in items):
            return False
        self._save((items + [text])[-20:])
        return True

    def list(self) -> list[str]:
        return self._load()

    def accept_all(self, notes) -> int:
        items = self._load()
        for text in items:
            clean, attrs = parse_attributes(text)
            notes.add_todo(clean or text, **attrs)
        self._save([])
        return len(items)

    def clear(self) -> int:
        n = len(self._load())
        self._save([])
        return n

    forget_all = clear

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        items = self._load()
        kept = [i for i in items if needle not in i.lower()] if needle else items
        if len(kept) != len(items):
            self._save(kept)
        return len(items) - len(kept)


def today_iso() -> str:
    return datetime.now().date().isoformat()
