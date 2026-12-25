from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from nikki.ai.session_journal import _entries_for_day, describe_minutes, summarize_day
from nikki.mind import activity

MIN_MINUTES = 5.0
MAX_ITEMS = 3
_OPEN_S = 5.0
_APP_LABELS = {"vs code": "VS Code", "chrome": "Chrome", "edge": "Edge", "firefox": "Firefox"}
_MUSIC = {"play_music", "youtube_search", "music_play"}
_SKIP = {None, "", "plan_today", "briefing", "mute", "unmute", "took_break", "reminder_done", "snooze_reminder"}


@dataclass
class DayFacts:
    day: date
    is_today: bool
    project_minutes: dict[str, float] = field(default_factory=dict)
    app_minutes: dict[str, float] = field(default_factory=dict)
    plan: str | None = None
    did_with_me: list[str] = field(default_factory=list)
    other_actions: int = 0
    breaks: int = 0
    reminders_done: list[str] = field(default_factory=list)
    meetings: list[str] = field(default_factory=list)
    accomplishments: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    todos_added: int = 0
    todos_done: list[str] = field(default_factory=list)
    now_app: str | None = None
    now_project: str | None = None


def app_label(app: str) -> str:
    return _APP_LABELS.get(app.lower(), app[:1].upper() + app[1:])


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _clean(text) -> str:
    return " ".join(str(text or "").split()).strip(" .")


def _on_day(stamp, day: date) -> bool:
    if not stamp:
        return False
    try:
        return datetime.fromisoformat(str(stamp)).date() == day
    except ValueError:
        return False


def _actions(entries) -> tuple[list[str], int]:
    opened: list[str] = []
    music = False
    other = 0
    for e in entries:
        if e.kind != "action" or e.data.get("ok") is False:
            continue
        intent = e.data.get("intent")
        if intent == "open_app":
            name = _clean(e.data.get("detail"))
            if name and name.lower() not in (o.lower() for o in opened):
                opened.append(name)
        elif intent in _MUSIC:
            music = True
        elif intent not in _SKIP:
            other += 1
    did: list[str] = []
    if opened:
        did.append("opened " + _join(opened[:MAX_ITEMS]))
    if music:
        did.append("played music")
    return did, other


def gather(state, day: date | None = None, now: float | None = None) -> DayFacts:
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now).date()
    day = day or today
    is_today = day == today
    journal = getattr(state, "journal", None)
    entries = _entries_for_day(journal, day) if journal is not None else []
    until = now if is_today else None
    segments = activity.segments_from_journal(entries, until=until)
    summary = summarize_day(entries, until=until)
    did, other = _actions(entries)
    facts = DayFacts(
        day=day,
        is_today=is_today,
        project_minutes=activity.minutes_by(segments, "project"),
        app_minutes=activity.minutes_by(segments, "app"),
        plan=_clean(summary.get("plan")) or None,
        did_with_me=did,
        other_actions=other,
        breaks=int(summary.get("breaks") or 0),
        reminders_done=[_clean(r) for r in summary.get("reminders_done") or [] if _clean(r)],
        meetings=[_clean(m) for m in summary.get("meetings") or [] if _clean(m)],
    )
    if is_today and segments and now - segments[-1].end < _OPEN_S:
        facts.now_app, facts.now_project = segments[-1].app, segments[-1].project
    digests = getattr(state, "digests", None)
    if digests is not None:
        try:
            digest = digests.load(day) or {}
        except Exception:
            digest = {}
        facts.accomplishments = [_clean(a) for a in digest.get("accomplishments") or [] if _clean(a)]
    notes = getattr(state, "notes", None)
    if notes is not None:
        try:
            items = notes.list_items()
        except Exception:
            items = []
        for item in items:
            text = _clean(item.get("text"))
            if not text:
                continue
            if item.get("kind") == "note" and _on_day(item.get("created_at"), day):
                facts.notes.append(text)
            elif item.get("kind") == "todo":
                if _on_day(item.get("created_at"), day):
                    facts.todos_added += 1
                if item.get("done") and _on_day(item.get("done_at"), day):
                    facts.todos_done.append(text)
    return facts


def _ranked(minutes: dict[str, float]) -> list[tuple[str, float]]:
    return sorted(((k, v) for k, v in minutes.items() if v >= MIN_MINUTES), key=lambda kv: -kv[1])


def _when(facts: DayFacts, today: date) -> str:
    if facts.is_today:
        return "Today"
    if facts.day == today - timedelta(days=1):
        return "Yesterday"
    return f"On {facts.day:%A}"


def describe(facts: DayFacts, today: date | None = None) -> str:
    today = today or date.today()
    when = _when(facts, today)
    worked, spent = ("you've worked", "you've spent") if facts.is_today else ("you worked", "you spent")
    projects = _ranked(facts.project_minutes)
    apps = _ranked(facts.app_minutes)
    parts: list[str] = []
    if projects:
        parts.append(f"{when} {worked} {_join([f'{describe_minutes(m)} on {p}' for p, m in projects])}.")
        if apps:
            parts.append(f"By app: {_join([f'{describe_minutes(m)} in {app_label(a)}' for a, m in apps[:MAX_ITEMS]])}.")
    elif apps:
        parts.append(f"{when} {spent} {_join([f'{describe_minutes(m)} in {app_label(a)}' for a, m in apps[:MAX_ITEMS]])}.")
    if facts.plan:
        parts.append(f"Your plan was: {facts.plan}.")
    together = list(facts.did_with_me)
    if facts.breaks:
        together.append("took a break" if facts.breaks == 1 else f"took {facts.breaks} breaks")
    if facts.other_actions:
        together.append("did one other thing" if facts.other_actions == 1 else f"did {facts.other_actions} other things")
    if together:
        parts.append(f"Together we {_join(together)}.")
    if facts.accomplishments:
        parts.append(f"You finished {_join(facts.accomplishments[:MAX_ITEMS])}.")
    if facts.todos_done:
        parts.append(f"You ticked off {_join(facts.todos_done[:MAX_ITEMS])}.")
    if facts.reminders_done:
        parts.append(f"Reminders done: {_join(facts.reminders_done[:MAX_ITEMS])}.")
    if facts.meetings:
        parts.append(f"Meetings: {_join(facts.meetings[:MAX_ITEMS])}.")
    if facts.notes:
        parts.append(f"You noted: {'; '.join(facts.notes[:MAX_ITEMS])}.")
    if facts.todos_added:
        parts.append("You added one to-do." if facts.todos_added == 1 else f"You added {facts.todos_added} to-dos.")
    if facts.now_app:
        on = f"on {facts.now_project} in" if facts.now_project else "in"
        parts.append(f"Right now you're {on} {app_label(facts.now_app)}.")
    if not parts:
        return f"I haven't seen any activity {'today' if facts.is_today else when.lower()} yet."
    return " ".join(parts)


def totals_line(facts: DayFacts) -> str | None:
    projects = _ranked(facts.project_minutes)
    apps = _ranked(facts.app_minutes)
    if not projects and not apps:
        return None
    pieces = [f"{describe_minutes(m)} on {p}" for p, m in projects]
    app_part = ", ".join(f"{app_label(a)} {describe_minutes(m)}" for a, m in apps[:MAX_ITEMS])
    if pieces:
        return f"today so far: {', '.join(pieces)}" + (f" (apps: {app_part})" if app_part else "")
    return f"today so far: {app_part}"
