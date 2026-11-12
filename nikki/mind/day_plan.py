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
    kind: str  # meeting | task | break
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
    run_min = [0] * len(free)  # minutes worked in a row, per free interval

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

    # A chunk that only missed its slot because of a break may still fit a gap without one.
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
