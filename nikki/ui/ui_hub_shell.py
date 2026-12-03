from __future__ import annotations

import logging
import os
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nikki.core import permissions, windows_privacy
from nikki.ui.ui_material import IconBadge, glyph

HOME_INDEX = 5
TASKS_INDEX = 6

OK = "ok"
WARN = "warn"
OFF = "off"

PAGES = (
    (HOME_INDEX, "home", "purple", "Home", "See at a glance that everything works, and fix what doesn't."),
    (0, "chat", "blue", "Chat", "Talk or type to Nikki. Her replies show here."),
    (1, "devices", "green", "Devices", "Pick your microphone, speaker and camera, and test them."),
    (2, "brain", "pink", "AI Brain", "Choose how Nikki thinks. Without a brain she still runs her commands."),
    (3, "settings", "grey", "Settings", "Your name, what Nikki may access, and preferences."),
    (4, "help", "teal", "Help", "What Nikki can do and how to talk to her."),
    (TASKS_INDEX, "tasks", "orange", "Tasks",
     "Web tasks Nikki does in her own browser: what she's doing, what she did, and what she may do."),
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


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _set_pos(widget: QWidget, i: int, n: int) -> None:
    widget.setProperty("group", "only" if n == 1 else "first" if i == 0 else "last" if i == n - 1 else "mid")
    _repolish(widget)


def _texts(title: str, sub: str = "") -> tuple[QVBoxLayout, QLabel, QLabel]:
    col = QVBoxLayout()
    col.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("rowTitle")
    s = QLabel(sub)
    s.setObjectName("rowSub")
    s.setWordWrap(True)
    for label in (t, s):
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
    col.addWidget(t)
    col.addWidget(s)
    return col, t, s


class _StatusCard(QFrame):
    def __init__(self, icon: str, tone: str, title: str) -> None:
        super().__init__()
        self.setObjectName("row")
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 16, 20, 16)
        row.setSpacing(16)
        row.addWidget(IconBadge(icon, tone))
        col, _t, self.status = _texts(title, "Checking…")
        row.addLayout(col, 1)
        self.chip = QLabel()
        row.addWidget(self.chip, 0, Qt.AlignVCenter)
        self.button = QPushButton()
        self.button.setCursor(Qt.PointingHandCursor)
        row.addWidget(self.button, 0, Qt.AlignVCenter)
        self.action = ""

    def show_state(self, level: str, text: str, label: str) -> None:
        self.status.setText(text)
        self.chip.setText(_CHIPS.get(level, ""))
        self.chip.setProperty("chip", level)
        _repolish(self.chip)
        self.chip.updateGeometry()
        self.button.setText(label)
        self.button.setProperty("variant", "primary" if level == WARN else "")
        _repolish(self.button)


class _LinkRow(QPushButton):
    def __init__(self, icon: str, tone: str, title: str, sub: str) -> None:
        super().__init__()
        self.setObjectName("linkRow")
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 14, 20, 14)
        row.setSpacing(16)
        row.addWidget(IconBadge(icon, tone))
        col, _t, _s = _texts(title, sub)
        row.addLayout(col, 1)
        text, family = glyph("chevron")
        chev = QLabel(text)
        chev.setAttribute(Qt.WA_TransparentForMouseEvents)
        chev.setStyleSheet(f"font-family: '{family}'; font-size: 14px; color: #cac4d0;" if family
                           else "font-size: 20px; color: #cac4d0;")
        row.addWidget(chev)
        self.setMinimumHeight(76)


def _group(widgets: list[QWidget]) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(3)
    for i, w in enumerate(widgets):
        _set_pos(w, i, len(widgets))
        box.addWidget(w)
    return box


def _section(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("section")
    return label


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
    talk.setProperty("variant", "primary")
    talk.setCursor(Qt.PointingHandCursor)
    talk.clicked.connect(win._trigger_voice_talk)
    btn_col.addWidget(talk)
    type_btn = QPushButton("Type a message")
    type_btn.setProperty("variant", "hero")
    type_btn.setCursor(Qt.PointingHandCursor)
    type_btn.clicked.connect(lambda: win.tabs.setCurrentIndex(0))
    btn_col.addWidget(type_btn)
    hl.addLayout(btn_col)
    layout.addWidget(hero)

    layout.addSpacing(12)
    layout.addWidget(_section("Is everything working?"))
    win._home_cards = {
        "mic": _StatusCard("mic", "green", "Microphone"),
        "speaker": _StatusCard("speaker", "teal", "Speaker"),
        "brain": _StatusCard("brain", "pink", "AI brain"),
        "camera": _StatusCard("camera", "orange", "Camera"),
    }
    for key, card in win._home_cards.items():
        card.button.clicked.connect(lambda _=False, k=key: _run_action(win, k))
    layout.addLayout(_group(list(win._home_cards.values())))

    layout.addSpacing(12)
    layout.addWidget(_section("More"))
    links = []
    for icon, tone, title, sub_text, slot in (
        ("restart", "purple", "Run the setup again", "Mic, speaker, camera and access, step by step",
         win.run_onboarding),
        ("help", "teal", "What can Nikki do?", "Things to say and how to talk to her",
         lambda: win.tabs.setCurrentIndex(4)),
        ("shield", "blue", "What Nikki can access", "Turn each permission on or off",
         lambda: win.tabs.setCurrentIndex(3)),
    ):
        row = _LinkRow(icon, tone, title, sub_text)
        row.clicked.connect(slot)
        links.append(row)
    layout.addLayout(_group(links))
    layout.addStretch()
    scroll.setWidget(body)
    outer.addWidget(scroll)
    return page


def _run_action(win, key: str) -> None:
    action = win._home_cards[key].action
    if action == "turn_on":
        permissions.set_permission("mic_access" if key == "mic" else "camera_access", True)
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
    card.show_state(level, text, _ACTION_LABELS.get((key, action), "Open"))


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
    def __init__(self, icon: str, tone: str, label: str) -> None:
        super().__init__()
        self.setProperty("nav", "true")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(52)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 16, 6)
        row.setSpacing(14)
        row.addWidget(IconBadge(icon, tone, 36))
        self.label = QLabel(label)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.label, 1)
        self.toggled.connect(self._mark)
        self._mark(False)

    def _mark(self, on: bool) -> None:
        self.label.setStyleSheet(f"font-size: 15px; font-weight: {700 if on else 500}; "
                                 f"color: {'#e8def8' if on else '#cac4d0'};")


def _ghost(button: QPushButton) -> QPushButton:
    text = "".join(ch for ch in button.text() if ch.isascii() or ch.isalpha()).strip()
    button.setText(text)
    button.setStyleSheet("")
    button.setProperty("ghost", "true")
    button.setCursor(Qt.PointingHandCursor)
    return button


def _build_tasks(win) -> QWidget | None:
    try:
        from nikki.ui.ui_agent_tasks import AgentTasksPage
        page = AgentTasksPage()
    except Exception:
        logging.getLogger(__name__).exception("Tasks page unavailable")
        return None
    scrolled = getattr(win, "_scrolled", None)
    return scrolled(page) if scrolled is not None else page


def apply_shell(win) -> None:
    win._shell_signals = _Signals()
    win._shell_signals.brain_checked.connect(lambda s, line: _show(win, "brain", brain_card(s, line)))

    for i in range(win.tabs.count()):
        _tighten(win.tabs.widget(i))
    win.tabs.addTab(_build_home(win), "Home")
    tasks_page = _build_tasks(win)
    if tasks_page is not None:
        win.tabs.addTab(tasks_page, "Tasks")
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
    brand_row.addWidget(IconBadge("person", "purple", 32))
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
    side.addSpacing(18)

    win._nav_group = QButtonGroup(sidebar)
    win._nav_group.setExclusive(True)
    win._nav_buttons = {}
    for index, icon, tone, label, _desc in PAGES:
        if index >= win.tabs.count():
            continue
        b = _NavItem(icon, tone, label)
        b.clicked.connect(lambda _=False, i=index: win.tabs.setCurrentIndex(i))
        win._nav_group.addButton(b)
        win._nav_buttons[index] = b
        side.addWidget(b)
    side.addStretch()
    for b in (win._doctor_btn, win._avatar_toggle_btn, win._quit_btn):
        side.addWidget(_ghost(b))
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
    win.setMinimumSize(1040, 660)
    if win.width() < 1240:
        win.resize(1240, max(win.height(), 820))


def _tighten(page: QWidget) -> None:
    target = page.widget() if isinstance(page, QScrollArea) else page
    if target is not None and target.layout() is not None:
        target.layout().setContentsMargins(0, 0, 10, 12)
    for scroll in page.findChildren(QScrollArea):
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = scroll.widget()
        if inner is not None and inner.layout() is not None:
            inner.layout().setContentsMargins(0, 0, 10, 12)


def _on_page(win, index: int) -> None:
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
