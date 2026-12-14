"""First-run onboarding: opened with the Nikki Hub on the very first start
(and from the Hub's Guide tab any time after). Walks a new user through
what Nikki is, microphone, speaker, camera and access consent (each asked
with an explicit Allow / Don't allow pop-up), whether an AI brain is
connected and what still works without one, and how to talk to her.

needs_onboarding(), brain_state() and finish() hold the logic and are testable
without a window; OnboardingWizard is only the form."""
from __future__ import annotations

import os
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from nikki.core import permissions, windows_privacy
from nikki.core.config import DATA_DIR
from nikki.core.env_file import update_env
from nikki.core.save import save_json_atomic
from nikki.ui import ui_logo, ui_setup

ONBOARDING_MARKER = DATA_DIR / "onboarding_done.json"
OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"

BRAIN_READY = "ready"
BRAIN_LOADING = "loading"
BRAIN_INSTALLED_OFF = "installed_off"
BRAIN_NONE = "none"

ACCESS_KEYS = ("win_control", "browser_tabs", "personal_info", "screen_inspection")

WORKS_WITHOUT_BRAIN = (
    ("⏰", "Timers & reminders", "\"Set a timer for 10 minutes\", \"remind me to stretch at 5\""),
    ("🌤️", "Weather", "\"What's the weather today?\""),
    ("🎵", "Music", "\"Play lo-fi beats on YouTube\", \"pause the music\""),
    ("🪟", "Apps & windows", "\"Open Notepad\", \"minimize this window\""),
    ("⚡", "PC health", "\"How's my CPU and RAM?\", \"check my battery\""),
    ("📁", "Tidy folders", "\"Organize my Downloads folder\""),
    ("🪑", "Moves & play", "\"Sit down\", \"dance\", \"let's play a game\""),
    ("💬", "Simple small talk", "\"Hi Nikki\", \"what are you doing?\", \"I'm bored\""),
)

NEEDS_BRAIN = (
    ("🧠", "Free conversation", "Open questions, advice, explaining things in her own words"),
    ("🖥️", "Screen help", "\"Look at my screen and help with this error\" (needs a cloud key with vision)"),
    ("💼", "Mock interviews & planning", "Practice interviews, planning your day, writing help"),
)

HOW_TO_TALK = (
    ("🖱️", "Click Nikki", "Click the character on your desktop, wait for the listening glow, then speak."),
    ("⌨️", "Talk hotkey", "Press {hotkey} anywhere in Windows, then speak."),
    ("💬", "Type instead", "Use the chat box on the Hub's Chat tab: no microphone needed."),
    ("❓", "Ask for help", "Say \"help\" or \"what can you do?\" and she lists her commands."),
    ("🖱️", "Right-click Nikki", "Opens her menu: settings, appearance, mute, the Nikki Hub and quit."),
)


def needs_onboarding(marker: Path | None = None, setup_marker: Path | None = None) -> bool:
    """True on a fresh install. Someone who already went through the older
    permissions prompt and setup form isn't sent through it again."""
    if Path(marker or ONBOARDING_MARKER).exists():
        return False
    return not (permissions.has_been_prompted() and Path(setup_marker or ui_setup.SETUP_MARKER).exists())


def mark_onboarded(marker: Path | None = None) -> None:
    save_json_atomic(marker or ONBOARDING_MARKER, {"done": True, "at": datetime.now().isoformat(timespec="seconds")})


def brain_state() -> tuple[str, str]:
    """Which AI brain Nikki can reach right now, as (state, plain-words
    line). Makes a short local network check, so call it off the UI thread."""
    from nikki.ai import llm, local_brain, ollama_manager

    if local_brain.enabled():
        if local_brain.ready():
            return BRAIN_READY, "Her on-device brain is running. Everything works, fully private."
        return BRAIN_LOADING, "Her on-device brain is still loading. Give it a minute; basic mode works meanwhile."
    url = os.getenv("NIKKI_LLM_BASE_URL", "").strip()
    if url and ollama_manager.is_ollama_url(url):
        base = url.replace("/v1", "").rstrip("/")
        if ollama_manager.is_running(base):
            return BRAIN_READY, "Connected to Ollama on this PC. Everything works, fully private."
        if ollama_manager.is_installed():
            return BRAIN_INSTALLED_OFF, "Ollama is installed but not running. Start it below to switch the brain on."
        return BRAIN_NONE, "No AI brain is installed yet, so Nikki runs in basic mode."
    if llm.available():
        return BRAIN_READY, "Connected to a cloud AI brain with your API key."
    return BRAIN_NONE, "No AI brain is connected yet, so Nikki runs in basic mode."


def finish(choices: dict, env_path: Path = ui_setup.ENV_PATH, template: Path = ui_setup.ENV_TEMPLATE,
           marker: Path | None = None) -> None:
    """Saves everything the wizard collected: the permission answers, the
    chosen microphone and speaker, and whether the Hub opens at startup."""
    perms = permissions.get_all_permissions()
    for key, granted in (choices.get("permissions") or {}).items():
        perms[key] = bool(granted)
    permissions.save_permissions(perms)
    updates = {"NIKKI_OPEN_APP": "true" if choices.get("open_hub_on_start") else "false"}
    if "mic" in choices:
        updates["NIKKI_MIC"] = choices.get("mic") or ""
        os.environ["NIKKI_MIC"] = updates["NIKKI_MIC"]
    if "speaker" in choices:
        updates["NIKKI_SPEAKER"] = choices.get("speaker") or ""
        os.environ["NIKKI_SPEAKER"] = updates["NIKKI_SPEAKER"]
    os.environ["NIKKI_OPEN_APP"] = updates["NIKKI_OPEN_APP"]
    update_env(env_path, updates, template)
    mark_onboarded(marker)


def _ask_with_popup(parent: QWidget, title: str, text: str,
                    yes: str = "Allow", no: str = "Don't allow") -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(title)
    box.setText(text)
    allow = box.addButton(yes, QMessageBox.AcceptRole)
    box.addButton(no, QMessageBox.RejectRole)
    box.setDefaultButton(allow)
    box.exec()
    return box.clickedButton() is allow


class _Signals(QObject):
    mic_tested = Signal(str)
    camera_checked = Signal(str)
    brain_checked = Signal(str, str)
    ollama_started = Signal(bool, str)


_STYLE = (
    "QDialog { background-color: #0b0f19; color: #f8fafc; font-family: 'Segoe UI', system-ui, sans-serif; }"
    "QLabel { color: #f8fafc; }"
    "QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }"
    "QFrame#card { background-color: #1e293b; border: 1px solid #334155; border-radius: 10px; }"
    "QPushButton { background-color: #334155; color: white; border: 1px solid #475569; border-radius: 8px;"
    " padding: 8px 16px; font-weight: 600; }"
    "QPushButton:hover { background-color: #475569; border-color: #818cf8; }"
    "QPushButton:disabled { background-color: #1e293b; color: #64748b; }"
    "QComboBox { background: #0b0f19; color: #f8fafc; border: 1px solid #334155; border-radius: 8px; padding: 6px 10px; }"
    "QCheckBox { color: #e2e8f0; spacing: 8px; }"
    "QProgressBar { border: 1px solid #334155; border-radius: 6px; background: #0b0f19; height: 12px; }"
    "QProgressBar::chunk { background-color: #10b981; border-radius: 5px; }"
)
_PRIMARY = "QPushButton { background-color: #6366f1; border: none; } QPushButton:hover { background-color: #4f46e5; }"
_MUTED = "color: #94a3b8; font-size: 12px;"
_OK = "color: #10b981; font-weight: 600; font-size: 12px;"
_WARN = "color: #f59e0b; font-weight: 600; font-size: 12px;"
_BAD = "color: #ef4444; font-weight: 600; font-size: 12px;"


class OnboardingWizard(QDialog):
    """Seven short pages with Back / Next. Nothing is saved until Finish,
    except the permission pop-up answers, which take effect at once so the
    mic and camera tests on the same page can run."""

    PAGE_TITLES = (
        "Welcome",
        "Microphone",
        "Speaker",
        "Camera",
        "Access & privacy",
        "AI brain",
        "How to talk to Nikki",
    )

    def __init__(self, parent=None, ask: Callable[..., bool] | None = None,
                 open_setup: Callable[[], None] | None = None,
                 windows_status: Callable[[str], str] | None = None,
                 open_windows_settings: Callable[[str], bool] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Welcome to Nikki — Getting Started")
        self.setWindowIcon(ui_logo.app_icon())
        self.resize(680, 600)
        self.setMinimumSize(600, 540)
        self.setStyleSheet(_STYLE)
        self._ask = ask or _ask_with_popup
        self._open_setup = open_setup
        self._windows_status = windows_status or windows_privacy.status
        self._open_windows_settings = open_windows_settings or windows_privacy.open_settings
        self._signals = _Signals()
        self._perm_answers: dict[str, bool] = {}
        self._asked: set[str] = set()
        self._level_meter = None
        self._level_timer = QTimer(self)
        self._level_timer.timeout.connect(self._poll_level)
        self.choices: dict = {}

        self._signals.mic_tested.connect(self._on_mic_tested)
        self._signals.camera_checked.connect(self._on_camera_checked)
        self._signals.brain_checked.connect(self._on_brain_checked)
        self._signals.ollama_started.connect(self._on_ollama_started)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        self._step_lbl = QLabel()
        self._step_lbl.setStyleSheet("color: #a5b4fc; font-size: 12px; font-weight: 700;")
        root.addWidget(self._step_lbl)
        self._progress = QProgressBar()
        self._progress.setTextVisible(False)
        self._progress.setRange(0, len(self.PAGE_TITLES))
        self._progress.setFixedHeight(6)
        root.addWidget(self._progress)

        self._stack = QStackedWidget()
        for build in (self._page_welcome, self._page_mic, self._page_speaker, self._page_camera,
                      self._page_access, self._page_brain, self._page_talk):
            self._stack.addWidget(self._scrollable(build()))
        root.addWidget(self._stack, 1)

        nav = QHBoxLayout()
        self._skip_btn = QPushButton("Skip setup")
        self._skip_btn.setToolTip("Keep the defaults. You can run this again from the Hub's Guide tab.")
        self._skip_btn.clicked.connect(self._on_skip)
        nav.addWidget(self._skip_btn)
        nav.addStretch()
        self._back_btn = QPushButton("◀ Back")
        self._back_btn.clicked.connect(lambda: self._go(self._stack.currentIndex() - 1))
        nav.addWidget(self._back_btn)
        self._next_btn = QPushButton("Next ▶")
        self._next_btn.setStyleSheet(_PRIMARY)
        self._next_btn.clicked.connect(self._on_next)
        nav.addWidget(self._next_btn)
        root.addLayout(nav)

        from nikki.ui import ui_material

        ui_material.theme(self)
        self._go(0)

    def _scrollable(self, page: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _page(self, title: str, subtitle: str, *, logo: bool = False) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 4, 4)
        layout.setSpacing(12)
        t = QLabel(title)
        t.setStyleSheet("font-size: 20px; font-weight: 800; color: #c4b5fd;")
        if logo:
            head = QHBoxLayout()
            head.setSpacing(12)
            head.addWidget(ui_logo.LogoBadge(40))
            head.addWidget(t, 1)
            layout.addLayout(head)
        else:
            layout.addWidget(t)
        s = QLabel(subtitle)
        s.setWordWrap(True)
        s.setStyleSheet("color: #cbd5e1; font-size: 13px;")
        layout.addWidget(s)
        return page, layout

    def _card(self) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        return card, layout

    def _rows(self, layout: QVBoxLayout, rows, fmt: dict | None = None) -> None:
        for icon, title, desc in rows:
            row = QHBoxLayout()
            ic = QLabel(icon)
            ic.setStyleSheet("font-size: 18px;")
            ic.setFixedWidth(30)
            row.addWidget(ic, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(1)
            tl = QLabel(title)
            tl.setStyleSheet("font-weight: 700; font-size: 13px;")
            dl = QLabel(desc.format(**(fmt or {})))
            dl.setWordWrap(True)
            dl.setStyleSheet(_MUTED)
            col.addWidget(tl)
            col.addWidget(dl)
            row.addLayout(col, 1)
            layout.addLayout(row)

    def _page_welcome(self) -> QWidget:
        page, layout = self._page(
            "👋 Hi, I'm Nikki!",
            "I live on your desktop as a little companion. I can listen and talk back, set timers, play music, "
            "open apps, keep an eye on your PC and keep you company through the day.",
            logo=True,
        )
        card, cl = self._card()
        head = QLabel("In the next two minutes we'll set up:")
        head.setStyleSheet("font-weight: 700;")
        cl.addWidget(head)
        self._rows(cl, (
            ("🎙️", "Your microphone", "So I can hear you. I only listen after you click me or press the hotkey."),
            ("🔊", "Your speaker", "So you can hear me."),
            ("📷", "Your camera (optional)", "For hand gestures and noticing when you're away. Off unless you allow it."),
            ("🛡️", "What I'm allowed to touch", "Windows, browser tabs, your calendar and screen. You decide."),
            ("🧠", "My AI brain", "What works right away, and how to unlock full conversation."),
        ))
        layout.addWidget(card)
        note = QLabel("Every choice can be changed later in the Nikki Hub. Nothing leaves your PC unless you add a cloud key.")
        note.setWordWrap(True)
        note.setStyleSheet(_MUTED)
        layout.addWidget(note)
        layout.addStretch()
        return page

    def _page_mic(self) -> QWidget:
        page, layout = self._page(
            "🎙️ Microphone",
            "Pick the microphone you talk into, then press Test and say something. The green bar should move when you speak.",
        )
        card, cl = self._card()
        self._mic_status = QLabel()
        self._mic_status.setWordWrap(True)
        cl.addWidget(self._mic_status)
        self._mic_allow_btn = QPushButton("Allow microphone…")
        self._mic_allow_btn.clicked.connect(lambda: self._request("mic_access", force=True))
        cl.addWidget(self._mic_allow_btn, 0, Qt.AlignLeft)
        self._mic_win_row = self._windows_fix_row(cl, windows_privacy.MICROPHONE)
        cl.addWidget(QLabel("Microphone:"))
        self._mic_combo = QComboBox()
        self._mic_combo.currentIndexChanged.connect(self._on_mic_changed)
        cl.addWidget(self._mic_combo)
        self._mic_meter = QProgressBar()
        self._mic_meter.setRange(0, 100)
        self._mic_meter.setTextVisible(False)
        cl.addWidget(self._mic_meter)
        row = QHBoxLayout()
        self._mic_test_btn = QPushButton("🎤 Test (speak for 3 seconds)")
        self._mic_test_btn.clicked.connect(self._on_test_mic)
        row.addWidget(self._mic_test_btn)
        refresh = QPushButton("🔄 Refresh")
        refresh.clicked.connect(self._fill_mics)
        row.addWidget(refresh)
        row.addStretch()
        cl.addLayout(row)
        self._mic_result = QLabel("")
        self._mic_result.setWordWrap(True)
        cl.addWidget(self._mic_result)
        layout.addWidget(card)
        tip = QLabel("Tip: on a laptop, the built-in array mic usually works best. With a headset, pick the headset.")
        tip.setWordWrap(True)
        tip.setStyleSheet(_MUTED)
        layout.addWidget(tip)
        layout.addStretch()
        return page

    def _page_speaker(self) -> QWidget:
        page, layout = self._page(
            "🔊 Speaker",
            "Choose where my voice comes out, then press Play. If you can't hear me, try another device or check the Windows volume.",
        )
        card, cl = self._card()
        cl.addWidget(QLabel("Speaker / headphones:"))
        self._speaker_combo = QComboBox()
        cl.addWidget(self._speaker_combo)
        row = QHBoxLayout()
        play = QPushButton("▶ Play test voice")
        play.clicked.connect(self._on_test_speaker)
        row.addWidget(play)
        row.addStretch()
        cl.addLayout(row)
        self._speaker_result = QLabel("")
        self._speaker_result.setWordWrap(True)
        cl.addWidget(self._speaker_result)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _page_camera(self) -> QWidget:
        page, layout = self._page(
            "📷 Camera (optional)",
            "With the camera I can follow hand gestures, steer with your head and notice when you step away. "
            "Video is processed on this PC and never saved or uploaded. Totally fine to skip.",
        )
        card, cl = self._card()
        self._cam_status = QLabel()
        self._cam_status.setWordWrap(True)
        cl.addWidget(self._cam_status)
        row = QHBoxLayout()
        self._cam_allow_btn = QPushButton("Allow camera…")
        self._cam_allow_btn.clicked.connect(lambda: self._request("camera_access", force=True))
        row.addWidget(self._cam_allow_btn)
        self._cam_check_btn = QPushButton("🔍 Check camera")
        self._cam_check_btn.clicked.connect(self._on_check_camera)
        row.addWidget(self._cam_check_btn)
        row.addStretch()
        cl.addLayout(row)
        self._cam_win_row = self._windows_fix_row(cl, windows_privacy.CAMERA)
        self._cam_result = QLabel("")
        self._cam_result.setWordWrap(True)
        cl.addWidget(self._cam_result)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _page_access(self) -> QWidget:
        page, layout = self._page(
            "🛡️ Access & privacy",
            "Switch on what I'm allowed to do. Anything you switch off, I'll politely refuse and tell you why. "
            "Risky actions (closing apps, deleting files) always ask you first anyway.",
        )
        current = permissions.get_all_permissions()
        self._access_boxes: dict[str, QCheckBox] = {}
        for key in ACCESS_KEYS:
            meta = permissions.PERMISSION_METADATA[key]
            card, cl = self._card()
            box = QCheckBox(f"{meta['icon']}  {meta['title']}")
            box.setStyleSheet("font-weight: 700; font-size: 13px;")
            box.setChecked(current.get(key, False))
            self._access_boxes[key] = box
            cl.addWidget(box)
            desc = QLabel(meta["description"])
            desc.setWordWrap(True)
            desc.setStyleSheet(_MUTED + " margin-left: 26px;")
            cl.addWidget(desc)
            layout.addWidget(card)
        layout.addStretch()
        return page

    def _page_brain(self) -> QWidget:
        page, layout = self._page(
            "🧠 My AI brain",
            "My commands work on their own. To chat freely and answer anything, I need an AI brain: "
            "a free one on your PC (Ollama) or a cloud API key.",
        )
        card, cl = self._card()
        self._brain_lbl = QLabel("Checking…")
        self._brain_lbl.setWordWrap(True)
        self._brain_lbl.setStyleSheet(_MUTED)
        cl.addWidget(self._brain_lbl)
        row = QHBoxLayout()
        self._ollama_start_btn = QPushButton("▶ Start Ollama")
        self._ollama_start_btn.clicked.connect(self._on_start_ollama)
        self._ollama_start_btn.hide()
        row.addWidget(self._ollama_start_btn)
        self._ollama_get_btn = QPushButton("⬇ Get Ollama (free, private)")
        self._ollama_get_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(OLLAMA_DOWNLOAD_URL)))
        row.addWidget(self._ollama_get_btn)
        row.addStretch()
        cl.addLayout(row)
        row = QHBoxLayout()
        key_btn = QPushButton("🔑 Add a cloud API key…")
        key_btn.clicked.connect(self._on_add_key)
        key_btn.setEnabled(self._open_setup is not None)
        row.addWidget(key_btn)
        recheck = QPushButton("🔄 Check again")
        recheck.clicked.connect(self._check_brain)
        row.addWidget(recheck)
        row.addStretch()
        cl.addLayout(row)
        layout.addWidget(card)

        works, wl = self._card()
        head = QLabel("✅ Works right now, even without a brain (basic mode)")
        head.setWordWrap(True)
        head.setStyleSheet("font-weight: 800; color: #10b981;")
        wl.addWidget(head)
        self._rows(wl, WORKS_WITHOUT_BRAIN)
        layout.addWidget(works)

        needs, nl = self._card()
        head = QLabel("🔒 Unlocks once a brain is connected")
        head.setWordWrap(True)
        head.setStyleSheet("font-weight: 800; color: #f59e0b;")
        nl.addWidget(head)
        self._rows(nl, NEEDS_BRAIN)
        hint = QLabel("Without a brain, anything outside my commands gets an honest \"my brain is offline\" reply, "
                      "never a made-up answer.")
        hint.setWordWrap(True)
        hint.setStyleSheet(_MUTED)
        nl.addWidget(hint)
        layout.addWidget(needs)
        layout.addStretch()
        return page

    def _page_talk(self) -> QWidget:
        from nikki.interaction import talk_hotkey

        spec = talk_hotkey.spec_from_env()
        hotkey = talk_hotkey.display(spec) if spec else "the talk hotkey (turned off in settings)"
        page, layout = self._page("🗣️ How to talk to me", "That's it! Here's how we get along:")
        card, cl = self._card()
        self._rows(cl, HOW_TO_TALK, {"hotkey": hotkey})
        layout.addWidget(card)
        try_card, tl = self._card()
        head = QLabel("Try saying:")
        head.setStyleSheet("font-weight: 700;")
        tl.addWidget(head)
        for line in ("\"Hi Nikki, what can you do?\"", "\"Set a timer for 5 minutes\"",
                     "\"What's the weather?\"", "\"Play some music\""):
            lbl = QLabel(f"   🗨️ {line}")
            lbl.setStyleSheet("color: #e2e8f0; font-style: italic;")
            tl.addWidget(lbl)
        layout.addWidget(try_card)
        self._open_hub_box = QCheckBox("Open the Nikki Hub every time Nikki starts")
        self._open_hub_box.setChecked(os.getenv("NIKKI_OPEN_APP", "true").strip().lower() in ("1", "true", "yes", "on"))
        layout.addWidget(self._open_hub_box)
        note = QLabel("You can run this setup again from the Hub's Help tab. "
                      "To open the Hub any time, right-click me → Open Nikki Hub.")
        note.setWordWrap(True)
        note.setStyleSheet(_MUTED)
        layout.addWidget(note)
        layout.addStretch()
        return page

    def _go(self, index: int) -> None:
        index = max(0, min(index, self._stack.count() - 1))
        self._stack.setCurrentIndex(index)
        self._step_lbl.setText(f"Step {index + 1} of {self._stack.count()} · {self.PAGE_TITLES[index]}")
        self._progress.setValue(index + 1)
        self._back_btn.setEnabled(index > 0)
        last = index == self._stack.count() - 1
        self._next_btn.setText("Finish ✓" if last else "Next ▶")
        self._skip_btn.setVisible(not last)
        if index != 1:
            self._stop_meter()
        if index == 1:
            self._request("mic_access")
            self._fill_mics()
            self._start_meter()
        elif index == 2:
            self._fill_speakers()
        elif index == 3:
            self._request("camera_access")
            self._sync_camera_ui()
        elif index == 5:
            self._check_brain()

    def _on_next(self) -> None:
        if self._stack.currentIndex() == self._stack.count() - 1:
            self._finish()
        else:
            self._go(self._stack.currentIndex() + 1)

    def _granted(self, key: str) -> bool:
        if key in self._perm_answers:
            return self._perm_answers[key]
        return permissions.is_granted(key)

    def _request(self, key: str, force: bool = False) -> None:
        """The Allow / Don't allow pop-up, asked once per key unless the
        user presses the Allow button again."""
        if key in self._asked and not force:
            if key == "mic_access":
                self._sync_mic_ui()
            else:
                self._sync_camera_ui()
            return
        self._asked.add(key)
        meta = permissions.PERMISSION_METADATA[key]
        allowed = self._ask(self, f"Nikki would like to use your {meta['title'].split()[0].lower()}",
                            f"{meta['icon']}  {meta['description']}\n\nYou can change this any time in the Nikki Hub.")
        self._perm_answers[key] = bool(allowed)
        permissions.set_permission(key, bool(allowed))
        if allowed:
            self._offer_windows_fix(windows_privacy.MICROPHONE if key == "mic_access" else windows_privacy.CAMERA)
        if key == "mic_access":
            self._sync_mic_ui()
            if allowed:
                self._start_meter()
            else:
                self._stop_meter()
        else:
            self._sync_camera_ui()

    def _windows_blocked(self, device: str) -> bool:
        return self._windows_status(device) not in (windows_privacy.ALLOWED, windows_privacy.UNKNOWN)

    def _offer_windows_fix(self, device: str) -> None:
        """Nikki may use the device now, but Windows can still block it:
        say which switch, and offer to open that Settings page."""
        if not self._windows_blocked(device):
            return
        name = "microphone" if device == windows_privacy.MICROPHONE else "camera"
        text = (f"{windows_privacy.explain(device, self._windows_status(device))}\n\n"
                "Nikki will open the right page in Windows Settings. Flip the switch on, then come back here.")
        if self._ask(self, f"Windows is blocking the {name}", text, "Open Windows Settings", "Later"):
            self._open_windows_settings(device)

    def _windows_fix_row(self, layout: QVBoxLayout, device: str) -> tuple[QLabel, QWidget]:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel()
        lbl.setWordWrap(True)
        lbl.setStyleSheet(_WARN)
        row.addWidget(lbl, 1)
        open_btn = QPushButton("Open Windows Settings")
        open_btn.clicked.connect(lambda: self._open_windows_settings(device))
        row.addWidget(open_btn)
        recheck = QPushButton("Check again")
        recheck.clicked.connect(self._sync_mic_ui if device == windows_privacy.MICROPHONE else self._sync_camera_ui)
        row.addWidget(recheck)
        box.hide()
        layout.addWidget(box)
        return lbl, box

    def _sync_windows_row(self, row: tuple[QLabel, QWidget], device: str, granted: bool) -> bool:
        lbl, box = row
        blocked = granted and self._windows_blocked(device)
        if blocked:
            lbl.setText("⚠ " + windows_privacy.explain(device, self._windows_status(device)))
        box.setVisible(blocked)
        return blocked

    def _sync_mic_ui(self) -> None:
        ok = self._granted("mic_access")
        blocked = self._sync_windows_row(self._mic_win_row, windows_privacy.MICROPHONE, ok)
        if blocked:
            self._mic_status.setText("Nikki is allowed, but Windows is still blocking the microphone:")
        else:
            self._mic_status.setText("✓ Microphone allowed." if ok else
                                     "Microphone not allowed. I can't hear you, but you can still type to me in the Hub.")
        self._mic_status.setStyleSheet(_OK if ok and not blocked else _WARN)
        self._mic_allow_btn.setVisible(not ok)
        for w in (self._mic_combo, self._mic_test_btn):
            w.setEnabled(ok)

    def _sync_camera_ui(self) -> None:
        ok = self._granted("camera_access")
        blocked = self._sync_windows_row(self._cam_win_row, windows_privacy.CAMERA, ok)
        if blocked:
            self._cam_status.setText("Nikki is allowed, but Windows is still blocking the camera:")
        else:
            self._cam_status.setText("✓ Camera allowed." if ok else "Camera off. Gestures and presence features stay disabled.")
        self._cam_status.setStyleSheet(_WARN if blocked else _OK if ok else _MUTED)
        self._cam_allow_btn.setVisible(not ok)
        self._cam_check_btn.setEnabled(ok)

    def _fill_mics(self) -> None:
        from nikki.interaction import stt

        current = os.getenv("NIKKI_MIC", "").strip()
        self._mic_combo.blockSignals(True)
        self._mic_combo.clear()
        self._mic_combo.addItem("Windows default microphone", "")
        for _index, name in stt.list_microphones():
            self._mic_combo.addItem(name, name)
        match = self._mic_combo.findData(current) if current else 0
        self._mic_combo.setCurrentIndex(max(match, 0))
        self._mic_combo.blockSignals(False)
        self._sync_mic_ui()

    def _on_mic_changed(self, _index: int) -> None:
        from nikki.interaction import stt

        stt.set_microphone_device(self._mic_combo.currentData() or None)
        if self._level_meter is not None and self._level_meter.is_running:
            self._stop_meter()
            self._start_meter()

    def _mic_device_index(self) -> int | None:
        from nikki.interaction import stt

        name = self._mic_combo.currentData()
        if not name:
            return None
        return next((i for i, n in stt.list_microphones() if n == name), None)

    def _start_meter(self) -> None:
        if not self._granted("mic_access") or os.environ.get("PYTEST_CURRENT_TEST"):
            return
        try:
            from nikki.perception.audio_level import LevelMeter

            if self._level_meter is None:
                self._level_meter = LevelMeter()
            self._level_meter.start(device=self._mic_device_index())
            self._level_timer.start(60)
        except Exception:
            self._level_meter = None

    def _stop_meter(self) -> None:
        self._level_timer.stop()
        if self._level_meter is not None:
            try:
                self._level_meter.stop()
            except Exception:
                pass
        if hasattr(self, "_mic_meter"):
            self._mic_meter.setValue(0)

    def _poll_level(self) -> None:
        if self._level_meter is not None and self._level_meter.is_running:
            self._mic_meter.setValue(min(int(self._level_meter.level * 100), 100))

    def _on_test_mic(self) -> None:
        from nikki.interaction import stt

        self._mic_test_btn.setEnabled(False)
        self._mic_result.setText("Listening… say something like \"Hello Nikki\".")
        self._mic_result.setStyleSheet("color: #3b82f6; font-weight: 600; font-size: 12px;")

        def run() -> None:
            try:
                text = stt.listen(phrase_time_limit=3.0, timeout=3.0)
                status = getattr(stt, "last_status", "")
                if text:
                    msg = f"✓ I heard: \"{text}\""
                elif status == "blocked":
                    msg = "❌ Windows is blocking the microphone. Press \"Open Windows Settings\" above."
                elif status == "no_mic":
                    msg = "❌ I couldn't open that microphone. Pick another one or check it's plugged in."
                else:
                    msg = "⚠ The mic opened but I didn't catch any words. Speak a bit louder or pick another mic."
            except Exception as exc:
                msg = f"❌ Mic test failed: {exc}"
            self._signals.mic_tested.emit(msg)

        threading.Thread(target=run, name="onboarding-mic-test", daemon=True).start()

    def _on_mic_tested(self, msg: str) -> None:
        self._mic_result.setText(msg)
        self._mic_result.setStyleSheet(_OK if msg.startswith("✓") else _BAD if msg.startswith("❌") else _WARN)
        self._mic_test_btn.setEnabled(self._granted("mic_access"))

    def _fill_speakers(self) -> None:
        if self._speaker_combo.count():
            return
        from nikki.interaction import tts

        current = os.getenv("NIKKI_SPEAKER", "").strip()
        self._speaker_combo.addItem("Windows default speaker", "")
        for _index, name in tts.list_speakers():
            self._speaker_combo.addItem(name, name)
        match = self._speaker_combo.findData(current) if current else 0
        self._speaker_combo.setCurrentIndex(max(match, 0))

    def _on_test_speaker(self) -> None:
        from nikki.core import config
        from nikki.interaction import tts

        if not tts.set_output_device(self._speaker_combo.currentData() or None):
            self._speaker_result.setText("❌ That device isn't available any more. Pick another one.")
            self._speaker_result.setStyleSheet(_BAD)
            return
        threading.Thread(target=tts.say, args=(f"Hi {config.OWNER_NAME}! Can you hear me okay?",),
                         daemon=True).start()
        self._speaker_result.setText("Playing… If you heard me, you're all set. The first time can take a few seconds.")
        self._speaker_result.setStyleSheet(_MUTED)

    def _on_check_camera(self) -> None:
        self._cam_check_btn.setEnabled(False)
        self._cam_result.setText("Looking for cameras…")
        self._cam_result.setStyleSheet(_MUTED)

        def run() -> None:
            try:
                from nikki.perception import camera

                found = camera.list_available_cameras()
                msg = ("✓ Found: " + ", ".join(c["name"] for c in found)) if found else \
                    "⚠ No working camera found. Check it's plugged in and not used by another app."
            except Exception as exc:
                msg = f"❌ Camera check failed: {exc}"
            self._signals.camera_checked.emit(msg)

        threading.Thread(target=run, name="onboarding-camera-check", daemon=True).start()

    def _on_camera_checked(self, msg: str) -> None:
        self._cam_result.setText(msg)
        self._cam_result.setStyleSheet(_OK if msg.startswith("✓") else _WARN)
        self._cam_check_btn.setEnabled(self._granted("camera_access"))

    def _check_brain(self) -> None:
        self._brain_lbl.setText("Checking which AI brain I can reach…")
        self._brain_lbl.setStyleSheet(_MUTED)
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return

        def run() -> None:
            try:
                state, line = brain_state()
            except Exception as exc:
                state, line = BRAIN_NONE, f"Couldn't check the brain ({exc}). Basic mode still works."
            self._signals.brain_checked.emit(state, line)

        threading.Thread(target=run, name="onboarding-brain-check", daemon=True).start()

    def _on_brain_checked(self, state: str, line: str) -> None:
        icon = {BRAIN_READY: "🟢", BRAIN_LOADING: "🟡", BRAIN_INSTALLED_OFF: "🟠"}.get(state, "⚪")
        self._brain_lbl.setText(f"{icon}  {line}")
        self._brain_lbl.setStyleSheet(_OK if state == BRAIN_READY else _WARN)
        self._ollama_start_btn.setVisible(state == BRAIN_INSTALLED_OFF)
        self._ollama_get_btn.setVisible(state == BRAIN_NONE)

    def _on_start_ollama(self) -> None:
        self._ollama_start_btn.setEnabled(False)
        self._brain_lbl.setText("Starting Ollama…")

        def run() -> None:
            from nikki.ai import ollama_manager

            try:
                ok, msg = ollama_manager.start_ollama()
            except Exception as exc:
                ok, msg = False, str(exc)
            self._signals.ollama_started.emit(ok, msg)

        threading.Thread(target=run, name="onboarding-ollama-start", daemon=True).start()

    def _on_ollama_started(self, ok: bool, msg: str) -> None:
        self._ollama_start_btn.setEnabled(True)
        if ok:
            self._check_brain()
        else:
            self._brain_lbl.setText(f"❌ Couldn't start Ollama: {msg}")
            self._brain_lbl.setStyleSheet(_BAD)

    def _on_add_key(self) -> None:
        if self._open_setup is not None:
            self._open_setup()
            self._check_brain()

    def collect(self) -> dict:
        perms = {key: box.isChecked() for key, box in self._access_boxes.items()}
        for key in ("mic_access", "camera_access"):
            perms[key] = self._granted(key)
        choices = {"permissions": perms, "open_hub_on_start": self._open_hub_box.isChecked()}
        if self._mic_combo.count():
            choices["mic"] = self._mic_combo.currentData() or ""
        if self._speaker_combo.count():
            choices["speaker"] = self._speaker_combo.currentData() or ""
        return choices

    def _finish(self) -> None:
        self._stop_meter()
        self.choices = self.collect()
        finish(self.choices)
        self.accept()

    def _on_skip(self) -> None:
        self.reject()

    def reject(self) -> None:
        self._stop_meter()
        permissions.mark_prompted()
        if not ONBOARDING_MARKER.exists():
            mark_onboarded()
        super().reject()
