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

from nikki.agent import docker_services, policy_file
from nikki.agent import search as web_search

VERDICT_BADGE = {"verified": "✅ checked", "uncertain": "❔ not confirmed", "failed": "❌ failed", None: ""}
STEP_MARK = {"verified": "✓", "uncertain": "?", "failed": "✗", None: "•"}
STATUS_TEXT = {
    None: "No task yet",
    "created": "Starting",
    "planning": "Planning",
    "running": "Working",
    "waiting_approval": "Waiting for your OK",
    "paused": "Paused",
    "verifying": "Checking the result",
    "completed": "Done",
    "failed": "Stopped",
    "cancelled": "Cancelled",
}
_ACTIVE = ("created", "planning", "running", "waiting_approval", "paused", "verifying")


def _write_env(key: str, value: str) -> None:
    from nikki.core import settings

    settings.save(key, value)


def _node_check() -> tuple[bool, str]:
    from nikki.agent import user_browser

    return user_browser.node_ok()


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


def link_line(index: int, link: dict) -> str:
    import urllib.parse

    host = (urllib.parse.urlsplit(str(link.get("url") or "")).hostname or "").removeprefix("www.")
    mark = "✓" if link.get("tried") else "○"
    title = str(link.get("title") or "").strip() or host
    return f"{mark} {index}. {title}  —  {host}" if title != host else f"{mark} {index}. {host}"


def _spawn(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="nikki-docker", daemon=True).start()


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
    _docker_done = Signal(object)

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
        node_check: Optional[Callable[[], tuple[bool, str]]] = None,
        docker: Any = None,
        spawn: Optional[Callable[[Callable[[], None]], None]] = None,
        state_getter: Optional[Callable[[], Any]] = None,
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
        self._node_check = node_check or _node_check
        self._docker = docker or docker_services
        self._spawn = spawn or _spawn
        self._docker_busy = False
        self._state_getter = state_getter or (lambda: None)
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
        self._docker_done.connect(self._show_docker)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(2000)
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        now = QGroupBox("🧭 Now")
        now_layout = QVBoxLayout(now)
        ask_row = QHBoxLayout()
        self.task_edit = QLineEdit()
        self.task_edit.setPlaceholderText("Ask me to research or do something on the web, e.g. 'compare the Pixel 10 and iPhone 17'")
        self.task_edit.returnPressed.connect(self.start_typed_task)
        self.kind_combo = QComboBox()
        self.kind_combo.addItem("I'll decide", "")
        self.kind_combo.addItem("Research and report", "research")
        self.kind_combo.addItem("Do it in the browser", "interactive")
        self.kind_combo.setToolTip("Research only reads pages. 'Do it' can click and type, and asks before anything important.")
        self.start_task_btn = QPushButton("▶ Start")
        self.start_task_btn.clicked.connect(self.start_typed_task)
        self.queue_task_btn = QPushButton("➕ Do next")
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
        self.status_label.setStyleSheet("padding: 2px 10px; border-radius: 10px; background: #1e293b;")
        head.addWidget(self.goal_label, 1)
        head.addWidget(self.status_label, 0, Qt.AlignTop)
        now_layout.addLayout(head)
        self.reason_label = QLabel("")
        self.reason_label.setWordWrap(True)
        self.reason_label.setStyleSheet("color: #94a3b8;")
        now_layout.addWidget(self.reason_label)
        self.steps_list = QListWidget()
        self.steps_list.setMinimumHeight(120)
        now_layout.addWidget(self.steps_list)
        preview_header = QHBoxLayout()
        self.preview_toggle_btn = QPushButton("▸ Live preview")
        self.preview_toggle_btn.setCheckable(True)
        self.preview_toggle_btn.setChecked(False)
        self.preview_toggle_btn.clicked.connect(self.toggle_preview)
        self.preview_meta_label = QLabel("No frame yet")
        self.preview_meta_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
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
        self.steer_edit.setPlaceholderText("Tell the task what to do next, e.g. 'click the reviews tab' or 'focus on pricing'")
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

        links_box = QGroupBox("🔗 Links from the last search")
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

        hist = QGroupBox("🗂 History")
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
        self.undo_file_btn = QPushButton("↩ Undo last file change")
        self.undo_file_btn.clicked.connect(self._undo_last_file)
        self.undo_label = QLabel("")
        self.undo_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        undo_row.addWidget(self.undo_file_btn)
        undo_row.addWidget(self.undo_label, 1)
        hist_layout.addLayout(undo_row)
        root.addWidget(hist)

        log_box = QGroupBox("📜 Activity log")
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
        root.addWidget(log_box)

        pol = QGroupBox("🛡 What the agent may do")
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
        for chk in (self.fill_chk, self.click_chk, self.download_chk, self.desktop_chk):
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
        root.addWidget(pol)

        srch = QGroupBox("🔎 Web search")
        srch_layout = QVBoxLayout(srch)
        srch_note = QLabel(
            "Where research tasks look things up. A search API never shows a 'are you a person?' page; "
            "pages from the results still open in my browser."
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
        where_row = QHBoxLayout()
        where_row.addWidget(QLabel("Where my browser runs:"))
        self.where_combo = QComboBox()
        self.where_combo.addItem("On this PC (you can watch and take over)", "local")
        self.where_combo.addItem("Isolated in Docker (headless, fresh each time)", "docker")
        self.where_combo.setToolTip("Docker needs the container from infrastructure/docker running.")
        where_row.addWidget(self.where_combo, 1)
        srch_layout.addLayout(where_row)
        self.own_browser_chk = QCheckBox("Let tasks that say 'my browser' use the tab I share in Chrome or Edge")
        self.own_browser_chk.setToolTip(
            "Needs Node.js 20+ and the Playwright extension (github.com/microsoft/playwright, packages/extension). "
            "Every click, typed text and Enter asks you first."
        )
        srch_layout.addWidget(self.own_browser_chk)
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
        root.addWidget(srch)

        dock = QGroupBox("🐳 Docker services")
        dock_layout = QVBoxLayout(dock)
        dock_note = QLabel(
            "Optional helpers that run in Docker on this PC only: an isolated browser for tasks, and SearXNG "
            "search that needs no key. I stay on Windows. Nothing starts unless you press Start."
        )
        dock_note.setWordWrap(True)
        dock_note.setStyleSheet("color: #94a3b8; font-size: 12px;")
        dock_layout.addWidget(dock_note)
        self.docker_state_label = QLabel("Press Check to see what's running.")
        self.docker_state_label.setWordWrap(True)
        self.docker_check_btn = QPushButton("Check")
        self.docker_check_btn.clicked.connect(self.check_docker)
        state_row = QHBoxLayout()
        state_row.addWidget(self.docker_state_label, 1)
        state_row.addWidget(self.docker_check_btn)
        dock_layout.addLayout(state_row)
        self.service_labels: dict[str, QLabel] = {}
        self.service_buttons: dict[str, QPushButton] = {}
        for name, label in self._docker.SERVICES.items():
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            state = QLabel("–")
            state.setStyleSheet("color: #94a3b8;")
            row.addWidget(state, 1)
            btn = QPushButton("Start")
            btn.setEnabled(False)
            btn.clicked.connect(lambda _=False, n=name: self.toggle_service(n))
            row.addWidget(btn)
            dock_layout.addLayout(row)
            self.service_labels[name] = state
            self.service_buttons[name] = btn
        self.use_local_search_btn = QPushButton("Search with my local SearXNG")
        self.use_local_search_btn.setToolTip(f"Sets Web search to SearXNG at {self._docker.SEARXNG_URL}.")
        self.use_local_search_btn.clicked.connect(self.use_local_searxng)
        dock_layout.addWidget(self.use_local_search_btn, 0, Qt.AlignLeft)
        root.addWidget(dock)

        lim = QGroupBox("⏱ Limits")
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
        root.addWidget(lim)
        root.addStretch()
        self.load_policy()
        self.load_search()
        self.load_limits()

    def _docker_job(self, fn: Callable[[], tuple[Optional[dict], str]]) -> None:
        if self._docker_busy:
            return
        self._docker_busy = True
        self.docker_check_btn.setEnabled(False)
        for btn in self.service_buttons.values():
            btn.setEnabled(False)

        def work() -> None:
            try:
                result = fn()
            except Exception as exc:
                result = (None, f"Docker didn't answer ({type(exc).__name__}).")
            self._docker_done.emit(result)

        self._spawn(work)

    def check_docker(self) -> None:
        def job() -> tuple[Optional[dict], str]:
            ok, text = self._docker.docker_state()
            return (self._docker.status() if ok else None), text

        self.docker_state_label.setText("Checking…")
        self._docker_job(job)

    def toggle_service(self, name: str) -> None:
        running = self.service_labels[name].text() == "running"
        action = self._docker.stop if running else self._docker.start

        def job() -> tuple[Optional[dict], str]:
            _ok, text = action(name)
            return self._docker.status(), text

        self.docker_state_label.setText(("Stopping " if running else "Starting ") + self._docker.SERVICES[name] + "…")
        self._docker_job(job)

    @Slot(object)
    def _show_docker(self, result: Any) -> None:
        states, text = result
        self._docker_busy = False
        self.docker_check_btn.setEnabled(True)
        self.docker_state_label.setText(text)
        for name, label in self.service_labels.items():
            state = (states or {}).get(name)
            label.setText(state or "–")
            label.setStyleSheet("color: #4ade80;" if state == "running" else "color: #94a3b8;")
            btn = self.service_buttons[name]
            btn.setText("Stop" if state == "running" else "Start")
            btn.setEnabled(states is not None)

    def use_local_searxng(self) -> None:
        self.search_combo.setCurrentIndex(max(0, self.search_combo.findData("searxng")))
        self.searxng_edit.setText(self._docker.SEARXNG_URL)
        self.save_search()
        if self.service_labels.get("nikki-search") and self.service_labels["nikki-search"].text() != "running":
            self.search_note.setText(f"{self.search_note.text()} Start Search (SearXNG) under Docker services.".strip())

    def _state(self) -> Any:
        return getattr(self._control, "_wired_state", None) or self._state_getter()

    def start_typed_task(self) -> None:
        goal = self.task_edit.text().strip()
        if not goal:
            self.action_label.setText("Type what you'd like me to do first.")
            return
        kind = self.kind_combo.currentData() or None
        if self._do(lambda: self._control.start(self._state(), goal, kind)):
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
        self.preview_toggle_btn.setText("▾ Live preview" if expanded else "▸ Live preview")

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
                if hasattr(runner, "_steer"):
                    runner._steer.append(text[:200])
                notes = getattr(runner, "steer_notes", None)
                if isinstance(notes, list):
                    notes.append(text[:200])
                else:
                    try:
                        runner.steer_notes = [text[:200]]
                    except Exception:
                        pass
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
                except Exception:
                    pass
        self._bus_callbacks = []
        self._listening_bus = None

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
        self.steps_list.clear()
        for step in (view or {}).get("steps", []):
            mark = STEP_MARK.get(step.get("verdict"), "•")
            if str(step.get("summary", "")).startswith(("Not allowed", "You said no")):
                mark = "⛔"
            QListWidgetItem(f"{mark} {step['index']}. {step['summary']}", self.steps_list)
        for fstep in self._feed_steps:
            mark = STEP_MARK.get(fstep.get("verdict"), "▶" if fstep.get("active") else "•")
            src = fstep.get("source") or "feed"
            QListWidgetItem(f"{mark} [{src}] {fstep['index']}. {fstep['summary']}", self.steps_list)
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
        else:
            self.history_detail.setText("")

    def load_policy(self) -> None:
        pol = policy_file.load(self._policy_path)
        self.fill_chk.setChecked(pol.fill_needs_approval)
        self.click_chk.setChecked(pol.click_needs_approval)
        self.download_chk.setChecked(pol.download == "auto")
        self.desktop_chk.setChecked(pol.desktop_needs_approval)
        self.domains_edit.setText(", ".join(sorted(pol.blocked_domains)))
        self.folders_edit.setText(", ".join(pol.allowed_folders))
        self.apps_edit.setText(", ".join(pol.launch_apps))

    def save_policy(self) -> None:
        raw = {
            "fill_needs_approval": self.fill_chk.isChecked(),
            "click_needs_approval": self.click_chk.isChecked(),
            "download": "auto" if self.download_chk.isChecked() else "approval",
            "desktop_needs_approval": self.desktop_chk.isChecked(),
            "blocked_domains": [d for d in self.domains_edit.text().replace(";", ",").split(",") if d.strip()],
            "allowed_folders": [f.strip() for f in self.folders_edit.text().replace(";", ",").split(",") if f.strip()],
            "launch_apps": [a.strip() for a in self.apps_edit.text().replace(";", ",").split(",") if a.strip()],
        }
        pol = policy_file.parse(raw)
        policy_file.save(pol, self._policy_path)
        self.load_policy()
        self.policy_note.setText(f"Saved at {time.strftime('%H:%M')}.")

    def load_search(self) -> None:
        from nikki.agent.browser_session import browser_where

        self.where_combo.setCurrentIndex(max(0, self.where_combo.findData(browser_where())))
        from nikki.agent import user_browser

        self.own_browser_chk.setChecked(user_browser.enabled())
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
        from nikki.agent.browser_session import browser_where

        where = str(self.where_combo.currentData() or "local")
        if where != browser_where():
            self._env_writer("NIKKI_AGENT_BROWSER", where)
            restart = getattr(self._control, "restart_browser_helper", None)
            if not (restart is not None and restart()):
                notes.append("The new browser place is used from the next task.")
            if where == "docker":
                notes.append("Start the container first: see infrastructure/docker/README.md.")
        from nikki.agent import user_browser

        own = self.own_browser_chk.isChecked()
        if own != user_browser.enabled():
            self._env_writer("NIKKI_USER_BROWSER", "extension" if own else "off")
            notes.append("Your own browser is used from the next task." if own else "Tasks no longer use your own browser.")
            if own:
                ok, why = self._node_check()
                if not ok:
                    notes.append(why)
        self.load_search()
        self.search_note.setText(" ".join([f"Saved at {time.strftime('%H:%M')}.", *notes]))

    def _undo_last_file(self) -> None:
        from nikki.agent import files

        _ok, msg = files.undo_last()
        self.undo_label.setText(msg)
        self.refresh()

    def _open_downloads(self) -> None:
        from nikki.agent.browser_session import downloads_dir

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
