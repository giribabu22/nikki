"""Roll-ups over days (P6.7, P9 of docs/NIKKI_INTELLIGENCE_PLAN.md): what a
day, a week or a month added up to, from the daily digests, the to-do list,
the user's goals and their learning. Outcomes first -- finished tasks,
accomplishments the user told her about, goal progress -- with time spent as
context, never as the measure of a good period.

One summary dict feeds both the spoken report (describe) and the dashboard
window (report_lines), so the two can never disagree.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from nikki.ai.session_journal import describe_minutes
from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

WEEKLY_MARKER = DATA_DIR / "weekly_review.json"
_REVIEW_WEEKDAY = 6  # Sunday
_REVIEW_HOUR = 18


def week_key(now: datetime) -> str:
    year, week, _ = now.isocalendar()
    return f"{year}-W{week:02d}"


def rollup(digests, notes, goals, now: datetime, learning=None, days: int = 7, label: str = "This week",
           horizons: tuple[str, ...] = ("week", "long")) -> dict:
    """The last `days` days (today included) as plain numbers and names."""
    since = (now - timedelta(days=days - 1)).date()
    seen = [d for d in (digests.days() if digests is not None else []) if since <= d <= now.date()]
    project_minutes: dict[str, float] = {}
    accomplishments: list[str] = []
    for day in seen:
        digest = digests.load(day) or {}
        for name, minutes in (digest.get("project_minutes") or {}).items():
            project_minutes[name] = project_minutes.get(name, 0.0) + minutes
        accomplishments.extend(digest.get("accomplishments") or [])

    done, open_items = [], []
    if notes is not None:
        for item in notes.list_items(kind="todo", include_done=True):
            if item.get("done") and (item.get("done_at") or "")[:10] >= since.isoformat():
                done.append(item["text"])
            elif not item.get("done"):
                open_items.append(item)
    goal_rows = []
    if goals is not None:
        for g in goals.active():
            if g.horizon in horizons:
                goal_rows.append((g.text, g.horizon, goals.progress(g, notes)))
    cutoff = datetime.combine(since, datetime.min.time()).timestamp()
    return {
        "label": label,
        "days_with_data": len(seen),
        "project_minutes": project_minutes,
        "tasks_done": done,
        "tasks_open": len(open_items),
        "tasks_carried": sum(1 for i in open_items if int(i.get("carried_over") or 0) > 0),
        "goals": goal_rows,
        "accomplishments": accomplishments,
        "learning": learning.covered_since(cutoff) if learning is not None else {},
    }


def daily(digests, notes, goals, now: datetime, learning=None) -> dict:
    return rollup(digests, notes, goals, now, learning, days=1, label="Today")


def weekly(digests, notes, goals, now: datetime, learning=None) -> dict:
    return rollup(digests, notes, goals, now, learning, days=7, label="This week")


def monthly(digests, notes, goals, now: datetime, learning=None) -> dict:
    return rollup(digests, notes, goals, now, learning, days=30, label="This month", horizons=("month", "long"))


def _bit(text: str, progress) -> str:
    return text + (f" at {round(progress * 100)}%" if progress is not None else "")


def describe(s: dict) -> str:
    from nikki.mind import learning as learning_mod

    label = s.get("label", "This week")
    parts = []
    if s["tasks_done"]:
        n = len(s["tasks_done"])
        parts.append(f"you finished {n} task{'s' if n != 1 else ''}")
    if s["accomplishments"]:
        parts.append("you told me you completed " + ", ".join(s["accomplishments"][:3]))
    if s["tasks_open"]:
        carried = f", {s['tasks_carried']} of them carried over" if s["tasks_carried"] else ""
        parts.append(f"{s['tasks_open']} to-do{'s are' if s['tasks_open'] != 1 else ' is'} still open{carried}")
    if s["project_minutes"]:
        top = sorted(s["project_minutes"].items(), key=lambda kv: -kv[1])[:2]
        parts.append("most time went to " + " and ".join(f"{name} ({describe_minutes(m)})" for name, m in top))
    text = f"{label}, " + "; ".join(parts) + "." if parts else f"I don't have much recorded for {label.lower()} yet."
    near = [_bit(t, p) for t, h, p in s["goals"] if h in ("week", "month")]
    career = [_bit(t, p) for t, h, p in s["goals"] if h == "long"]
    if near:
        text += " Goals: " + "; ".join(near[:3]) + "."
    if career:
        text += " Long term: " + "; ".join(career[:2]) + "."
    line = learning_mod.week_line(s.get("learning") or {}, label.lower())
    return f"{text} {line}" if line else text


describe_weekly = describe


def report_lines(s: dict) -> list[str]:
    """The same summary as lines for the dashboard, outcomes first."""
    from nikki.mind import learning as learning_mod

    lines = []
    if s["tasks_done"]:
        lines.append(f"Finished {len(s['tasks_done'])}: " + ", ".join(s["tasks_done"][:6]))
    if s["accomplishments"]:
        lines.append("You told me you completed: " + ", ".join(s["accomplishments"][:6]))
    if s["tasks_open"]:
        carried = f" ({s['tasks_carried']} carried over)" if s["tasks_carried"] else ""
        lines.append(f"Still open: {s['tasks_open']}{carried}")
    for t, h, p in s["goals"]:
        lines.append(f"{'Long-term goal' if h == 'long' else 'Goal'}: {_bit(t, p)}")
    line = learning_mod.week_line(s.get("learning") or {}, s.get("label", "").lower())
    if line:
        lines.append(line.rstrip("."))
    if s["project_minutes"]:
        top = sorted(s["project_minutes"].items(), key=lambda kv: -kv[1])[:5]
        lines.append("Time, for context: " + ", ".join(f"{name} {describe_minutes(m)}" for name, m in top))
    return lines or ["Not much recorded yet."]


def weekly_due(now: datetime, marker=WEEKLY_MARKER) -> bool:
    """Sunday evening, once per ISO week."""
    if now.weekday() != _REVIEW_WEEKDAY or now.hour < _REVIEW_HOUR:
        return False
    data = load_json(marker, {})
    return not (isinstance(data, dict) and data.get("last") == week_key(now))


def mark_weekly(now: datetime, marker=WEEKLY_MARKER) -> None:
    save_json_atomic(marker, {"last": week_key(now)})
