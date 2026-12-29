from __future__ import annotations

import logging
import os
import threading

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nikki.core import permissions, windows_privacy
from nikki.ui import ui_logo
from nikki.ui.ui_material import M, IconBadge, glyph_icon
from nikki.ui.ui_polish import strip_emoji
from nikki.ui.ui_rows import LinkRow, StatusCard, group, section

HOME_INDEX = 5
TASKS_INDEX = 6
ACTIVITIES_INDEX = 7
CHARACTER_INDEX = 8
TODAY_INDEX = 9
INTERVIEW_INDEX = 10
GOLD_INDEX = 11
HISTORY_INDEX = 12
SETTINGS_INDEX = 3

OK = "ok"
WARN = "warn"
OFF = "off"

PAGES = (
    (HOME_INDEX, "home", "purple", "Home", "Start here, see what needs attention, and reach Nikki's main features."),
    (0, "chat", "blue", "Talk to Nikki", "Talk or type naturally. Your conversation stays together here."),
    (HISTORY_INDEX, "history", "teal", "History", "Everything you and Nikki said, searchable."),
    (TODAY_INDEX, "calendar", "purple", "Today", "Your meetings, plan, to-dos and notes, and how the week went."),
    (INTERVIEW_INDEX, "talk", "blue", "Interview", "Practice interviews out loud. Nikki asks, listens and scores."),
    (GOLD_INDEX, "star", "gold", "Gold", "Today's gold rates, a buy score and what jewellery will cost."),
    (ACTIVITIES_INDEX, "games", "orange", "Activities", "Games and help inside other apps."),
    (CHARACTER_INDEX, "moves", "teal", "Desktop Nikki", "Choose how Nikki looks and behaves on your desktop."),
    (TASKS_INDEX, "tasks", "orange", "Voice & desktop controls",
     "Tell Nikki what to do by voice or text, then follow or take over at any time."),
    (1, "devices", "green", "Devices", "Pick your microphone, speaker and camera, and test them."),
    (2, "brain", "pink", "AI setup", "Connect the AI Nikki uses for open-ended conversation."),
    (SETTINGS_INDEX, "settings", "grey", "Settings", "Your details, privacy choices, and preferences."),
    (4, "help", "teal", "Help & examples", "See what Nikki can do and try ready-made requests."),
)

NAV_SECTIONS = {TODAY_INDEX: "Your day", ACTIVITIES_INDEX: "More with Nikki", 1: "Setup & privacy"}

PAGE_NAMES = {
    "chat": 0, "devices": 1, "brain": 2, "settings": SETTINGS_INDEX, "help": 4, "home": HOME_INDEX,
    "tasks": TASKS_INDEX, "activities": ACTIVITIES_INDEX, "character": CHARACTER_INDEX, "today": TODAY_INDEX,
    "interview": INTERVIEW_INDEX, "gold": GOLD_INDEX, "history": HISTORY_INDEX,
}

MENU_PAGES = (
    (ACTIVITIES_INDEX, "Activities", (("Activities", "Activities"),)),
    (CHARACTER_INDEX, "Character", (("Moves", "Moves"), ("Appearance", "Appearance"))),
)

_CHIPS = {OK: "Ready", WARN: "Needs a click", OFF: "Off"}


def mic_state() -> tuple[str, str, str]:
    if not permissions.is_granted("mic_access"):
        return WARN, "Turned off in Nikki's permissions.", "turn_on"
    if windows_privacy.is_blocked(windows_privacy.MICROPHONE):
        return WARN, "Windows is blocking it.", "windows"
    try:
        from nikki.interaction import stt

        found = stt.list_microphones()
    except Exception:
        found = []
    if not found:
        return WARN, "No microphone found. Plug one in.", "devices"
    return OK, "Click Nikki or press the hotkey to talk.", "test"


def camera_state() -> tuple[str, str, str]:
    if not permissions.is_granted("camera_access"):
        return OFF, "Optional, for gestures and noticing you.", "turn_on"
    if windows_privacy.is_blocked(windows_privacy.CAMERA):
        return WARN, "Windows is blocking it.", "windows"
    return OK, "On. Video stays on this PC.", "devices"


def speaker_state() -> tuple[str, str, str]:
    name = os.getenv("NIKKI_SPEAKER", "").strip() or "your Windows default speaker"
    return OK, f"Plays on {name}.", "test"


def brain_card(state: str, line: str) -> tuple[str, str, str]:
    from nikki.ui import ui_onboarding

    if state == ui_onboarding.BRAIN_READY:
        return OK, "Connected. Nikki can chat about anything.", "brain"
    if state == ui_onboarding.BRAIN_LOADING:
        return WARN, "Starting up. Basic mode until it's ready.", "brain"
    return WARN, "Basic mode: commands work, free chat doesn't.", "brain"


_ACTION_LABELS = {
    ("mic", "turn_on"): "Turn on",
    ("mic", "windows"): "Open Windows settings",
    ("mic", "devices"): "Open Devices",
    ("mic", "test"): "Test",
    ("speaker", "test"): "Play test voice",
    ("brain", "brain"): "Set up brain",
    ("camera", "turn_on"): "Turn on",
    ("camera", "windows"): "Open Windows settings",
    ("camera", "devices"): "Preview",
}


class _Signals(QObject):
    brain_checked = Signal(str, str)


class LazyPage(QWidget):
    """Holds a Hub page's place in the stack and builds the page the first
    time it is opened, so the Hub only builds and themes what is used."""

    def __init__(self, build, tighten: bool = False) -> None:
        super().__init__()
        self._build = build
        self._tighten = tighten
        self.page: QWidget | None = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)

    def ensure(self) -> QWidget:
        if self.page is None:
            from nikki.ui import ui_polish

            try:
                page = self._build()
            except Exception as exc:
                logging.getLogger(__name__).exception("Hub page failed to build")
                page = self._error_page(exc)
            page = page if page is not None else self._error_page(RuntimeError("This page returned no content."))
            ui_polish.fix_texts(page)
            if self._tighten:
                _tighten(page)
            self.page = page
            self.layout().addWidget(page)
            page.show()
        return self.page

    def _error_page(self, error: Exception) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(10)
        title = QLabel("This page couldn't open")
        title.setObjectName("sectionTitle")
        detail = QLabel("Nikki is still running. Try opening this page again.")
        detail.setWordWrap(True)
        detail.setToolTip(f"{type(error).__name__}: {error}")
        retry = QPushButton("Try again")
        retry.setProperty("variant", "primary")
        retry.setAccessibleName("Try opening this page again")
        retry.clicked.connect(self._retry)
        layout.addWidget(title)
        layout.addWidget(detail)
        layout.addWidget(retry, 0, Qt.AlignLeft)
        layout.addStretch()
        return page

    def _retry(self) -> None:
        old_page = self.page
        self.page = None
        if old_page is not None:
            self.layout().removeWidget(old_page)
            old_page.deleteLater()
        self.ensure()


def page(win, index: int) -> QWidget | None:
    widget = win.tabs.widget(index)
    return widget.ensure() if isinstance(widget, LazyPage) else widget


def built(win, index: int) -> QWidget | None:
    widget = win.tabs.widget(index)
    return widget.page if isinstance(widget, LazyPage) else widget


def _build_home(win) -> QWidget:
    from nikki.core import config

    page = QWidget()
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 10, 16)
    layout.setSpacing(12)

    hero = QFrame()
    hero.setObjectName("heroCard")
    hl = QHBoxLayout(hero)
    hl.setContentsMargins(32, 28, 32, 28)
    hl.setSpacing(24)
    text_col = QVBoxLayout()
    text_col.setSpacing(6)
    hi = QLabel(f"Hi {config.OWNER_NAME}")
    hi.setObjectName("heroTitle")
    text_col.addWidget(hi)
    sub = QLabel("Click Nikki on your desktop or press Talk. "
                 "Anything marked “Needs a click” below is one button away from working.")
    sub.setObjectName("heroSub")
    sub.setWordWrap(True)
    text_col.addWidget(sub)
    hl.addLayout(text_col, 1)
    btn_col = QVBoxLayout()
    btn_col.setSpacing(10)
    talk = QPushButton("Talk to Nikki")
    talk.setIcon(glyph_icon("mic", M["on_primary"], 18))
    talk.setProperty("variant", "primary")
    talk.setCursor(Qt.PointingHandCursor)
    talk.clicked.connect(win._trigger_voice_talk)
    btn_col.addWidget(talk)
    type_btn = QPushButton("Type a message")
    type_btn.setIcon(glyph_icon("keyboard", M["on_pc"], 18))
    type_btn.setProperty("variant", "hero")
    type_btn.setCursor(Qt.PointingHandCursor)
    type_btn.clicked.connect(lambda: win.tabs.setCurrentIndex(0))
    btn_col.addWidget(type_btn)
    hl.addLayout(btn_col)
    quick_row = QHBoxLayout()
    quick_row.setSpacing(8)
    win._home_message_input = QLineEdit()
    win._home_message_input.setPlaceholderText("Ask Nikki anything or tell her what to do")
    win._home_message_input.setAccessibleName("Message Nikki")
    win._home_message_input.setClearButtonEnabled(True)
    quick_send = QPushButton("Send")
    quick_send.setProperty("variant", "hero")
    quick_send.setAccessibleName("Send message to Nikki")
    quick_send.clicked.connect(lambda: _send_home_message(win))
    win._home_message_input.returnPressed.connect(quick_send.click)
    quick_row.addWidget(win._home_message_input, 1)
    quick_row.addWidget(quick_send)
    text_col.addSpacing(8)
    text_col.addLayout(quick_row)
    layout.addWidget(hero)

    layout.addSpacing(12)
    layout.addWidget(section("Is everything working?"))
    win._home_cards = {
        "mic": StatusCard("mic", "green", "Microphone"),
        "speaker": StatusCard("speaker", "teal", "Speaker"),
        "brain": StatusCard("brain", "pink", "AI brain"),
        "camera": StatusCard("camera", "orange", "Camera"),
    }
    for key, card in win._home_cards.items():
        card.button.clicked.connect(lambda _=False, k=key: _run_action(win, k))
    layout.addLayout(group(list(win._home_cards.values())))

    layout.addSpacing(12)
    layout.addWidget(section("More"))
    links = []
    for icon, tone, title, sub_text, slot in (
        ("restart", "purple", "Run the setup again", "Mic, speaker, camera and access, step by step",
         win.run_onboarding),
        ("star", "orange", "New in Nikki", "Several steps at once, windows and tabs, plans, learning: try each in one click",
         lambda: win.tabs.setCurrentIndex(4)),
        ("help", "teal", "What can Nikki do?", "Things to say and how to talk to her",
         lambda: win.tabs.setCurrentIndex(4)),
        ("shield", "blue", "What Nikki can access", "Turn each permission on or off",
         lambda: win.tabs.setCurrentIndex(3)),
    ):
        row = LinkRow(icon, tone, title, sub_text)
        row.clicked.connect(slot)
        links.append(row)
    layout.addLayout(group(links))
    layout.addStretch()
    scroll.setWidget(body)
    outer.addWidget(scroll)
    return page


def _send_home_message(win) -> None:
    field = getattr(win, "_home_message_input", None)
    text = field.text().strip() if field is not None else ""
    if not text:
        if field is not None:
            field.setFocus(Qt.OtherFocusReason)
        return
    field.clear()
    win.tabs.setCurrentIndex(0)
    win._send_user_message(text)


def _run_action(win, key: str) -> None:
    action = win._home_cards[key].action
    if action == "turn_on":
        perm_key = "mic_access" if key == "mic" else "camera_access"
        try:
            permissions.set_permission(perm_key, True)
        except OSError as exc:
            QMessageBox.warning(
                win,
                "Couldn't save permission",
                f"Nikki could not save that permission change ({type(exc).__name__}). Please try again.",
            )
            return
        refresh_home(win)
    elif action == "windows":
        windows_privacy.open_settings(windows_privacy.MICROPHONE if key == "mic" else windows_privacy.CAMERA)
    elif action == "devices" or (key == "mic" and action == "test"):
        win.tabs.setCurrentIndex(1)
    elif action == "test":
        win._on_test_voice()
    elif action == "brain":
        win.tabs.setCurrentIndex(2)


def _show(win, key: str, state: tuple[str, str, str]) -> None:
    level, text, action = state
    card = win._home_cards[key]
    card.action = action
    card.show_state(level, text, _ACTION_LABELS.get((key, action), "Open"), _CHIPS.get(level, ""))


def refresh_home(win) -> None:
    if not hasattr(win, "_home_cards"):
        return
    _show(win, "mic", mic_state())
    _show(win, "speaker", speaker_state())
    _show(win, "camera", camera_state())
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return

    def run() -> None:
        from nikki.ui import ui_onboarding

        try:
            state, line = ui_onboarding.brain_state()
        except Exception:
            state, line = ui_onboarding.BRAIN_NONE, ""
        win._shell_signals.brain_checked.emit(state, line)

    threading.Thread(target=run, name="hub-home-brain", daemon=True).start()


class _NavItem(QPushButton):
    def __init__(self, icon: str, tone: str, label: str, description: str = "") -> None:
        super().__init__()
        self.setProperty("nav", "true")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(36)
        self.setAccessibleName(label)
        self.setAccessibleDescription(description)
        self.setToolTip(description)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 2, 14, 2)
        row.setSpacing(12)
        row.addWidget(IconBadge(icon, tone, 28))
        self.label = QLabel(label)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.label, 1)
        self.toggled.connect(self._mark)
        self._mark(False)

    def _mark(self, on: bool) -> None:
        self.label.setStyleSheet(f"font-size: 15px; font-weight: {700 if on else 500}; "
                                 f"color: {M['on_sc'] if on else M['onv']};")


def _ghost(button: QPushButton, icon: str) -> QPushButton:
    button.setText(strip_emoji(button.text()))
    button.setStyleSheet("")
    button.setProperty("ghost", "true")
    button.setIcon(glyph_icon(icon, M["onv"], 18))
    button.setCursor(Qt.PointingHandCursor)
    return button


def _tasks_available() -> bool:
    try:
        from nikki.ui.ui_agent_tasks import AgentTasksPage
    except Exception:
        logging.getLogger(__name__).exception("Tasks page unavailable")
        return False
    return AgentTasksPage is not None


def _build_tasks(win) -> QWidget:
    from nikki.ui.ui_agent_tasks import AgentTasksPage

    tasks = AgentTasksPage(
        state_getter=lambda: getattr(getattr(win, "_worker", None), "state", None),
        command_submit=win._execute_guide_prompt,
    )
    scrolled = getattr(win, "_scrolled", None)
    return scrolled(tasks) if scrolled is not None else tasks


def _bubble(win):
    find = getattr(win, "_find_bubble", None)
    return find() if find is not None else getattr(win, "_bubble", None)


def _add_menu_pages(win) -> None:
    from nikki.ui import ui_hub_menu

    for _index, label, sections in MENU_PAGES:
        win.tabs.addTab(LazyPage(lambda s=sections: ui_hub_menu.build_page(_bubble(win), s)), label)
    page = win.tabs.widget(SETTINGS_INDEX)
    target = page.widget() if isinstance(page, QScrollArea) else page
    layout = target.layout() if target is not None else None
    if layout is None:
        return
    box = QVBoxLayout()
    box.setSpacing(6)
    if ui_hub_menu.add_sections(box, _bubble(win), (("Settings", "More settings"),)):
        layout.insertLayout(max(layout.count() - 1, 0), box)


def _add_window_pages(win) -> None:
    from nikki.ui.ui_hub_pages import GoldPage, HistoryPage, TodayPage
    from nikki.ui.ui_interview_dashboard import InterviewPage

    def state():
        worker = getattr(win, "_worker", None)
        return getattr(worker, "state", None) if worker is not None else None

    def interview() -> QWidget:
        bubble = _bubble(win)
        if bubble is not None and callable(getattr(bubble, "_ensure_interview_dashboard", None)):
            made = bubble._ensure_interview_dashboard()
            if isinstance(made, InterviewPage):
                return made
        made = getattr(bubble, "_interview_dashboard", None) if bubble is not None else None
        if isinstance(made, InterviewPage):
            return made
        made = InterviewPage()
        worker = getattr(win, "_worker", None)
        if worker is not None and callable(getattr(worker, "submit_command", None)):
            made.set_command_callback(worker.submit_command)
        return made

    win.tabs.addTab(LazyPage(lambda: TodayPage(state())), "Today")
    win.tabs.addTab(LazyPage(interview), "Interview")
    win.tabs.addTab(LazyPage(GoldPage), "Gold")
    win.tabs.addTab(LazyPage(lambda: HistoryPage(state())), "History")


def open_page(win, name: str) -> bool:
    index = PAGE_NAMES.get(name)
    if index is None or index >= win.tabs.count():
        return False
    win.tabs.setCurrentIndex(index)
    return True


def apply_shell(win) -> None:
    win._shell_signals = _Signals()
    win._shell_signals.brain_checked.connect(lambda s, line: _show(win, "brain", brain_card(s, line)))

    for i in range(win.tabs.count()):
        if not isinstance(win.tabs.widget(i), LazyPage):
            _tighten(win.tabs.widget(i))
    win.tabs.addTab(_build_home(win), "Home")
    has_tasks = _tasks_available()
    win.tabs.addTab(LazyPage(lambda: _build_tasks(win)) if has_tasks else QWidget(), "Tasks")
    _add_menu_pages(win)
    _add_window_pages(win)
    win.tabs.tabBar().hide()
    win.tabs.setDocumentMode(True)

    root = QWidget()
    root.setObjectName("hubRoot")
    row = QHBoxLayout(root)
    row.setContentsMargins(12, 12, 0, 12)
    row.setSpacing(0)

    sidebar = QFrame()
    sidebar.setObjectName("sidebar")
    sidebar.setFixedWidth(232)
    side = QVBoxLayout(sidebar)
    side.setContentsMargins(12, 22, 12, 14)
    side.setSpacing(4)
    brand_row = QHBoxLayout()
    brand_row.setContentsMargins(10, 0, 0, 0)
    brand_row.setSpacing(10)
    brand_row.addWidget(ui_logo.LogoBadge(32))
    brand = QLabel("Nikki")
    brand.setObjectName("brand")
    brand_row.addWidget(brand, 1)
    side.addLayout(brand_row)
    status_row = QHBoxLayout()
    status_row.setContentsMargins(10, 8, 0, 0)
    status_row.setSpacing(6)
    for pill in (win._status_badge, win._header_brain_pill):
        pill.setProperty("pill", True)
        status_row.addWidget(pill)
    status_row.addStretch()
    side.addLayout(status_row)
    side.addSpacing(10)

    nav_panel = QFrame()
    nav_panel.setObjectName("navPanel")
    nav = QVBoxLayout(nav_panel)
    nav.setContentsMargins(0, 0, 0, 0)
    nav.setSpacing(2)
    win._nav_group = QButtonGroup(sidebar)
    win._nav_group.setExclusive(True)
    win._nav_buttons = {}
    for index, icon, tone, label, desc in PAGES:
        if index >= win.tabs.count() or (index == TASKS_INDEX and not has_tasks):
            continue
        if index in NAV_SECTIONS:
            heading = QLabel(NAV_SECTIONS[index])
            heading.setObjectName("navSection")
            nav.addWidget(heading)
        b = _NavItem(icon, tone, label, desc)
        b.clicked.connect(lambda _=False, i=index: win.tabs.setCurrentIndex(i))
        win._nav_group.addButton(b)
        win._nav_buttons[index] = b
        nav.addWidget(b)
    nav.addStretch()
    nav_scroll = QScrollArea()
    nav_scroll.setWidgetResizable(True)
    nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    nav_scroll.setFrameShape(QFrame.NoFrame)
    nav_scroll.setWidget(nav_panel)
    side.addWidget(nav_scroll, 1)
    side.addSpacing(8)
    for b, icon in ((win._doctor_btn, "repair"), (win._avatar_toggle_btn, "eye"), (win._quit_btn, "power")):
        side.addWidget(_ghost(b, icon))
    row.addWidget(sidebar)

    main = QWidget()
    main_col = QVBoxLayout(main)
    main_col.setContentsMargins(32, 18, 22, 4)
    main_col.setSpacing(18)
    header = QHBoxLayout()
    titles = QVBoxLayout()
    titles.setSpacing(4)
    win._page_title = QLabel()
    win._page_title.setObjectName("pageTitle")
    win._page_subtitle = QLabel()
    win._page_subtitle.setObjectName("pageSubtitle")
    win._page_subtitle.setWordWrap(True)
    titles.addWidget(win._page_title)
    titles.addWidget(win._page_subtitle)
    header.addLayout(titles, 1)
    win._talk_btn.setStyleSheet("")
    win._talk_btn.setText(strip_emoji(win._talk_btn.text()))
    win._talk_btn.setIcon(glyph_icon("mic", M["on_primary"], 18))
    win._talk_btn.setProperty("variant", "primary")
    win._talk_btn.setCursor(Qt.PointingHandCursor)
    header.addWidget(win._talk_btn, 0, Qt.AlignVCenter)
    main_col.addLayout(header)
    main_col.addWidget(win.tabs, 1)
    row.addWidget(main, 1)

    win.setCentralWidget(root)
    win.tabs.currentChanged.connect(lambda i: _on_page(win, i))
    win.tabs.setCurrentIndex(HOME_INDEX)
    _on_page(win, HOME_INDEX)
    win.setMinimumSize(1040, 720)
    if win.width() < 1240:
        win.resize(1240, max(win.height(), 840))


def _tighten(page: QWidget) -> None:
    target = page.widget() if isinstance(page, QScrollArea) else page
    if target is not None and target.layout() is not None:
        target.layout().setContentsMargins(0, 0, 10, 12)
    for scroll in page.findChildren(QScrollArea):
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = scroll.widget()
        if inner is not None and inner.layout() is not None:
            inner.layout().setContentsMargins(0, 0, 10, 12)


def _fade_in(widget: QWidget | None) -> None:
    if widget is None or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    fade = QPropertyAnimation(effect, b"opacity", widget)
    fade.setDuration(140)
    fade.setStartValue(0.0)
    fade.setEndValue(1.0)
    fade.setEasingCurve(QEasingCurve.OutCubic)
    fade.finished.connect(lambda: widget.setGraphicsEffect(None))
    fade.start(QPropertyAnimation.DeleteWhenStopped)


def _on_page(win, index: int) -> None:
    page(win, index)
    _fade_in(win.tabs.widget(index))
    for i, _icon, _tone, label, desc in PAGES:
        if i == index:
            win._page_title.setText(label)
            win._page_subtitle.setText(desc)
    button = win._nav_buttons.get(index)
    if button is not None:
        button.setChecked(True)
    win._talk_btn.setVisible(index != HOME_INDEX)
    if index == HOME_INDEX:
        refresh_home(win)
