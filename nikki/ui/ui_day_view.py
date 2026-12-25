"""The data behind the Today page of Nikki Hub (ui_hub_pages.TodayPage):
to-dos and notes, today's calendar meetings, pending reminders, the plan and
what Nikki noticed today. `DayViewModel` is plain Python (no Qt) so every
section is unit-tested directly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from nikki.ai import session_journal
from nikki.companion import meetings


@dataclass
class DayViewSnapshot:
    header: str
    meetings: list[dict] = field(default_factory=list)
    todos: list[dict] = field(default_factory=list)
    reminders: list[dict] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)
    noticed: list[str] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)


class DayViewModel:
    """Pure state builder for the Day View & Notes panel."""

    @staticmethod
    def build(state, now: datetime | None = None) -> DayViewSnapshot:
        now = now or datetime.now()
        header = now.strftime("%A, %B %d")

        meeting_rows: list[dict] = []
        for m in meetings.all_today_agenda(now):
            if m.get("all_day"):
                when = "All day"
                status = "today"
            else:
                start_t = datetime.strptime(m["start"], "%H:%M").time()
                end_t = datetime.strptime(m["end"], "%H:%M").time()
                when = f"{m['start']}-{m['end']}"
                if end_t < now.time():
                    status = "done"
                elif start_t <= now.time() <= end_t:
                    status = "now"
                else:
                    status = "upcoming"
            meeting_rows.append({"name": m["name"], "when": when, "status": status, "source": m.get("source", "local")})

        notes_store = getattr(state, "notes", None)
        if notes_store is not None:
            todos = list(reversed(notes_store.list_items(kind="todo", include_done=True)))
            notes = list(reversed(notes_store.notes()))
        else:
            todos, notes = [], []

        reminders_store = getattr(state, "reminders", None)
        reminder_rows: list[dict] = []
        if reminders_store is not None and hasattr(reminders_store, "pending"):
            for r in reminders_store.pending(now):
                due = r.get("due")
                due_str = due.strftime("%I:%M %p").lstrip("0") if hasattr(due, "strftime") else (r.get("app") or "soon")
                reminder_rows.append({"what": r.get("what", ""), "due": due_str})

        noticed: list[str] = []
        journal = getattr(state, "journal", None)
        if journal is not None:
            summary = session_journal.day_summary(journal, now.date(), now=now.timestamp())
            if summary.get("plan"):
                noticed.append(f"Morning plan: {summary['plan']}")
            apps = summary.get("apps") or {}
            if apps:
                top_apps = sorted(apps.items(), key=lambda kv: kv[1], reverse=True)[:3]
                app_parts = [f"{app} ({session_journal.describe_minutes(mins)})" for app, mins in top_apps]
                noticed.append("Focused apps: " + ", ".join(app_parts))
            if summary.get("conversations"):
                noticed.append(f"Conversations today: {summary['conversations']}")
            if summary.get("interviews"):
                noticed.append(f"Interviews practiced: {len(summary['interviews'])}")
            if summary.get("games_played"):
                noticed.append(f"Games played: {summary['games_played']} (won {summary.get('games_won', 0)})")

        episodic = getattr(state, "episodic_memory", None)
        if episodic is not None and hasattr(episodic, "recent"):
            today_iso = now.date().isoformat()
            for ep in reversed(episodic.recent(20)):
                ts = str(ep.get("ts", ""))
                if ts and not ts.startswith(today_iso):
                    continue
                kind = ep.get("kind", "")
                text = ep.get("text", "")
                if text and kind in ("meeting", "habit", "app", "event", "achievement"):
                    noticed.append(f"[{kind}] {text}")
                    if len(noticed) >= 8:
                        break

        agenda = getattr(state, "agenda", None)
        if agenda is not None and hasattr(agenda, "pending"):
            waiting = agenda.pending(now.timestamp())
            if waiting:
                noticed.append(f"Queued to tell you: {len(waiting)} item{'s' if len(waiting) != 1 else ''}")

        if not noticed:
            noticed.append("Nothing logged yet today.")

        plan_store = getattr(state, "plan_store", None)
        plan_lines = plan_store.lines(now.date()) if plan_store is not None else []

        return DayViewSnapshot(
            header=header,
            plan=plan_lines,
            meetings=meeting_rows,
            todos=todos,
            reminders=reminder_rows,
            notes=notes,
            noticed=noticed,
        )
