"""Roll-ups over days (P6.7 now, P9 later): what a week added up to, from the
daily digests, the to-do list and the user's goals. Outcomes first --
finished tasks and goal progress -- with time spent as context, never as the
measure of a good week.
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


def weekly(digests, notes, goals, now: datetime, learning=None) -> dict:
    """The last seven days (today included) as plain numbers and names."""
    since = (now - timedelta(days=6)).date()
    days = [d for d in (digests.days() if digests is not None else []) if since <= d <= now.date()]
    project_minutes: dict[str, float] = {}
    accomplishments: list[str] = []
    for day in days:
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
            if g.horizon in ("week", "long"):
                goal_rows.append((g.text, g.horizon, goals.progress(g, notes)))
    return {
        "days_with_data": len(days),
        "project_minutes": project_minutes,
        "tasks_done": done,
        "tasks_open": len(open_items),
        "tasks_carried": sum(1 for i in open_items if int(i.get("carried_over") or 0) > 0),
        "goals": goal_rows,
        "accomplishments": accomplishments,
        "learning": learning.covered_this_week(now.timestamp()) if learning is not None else {},
    }


def describe_weekly(s: dict) -> str:
    parts = []
    if s["tasks_done"]:
        n = len(s["tasks_done"])
        parts.append(f"you finished {n} task{'s' if n != 1 else ''}")
    if s["accomplishments"]:
        parts.append("you told me you completed " + ", ".join(s["accomplishments"][:3]))
    if s["tasks_open"]:
        carried = f", {s['tasks_carried']} of them carried over" if s["tasks_carried"] else ""
        parts.append(f"{s['tasks_open']} to-do{'s' if s['tasks_open'] != 1 else ''} are still open{carried}")
    if s["project_minutes"]:
        top = sorted(s["project_minutes"].items(), key=lambda kv: -kv[1])[:2]
        parts.append("most time went to " + " and ".join(f"{name} ({describe_minutes(m)})" for name, m in top))
    text = "This week, " + "; ".join(parts) + "." if parts else "I don't have much recorded for this week yet."
    def _bit(t, p):
        return f"{t}" + (f" at {round(p * 100)}%" if p is not None else "")

    near = [_bit(t, p) for t, h, p in s["goals"] if h == "week"]
    career = [_bit(t, p) for t, h, p in s["goals"] if h == "long"]
    if near:
        text += " Goals: " + "; ".join(near[:3]) + "."
    if career:
        text += " Long term: " + "; ".join(career[:2]) + "."
    from nikki.mind import learning as learning_mod

    line = learning_mod.week_line(s.get("learning") or {})
    return f"{text} {line}" if line else text


def weekly_due(now: datetime, marker=WEEKLY_MARKER) -> bool:
    """Sunday evening, once per ISO week."""
    if now.weekday() != _REVIEW_WEEKDAY or now.hour < _REVIEW_HOUR:
        return False
    data = load_json(marker, {})
    return not (isinstance(data, dict) and data.get("last") == week_key(now))


def mark_weekly(now: datetime, marker=WEEKLY_MARKER) -> None:
    save_json_atomic(marker, {"last": week_key(now)})
