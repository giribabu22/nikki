"""Day View & Notes window (Phase 3): visible to-do/notes list plus today's
real calendar meetings, pending reminders, and what Nikki noticed today.

Follows the same pure-model / thin-QDialog split as ui_interview_dashboard.py:
`DayViewModel` is plain Python (no Qt) so every section is unit-tested directly,
and `DayViewDialog` renders and updates interactively when `notes_updated`,
`reminder_added`, or `proposal_added` events arrive.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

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

        # 1. Meetings (meetings.json + read-only .ics calendar)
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

        # 2. To-dos & notes
        notes_store = getattr(state, "notes", None)
        if notes_store is not None:
            todos = list(reversed(notes_store.list_items(kind="todo", include_done=True)))
            notes = list(reversed(notes_store.notes()))
        else:
            todos, notes = [], []

        # 3. Pending reminders
        reminders_store = getattr(state, "reminders", None)
        reminder_rows: list[dict] = []
        if reminders_store is not None and hasattr(reminders_store, "pending"):
            for r in reminders_store.pending(now):
                due = r.get("due")
                due_str = due.strftime("%I:%M %p").lstrip("0") if hasattr(due, "strftime") else (r.get("app") or "soon")
                reminder_rows.append({"what": r.get("what", ""), "due": due_str})

        # 4. What Nikki noticed today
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


class DayViewDialog(QDialog):
    """Interactive Day View & Notes window."""

    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self._state = state
        self.setWindowTitle("Nikki -- Day View & Notes")
        self.resize(540, 620)

        layout = QVBoxLayout(self)
        self._header_label = QLabel()
        self._header_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(self._header_label)

        # Quick capture row
        capture_row = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("Add a note or to-do...")
        self._input.returnPressed.connect(self._add_note)
        self._add_note_btn = QPushButton("Add Note")
        self._add_note_btn.clicked.connect(self._add_note)
        self._add_todo_btn = QPushButton("Add To-Do")
        self._add_todo_btn.clicked.connect(self._add_todo)
        capture_row.addWidget(self._input, 1)
        capture_row.addWidget(self._add_note_btn)
        capture_row.addWidget(self._add_todo_btn)
        layout.addLayout(capture_row)

        layout.addWidget(QLabel("Today's Meetings (Calendar):"))
        self._meetings_list = QListWidget()
        self._meetings_list.setMaximumHeight(110)
        layout.addWidget(self._meetings_list)

        layout.addWidget(QLabel("Today's Plan (say \"help me plan today\"):"))
        self._plan_list = QListWidget()
        self._plan_list.setMaximumHeight(130)
        layout.addWidget(self._plan_list)

        layout.addWidget(QLabel("To-Do List & Pending Reminders:"))
        self._todos_list = QListWidget()
        self._todos_list.itemDoubleClicked.connect(self._toggle_todo)
        layout.addWidget(self._todos_list)

        todo_actions = QHBoxLayout()
        self._done_btn = QPushButton("Mark Done")
        self._done_btn.clicked.connect(self._mark_selected_done)
        self._del_todo_btn = QPushButton("Delete Selected")
        self._del_todo_btn.clicked.connect(self._delete_selected)
        todo_actions.addWidget(self._done_btn)
        todo_actions.addWidget(self._del_todo_btn)
        todo_actions.addStretch(1)
        layout.addLayout(todo_actions)

        layout.addWidget(QLabel("Notes:"))
        self._notes_list = QListWidget()
        layout.addWidget(self._notes_list)

        layout.addWidget(QLabel("What Nikki Noticed Today:"))
        self._noticed_list = QListWidget()
        self._noticed_list.setMaximumHeight(130)
        layout.addWidget(self._noticed_list)

        footer = QHBoxLayout()
        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self.refresh)
        self._close_btn = QPushButton("Close")
        self._close_btn.clicked.connect(self.close)
        footer.addStretch(1)
        footer.addWidget(self._refresh_btn)
        footer.addWidget(self._close_btn)
        layout.addLayout(footer)

        self.refresh()

    def refresh(self) -> None:
        snap = DayViewModel.build(self._state)
        self._header_label.setText(f"Today -- {snap.header}")

        self._meetings_list.clear()
        if not snap.meetings:
            self._meetings_list.addItem("No meetings scheduled today.")
        else:
            for m in snap.meetings:
                tag = f" [{m['status']}]" if m["status"] in ("now", "done") else ""
                self._meetings_list.addItem(f"{m['when']}  {m['name']}{tag}")

        self._plan_list.clear()
        for line in snap.plan or ["No plan yet. Say \"help me plan today\"."]:
            self._plan_list.addItem(line)

        self._todos_list.clear()
        for t in snap.todos:
            prefix = "[x]" if t.get("done") else "[ ]"
            item = QListWidgetItem(f"{prefix} {t['text']}")
            item.setData(Qt.UserRole, ("todo", t["id"], bool(t.get("done"))))
            self._todos_list.addItem(item)
        for r in snap.reminders:
            item = QListWidgetItem(f"[reminder @ {r['due']}] {r['what']}")
            item.setData(Qt.UserRole, ("reminder", "", False))
            self._todos_list.addItem(item)
        if not snap.todos and not snap.reminders:
            self._todos_list.addItem("No pending to-dos or reminders.")

        self._notes_list.clear()
        if not snap.notes:
            self._notes_list.addItem("No notes captured yet.")
        else:
            for n in snap.notes:
                item = QListWidgetItem(f"- {n['text']}  ({n.get('created_at', '')[:16].replace('T', ' ')})")
                item.setData(Qt.UserRole, ("note", n["id"]))
                self._notes_list.addItem(item)

        self._noticed_list.clear()
        for line in snap.noticed:
            self._noticed_list.addItem(line)

    def _add_note(self) -> None:
        text = self._input.text().strip()
        notes_store = getattr(self._state, "notes", None)
        if text and notes_store is not None:
            notes_store.add_note(text)
            self._input.clear()
            self.refresh()

    def _add_todo(self) -> None:
        text = self._input.text().strip()
        notes_store = getattr(self._state, "notes", None)
        if text and notes_store is not None:
            notes_store.add_todo(text)
            self._input.clear()
            self.refresh()

    def _toggle_todo(self, item: QListWidgetItem) -> None:
        payload = item.data(Qt.UserRole)
        notes_store = getattr(self._state, "notes", None)
        if not payload or payload[0] != "todo" or notes_store is None:
            return
        _, item_id, done = payload
        if done:
            notes_store.reopen_todo(item_id)
        else:
            notes_store.complete_todo(item_id)
        self.refresh()

    def _mark_selected_done(self) -> None:
        item = self._todos_list.currentItem()
        if item is not None:
            self._toggle_todo(item)

    def _delete_selected(self) -> None:
        notes_store = getattr(self._state, "notes", None)
        if notes_store is None:
            return
        for lst in (self._todos_list, self._notes_list):
            item = lst.currentItem()
            payload = item.data(Qt.UserRole) if item is not None else None
            if payload and payload[1]:
                notes_store.remove(payload[1])
                self.refresh()
                return
