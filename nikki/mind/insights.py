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
_REVIEW_WEEKDAY = 6
_REVIEW_HOUR = 18


def week_key(now: datetime) -> str:
    year, week, _ = now.isocalendar()
    return f"{year}-W{week:02d}"


def rollup(
    digests,
    notes,
    goals,
    now: datetime,
    learning=None,
    days: int = 7,
    label: str = "This week",
    horizons: tuple[str, ...] = ("week", "long"),
    journal=None,
    water: int | None = None,
) -> dict:
    """The last `days` days (today included) as plain numbers and names,
    falling back to SessionJournal when digests omit activity or don't exist."""
    from nikki.ai import session_journal
    from nikki.mind import activity, digests as digests_mod

    since = (now - timedelta(days=days - 1)).date()
    seen = [d for d in (digests.days() if digests is not None else []) if since <= d <= now.date()]
    seen_set = set(seen)
    project_minutes: dict[str, float] = {}
    accomplishments: list[str] = []
    coding_minutes = 0.0
    breaks = 0
    meetings = 0
    interviews = 0
    tough_days = 0
    water_total = int(water or 0)
    empty_activity_days: set = set()

    for day in seen:
        digest = digests.load(day) or {}
        proj = digest.get("project_minutes") or {}
        for name, minutes in proj.items():
            project_minutes[name] = project_minutes.get(name, 0.0) + minutes
        accomplishments.extend(digest.get("accomplishments") or [])
        c_mins = float(digest.get("coding_minutes") or 0.0)
        coding_minutes += c_mins
        breaks += int(digest.get("breaks") or 0)
        meetings += len(digest.get("meetings") or [])
        interviews += len(digest.get("interviews") or [])
        if digest.get("tough_day"):
            tough_days += 1
        water_total += int(digest.get("water") or 0)
        if not proj and c_mins <= 0.0 and int(digest.get("segments") or 0) == 0:
            empty_activity_days.add(day)

    if journal is not None:
        cutoff_day = now.date() - timedelta(days=days - 1)
        for offset in range(days):
            day = now.date() - timedelta(days=offset)
            if day < cutoff_day:
                continue
            if day in seen_set and day not in empty_activity_days:
                continue
            try:
                entries = session_journal._entries_for_day(journal, day)
            except Exception:
                entries = []
            if not entries:
                continue
            until = now.timestamp() if day == now.date() else None
            day_sum = session_journal.summarize_day(entries, until=until)
            segments = activity.segments_from_journal(entries, until=until)
            for name, minutes in activity.minutes_by(segments, "project").items():
                if minutes > 0:
                    project_minutes[name] = project_minutes.get(name, 0.0) + round(minutes, 1)
            coding_minutes += float(day_sum.get("coding_minutes") or 0.0)
            if day not in seen_set:
                seen_set.add(day)
                breaks += int(day_sum.get("breaks") or 0)
                meetings += len(day_sum.get("meetings") or [])
                interviews += len(day_sum.get("interviews") or [])
                if digests_mod._is_tough_day(day_sum.get("feelings") or []):
                    tough_days += 1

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
        "days_with_data": len(seen_set),
        "project_minutes": project_minutes,
        "coding_minutes": round(coding_minutes, 1),
        "breaks": breaks,
        "meetings": meetings,
        "interviews": interviews,
        "tough_days": tough_days,
        "water": water_total,
        "tasks_done": done,
        "tasks_open": len(open_items),
        "tasks_carried": sum(1 for i in open_items if int(i.get("carried_over") or 0) > 0),
        "goals": goal_rows,
        "accomplishments": accomplishments,
        "learning": learning.covered_since(cutoff) if learning is not None else {},
    }


def daily(digests, notes, goals, now: datetime, learning=None, journal=None, water: int | None = None) -> dict:
    return rollup(digests, notes, goals, now, learning, days=1, label="Today", journal=journal, water=water)


def weekly(digests, notes, goals, now: datetime, learning=None, journal=None, water: int | None = None) -> dict:
    return rollup(digests, notes, goals, now, learning, days=7, label="This week", journal=journal, water=water)


def monthly(digests, notes, goals, now: datetime, learning=None, journal=None, water: int | None = None) -> dict:
    return rollup(
        digests, notes, goals, now, learning, days=30, label="This month", horizons=("month", "long"),
        journal=journal, water=water,
    )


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

    extra_bits: list[str] = []
    if (s.get("coding_minutes") or 0) >= 5 and not s.get("project_minutes"):
        extra_bits.append(f"you coded for {describe_minutes(float(s['coding_minutes']))}")
    if s.get("breaks"):
        b = int(s["breaks"])
        extra_bits.append(f"took {b} break{'s' if b != 1 else ''}")
    if s.get("meetings"):
        m = int(s["meetings"])
        extra_bits.append(f"had {m} meeting{'s' if m != 1 else ''}")
    if s.get("interviews"):
        iv = int(s["interviews"])
        extra_bits.append(f"practiced {iv} interview{'s' if iv != 1 else ''}")
    if s.get("tough_days"):
        td = int(s["tough_days"])
        extra_bits.append(f"pushed through {td} tough day{'s' if td != 1 else ''}")
    if s.get("water"):
        w = int(s["water"])
        extra_bits.append(f"logged {w} glass{'es' if w != 1 else ''} of water")

    if parts:
        text = f"{label}, " + "; ".join(parts) + "."
        if extra_bits:
            text += " You also " + ", ".join(extra_bits) + "."
    elif extra_bits:
        text = f"{label}, you " + ", ".join(extra_bits) + "."
    else:
        text = f"I don't have much recorded for {label.lower()} yet."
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
    stats = []
    if (s.get("coding_minutes") or 0) >= 5:
        stats.append(f"coding {describe_minutes(float(s['coding_minutes']))}")
    if s.get("breaks"):
        stats.append(f"{s['breaks']} break{'s' if s['breaks'] != 1 else ''}")
    if s.get("meetings"):
        stats.append(f"{s['meetings']} meeting{'s' if s['meetings'] != 1 else ''}")
    if s.get("interviews"):
        stats.append(f"{s['interviews']} interview{'s' if s['interviews'] != 1 else ''}")
    if s.get("tough_days"):
        stats.append(f"{s['tough_days']} tough day{'s' if s['tough_days'] != 1 else ''}")
    if s.get("water"):
        stats.append(f"{s['water']} water")
    if stats:
        lines.append("Highlights: " + ", ".join(stats))
    return lines or ["Not much recorded yet."]


def weekly_due(now: datetime, marker=WEEKLY_MARKER) -> bool:
    """Sunday evening, once per ISO week."""
    if now.weekday() != _REVIEW_WEEKDAY or now.hour < _REVIEW_HOUR:
        return False
    data = load_json(marker, {})
    return not (isinstance(data, dict) and data.get("last") == week_key(now))


def mark_weekly(now: datetime, marker=WEEKLY_MARKER) -> None:
    save_json_atomic(marker, {"last": week_key(now)})
