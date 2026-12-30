"""The day plan (P6.4 of docs/NIKKI_INTELLIGENCE_PLAN.md): a realistic plan
for what is left of today, built from the calendar, the open tasks and the
user's working hours -- not a list that only grows.

`build_plan` is pure. Meetings are fixed; the rest of the working window is
free time; tasks go into it by score (overdue, priority, slipped, goal-linked)
using their estimates; a break is inserted whenever work has run longer
than the user's break interval; and whatever does not fit is returned as
overflow ("not today") instead of being squeezed in.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from nikki.mind import tasks as tasks_mod
from nikki.mind.tasks import Task
from nikki.mind.work_prefs import WorkPrefs

_ROUND_MIN = 5
_MIN_CHUNK_MIN = 15


@dataclass(frozen=True)
class Block:
    start: datetime
    end: datetime
    kind: str
    title: str
    task_id: str | None = None

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass(frozen=True)
class DayPlan:
    day: date
    blocks: tuple[Block, ...]
    overflow: tuple[Task, ...]
    free_minutes: int

    def task_ids(self) -> set[str]:
        return {b.task_id for b in self.blocks if b.task_id}


def _round_up(moment: datetime) -> datetime:
    moment = moment.replace(second=0, microsecond=0)
    extra = (-moment.minute) % _ROUND_MIN
    return moment + timedelta(minutes=extra)


def _at(day: date, hour: float) -> datetime:
    return datetime.combine(day, datetime.min.time()) + timedelta(minutes=round(hour * 60))


def _meeting_blocks(day: date, meetings: list[dict]) -> list[Block]:
    out = []
    for m in meetings:
        if m.get("all_day") or not m.get("start") or not m.get("end"):
            continue
        try:
            start = datetime.combine(day, datetime.strptime(m["start"], "%H:%M").time())
            end = datetime.combine(day, datetime.strptime(m["end"], "%H:%M").time())
        except ValueError:
            continue
        if end > start:
            out.append(Block(start, end, "meeting", str(m.get("name") or "meeting")))
    return sorted(out, key=lambda b: b.start)


def _free_intervals(window: tuple[datetime, datetime], taken: list[Block]) -> list[tuple[datetime, datetime]]:
    free, cursor = [], window[0]
    for b in sorted(taken, key=lambda b: b.start):
        if b.end <= cursor:
            continue
        if b.start > cursor:
            free.append((cursor, min(b.start, window[1])))
        cursor = max(cursor, b.end)
        if cursor >= window[1]:
            break
    if cursor < window[1]:
        free.append((cursor, window[1]))
    return [(s, e) for s, e in free if e > s]


def _chunks(task: Task, deep_block_min: int) -> list[tuple[Task, int, str]]:
    """A task longer than one deep-work block is split into block-sized parts."""
    total = max(5, task.estimate_min)
    if total <= deep_block_min:
        return [(task, total, task.text)]
    parts, left, n = [], total, 0
    count = -(-total // deep_block_min)
    while left > 0:
        n += 1
        size = min(deep_block_min, left)
        parts.append((task, size, f"{task.text} (part {n}/{count})"))
        left -= size
    return parts


def build_plan(
    now: datetime,
    meetings: list[dict],
    open_tasks: list[Task],
    prefs: WorkPrefs,
    goal_linked: Callable[[Task], bool] | None = None,
) -> DayPlan:
    day = now.date()
    window = (max(_round_up(now), _at(day, prefs.work_start)), _at(day, prefs.work_end))
    fixed = [b for b in _meeting_blocks(day, meetings) if b.end > now]
    free = _free_intervals(window, fixed) if window[0] < window[1] else []

    goal_linked = goal_linked or (lambda _t: False)
    ordered = sorted(
        open_tasks,
        key=lambda t: (-tasks_mod.score(t, day, goal_linked(t)), t.estimate_min, t.text),
    )
    chunks = [c for task in ordered for c in _chunks(task, prefs.deep_block_min)]

    placed: list[Block] = []
    overflow_chunks: list[tuple[Task, int, str]] = []
    cursors = [s for s, _ in free]
    run_min = [0] * len(free)

    for task, minutes, title in chunks:
        need = timedelta(minutes=minutes)
        for i, (_s, end) in enumerate(free):
            start = cursors[i]
            insert_break = run_min[i] > 0 and run_min[i] + minutes > prefs.break_every_min
            gap = timedelta(minutes=prefs.break_min) if insert_break else timedelta(0)
            if start + gap + need > end:
                continue
            if insert_break:
                placed.append(Block(start, start + gap, "break", "Break"))
                start += gap
                run_min[i] = 0
            placed.append(Block(start, start + need, "task", title, task.id))
            cursors[i] = start + need
            run_min[i] += minutes
            break
        else:
            overflow_chunks.append((task, minutes, title))

    still_over: list[tuple[Task, int, str]] = []
    for task, minutes, title in overflow_chunks:
        need = timedelta(minutes=minutes)
        for start, end in _free_intervals(window, fixed + placed):
            if end - start >= need:
                placed.append(Block(start, start + need, "task", title, task.id))
                break
        else:
            still_over.append((task, minutes, title))

    seen: set[str] = set()
    overflow = tuple(t for t, _m, _title in still_over if not (t.id in seen or seen.add(t.id)))
    blocks = tuple(sorted(fixed + placed, key=lambda b: (b.start, b.end)))
    free_minutes = sum(int((e - s).total_seconds() // 60) for s, e in _free_intervals(window, fixed + placed)) if free else 0
    return DayPlan(day, blocks, overflow, free_minutes)


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M").lstrip("0") + moment.strftime("%p").lower()


def describe_plan(plan: DayPlan, now: datetime, limit: int = 4) -> str:
    """The spoken plan: the next few blocks, then what does not fit today."""
    upcoming = [b for b in plan.blocks if b.kind != "break" and b.end > now]
    if not upcoming and not plan.overflow:
        return "There's nothing left to plan today. Enjoy the rest of it."
    parts = [f"{_clock(b.start)} {b.title}" if b.kind == "task" else f"{_clock(b.start)} meeting, {b.title}" for b in upcoming[:limit]]
    text = "Here's what's left of today. " + "; ".join(parts) + "." if parts else ""
    if len(upcoming) > limit:
        text += f" Plus {len(upcoming) - limit} more in the plan."
    if plan.overflow:
        names = ", ".join(t.text for t in plan.overflow[:3])
        text += f" These don't fit today, so I'll move them to tomorrow: {names}."
    return text.strip() or "Your day is clear."


from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

PLAN_FILE = DATA_DIR / "day_plan.json"
STRIKES = 3


def plan_lines(plan: DayPlan) -> list[str]:
    lines = []
    for b in plan.blocks:
        if b.kind == "break":
            continue
        tag = "meeting: " if b.kind == "meeting" else ""
        lines.append(f"{_clock(b.start)}-{_clock(b.end)}  {tag}{b.title}")
    for t in plan.overflow:
        lines.append(f"not today: {t.text}")
    return lines


class PlanStore:
    """Today's plan as saved when it was made (the task ids it covered and the
    lines the Day View shows), so the next morning can tell what slipped."""

    def __init__(self, path: Path = PLAN_FILE) -> None:
        self._path = Path(path)

    def _load(self) -> dict:
        data = load_json(self._path, {})
        return data if isinstance(data, dict) else {}

    def save(self, plan: DayPlan) -> None:
        previous = self._load()
        keep = previous.get("finalized") if previous.get("day") != plan.day.isoformat() else None
        save_json_atomic(self._path, {
            "day": plan.day.isoformat(),
            "task_ids": sorted(plan.task_ids()),
            "lines": plan_lines(plan),
            "finalized": keep if keep else previous.get("finalized"),
        })

    def planned_ids(self, day: date) -> set[str]:
        data = self._load()
        return set(data.get("task_ids", [])) if data.get("day") == day.isoformat() else set()

    def lines(self, day: date) -> list[str]:
        data = self._load()
        return list(data.get("lines", [])) if data.get("day") == day.isoformat() else []

    def discard(self, task_id: str) -> None:
        """A task moved to another day: it was not carried, so it must not be counted as slipped."""
        data = self._load()
        if task_id in data.get("task_ids", []):
            data["task_ids"] = [t for t in data["task_ids"] if t != task_id]
            save_json_atomic(self._path, data)

    def finalize(self, notes, today: date) -> list[str]:
        """The first time a later day starts: every task that was in the saved
        plan and is still open slipped once. Returns the ids carried."""
        data = self._load()
        day = data.get("day")
        if not day or day >= today.isoformat() or data.get("finalized") == day:
            return []
        carried = []
        open_by_id = {i["id"]: i for i in notes.pending_todos()}
        for task_id in data.get("task_ids", []):
            item = open_by_id.get(task_id)
            if item is not None:
                notes.update_todo(task_id, carried_over=int(item.get("carried_over") or 0) + 1)
                carried.append(task_id)
        data["finalized"] = day
        save_json_atomic(self._path, data)
        return carried

    def forget_all(self) -> None:
        self._path.unlink(missing_ok=True)

    def forget_since(self, cutoff: float) -> int:
        if str(self._load().get("day") or "") < date.fromtimestamp(cutoff).isoformat():
            return 0
        self._path.unlink(missing_ok=True)
        return 1

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        data = self._load()
        lines = list(data.get("lines", []))
        kept = [line for line in lines if needle not in str(line).lower()] if needle else lines
        if len(kept) != len(lines):
            data["lines"] = kept
            save_json_atomic(self._path, data)
        return len(lines) - len(kept)


def rollover(state, today: date | None = None) -> list[Task]:
    """Tick hook: finalise yesterday's plan (counting slips) and return open
    tasks that have now slipped STRIKES times and have not been asked about
    today -- the caller asks "drop, shrink or keep?" for each."""
    today = today or date.today()
    notes, store = getattr(state, "notes", None), getattr(state, "plan_store", None)
    if notes is None:
        return []
    if store is not None:
        store.finalize(notes, today)
    ask = []
    for item in notes.pending_todos():
        if int(item.get("carried_over") or 0) >= STRIKES and item.get("strike_day") != today.isoformat():
            notes.update_todo(item["id"], strike_day=today.isoformat())
            ask.append(Task.from_item(item))
    return ask


def strike_question(task: Task) -> str:
    return f"{task.text} has slipped {task.carried_over} days now. Should I drop it, shrink it, or keep it?"


def parse_strike_answer(text: str) -> str | None:
    low = text.lower()
    if any(w in low for w in ("drop", "delete", "remove", "forget it", "scrap")):
        return "drop"
    if any(w in low for w in ("shrink", "smaller", "half", "split")):
        return "shrink"
    if any(w in low for w in ("keep", "still", "schedule")):
        return "keep"
    return None
