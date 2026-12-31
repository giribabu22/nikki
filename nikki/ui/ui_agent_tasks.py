"""Hub › Tasks: the web task running now (with Pause, Resume, Stop and
Take control), past tasks from data/nikki.db with their verdicts, the
activity log of everything Nikki did, the agent policy the user may change,
and the limits in force.

It never starts the agent browser or the task runner by itself: it shows
the runner only once a task has created it."""
from __future__ import annotations

import base64
import binascii
import os
import threading
import time
import weakref
from datetime import datetime
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from nikki.agent import policy_file
from nikki.agent import search as web_search
from nikki.ui.ui_material import M

VERDICT_BADGE = {"verified": "✅ checked", "uncertain": "❔ not confirmed", "failed": "❌ failed", "asked": "💬 asked you", None: ""}
STEP_MARK = {"verified": "✓", "uncertain": "?", "failed": "✗", None: "•"}
STATUS_TEXT = {
    None: "Ready for a task",
    "created": "Starting",
    "planning": "Planning",
    "running": "Working",
    "waiting_approval": "Waiting for your OK",
    "waiting_user": "Waiting for you",
    "paused": "Paused",
    "interrupted": "Interrupted",
    "recoverable": "Ready to pick up",
    "verifying": "Checking the result",
    "completed": "Done",
    "failed": "Stopped",
    "cancelled": "Cancelled",
}
_ACTIVE = ("created", "planning", "running", "waiting_approval", "paused", "verifying")


def _write_env(key: str, value: str) -> None:
    from nikki.core import settings

    settings.save(key, value)


def _default_runner() -> Any:
    from nikki.agent import task_runner

    return task_runner.peek()


def _default_store() -> Any:
    from nikki.agent import store

    return store.shared()


def _default_audit() -> Any:
    from nikki.core import audit

    return audit.log()


KIND_TEXT = {"intent": "command", "mcp": "tool", "tool": "step", "approval": "your answer", "task": "task"}
OUTCOME_MARK = {
    "ok": "✓", "verified": "✓", "done": "✓", "approved": "👍", "completed": "✓", "started": "▶",
    "failed": "✗", "error": "✗", "rejected": "✋", "refused": "⛔", "blocked": "⛔", "cancelled": "⏹",
    "asked to confirm": "❔", "uncertain": "❔", "timeout": "⌛",
}


def audit_line(row: dict) -> str:
    mark = OUTCOME_MARK.get(str(row.get("outcome") or ""), "•")
    who = {"user": "you", "nikki": "Nikki", "agent": "agent", "ai_planner": "AI"}.get(row.get("actor"), row.get("actor") or "")
    kind = KIND_TEXT.get(row.get("kind"), row.get("kind") or "")
    name = str(row.get("name") or "").replace("_", " ")
    outcome = row.get("outcome") or ""
    return f"{_when(row.get('ts'))}  {mark} {kind}: {name[:60]}  ({who}{', ' + outcome if outcome else ''})"


def _when(ts: Optional[float]) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(float(ts)).strftime("%d %b %H:%M")


def limits_text() -> list[str]:
    from nikki.agent import task_runner
    from nikki.core import settings

    steps = settings.get_int("NIKKI_AGENT_MAX_STEPS") or task_runner.default_max_steps()
    cap = settings.get_int("NIKKI_AGENT_TIME_CAP_S") or int(task_runner.TIME_CAP_S)
    pages = settings.get_int("NIKKI_AGENT_RESEARCH_PAGES") or 3
    return [
        f"Up to {steps} steps per task",
        f"Up to {cap // 60} minutes per task (pauses don't count)",
        f"Research reads {pages} pages",
        "One task at a time; approvals expire after 2 minutes",
    ]


TIPS = (
    "While a task runs: 'click the reviews tab', 'scroll down', 'go back', 'search for … instead'.",
    "After research: 'open the second link', 'read the other results', 'what links did you find'.",
    "Line up more: 'after that research …', or 'instead, research …' to switch now.",
    "'Stop everything' or Ctrl+Alt+Shift+X stops it all at once.",
)

LIMIT_KEYS = (
    ("NIKKI_AGENT_MAX_STEPS", "Steps per task", 5, 200, "max_steps"),
    ("NIKKI_AGENT_TIME_CAP_S", "Minutes per task", 1, 60, "time_cap_s"),
    ("NIKKI_AGENT_RESEARCH_PAGES", "Pages research reads", 1, 6, "research_pages"),
)

TASK_CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "Website automation": (
        "Works on web pages. Needs browser permission and a smart AI connected in AI setup for multi-step web tasks; risky actions pause to ask you first.",
        (
            "Open Chrome",
            "Web task: Open https://example.com and read the page title.",
            "Web task: Search for Python asyncio docs and click the official documentation link.",
            "Web task: Scroll down on this page and extract the main headings.",
            "Web research: Compare Python and Rust using official documentation.",
            "Web task: Fill out the contact search field on https://example.com and submit only after asking me.",
            "Web task: Open https://www.python.org, then navigate to the Downloads page and list the latest release link.",
            "List browser tabs",
            "Go back to the previous page",
            "Web task: Continue interacting with the currently open webpage.",
        ),
    ),
    "Desktop applications": (
        "Controls allowed desktop apps with Nikki's desktop engine (nikki-ctl) and keeps working in the same app across follow-up requests. Routine actions follow your desktop approval settings.",
        (
            "Open Paint and draw a house",
            "Add a tree beside it",
            "Change the roof to red",
            "Add text Home to the drawing",
            "Undo the last change",
            "Save the drawing as house.png",
            "Go back to Paint and add a sun",
            "Open Notepad",
            "Agent task: Open Notepad and type a short meeting note.",
            "Open Calculator",
            "Snap Calculator to the left",
            "Maximize Calculator",
            "Minimize Calculator",
            "Restore Calculator",
            "Switch to Chrome",
            "Return to the previous application",
            "Close Calculator",
            "Agent task: List open windows.",
        ),
    ),
    "Files and folders": (
        "Finds, copies, moves, renames, recycles, writes, and edits files in your allowed folders with overwrite protection and undo. Reading or summarizing files uses a smart AI connected in AI setup. Deleting or risky changes always ask first.",
        (
            "Agent task: Find PDF files in my Downloads folder.",
            "Agent task: Find PNG files in my Pictures folder.",
            "Agent task: Create a text file called notes.txt in Documents.",
            "Agent task: Rename notes.txt in Documents to summary.txt.",
            "Agent task: Copy summary.txt from Documents to Desktop.",
            "Agent task: Move summary.txt from Documents to Documents/ProjectNotes.",
            "Agent task: Organize my Downloads folder by type.",
            "Agent task: Read summary.txt in Documents using available tools and summarize it.",
        ),
    ),
    "Developer assistance": (
        "Works in your project folders using developer tools (turn them on in Advanced settings). Commands and tests ask before risky actions.",
        (
            "Open VS Code",
            "Git status",
            "Agent task: Run git diff in my configured project root.",
            "Run tests",
            "Agent task: Open my configured project in VS Code and explain the folder structure.",
            "Agent task: Read README.md in my configured project root and explain it.",
            "Agent task: Create a scratch file notes.md in my configured project root.",
            "Agent task: Diagnose the latest error shown in my terminal.",
        ),
    ),
    "Voice commands": (
        "Speak these or run them here — both work the same way. Voice still asks before anything risky.",
        (
            "Open Paint",
            "Draw a house in Paint",
            "Add a tree beside it",
            "Switch to Chrome",
            "Go back to Paint",
            "Continue the previous task",
            "Save the drawing as house.png",
            "Stop the current task",
            "Stop everything",
        ),
    ),
    "Multi-step automation": (
        "Combines browser, desktop, and file steps so Nikki can watch, ask before risky moves, undo when possible, and check the result. Paint drawings go one step at a time ('Open Paint and draw a house', then 'Add a tree beside it', then 'Save the drawing as house.png').",
        (
            "Agent task: Open Notepad, write a short checklist, save it, and reopen it.",
            "Agent task: Open Notepad, then snap Notepad to the right.",
            "Web research: Research Python dataclasses, then summarize the key points into a note.",
            "Web task: Open https://example.com, read the page title, and switch back to Notepad.",
            "Open Paint and draw a house",
        ),
    ),
}


def _is_stop_command(text: str) -> bool:
    from nikki.agent import intents as agent_intents
    from nikki.automation.commands import REGISTRY

    if agent_intents.match_quick_control(text.lower().strip()) is not None:
        return True
    found = REGISTRY.match(text)
    return found is not None and found[0].name == "STOP_EVERYTHING"


def _desktop_engine_line() -> str:
    from nikki.agent import drivers

    return "Desktop engine: Rust (nikki-ctl)." if drivers.native_selected() else "Desktop control: Windows only for now."


def _web_browser_line() -> str:
    from nikki.agent import open_browser

    return "Browser: the one you have open, in a new tab." if open_browser.active() else "Web tasks: Windows only for now."


def link_line(index: int, link: dict) -> str:
    import urllib.parse

    host = (urllib.parse.urlsplit(str(link.get("url") or "")).hostname or "").removeprefix("www.")
    mark = "✓" if link.get("tried") else "○"
    title = str(link.get("title") or "").strip() or host
    return f"{mark} {index}. {title}  —  {host}" if title != host else f"{mark} {index}. {host}"


def _extract_frame(payload: Any) -> tuple[Any, str]:
    if not isinstance(payload, dict):
        return None, ""
    meta = str(
        payload.get("url") or payload.get("window_title") or payload.get("title") or payload.get("brief") or ""
    ).strip()
    for key in ("screenshot_b64", "image_b64", "thumbnail_b64", "frame_b64", "frame", "thumbnail", "screenshot"):
        val = payload.get(key)
        if isinstance(val, (str, bytes, bytearray)) and val:
            return val, meta
        if isinstance(val, dict):
            inner, inner_meta = _extract_frame(val)
            if inner:
                return inner, inner_meta or meta
    for nested_key in ("observation", "data"):
        nested = payload.get(nested_key)
        if isinstance(nested, dict):
            inner, inner_meta = _extract_frame(nested)
            if inner:
                return inner, inner_meta or meta
    return None, meta


def _decode_preview_image(raw_frame: Any) -> Optional[QImage]:
    if isinstance(raw_frame, (bytes, bytearray)):
        raw_bytes = bytes(raw_frame)
    elif isinstance(raw_frame, str):
        text = raw_frame.strip()
        if not text:
            return None
        if text.startswith("data:") and "," in text:
            text = text.split(",", 1)[1].strip()
        try:
            raw_bytes = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            return None
    else:
        return None
    if not raw_bytes:
        return None
    image = QImage.fromData(raw_bytes)
    return None if image.isNull() else image


class AgentTasksPage(QWidget):
    _event = Signal(object)
    _bus_event = Signal(str, object)

    def __init__(
        self,
        runner_getter: Callable[[], Any] = _default_runner,
        store_getter: Callable[[], Any] = _default_store,
        audit_getter: Callable[[], Any] = _default_audit,
        policy_path: Any = None,
        control: Any = None,
        search_path: Any = None,
        brave_key_store: Any = None,
        env_writer: Optional[Callable[[str, str], None]] = None,
        state_getter: Optional[Callable[[], Any]] = None,
        command_submit: Optional[Callable[[str], None]] = None,
        bus: Any = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("agentTasksPage")
        self._runner_getter = runner_getter
        self._store_getter = store_getter
        self._audit_getter = audit_getter
        self._audit_top: Any = None
        self._policy_path = policy_path
        self._search_path = search_path
        self._brave = brave_key_store or (web_search.brave_key, web_search.set_brave_key)
        self._env_writer = env_writer or _write_env
        self._state_getter = state_getter or (lambda: None)
        self._command_submit = command_submit
        self._explicit_bus = bus
        self._listening_bus: Any = None
        self._bus_callbacks: list[tuple[str, Any]] = []
        self._feed_steps: list[dict] = []
        self._feed_status: str = ""
        self._feed_goal: str = ""
        self._links: list[dict] = []
        if control is None:
            from nikki.agent import control as control_mod

            control = control_mod
        self._control = control
        self._listening_to: Any = None
        self._history_rows: list[dict] = []
        self._build()
        self._event.connect(self._on_event)
        self._bus_event.connect(self._on_bus_event)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        if self.isVisible():
            self._timer.start(2000)
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        mode_row = QHBoxLayout()
        mode_title = QLabel("Controls")
        mode_title.setStyleSheet("font-weight: 700;")
        self.view_mode_combo = QComboBox()
        self.view_mode_combo.addItem("Simple", "simple")
        self.view_mode_combo.addItem("Advanced", "advanced")
        self.view_mode_combo.setAccessibleName("Control detail level")
        self.view_mode_combo.setToolTip("Simple shows everyday controls; Advanced adds detailed task and Agent/MCP settings.")
        mode_row.addWidget(mode_title)
        mode_row.addWidget(self.view_mode_combo)
        mode_row.addStretch()
        root.addLayout(mode_row)
        mode_note = QLabel("Nikki asks before anything risky — like sending, buying, or deleting.")
        mode_note.setWordWrap(True)
        mode_note.setStyleSheet(f"color: {M['onv']}; font-size: 12px;")
        root.addWidget(mode_note)

        now = QGroupBox("Ask Nikki to do something")
        now_layout = QVBoxLayout(now)
        ask_row = QHBoxLayout()
        self.task_edit = QLineEdit()
        self.task_edit.setPlaceholderText("What would you like Nikki to do? For example: compare two phones")
        self.task_edit.setAccessibleName("Task for Nikki")
        self.task_edit.returnPressed.connect(self.start_typed_task)
        self.kind_combo = QComboBox()
        self.kind_combo.setAccessibleName("How Nikki should handle this task")
        self.kind_combo.addItem("Let Nikki choose", "")
        self.kind_combo.addItem("Find information", "research")
        self.kind_combo.addItem("Use a website for me", "interactive")
        self.kind_combo.setToolTip("Nikki asks before sending, buying, uploading, deleting, or changing an account.")
        self.start_task_btn = QPushButton("Start task")
        self.start_task_btn.setAccessibleName("Start this task now")
        self.start_task_btn.clicked.connect(self.start_typed_task)
        self.queue_task_btn = QPushButton("Add next")
        self.queue_task_btn.setAccessibleName("Add this task after the current task")
        self.queue_task_btn.setToolTip("Starts this after the current task finishes.")
        self.queue_task_btn.clicked.connect(self.queue_typed_task)
        ask_row.addWidget(self.task_edit, 1)
        ask_row.addWidget(self.kind_combo)
        ask_row.addWidget(self.start_task_btn)
        ask_row.addWidget(self.queue_task_btn)
        now_layout.addLayout(ask_row)
        head = QHBoxLayout()
        self.goal_label = QLabel("No task is running.")
        self.goal_label.setWordWrap(True)
        self.goal_label.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.status_label = QLabel(STATUS_TEXT[None])
        self.status_label.setStyleSheet(
            f"padding: 2px 10px; border-radius: 10px; background: {M['high']}; color: {M['on']};"
        )
        head.addWidget(self.goal_label, 1)
        head.addWidget(self.status_label, 0, Qt.AlignTop)
        now_layout.addLayout(head)
        self.reason_label = QLabel("")
        self.reason_label.setWordWrap(True)
        self.reason_label.setStyleSheet(f"color: {M['onv']};")
        now_layout.addWidget(self.reason_label)
        self.steps_list = QListWidget()
        self.steps_list.setMinimumHeight(120)
        now_layout.addWidget(self.steps_list)
        preview_header = QHBoxLayout()
        self.preview_toggle_btn = QPushButton("See what Nikki sees")
        self.preview_toggle_btn.setCheckable(True)
        self.preview_toggle_btn.setChecked(False)
        self.preview_toggle_btn.clicked.connect(self.toggle_preview)
        self.preview_meta_label = QLabel("No frame yet")
        self.preview_meta_label.setStyleSheet(f"color: {M['onv']}; font-size: 12px;")
        preview_header.addWidget(self.preview_toggle_btn)
        preview_header.addWidget(self.preview_meta_label, 1)
        now_layout.addLayout(preview_header)
        self.preview_container = QWidget()
        preview_layout = QVBoxLayout(self.preview_container)
        preview_layout.setContentsMargins(0, 4, 0, 4)
        self.preview_label = QLabel("No live preview frame yet.")
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumHeight(140)
        self.preview_label.setMaximumHeight(220)
        self.preview_label.setStyleSheet(
            "background: #0f172a; border: 1px solid #334155; border-radius: 6px; color: #94a3b8;"
        )
        preview_layout.addWidget(self.preview_label)
        self._preview_expanded = False
        self.preview_container.setVisible(False)
        now_layout.addWidget(self.preview_container)
        steer_row = QHBoxLayout()
        self.steer_edit = QLineEdit()
        self.steer_edit.setPlaceholderText("Change direction or add a detail while Nikki works")
        self.steer_edit.setAccessibleName("Guide the running task")
        self.steer_edit.returnPressed.connect(self.send_steer)
        self.steer_btn = QPushButton("Send")
        self.steer_btn.clicked.connect(self.send_steer)
        self.back_btn = QPushButton("⬅ Go back")
        self.back_btn.setToolTip("Goes back a page in a running task, or reads the other links after research.")
        self.back_btn.clicked.connect(lambda: self._do(lambda: self._control.go_back(self._state())))
        steer_row.addWidget(self.steer_edit, 1)
        steer_row.addWidget(self.steer_btn)
        steer_row.addWidget(self.back_btn)
        now_layout.addLayout(steer_row)
        buttons = QHBoxLayout()
        self.pause_btn = QPushButton("⏸ Pause")
        self.resume_btn = QPushButton("▶ Resume")
        self.stop_btn = QPushButton("⏹ Stop")
        self.take_btn = QPushButton("🖐 Take control")
        self.pause_btn.clicked.connect(lambda: self._do(self._control.pause))
        self.resume_btn.clicked.connect(lambda: self._do(self._control.resume))
        self.stop_btn.clicked.connect(lambda: self._do(self._control.stop))
        self.take_btn.clicked.connect(lambda: self._do(self._control.take_control))
        self.stop_all_btn = QPushButton("🛑 Stop everything")
        self.stop_all_btn.setToolTip("Stops the task, cancels questions waiting for your OK and closes my browser.")
        self.stop_all_btn.clicked.connect(lambda: self._do(lambda: self._control.stop_everything(via="hub")))
        for b in (self.pause_btn, self.resume_btn, self.stop_btn, self.take_btn, self.stop_all_btn):
            buttons.addWidget(b)
        buttons.addStretch()
        now_layout.addLayout(buttons)
        self.action_label = QLabel("")
        self.action_label.setWordWrap(True)
        self.action_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        now_layout.addWidget(self.action_label)
        next_row = QHBoxLayout()
        self.queue_label = QLabel("Up next: nothing")
        self.queue_label.setWordWrap(True)
        self.queue_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self.clear_queue_btn = QPushButton("Clear")
        self.clear_queue_btn.clicked.connect(lambda: self._do(self._control.clear_queue))
        next_row.addWidget(self.queue_label, 1)
        next_row.addWidget(self.clear_queue_btn)
        now_layout.addLayout(next_row)
        self.tips_label = QLabel("💡 " + "<br>💡 ".join(TIPS))
        self.tips_label.setWordWrap(True)
        self.tips_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        now_layout.addWidget(self.tips_label)
        root.addWidget(now)

        catalog = QGroupBox("What Nikki can do")
        catalog_layout = QVBoxLayout(catalog)
        catalog_top = QHBoxLayout()
        catalog_top.addWidget(QLabel("Task type"))
        self.task_category_combo = QComboBox()
        self.task_category_combo.addItems(TASK_CATEGORIES)
        self.task_category_combo.setAccessibleName("Nikki capability category")
        self.task_category_combo.currentTextChanged.connect(self._show_task_category)
        catalog_top.addWidget(self.task_category_combo, 1)
        catalog_layout.addLayout(catalog_top)
        self.task_category_description = QLabel()
        self.task_category_description.setWordWrap(True)
        self.task_category_description.setStyleSheet("color: #94a3b8; font-size: 12px;")
        catalog_layout.addWidget(self.task_category_description)
        self.task_examples_list = QListWidget()
        self.task_examples_list.setMaximumHeight(155)
        self.task_examples_list.setAccessibleName("Example requests")
        self.task_examples_list.itemDoubleClicked.connect(lambda _item: self._run_selected_example())
        catalog_layout.addWidget(self.task_examples_list)
        catalog_actions = QHBoxLayout()
        self.use_example_btn = QPushButton("Use in request box")
        self.use_example_btn.clicked.connect(self._use_selected_example)
        self.run_example_btn = QPushButton("Run selected example")
        self.run_example_btn.setProperty("variant", "primary")
        self.run_example_btn.clicked.connect(self._run_selected_example)
        catalog_actions.addWidget(self.use_example_btn)
        catalog_actions.addWidget(self.run_example_btn)
        catalog_actions.addStretch()
        catalog_layout.addLayout(catalog_actions)
        catalog_note = QLabel(
            "Sensitive actions pause for your approval. Passwords, payment details, and security codes stay with you."
        )
        catalog_note.setWordWrap(True)
        catalog_note.setStyleSheet(f"color: {M['amber']}; font-size: 12px;")
        catalog_layout.addWidget(catalog_note)
        root.addWidget(catalog)
        self._show_task_category(self.task_category_combo.currentText())

        root.addWidget(self._build_desktop_controls())

        links_box = QGroupBox("Sources from the last search")
        links_layout = QVBoxLayout(links_box)
        self.links_note = QLabel("After a research task, every link I found shows here. ✓ means I read it.")
        self.links_note.setWordWrap(True)
        self.links_note.setStyleSheet("color: #94a3b8; font-size: 12px;")
        links_layout.addWidget(self.links_note)
        self.links_list = QListWidget()
        self.links_list.setMinimumHeight(90)
        self.links_list.setMaximumHeight(150)
        self.links_list.itemDoubleClicked.connect(lambda _item: self.open_selected_link())
        links_layout.addWidget(self.links_list)
        links_row = QHBoxLayout()
        self.open_link_btn = QPushButton("📖 Read this one")
        self.open_link_btn.clicked.connect(self.open_selected_link)
        self.open_other_btn = QPushButton("📚 Read the ones I haven't read")
        self.open_other_btn.clicked.connect(lambda: self._do(lambda: self._control.open_link(self._state(), "other")))
        self.show_link_btn = QPushButton("🌐 Open in my browser")
        self.show_link_btn.setToolTip("Opens the page in your normal browser so you can look yourself.")
        self.show_link_btn.clicked.connect(self.show_selected_link)
        for b in (self.open_link_btn, self.open_other_btn, self.show_link_btn):
            links_row.addWidget(b)
        links_row.addStretch()
        links_layout.addLayout(links_row)
        root.addWidget(links_box)
        self._advanced_mode_widgets = [links_box]

        hist = QGroupBox("Past tasks")
        hist_layout = QVBoxLayout(hist)
        self.history_list = QListWidget()
        self.history_list.setMinimumHeight(140)
        self.history_list.currentRowChanged.connect(self._show_history_detail)
        hist_layout.addWidget(self.history_list)
        self.history_detail = QLabel("")
        self.history_detail.setWordWrap(True)
        self.history_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        hist_layout.addWidget(self.history_detail)
        undo_row = QHBoxLayout()
        self.resume_past_btn = QPushButton("▶ Resume selected task")
        self.resume_past_btn.setEnabled(False)
        self.resume_past_btn.clicked.connect(self._resume_selected_task)
        self.undo_file_btn = QPushButton("↩ Undo last file change")
        self.undo_file_btn.clicked.connect(self._undo_last_file)
        self.undo_label = QLabel("")
        self.undo_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        undo_row.addWidget(self.resume_past_btn)
        undo_row.addWidget(self.undo_file_btn)
        undo_row.addWidget(self.undo_label, 1)
        hist_layout.addLayout(undo_row)
        root.addWidget(hist)
        self._advanced_mode_widgets.append(hist)

        self.advanced_toggle_btn = QPushButton("Show agent, MCP & advanced settings")
        self.advanced_toggle_btn.setCheckable(True)
        self.advanced_toggle_btn.setToolTip("Show detailed logs, safety rules, browser setup, and task limits")
        self.advanced_toggle_btn.toggled.connect(self._set_advanced_visible)
        root.addWidget(self.advanced_toggle_btn, 0, Qt.AlignLeft)
        self._advanced_mode_widgets.append(self.advanced_toggle_btn)
        self.advanced_controls = QWidget()
        advanced_layout = QVBoxLayout(self.advanced_controls)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(12)
        self.advanced_controls.setVisible(False)
        root.addWidget(self.advanced_controls)

        log_box = QGroupBox("Detailed activity")
        log_layout = QVBoxLayout(log_box)
        log_note = QLabel(
            "Everything Nikki did or was asked to do: commands, tools, web steps and your answers. "
            "Typed text and passwords are never kept here."
        )
        log_note.setWordWrap(True)
        log_note.setStyleSheet("color: #94a3b8; font-size: 12px;")
        log_layout.addWidget(log_note)
        self.audit_list = QListWidget()
        self.audit_list.setMinimumHeight(160)
        log_layout.addWidget(self.audit_list)
        check_row = QHBoxLayout()
        self.verify_btn = QPushButton("🔒 Check the log")
        self.verify_btn.setToolTip("Confirms no entry was changed or removed since Nikki wrote it")
        self.verify_btn.clicked.connect(self.verify_log)
        self.verify_label = QLabel("")
        self.verify_label.setWordWrap(True)
        self.verify_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        check_row.addWidget(self.verify_btn)
        check_row.addWidget(self.verify_label, 1)
        log_layout.addLayout(check_row)
        advanced_layout.addWidget(log_box)

        pol = QGroupBox("Safety and permissions")
        pol_layout = QVBoxLayout(pol)
        always = QLabel(
            "Always asks before submitting, buying, sending, uploading, deleting or changing account settings. "
            "Never types passwords, card numbers or codes, and never opens local or private addresses."
        )
        always.setWordWrap(True)
        always.setStyleSheet("color: #94a3b8; font-size: 12px;")
        pol_layout.addWidget(always)
        self.fill_chk = QCheckBox("Also ask before typing into ordinary fields")
        self.click_chk = QCheckBox("Also ask before ordinary clicks")
        self.download_chk = QCheckBox("Download into NikkiDownloads without asking (programs are never downloaded)")
        self.desktop_chk = QCheckBox("Ask before every desktop app action I choose (open, switch, click, type)")
        self.desktop_chk.setToolTip("What you ask for directly by voice or chat runs without a second question.")
        self.paint_once_chk = QCheckBox(
            "For Paint drawings, ask once for the whole drawing (saving, closing, and deleting still ask)"
        )
        self.paint_once_chk.setObjectName("askOnceForDrawingChk")
        self.paint_once_chk.setToolTip(
            "When on, one approval covers safe drawing steps inside that Paint window. Turn off to approve every stroke."
        )
        self.task_once_chk = QCheckBox(
            "Ask once per task for safe actions (saving, closing, deleting, paying, and submitting still ask)"
        )
        self.task_once_chk.setObjectName("askOncePerTaskChk")
        self.task_once_chk.setToolTip(
            "When on, one approval covers safe desktop/browser steps for that task. High-risk actions always ask."
        )
        for chk in (
            self.fill_chk,
            self.click_chk,
            self.download_chk,
            self.desktop_chk,
            self.paint_once_chk,
            self.task_once_chk,
        ):
            pol_layout.addWidget(chk)
        domains_row = QHBoxLayout()
        domains_row.addWidget(QLabel("Never visit:"))
        self.domains_edit = QLineEdit()
        self.domains_edit.setPlaceholderText("example.com, another-site.com")
        domains_row.addWidget(self.domains_edit, 1)
        pol_layout.addLayout(domains_row)
        folders_row = QHBoxLayout()
        folders_row.addWidget(QLabel("Allowed folders:"))
        self.folders_edit = QLineEdit()
        self.folders_edit.setPlaceholderText("Downloads, Documents, Desktop")
        folders_row.addWidget(self.folders_edit, 1)
        pol_layout.addLayout(folders_row)
        apps_row = QHBoxLayout()
        apps_row.addWidget(QLabel("Apps I may open:"))
        self.apps_edit = QLineEdit()
        self.apps_edit.setPlaceholderText("Notepad, Calculator, VS Code")
        self.apps_edit.setToolTip("Tasks can only open these apps. Anything else is refused, not asked about.")
        apps_row.addWidget(self.apps_edit, 1)
        pol_layout.addLayout(apps_row)
        save_row = QHBoxLayout()
        self.save_policy_btn = QPushButton("Save")
        self.save_policy_btn.clicked.connect(self.save_policy)
        self.policy_note = QLabel("")
        self.policy_note.setStyleSheet("color: #94a3b8; font-size: 12px;")
        save_row.addWidget(self.save_policy_btn)
        save_row.addWidget(self.policy_note, 1)
        pol_layout.addLayout(save_row)
        advanced_layout.addWidget(pol)

        from nikki.ui.ui_agent_mcp_settings import AgentMCPSettings

        self.agent_mcp_settings = AgentMCPSettings()
        advanced_layout.addWidget(self.agent_mcp_settings)

        srch = QGroupBox("Search setup")
        srch_layout = QVBoxLayout(srch)
        srch_note = QLabel(
            "Where research tasks look things up. A search API never shows a 'are you a person?' page; "
            "pages from the results still open in your browser."
        )
        srch_note.setWordWrap(True)
        srch_note.setStyleSheet("color: #94a3b8; font-size: 12px;")
        srch_layout.addWidget(srch_note)
        prov_row = QHBoxLayout()
        prov_row.addWidget(QLabel("Search with:"))
        self.search_combo = QComboBox()
        for name in web_search.PROVIDERS:
            self.search_combo.addItem(web_search.LABELS[name], name)
        prov_row.addWidget(self.search_combo, 1)
        srch_layout.addLayout(prov_row)
        key_row = QHBoxLayout()
        key_row.addWidget(QLabel("Brave API key:"))
        self.brave_key_edit = QLineEdit()
        self.brave_key_edit.setEchoMode(QLineEdit.Password)
        key_row.addWidget(self.brave_key_edit, 1)
        srch_layout.addLayout(key_row)
        sx_row = QHBoxLayout()
        sx_row.addWidget(QLabel("SearXNG address:"))
        self.searxng_edit = QLineEdit()
        self.searxng_edit.setPlaceholderText("https://searx.example.org or http://localhost:8080")
        sx_row.addWidget(self.searxng_edit, 1)
        srch_layout.addLayout(sx_row)
        srch_save = QHBoxLayout()
        self.save_search_btn = QPushButton("Save")
        self.save_search_btn.clicked.connect(self.save_search)
        self.search_note = QLabel("")
        self.search_note.setWordWrap(True)
        self.search_note.setStyleSheet("color: #94a3b8; font-size: 12px;")
        srch_save.addWidget(self.save_search_btn)
        srch_save.addWidget(self.search_note, 1)
        srch_layout.addLayout(srch_save)
        advanced_layout.addWidget(srch)

        lim = QGroupBox("Task limits")
        lim_layout = QVBoxLayout(lim)
        self.limit_labels = []
        for line in limits_text():
            lbl = QLabel(f"• {line}")
            lim_layout.addWidget(lbl)
            self.limit_labels.append(lbl)
        self.limit_spins: dict[str, QSpinBox] = {}
        spins_row = QHBoxLayout()
        for key, label, low, high, _attr in LIMIT_KEYS:
            spin = QSpinBox()
            spin.setRange(low, high)
            spins_row.addWidget(QLabel(label))
            spins_row.addWidget(spin)
            self.limit_spins[key] = spin
        spins_row.addStretch()
        lim_layout.addLayout(spins_row)
        lim_save = QHBoxLayout()
        self.save_limits_btn = QPushButton("Save limits")
        self.save_limits_btn.clicked.connect(self.save_limits)
        self.limits_note = QLabel("Used from the next task.")
        self.limits_note.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lim_save.addWidget(self.save_limits_btn)
        lim_save.addWidget(self.limits_note, 1)
        lim_layout.addLayout(lim_save)
        folder_btn = QPushButton("📂 Open NikkiDownloads")
        folder_btn.clicked.connect(self._open_downloads)
        lim_layout.addWidget(folder_btn, 0, Qt.AlignLeft)
        advanced_layout.addWidget(lim)
        root.addStretch()
        self.load_policy()
        self.load_search()
        self.load_limits()
        self.view_mode_combo.currentIndexChanged.connect(self._on_view_mode_changed)
        self._on_view_mode_changed(0)

    def _state(self) -> Any:
        return getattr(self._control, "_wired_state", None) or self._state_getter()

    def start_typed_task(self) -> None:
        goal = self.task_edit.text().strip()
        if not goal:
            self.action_label.setText("Type what you'd like me to do first.")
            return
        kind = self.kind_combo.currentData() or None
        if kind is None and self._command_submit is not None and _is_stop_command(goal):
            self._submit_command(goal)
            return
        if self._do(lambda: self._control.start(self._state(), goal, kind)):
            self.task_edit.clear()

    def _submit_command(self, prompt: str) -> None:
        self._command_submit(prompt)
        self.action_label.setText("Request sent. Follow the reply and any approval in Chat.")
        self.task_edit.clear()

    def queue_typed_task(self) -> None:
        goal = self.task_edit.text().strip()
        if not goal:
            self.action_label.setText("Type what you'd like me to do next first.")
            return
        if self._do(lambda: self._control.research_next(self._state(), goal, "after")):
            self.task_edit.clear()

    def toggle_preview(self, checked: Optional[bool] = None) -> None:
        expanded = (not self._preview_expanded) if checked is None else bool(checked)
        self._preview_expanded = expanded
        self.preview_toggle_btn.blockSignals(True)
        self.preview_toggle_btn.setChecked(expanded)
        self.preview_toggle_btn.blockSignals(False)
        self.preview_container.setVisible(expanded)
        self.preview_toggle_btn.setText("Hide Nikki's view" if expanded else "See what Nikki sees")

    def _set_advanced_visible(self, visible: bool) -> None:
        self.advanced_controls.setVisible(visible)
        self.advanced_toggle_btn.setText(
            "Hide agent, MCP & advanced settings" if visible else "Show agent, MCP & advanced settings"
        )

    def _on_view_mode_changed(self, _index: int) -> None:
        advanced = self.view_mode_combo.currentData() == "advanced"
        for widget in self._advanced_mode_widgets:
            widget.setVisible(advanced)
        if not advanced:
            self.advanced_toggle_btn.setChecked(False)
        self.kind_combo.setVisible(advanced)
        self.queue_task_btn.setVisible(advanced)
        self.steps_list.setVisible(advanced)
        self.preview_toggle_btn.setVisible(advanced)
        self.preview_meta_label.setVisible(advanced)
        self.steer_edit.setVisible(advanced)
        self.steer_btn.setVisible(advanced)
        self.back_btn.setVisible(advanced)
        self.pause_btn.setVisible(True)
        self.resume_btn.setVisible(True)
        self.take_btn.setVisible(advanced)
        self.queue_label.setVisible(advanced)
        self.clear_queue_btn.setVisible(advanced)
        self.tips_label.setVisible(advanced)

    def _show_task_category(self, category: str) -> None:
        description, examples = TASK_CATEGORIES.get(category, ("", ()))
        if category == "Desktop applications":
            description = f"{description} {_desktop_engine_line()}"
        elif category == "Website automation":
            description = f"{description} {_web_browser_line()}"
        self.task_category_description.setText(description)
        self.task_examples_list.clear()
        self.task_examples_list.addItems(examples)
        if examples:
            self.task_examples_list.setCurrentRow(0)
        self.use_example_btn.setEnabled(bool(examples))
        self.run_example_btn.setEnabled(bool(examples))

    def _selected_example(self) -> str:
        item = self.task_examples_list.currentItem()
        return item.text().strip() if item is not None else ""

    def _use_selected_example(self) -> None:
        prompt = self._selected_example()
        if prompt:
            self.task_edit.setText(prompt)
            self.task_edit.setFocus(Qt.OtherFocusReason)

    def _run_selected_example(self) -> None:
        prompt = self._selected_example()
        if prompt:
            self._start_desktop_example(prompt)

    def update_preview_frame(self, raw_frame: Any, meta: str = "") -> bool:
        image = _decode_preview_image(raw_frame)
        if image is None:
            return False
        pixmap = QPixmap.fromImage(image).scaled(360, 200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if pixmap.isNull():
            return False
        self.preview_label.setPixmap(pixmap)
        self.preview_meta_label.setText(meta[:80] if meta else f"Updated {time.strftime('%H:%M:%S')}")
        return True

    def send_steer(self) -> None:
        text = self.steer_edit.text().strip()
        if not text:
            return
        ok = self._do(lambda: self._control.steer(text))
        if not ok:
            runner = self._runner_getter()
            if runner is not None and getattr(runner, "active", False) and getattr(runner, "task_type", "") == "research":
                if callable(getattr(runner, "steer", None)):
                    runner.steer(text[:200])
                elif hasattr(runner, "_steer"):
                    lock = getattr(runner, "_lock", None)
                    if lock is not None:
                        with lock:
                            runner._steer.append(text[:200])
                            if hasattr(runner, "_steer_redirect"):
                                runner._steer_redirect.append(False)
                    else:
                        runner._steer.append(text[:200])
                        if hasattr(runner, "_steer_redirect"):
                            runner._steer_redirect.append(False)
                notes = getattr(runner, "steer_notes", None)
                if isinstance(notes, list):
                    notes.append(text[:200])
                else:
                    try:
                        runner.steer_notes = [text[:200]]
                    except Exception as _nikki_exc:
                        from nikki.core.app_log import report_error as _nikki_report_error
                        _nikki_report_error("ui.ui_agent_tasks:885", _nikki_exc)
                if getattr(runner, "_pause", None) is not None and runner._pause.is_set() and not getattr(runner, "pending_approval", None):
                    runner.resume()
                self.action_label.setText("Okay, I'll factor that into the research.")
                self.steer_edit.clear()
                self.refresh()
                return
        if ok:
            self.steer_edit.clear()

    def open_selected_link(self) -> None:
        row = self.links_list.currentRow()
        if row < 0:
            self.action_label.setText("Pick a link first.")
            return
        self._do(lambda: self._control.open_link(self._state(), row))

    def show_selected_link(self) -> None:
        row = self.links_list.currentRow()
        if not 0 <= row < len(self._links):
            self.action_label.setText("Pick a link first.")
            return
        import webbrowser

        webbrowser.open(self._links[row]["url"])

    def load_limits(self) -> None:
        from nikki.agent import task_runner
        from nikki.core import settings

        defaults = {"NIKKI_AGENT_MAX_STEPS": task_runner.default_max_steps(),
                    "NIKKI_AGENT_TIME_CAP_S": int(task_runner.TIME_CAP_S), "NIKKI_AGENT_RESEARCH_PAGES": 3}
        for key, spin in self.limit_spins.items():
            value = settings.get_int(key) or defaults[key]
            spin.setValue(max(1, value // 60) if key == "NIKKI_AGENT_TIME_CAP_S" else value)

    def save_limits(self) -> None:
        runner = self._runner_getter()
        for key, _label, _low, _high, attr in LIMIT_KEYS:
            value = self.limit_spins[key].value()
            stored = value * 60 if key == "NIKKI_AGENT_TIME_CAP_S" else value
            os.environ[key] = str(stored)
            try:
                self._env_writer(key, str(stored))
            except Exception:
                self.limits_note.setText("Couldn't write .env; the new limits last until Nikki restarts.")
                return
            if runner is not None and hasattr(runner, attr):
                setattr(runner, attr, float(stored) if attr == "time_cap_s" else int(stored))
        for lbl, line in zip(self.limit_labels, limits_text()):
            lbl.setText(f"• {line}")
        self.limits_note.setText("Saved. Used from the next task.")

    def _render_links(self, view: Optional[dict]) -> None:
        links = list((view or {}).get("links") or [])
        if links == self._links:
            return
        current = self.links_list.currentRow()
        self._links = links
        self.links_list.clear()
        for i, link in enumerate(links, start=1):
            QListWidgetItem(link_line(i, link), self.links_list)
        if 0 <= current < len(links):
            self.links_list.setCurrentRow(current)
        has = bool(links)
        self.open_link_btn.setEnabled(has)
        self.show_link_btn.setEnabled(has)
        self.open_other_btn.setEnabled(any(not link.get("tried") for link in links))

    def _render_queue(self) -> None:
        goals = list(getattr(self._control, "queued_goals", lambda: [])())
        self.queue_label.setText("Up next: " + (" → ".join(goals) if goals else "nothing"))
        self.clear_queue_btn.setEnabled(bool(goals))

    def _do(self, fn: Callable[[], tuple[bool, str]]) -> bool:
        ok, text = fn()
        self.action_label.setText(text)
        self.refresh()
        return bool(ok)

    def _listen(self, runner: Any) -> None:
        if runner is None or runner is self._listening_to:
            return
        runner.add_listener(self._event.emit)
        self._listening_to = runner

    def _disconnect_bus(self) -> None:
        bus = self._listening_bus
        if bus is not None and hasattr(bus, "unsubscribe"):
            for ev_name, cb in self._bus_callbacks:
                try:
                    bus.unsubscribe(ev_name, cb)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("ui.ui_agent_tasks:978", _nikki_exc)
        self._bus_callbacks = []
        self._listening_bus = None

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._disconnect_bus()
        runner = self._listening_to
        if runner is not None and hasattr(runner, "remove_listener"):
            try:
                runner.remove_listener(self._event.emit)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_agent_tasks:990", _nikki_exc)
        self._listening_to = None
        super().closeEvent(event)

    def _connect_bus(self) -> None:
        bus = self._explicit_bus
        if bus is None:
            state = self._state()
            bus = getattr(state, "bus", None) if state is not None else None
        if bus is None or bus is self._listening_bus or not hasattr(bus, "subscribe"):
            return
        self._disconnect_bus()
        page_ref = weakref.ref(self)
        callbacks: list[tuple[str, Any]] = []
        for ev_name in ("everyday_steps", "planner_step", "agent_task", "observation", "task_frame"):
            def _cb(_n=ev_name, **payload) -> None:
                page = page_ref()
                if page is not None:
                    try:
                        page._bus_event.emit(_n, payload)
                    except RuntimeError:
                        pass

            bus.subscribe(ev_name, _cb)
            callbacks.append((ev_name, _cb))
        self._bus_callbacks = callbacks
        self._listening_bus = bus

    def _ingest_bus_feed(self, name: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        if name == "everyday_steps":
            ev_type = payload.get("type")
            if ev_type == "started":
                steps = list(payload.get("steps") or [])
                self._feed_status = "running"
                self._feed_goal = " · ".join(str(s) for s in steps[:2])
                self._feed_steps = [
                    {"source": "everyday", "index": i + 1, "summary": str(cmd), "verdict": None, "active": i == 0}
                    for i, cmd in enumerate(steps)
                ]
            elif ev_type == "step":
                idx = int(payload.get("index", 0))
                cmd = str(payload.get("command") or "")
                self._feed_status = "running"
                while len(self._feed_steps) <= idx:
                    self._feed_steps.append(
                        {"source": "everyday", "index": len(self._feed_steps) + 1, "summary": "", "verdict": None, "active": False}
                    )
                for i, entry in enumerate(self._feed_steps):
                    if entry.get("source") == "everyday":
                        if i < idx and entry.get("verdict") is None:
                            entry["verdict"] = "verified"
                        entry["active"] = (i == idx)
                self._feed_steps[idx]["summary"] = cmd
                self._feed_steps[idx]["active"] = True
            elif ev_type == "finished":
                results = list(payload.get("results") or [])
                self._feed_status = "completed"
                everyday_entries = [e for e in self._feed_steps if e.get("source") == "everyday"]
                for i, status in enumerate(results):
                    if i < len(everyday_entries):
                        everyday_entries[i]["verdict"] = (
                            "failed" if status == "failed" else ("uncertain" if status == "asked" else "verified")
                        )
                        everyday_entries[i]["active"] = False
            return

        if name == "planner_step":
            if payload.get("reset"):
                self._feed_steps = [s for s in self._feed_steps if s.get("source") != "planner"]
            summary = str(payload.get("summary") or payload.get("command") or payload.get("tool") or "").strip()
            if not summary:
                return
            verdict = payload.get("verdict")
            if verdict is None and "ok" in payload:
                verdict = "verified" if payload.get("ok") else "failed"
            planner_entries = [s for s in self._feed_steps if s.get("source") == "planner"]
            idx = int(payload.get("index") or (len(planner_entries) + 1))
            entry = next((s for s in planner_entries if s.get("index") == idx), None)
            if entry is None:
                self._feed_steps.append(
                    {"source": "planner", "index": idx, "summary": summary, "verdict": verdict, "active": verdict is None}
                )
            else:
                entry["summary"] = summary
                entry["verdict"] = verdict
                entry["active"] = verdict is None
            if len(self._feed_steps) > 30:
                self._feed_steps = self._feed_steps[-30:]
            self._feed_status = str(payload.get("status") or ("completed" if payload.get("finished") else "running"))
            if payload.get("goal"):
                self._feed_goal = str(payload.get("goal"))
            return

        if name == "agent_task":
            runner = self._runner_getter()
            runner_tid = getattr(runner, "task_id", None) if runner is not None else None
            if runner_tid and payload.get("task_id") == runner_tid:
                return
            ev_type = payload.get("type")
            if ev_type == "step":
                summary = str(payload.get("summary") or payload.get("tool") or "").strip()
                if not summary:
                    return
                idx = int(payload.get("index") or (len(self._feed_steps) + 1))
                self._feed_steps.append(
                    {"source": "agent", "index": idx, "summary": summary, "verdict": payload.get("verdict"), "active": False}
                )
                if len(self._feed_steps) > 30:
                    self._feed_steps = self._feed_steps[-30:]
                self._feed_status = "running"
            elif ev_type == "finished":
                self._feed_status = str(payload.get("status") or "completed")

    @Slot(object)
    def _on_event(self, event: dict) -> None:
        frame, meta = _extract_frame(event)
        if frame:
            self.update_preview_frame(frame, meta)
        self.refresh()

    @Slot(str, object)
    def _on_bus_event(self, name: str, payload: Any) -> None:
        frame, meta = _extract_frame(payload)
        if frame:
            self.update_preview_frame(frame, meta)
        self._ingest_bus_feed(name, payload)
        self.refresh()

    def refresh(self) -> None:
        runner = self._runner_getter()
        self._listen(runner)
        self._connect_bus()
        view = runner.view() if runner is not None and getattr(runner, "task_id", None) else None
        self._render_now(view)
        self._render_links(view)
        self._render_queue()
        self._render_history()
        self._render_audit()
        self._refresh_undo()

    def _refresh_undo(self) -> None:
        btn = getattr(self, "undo_file_btn", None)
        if btn is None:
            return
        try:
            from nikki.agent import files

            has_undo = bool(files.undo_history())
        except Exception:
            has_undo = False
        btn.setEnabled(has_undo)
        btn.setToolTip("Undo the last file move, copy, or rename" if has_undo else "No file changes to undo yet")

    def _render_audit(self) -> None:
        try:
            rows = self._audit_getter().recent(50)
        except Exception:
            rows = []
        top = rows[0]["id"] if rows else None
        if top == self._audit_top:
            return
        self._audit_top = top
        self.audit_list.clear()
        for r in rows:
            QListWidgetItem(audit_line(r), self.audit_list)

    def verify_log(self) -> None:
        try:
            log = self._audit_getter()
            ok, bad = log.verify()
            count = log.count()
        except Exception as exc:
            self.verify_label.setText(f"Couldn't check the log: {exc}")
            return
        if ok:
            self.verify_label.setText(f"✅ The log is intact: {count} entries, none changed or removed.")
        else:
            self.verify_label.setText(f"⚠️ Entry {bad} was changed or an entry before it was removed.")

    def _render_now(self, view: Optional[dict]) -> None:
        if view:
            frame, meta = _extract_frame(view)
            if frame:
                self.update_preview_frame(frame, meta)
        status = view["status"] if view else (self._feed_status if self._feed_status == "running" else None)
        self.status_label.setText(STATUS_TEXT.get(status, status or ""))
        if view:
            t_type = view.get("task_type")
            goal_text = f"[{t_type}] {view['goal']}" if t_type and t_type != "generic" else view["goal"]
        elif self._feed_status == "running" and self._feed_goal:
            goal_text = self._feed_goal
        else:
            goal_text = "No task is running."
        self.goal_label.setText(goal_text)
        reason = ""
        if view:
            if status == "completed" and view.get("verdict"):
                reason = f"{VERDICT_BADGE.get(view['verdict'], '')}. {view.get('summary') or ''}".strip()
            else:
                reason = view.get("reason") or ""
        self.reason_label.setText(reason)
        step_items: list[str] = []
        for step in (view or {}).get("steps", []):
            mark = STEP_MARK.get(step.get("verdict"), "•")
            if str(step.get("summary", "")).startswith(("Not allowed", "You said no")):
                mark = "⛔"
            step_items.append(f"{mark} {step['index']}. {step['summary']}")
        for fstep in self._feed_steps:
            mark = STEP_MARK.get(fstep.get("verdict"), "▶" if fstep.get("active") else "•")
            src = fstep.get("source") or "feed"
            step_items.append(f"{mark} [{src}] {fstep['index']}. {fstep['summary']}")
        existing_items = [self.steps_list.item(i).text() for i in range(self.steps_list.count())]
        if step_items != existing_items:
            current_row = self.steps_list.currentRow()
            self.steps_list.clear()
            self.steps_list.addItems(step_items)
            if 0 <= current_row < len(step_items):
                self.steps_list.setCurrentRow(current_row)
        active = (view["status"] if view else None) in _ACTIVE
        self.pause_btn.setEnabled(active and status != "paused")
        self.take_btn.setEnabled(active)
        self.resume_btn.setEnabled(status == "paused")
        self.stop_btn.setEnabled(active)
        can_steer = active
        self.steer_edit.setEnabled(can_steer)
        self.steer_btn.setEnabled(can_steer)
        self.back_btn.setEnabled(can_steer or bool((view or {}).get("links")))

    def _render_history(self) -> None:
        try:
            rows = self._store_getter().list_tasks(30)
        except Exception:
            rows = []
        if [r["id"] + str(r["status"]) + str(r.get("verdict")) for r in rows] == [
            r["id"] + str(r["status"]) + str(r.get("verdict")) for r in self._history_rows
        ]:
            return
        self._history_rows = rows
        current = self.history_list.currentRow()
        self.history_list.clear()
        for r in rows:
            badge = VERDICT_BADGE.get(r.get("verdict")) or STATUS_TEXT.get(r["status"], r["status"])
            QListWidgetItem(f"{_when(r['created_at'])}  {r['user_request'][:70]}  —  {badge}", self.history_list)
        if 0 <= current < len(rows):
            self.history_list.setCurrentRow(current)

    def _show_history_detail(self, row: int) -> None:
        if 0 <= row < len(self._history_rows):
            r = self._history_rows[row]
            lines = [r.get("result_summary") or STATUS_TEXT.get(r["status"], r["status"])]
            store = self._store_getter()
            try:
                events = store.events(r["id"])
            except Exception:
                events = []
            if events:
                lines.append("")
                lines.append("Steps:")
                for ev in events:
                    mark = STEP_MARK.get(ev.get("verdict"), "•")
                    if ev.get("status") == "refused":
                        mark = "⛔"
                    what = ev.get("result_summary") or ev.get("error") or str(ev.get("tool") or "").replace("_", " ")
                    lines.append(f"  {mark} {ev.get('seq', '')}. {what}")
            try:
                approvals = store.approvals(r["id"]) if hasattr(store, "approvals") else []
            except Exception:
                approvals = []
            if approvals:
                lines.append("")
                lines.append("Approvals:")
                for ap in approvals:
                    dec = ap.get("decision") or "pending"
                    mark = "👍" if dec == "approved" else ("✋" if dec == "rejected" else "•")
                    lines.append(f"  {mark} {ap.get('summary') or ''} ({dec})")
            self.history_detail.setText("\n".join(lines))
            self.resume_past_btn.setEnabled(str(r.get("status") or "") in ("interrupted", "recoverable"))
        else:
            self.history_detail.setText("")
            self.resume_past_btn.setEnabled(False)

    def _resume_selected_task(self) -> None:
        row = self.history_list.currentRow()
        if not (0 <= row < len(self._history_rows)):
            return
        task = self._history_rows[row]
        task_id = str(task.get("id") or "")
        if not task_id:
            return
        from PySide6.QtWidgets import QMessageBox

        state = self._state()
        ok, msg = self._control.resume_task(task_id, state, confirmed=False)
        if not ok and "safe" in msg.lower():
            answer = QMessageBox.question(self, "Resume interrupted task?", msg)
            if answer == QMessageBox.Yes:
                ok, msg = self._control.resume_task(task_id, state, confirmed=True)
        self.action_label.setText(msg)
        self.refresh()

    def load_policy(self) -> None:
        pol = policy_file.load(self._policy_path)
        self.fill_chk.setChecked(pol.fill_needs_approval)
        self.click_chk.setChecked(pol.click_needs_approval)
        self.download_chk.setChecked(pol.download == "auto")
        self.desktop_chk.setChecked(pol.desktop_needs_approval)
        self.paint_once_chk.setChecked(getattr(pol, "ask_once_for_drawing", True))
        self.task_once_chk.setChecked(getattr(pol, "ask_once_per_task", True))
        self.domains_edit.setText(", ".join(sorted(pol.blocked_domains)))
        self.folders_edit.setText(", ".join(pol.allowed_folders))
        self.apps_edit.setText(", ".join(pol.launch_apps))
        self._refresh_allowed_apps_label(pol.launch_apps)

    def _build_desktop_controls(self) -> QGroupBox:
        from nikki.core import settings

        self.skydive_group = QGroupBox("Voice & desktop controls")
        layout = QVBoxLayout(self.skydive_group)
        intro = QLabel(
            "Say or type what you want. Nikki can open allowed apps, switch windows, click buttons, "
            "type ordinary text, and scroll. "
            "You can pause, take control, undo supported actions, or stop everything at any time."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(f"font-size: 13px; color: {M['on']};")
        layout.addWidget(intro)
        safety = QLabel(
            "For your safety, Nikki asks before sending, buying, uploading, deleting, or changing an account. "
            "She does not type passwords, payment details, or security codes."
        )
        safety.setWordWrap(True)
        safety.setStyleSheet(f"color: {M['onv']}; font-size: 12px;")
        layout.addWidget(safety)

        examples_label = QLabel("Try saying or choosing one")
        examples_label.setStyleSheet("font-weight: 700; margin-top: 6px;")
        layout.addWidget(examples_label)
        examples = QHBoxLayout()
        for label, prompt in (
            ("Open Calculator", "Open Calculator"),
            ("Write a note", "Open Notepad and type a short note for me"),
            ("Check Wi-Fi", "Check my Wi-Fi status"),
        ):
            button = QPushButton(label)
            button.setAccessibleName(f"Ask Nikki to {label.lower()}")
            button.clicked.connect(lambda _checked=False, text=prompt: self._start_desktop_example(text))
            examples.addWidget(button)
        examples.addStretch()
        layout.addLayout(examples)

        speed = self._desktop_speed = QComboBox()
        speed.addItem("Slow", "slow")
        speed.addItem("Normal", "normal")
        speed.addItem("Fast", "fast")
        speed.setAccessibleName("Nikki pointer speed")
        saved_speed = settings.get_str("NIKKI_AGENT_CURSOR_SPEED") or "normal"
        speed.setCurrentIndex(max(0, speed.findData(saved_speed)))
        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("Pointer speed"))
        speed_row.addWidget(speed)
        speed_row.addStretch()
        layout.addLayout(speed_row)

        def publish(event, **payload):
            bus = self._explicit_bus or getattr(self._state(), "bus", None)
            if bus is not None:
                bus.publish(event, **payload)

        def set_speed(_index):
            value = str(speed.currentData() or "normal")
            settings.save("NIKKI_AGENT_CURSOR_SPEED", value)
            publish("cursor_speed_changed", speed=value)

        speed.currentIndexChanged.connect(set_speed)

        def toggle(key, value, event, field):
            settings.save(key, value)
            if event:
                publish(event, **{field: value})

        self._desktop_switches = {}
        for label, key, event, field in (
            ("Show circles, arrows, and guidance on screen", "NIKKI_OVERLAY_ENABLED", "coaching_overlay_config", "enabled"),
            ("Press Esc twice to stop all tasks", "NIKKI_DOUBLE_ESC_KILL", "", ""),
            ("Keep the small task-control bar visible", "NIKKI_HUD_PINNED", "hud_pin_changed", "pinned"),
        ):
            check = QCheckBox(label)
            check.setChecked(settings.get_bool(key))
            self._desktop_switches[key] = check
            check.toggled.connect(lambda value, k=key, e=event, f=field: toggle(k, value, e, f))
            layout.addWidget(check)

        def _show_live_bar() -> None:
            publish("hud_show_requested")
            try:
                from nikki.ui import ui_task_chip

                ui_task_chip.show_live_bar(self._runner_getter())
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_agent_tasks:1370", _nikki_exc)

        actions = QHBoxLayout()
        for label, callback in (
            ("Undo last action", lambda: self._do(lambda: self._control.undo_last(self._state()))),
            ("Show live bar", _show_live_bar),
            ("Preview guidance", lambda: publish("coaching_overlay_show", id="hub-preview", kind="text",
                                             x=80, y=96, text="Nikki overlay preview", duration_ms=3500)),
            ("Clear guidance", lambda: publish("coaching_overlay_clear")),
            ("See more examples", lambda: self.window().tabs.setCurrentIndex(4)
             if hasattr(self.window(), "tabs") else None),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        layout.addLayout(actions)

        allowed_title = QLabel("Apps Nikki may open")
        allowed_title.setStyleSheet("font-weight: 700; margin-top: 6px;")
        layout.addWidget(allowed_title)
        self.allowed_apps_label = QLabel()
        self.allowed_apps_label.setWordWrap(True)
        self.allowed_apps_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(self.allowed_apps_label)
        self._refresh_allowed_apps_label()
        for group in (("Chrome", "Edge", "Discord", "Slack"), ("VLC", "Figma", "OBS Studio", "Notion")):
            row = QHBoxLayout()
            for app in group:
                button = QPushButton(app)
                button.clicked.connect(lambda _checked=False, name=app: self._add_allowed_app(name))
                row.addWidget(button)
            layout.addLayout(row)
        custom = QHBoxLayout()
        self.add_app_edit = QLineEdit(placeholderText="Add another app by name")
        self.add_app_edit.setAccessibleName("App Nikki may open")
        self.add_app_btn = QPushButton("Allow app")
        self.add_app_btn.clicked.connect(lambda: self._add_allowed_app(self.add_app_edit.text()))
        self.add_app_edit.returnPressed.connect(self.add_app_btn.click)
        custom.addWidget(self.add_app_edit, 1)
        custom.addWidget(self.add_app_btn)
        layout.addLayout(custom)
        return self.skydive_group

    def _start_desktop_example(self, prompt: str) -> None:
        if self._command_submit is not None:
            self._submit_command(prompt)
            return
        self.task_edit.setText(prompt)
        self.kind_combo.setCurrentIndex(0)
        self.start_typed_task()

    def _refresh_allowed_apps_label(self, apps: Any = None) -> None:
        label = getattr(self, "allowed_apps_label", None)
        if label is None:
            return
        if apps is None:
            apps = policy_file.load(self._policy_path).launch_apps
        names = [str(app).strip() for app in apps if str(app).strip()]
        label.setText("Currently allowed: " + (", ".join(names) if names else "No apps yet"))

    def showEvent(self, event) -> None:
        from nikki.core import settings

        speed_value = settings.get_str("NIKKI_AGENT_CURSOR_SPEED") or "normal"
        speed_index = self._desktop_speed.findData(speed_value)
        previous = self._desktop_speed.blockSignals(True)
        self._desktop_speed.setCurrentIndex(max(0, speed_index))
        self._desktop_speed.blockSignals(previous)
        for key, check in self._desktop_switches.items():
            value = settings.get_bool(key)
            widget, setter = check, check.setChecked
            previous = widget.blockSignals(True)
            setter(value)
            widget.blockSignals(previous)
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start(2000)
        self.refresh()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _add_allowed_app(self, name: str) -> None:
        name = name.strip()
        if not name or any(separator in name for separator in ",;\r\n"):
            return
        from dataclasses import replace

        policy = policy_file.load(self._policy_path)
        if name.casefold() not in {app.casefold() for app in policy.launch_apps}:
            policy_file.save(replace(policy, launch_apps=(*policy.launch_apps, name)), self._policy_path)
        updated_apps = policy_file.load(self._policy_path).launch_apps
        self.apps_edit.setText(", ".join(updated_apps))
        self._refresh_allowed_apps_label(updated_apps)
        self.add_app_edit.clear()

    def save_policy(self) -> None:
        raw = {
            "fill_needs_approval": self.fill_chk.isChecked(),
            "click_needs_approval": self.click_chk.isChecked(),
            "download": "auto" if self.download_chk.isChecked() else "approval",
            "desktop_needs_approval": self.desktop_chk.isChecked(),
            "ask_once_for_drawing": self.paint_once_chk.isChecked(),
            "ask_once_per_task": self.task_once_chk.isChecked(),
            "blocked_domains": [d for d in self.domains_edit.text().replace(";", ",").split(",") if d.strip()],
            "allowed_folders": [f.strip() for f in self.folders_edit.text().replace(";", ",").split(",") if f.strip()],
            "launch_apps": [a.strip() for a in self.apps_edit.text().replace(";", ",").split(",") if a.strip()],
        }
        pol = policy_file.parse(raw)
        policy_file.save(pol, self._policy_path)
        self.load_policy()
        self.policy_note.setText(f"Saved at {time.strftime('%H:%M')}.")

    def load_search(self) -> None:
        cfg = web_search.load_config(self._search_path)
        self.search_combo.setCurrentIndex(max(0, self.search_combo.findData(cfg.provider)))
        self.searxng_edit.setText(cfg.searxng_url)
        has_key = bool(self._brave[0]())
        self.brave_key_edit.clear()
        self.brave_key_edit.setPlaceholderText(
            "A key is saved; type a new one to replace it" if has_key else "Free key from api.search.brave.com; kept encrypted"
        )

    def save_search(self) -> None:
        typed_url = self.searxng_edit.text().strip()
        cfg = web_search.parse_config({"provider": self.search_combo.currentData(), "searxng_url": typed_url})
        notes = []
        if typed_url and not cfg.searxng_url:
            notes.append("That SearXNG address isn't allowed: use https, or http on this PC.")
        key = self.brave_key_edit.text().strip()
        if key and not self._brave[1](key):
            notes.append("I couldn't store the Brave key.")
        if cfg.provider == "brave" and not self._brave[0]():
            notes.append("Brave needs a key before it can search.")
        if cfg.provider == "searxng" and not cfg.searxng_url:
            notes.append("SearXNG needs its address before it can search.")
        web_search.save_config(cfg, self._search_path)
        self.load_search()
        self.search_note.setText(" ".join([f"Saved at {time.strftime('%H:%M')}.", *notes]))

    def _undo_last_file(self) -> None:
        from nikki.agent import files

        _ok, msg = files.undo_last()
        self.undo_label.setText(msg)
        self.refresh()

    def _open_downloads(self) -> None:
        from nikki.agent.agent_common import downloads_dir

        folder = downloads_dir()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(folder))
        except (AttributeError, OSError):
            pass


class _HubOpener(QObject):
    request = Signal(str, str)

    def __init__(self) -> None:
        super().__init__()
        self.request.connect(self._open)

    @Slot(str, str)
    def _open(self, page: str, focus: str) -> None:
        open_hub(page, focus)


def open_hub(page: str = "tasks", focus: str = "") -> bool:
    app = QApplication.instance()
    if app is None:
        return False
    bubble = next((w for w in app.topLevelWidgets() if hasattr(w, "open_app_window") and hasattr(w, "worker")), None)
    if bubble is None:
        return False
    bubble.open_app_window()
    from nikki.ui.ui_app_window import NikkiAppWindow

    win = NikkiAppWindow.get_instance()
    tabs = getattr(win, "tabs", None)
    if tabs is None:
        return True
    from nikki.ui import ui_hub_shell

    if page != "settings" and ui_hub_shell.open_page(win, page):
        return True
    for i in range(tabs.count()):
        if "Settings" in tabs.tabText(i):
            tabs.setCurrentIndex(i)
            break
    chk = getattr(win, "_perm_chks", {}).get(focus)
    if chk is not None:
        chk.setFocus()
        parent = chk.parent()
        while parent is not None and not hasattr(parent, "ensureWidgetVisible"):
            parent = parent.parent()
        if parent is not None:
            parent.ensureWidgetVisible(chk)
    return True


_opener: Optional[_HubOpener] = None
_opener_lock = threading.Lock()


def request_open_hub(page: str = "tasks", focus: str = "") -> bool:
    global _opener
    app = QApplication.instance()
    if app is None:
        return False
    with _opener_lock:
        if _opener is None:
            _opener = _HubOpener()
            _opener.moveToThread(app.thread())
    _opener.request.emit(page, focus)
    return True
