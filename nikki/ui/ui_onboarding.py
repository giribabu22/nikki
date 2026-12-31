"""First-run setup: one window, five short steps, no pop-ups.

Welcome (name and city), permissions, microphone, downloads, ready. It opens
on the very first start and from the Hub's Help tab any time after. It is not
modal, so Nikki can still be moved, and she stays behind it
(ui_step_aside.py). Downloads run in core/setup_downloads.py, which carries on
when this window closes.

needs_onboarding(), brain_state() and finish() hold the logic and are testable
without a window; OnboardingWizard is only the form."""
from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from nikki.core import keystore, permissions, setup_downloads, windows_privacy
from nikki.core.config import DATA_DIR
from nikki.core.env_file import read_env, update_env
from nikki.core.save import save_json_atomic
from nikki.ui import ui_logo, ui_material, ui_setup, ui_step_aside
from nikki.ui.ui_rows import Row, SwitchRow, group, repolish, scroll_page, section

ONBOARDING_MARKER = DATA_DIR / "onboarding_done.json"

BRAIN_READY = "ready"
BRAIN_LOADING = "loading"
BRAIN_NONE = "none"

ACCESS_KEYS = tuple(permissions.PERMISSION_METADATA)
RECOMMENDED_KEYS = tuple(k for k in ACCESS_KEYS if k in permissions.ESSENTIAL_PERMISSIONS)
OPTIONAL_KEYS = tuple(k for k in ACCESS_KEYS if k not in permissions.ESSENTIAL_PERMISSIONS)
_ACCESS_ICONS = {
    "win_control": ("window", "blue"),
    "browser_tabs": ("open", "teal"),
    "browser_agent": ("tasks", "purple"),
    "personal_info": ("lock", "pink"),
    "files_read": ("folder", "gold"),
    "files_write": ("note", "gold"),
    "comms_send": ("send", "blue"),
    "mic_access": ("mic", "green"),
    "camera_access": ("camera", "orange"),
    "screen_inspection": ("screen", "purple"),
    "network_lookup": ("search", "teal"),
}
_DOWNLOAD_ICONS = {
    "voice": ("speaker", "blue"),
    "speech": ("mic", "green"),
    "memory": ("history", "pink"),
    "brain": ("brain", "purple"),
    "camera": ("camera", "orange"),
    "gestures": ("hand", "teal"),
}

WORKS_WITHOUT_BRAIN = (
    ("⏰", "Timers & reminders", "\"Set a timer for 10 minutes\", \"remind me to stretch at 5\""),
    ("🌤️", "Weather", "\"What's the weather today?\" (after you allow online lookups)"),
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
    from nikki.ai import cli_brain, llm, local_brain, ollama_client

    signed_in = cli_brain.selected()
    if signed_in is not None and cli_brain.ready():
        return BRAIN_READY, f"Talking through your {signed_in.label} sign-in."
    if local_brain.enabled():
        if local_brain.ready():
            return BRAIN_READY, "Her on-device brain is running. Everything works, fully private."
        return BRAIN_LOADING, "Her on-device brain is still loading. Give it a minute; basic mode works meanwhile."
    url = os.getenv("NIKKI_LLM_BASE_URL", "").strip()
    if url and ollama_client.is_ollama_url(url):
        base = url.replace("/v1", "").rstrip("/")
        if ollama_client.is_running(base):
            return BRAIN_READY, "Connected to Ollama on this PC. Everything works, fully private."
        return BRAIN_NONE, "Ollama isn't running. Open the Ollama app, then check again. Until then Nikki runs in basic mode."
    if llm.available():
        from nikki.ai import provider_auth

        spec = provider_auth.active_provider_spec()
        if spec.kind == "local":
            return BRAIN_READY, f"Connected to {spec.label} on this PC. Everything works, fully private."
        _key, src = provider_auth.resolve_api_key_with_source(spec.base_url, slug=spec.slug)
        via = f" ({src})" if src else ""
        return BRAIN_READY, f"Connected to {spec.label}{via}."
    return BRAIN_NONE, "No AI brain is connected yet, so Nikki runs in basic mode."


def finish(choices: dict, env_path: Path | None = None, template: Path = ui_setup.ENV_TEMPLATE,
           marker: Path | None = None, memory=None) -> None:
    """Saves everything setup collected: the permission answers, name and
    city, the chosen microphone and speaker, and whether the Hub opens at
    startup."""
    perms = permissions.get_all_permissions()
    for key, granted in (choices.get("permissions") or {}).items():
        perms[key] = bool(granted)
    permissions.save_permissions(perms)
    updates = {"NIKKI_OPEN_APP": "true" if choices.get("open_hub_on_start") else "false"}
    if "mic" in choices:
        updates["NIKKI_MIC"] = choices.get("mic") or ""
    if "speaker" in choices:
        updates["NIKKI_SPEAKER"] = choices.get("speaker") or ""
    for choice, name, fact in (("name", "NIKKI_OWNER_NAME", "name"), ("city", "NIKKI_HOME_LOCATION", "lives_in")):
        value = (choices.get(choice) or "").strip()
        if value:
            updates[name] = value
            if memory is not None:
                memory.remember(fact, value)
    os.environ.update(updates)
    update_env(env_path or keystore.ENV_PATH, updates, template)
    mark_onboarded(marker)


def size_text(count: float) -> str:
    if count >= 10**9:
        return f"{count / 10**9:.1f} GB"
    return f"{count / 10**6:.0f} MB"


def time_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    if seconds < 60:
        return "less than a minute left"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"about {minutes} min left"
    return f"about {minutes // 60} h {minutes % 60} min left"


def progress_text(p: setup_downloads.Progress) -> str:
    """One honest line for a download, from the bytes that really arrived."""
    got = f"{size_text(p.done)} of {size_text(p.total)}" if p.total else ""
    if p.status == setup_downloads.WAITING:
        return "Waiting for its turn"
    if p.status == setup_downloads.CHECKING:
        return "Downloaded. Checking and installing…"
    if p.status == setup_downloads.PAUSED:
        return f"Paused at {got}" if got else "Paused"
    if p.status == setup_downloads.ERROR:
        return p.error
    if p.status == setup_downloads.DOWNLOADING:
        if not got:
            return "Connecting…"
        rate = f"{size_text(p.speed)}/s" if p.speed else "waiting for the connection"
        return " · ".join(part for part in (got, rate, time_text(p.seconds_left)) if part)
    return ""


def _announce(key: str, ok: bool, message: str) -> None:
    if _wizard is not None:
        return
    from nikki.ui import ui_toast

    title = next((item.title for item in setup_downloads.catalog() if item.key == key), "Download")
    if ok:
        ui_toast.post(f"{title} is ready", "It's downloaded and installed.", "download", "green", 6000)
    else:
        ui_toast.post(f"{title} didn't download", f"{message} Open Help, Run setup again to retry.",
                      "download", "orange", 9000)


def resume_downloads() -> None:
    """Carry on with what was still downloading when Nikki last closed."""
    manager = setup_downloads.manager()
    manager.on_result = _announce

    def run() -> None:
        try:
            manager.resume_from_last_time()
        except Exception as exc:
            print(f"Nikki: couldn't resume downloads ({exc})", flush=True)

    threading.Thread(target=run, name="setup-downloads-resume", daemon=True).start()


_wizard: OnboardingWizard | None = None


def open_wizard(bubble=None, parent: QWidget | None = None,
                on_closed: Callable[[], None] | None = None) -> OnboardingWizard:
    """Show setup, or bring the open one forward. Returns at once."""
    global _wizard
    if _wizard is not None:
        _wizard.showNormal()
        _wizard.raise_()
        _wizard.activateWindow()
        return _wizard
    state = getattr(getattr(bubble, "worker", None), "state", None)
    wizard = OnboardingWizard(parent, open_setup=getattr(bubble, "_show_setup", None),
                              memory=getattr(state, "semantic_memory", None))
    _wizard = wizard

    def closed(_result: int) -> None:
        global _wizard
        _wizard = None
        wizard.deleteLater()
        if on_closed is not None:
            on_closed()

    wizard.finished.connect(closed)
    wizard.show()
    wizard.raise_()
    wizard.activateWindow()
    return wizard


class _Signals(QObject):
    mic_tested = Signal(str, str)
    brain_checked = Signal(str, str)
    catalog_loaded = Signal(object, object)


def _button(text: str, variant: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    button.setAutoDefault(False)
    if variant:
        button.setProperty("variant", variant)
    return button


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(True)
    return label


def _chip(widget: QLabel, level: str, text: str) -> None:
    widget.setText(text)
    widget.setProperty("chip", level)
    widget.setVisible(bool(text))
    repolish(widget)


class _DownloadRow(Row):
    """One download: a switch to choose it, then its real progress."""

    def __init__(self, item: setup_downloads.Item, ready: bool) -> None:
        icon, tone = _DOWNLOAD_ICONS.get(item.key, ("download", "grey"))
        size = size_text(item.size_mb * 10**6)
        super().__init__(icon, tone, item.title, item.purpose if ready else f"{item.purpose} {size}." if item.size_mb
                         else f"{item.purpose} Already on this PC, switch it on to use it.")
        self.item = item
        self.ready = ready
        column = self.line.itemAt(1).layout()
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.hide()
        self.detail = _muted("")
        self.detail.hide()
        column.addWidget(self.bar)
        column.addWidget(self.detail)
        self.retry = self.trail(_button("Try again"))
        self.retry.hide()
        self.chip = self.trail(QLabel())
        self.switch = self.trail(QCheckBox())
        self.switch.setAccessibleName(f"Download {item.title}, {size}")
        self.switch.setChecked(item.recommended and not ready)
        self.switch.setVisible(not ready)
        _chip(self.chip, "ok", "Installed" if ready else "")

    def wanted(self) -> bool:
        return not self.ready and self.switch.isChecked()

    def show_progress(self, p: setup_downloads.Progress) -> None:
        if p.status == setup_downloads.IDLE:
            return
        self.ready = p.status == setup_downloads.READY
        failed = p.status == setup_downloads.ERROR
        active = p.status in setup_downloads.ACTIVE
        self.bar.setVisible(active or p.status == setup_downloads.PAUSED)
        self.bar.setRange(0, 100 if p.total and p.status != setup_downloads.CHECKING else 0)
        if p.status in (setup_downloads.WAITING, setup_downloads.PAUSED):
            self.bar.setRange(0, 100)
        self.bar.setValue(p.percent)
        text = progress_text(p)
        self.detail.setText(text)
        self.detail.setVisible(bool(text))
        self.switch.setVisible(not (self.ready or active or failed))
        self.retry.setVisible(failed)
        level, label = {
            setup_downloads.READY: ("ok", "Installed"),
            setup_downloads.ERROR: ("warn", "Didn't finish"),
            setup_downloads.DOWNLOADING: ("busy", f"{p.percent}%"),
        }.get(p.status, ("off", ""))
        if self.chip.text() != label:
            _chip(self.chip, level, label)


class OnboardingWizard(QDialog):
    """Five steps with Back and Continue. Permissions are saved when that step
    is left, so the microphone test on the next one works; the rest is saved
    by Finish. Closing the window keeps the defaults."""

    PAGE_TITLES = ("Welcome", "Permissions", "Microphone", "Downloads", "Ready")
    WELCOME, PERMISSIONS, MICROPHONE, DOWNLOADS, READY = range(5)

    def __init__(self, parent=None, open_setup: Callable[[], None] | None = None,
                 windows_status: Callable[[str], str] | None = None,
                 open_windows_settings: Callable[[str], bool] | None = None,
                 downloads: setup_downloads.Downloads | None = None, memory=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Set up Nikki")
        self.setWindowIcon(ui_logo.app_icon())
        self.setWindowFlags(Qt.Window | Qt.WindowTitleHint | Qt.WindowSystemMenuHint
                            | Qt.WindowMinimizeButtonHint | Qt.WindowCloseButtonHint)
        self.setProperty(ui_step_aside.FRONT_PROPERTY, True)
        self.resize(760, 680)
        self.setMinimumSize(620, 540)
        self._open_setup = open_setup
        self._windows_status = windows_status or windows_privacy.status
        self._open_windows_settings = open_windows_settings or windows_privacy.open_settings
        self._downloads = downloads or setup_downloads.manager()
        self._memory = memory
        self._signals = _Signals()
        self._level_meter = None
        self._level_timer = QTimer(self)
        self._level_timer.timeout.connect(self._poll_level)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_live)
        self._download_rows: dict[str, _DownloadRow] = {}
        self._catalog_asked = False
        self.choices: dict = {}

        self._signals.mic_tested.connect(self._on_mic_tested)
        self._signals.brain_checked.connect(self._on_brain_checked)
        self._signals.catalog_loaded.connect(self._show_catalog)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 20)
        root.setSpacing(14)
        root.addLayout(self._build_steps())
        self._stack = QStackedWidget()
        for build in (self._page_welcome, self._page_permissions, self._page_mic,
                      self._page_downloads, self._page_ready):
            self._stack.addWidget(scroll_page(build()))
        root.addWidget(self._stack, 1)
        root.addLayout(self._build_footer())

        ui_material.theme(self)
        self._go(0)
        self._refresh_timer.start(300)

    def _build_steps(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self._step_bars: list[QProgressBar] = []
        for title in self.PAGE_TITLES:
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, 1)
            bar.setFixedHeight(5)
            bar.setAccessibleName(title)
            self._step_bars.append(bar)
            row.addWidget(bar, 1)
        row.addSpacing(8)
        self._step_lbl = _muted("")
        self._step_lbl.setWordWrap(False)
        row.addWidget(self._step_lbl)
        return row

    def _build_footer(self) -> QHBoxLayout:
        nav = QHBoxLayout()
        self._skip_btn = _button("Skip setup", "text")
        self._skip_btn.setToolTip("Keeps the defaults. You can run setup again from the Hub's Help tab.")
        self._skip_btn.clicked.connect(self._on_skip)
        nav.addWidget(self._skip_btn)
        nav.addStretch()
        self._back_btn = _button("Back")
        self._back_btn.clicked.connect(lambda: self._go(self._stack.currentIndex() - 1))
        nav.addWidget(self._back_btn)
        self._next_btn = _button("Continue", "primary")
        self._next_btn.setDefault(True)
        self._next_btn.clicked.connect(self._on_next)
        nav.addWidget(self._next_btn)
        return nav

    def _page(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 8, 6)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(_muted(subtitle))
        return page, layout

    def _page_welcome(self) -> QWidget:
        page, layout = self._page(
            "Hi, I'm Nikki",
            "I live on your desktop. Talk to me to open apps, set timers, play music, get work done "
            "or just chat. Setup takes about two minutes.")
        layout.insertWidget(0, ui_logo.LogoBadge(48), 0, Qt.AlignLeft)
        current = read_env(keystore.ENV_PATH)
        name = current.get("NIKKI_OWNER_NAME", "")
        layout.addWidget(section("About you"))
        self._name_edit = QLineEdit("" if name == ui_setup._DEFAULT_NAME else name)
        self._name_edit.setPlaceholderText("What should I call you?")
        self._name_edit.setAccessibleName("Your name")
        self._city_edit = QLineEdit(current.get("NIKKI_HOME_LOCATION", ""))
        self._city_edit.setPlaceholderText("Your city (optional)")
        self._city_edit.setAccessibleName("Your city")
        about = QHBoxLayout()
        about.addWidget(self._name_edit)
        about.addWidget(self._city_edit)
        layout.addLayout(about)
        layout.addWidget(section("What happens next"))
        layout.addLayout(group([
            Row("shield", "blue", "You choose what I may use", "Every permission is on one page, and you can change it later."),
            Row("mic", "green", "We check your microphone", "So I hear you the first time."),
            Row("download", "purple", "I download what I need", "My voice, my memory and, if you like, my own AI brain."),
        ]))
        layout.addStretch()
        return page

    def _page_permissions(self) -> QWidget:
        page, layout = self._page(
            "What may I use?",
            "If something is off, I won't touch it. Risky actions, like deleting files or sending a message, "
            "always ask you first.")
        row = QHBoxLayout()
        recommended = _button("Allow recommended", "primary")
        recommended.clicked.connect(lambda: self._set_access(RECOMMENDED_KEYS))
        everything = _button("Allow all")
        everything.clicked.connect(lambda: self._set_access(ACCESS_KEYS))
        row.addWidget(recommended)
        row.addWidget(everything)
        row.addStretch()
        layout.addLayout(row)
        current = permissions.get_all_permissions()
        self._access_boxes: dict[str, QCheckBox] = {}
        for heading, keys in (("Recommended", RECOMMENDED_KEYS), ("Optional", OPTIONAL_KEYS)):
            layout.addWidget(section(heading))
            rows = []
            for key in keys:
                meta = permissions.PERMISSION_METADATA[key]
                icon, tone = _ACCESS_ICONS.get(key, ("settings", "grey"))
                switch = SwitchRow(icon, tone, meta["title"], meta["description"])
                switch.switch.setChecked(current.get(key, False))
                self._access_boxes[key] = switch.switch
                rows.append(switch)
            layout.addLayout(group(rows))
        self._camera_fix = self._windows_fix_row(layout, windows_privacy.CAMERA)
        self._access_boxes["camera_access"].toggled.connect(lambda _on: self._sync_windows_rows())
        layout.addStretch()
        return page

    def _page_mic(self) -> QWidget:
        page, layout = self._page("Let's check your microphone", "Pick the one you talk into and say something. The bar should move.")
        self._mic_off = Row("mute", "orange", "The microphone is off",
                            "I can't hear you, but you can still type to me in the Hub.")
        self._mic_allow_btn = self._mic_off.trail(_button("Turn on", "primary"))
        self._mic_allow_btn.clicked.connect(self._allow_mic)
        layout.addLayout(group([self._mic_off]))
        self._mic_fix = self._windows_fix_row(layout, windows_privacy.MICROPHONE)
        layout.addWidget(section("Microphone"))
        pick = QHBoxLayout()
        self._mic_combo = QComboBox()
        self._mic_combo.setAccessibleName("Microphone")
        self._mic_combo.currentIndexChanged.connect(self._on_mic_changed)
        pick.addWidget(self._mic_combo, 1)
        refresh = _button("Refresh")
        refresh.clicked.connect(self._fill_mics)
        pick.addWidget(refresh)
        layout.addLayout(pick)
        self._mic_meter = QProgressBar()
        self._mic_meter.setRange(0, 100)
        self._mic_meter.setTextVisible(False)
        self._mic_meter.setFixedHeight(12)
        self._mic_meter.setAccessibleName("Microphone level")
        layout.addWidget(self._mic_meter)
        test = QHBoxLayout()
        self._mic_test_btn = _button("Test: say \"Hello Nikki\"")
        self._mic_test_btn.clicked.connect(self._on_test_mic)
        test.addWidget(self._mic_test_btn)
        self._mic_result = QLabel()
        self._mic_result.hide()
        test.addWidget(self._mic_result)
        test.addStretch()
        layout.addLayout(test)
        layout.addWidget(_muted(
            "I only listen after you click me or press the hotkey. By default Google's speech service turns your "
            "words into text over the internet. You can switch to speech recognition on this PC in the Hub, Devices."))
        layout.addStretch()
        return page

    def _page_downloads(self) -> QWidget:
        page, layout = self._page(
            "Download what I need",
            "These come straight from their publishers and are installed on this PC. You can keep going while they download.")
        self._download_box = QVBoxLayout()
        layout.addLayout(self._download_box)
        self._catalog_note = _muted("Checking what's already on this PC…")
        layout.addWidget(self._catalog_note)
        row = QHBoxLayout()
        self._download_total = _muted("")
        row.addWidget(self._download_total, 1)
        self._pause_btn = _button("Pause")
        self._pause_btn.clicked.connect(self._on_pause)
        self._pause_btn.hide()
        row.addWidget(self._pause_btn)
        layout.addLayout(row)

        from nikki.core import resources

        self._low_ram = resources.tiny_machine()
        layout.addWidget(section("Another AI brain"))
        self._brain_row = Row("brain", "purple", "AI brain", "Checking…")
        key_btn = self._brain_row.trail(_button("Add a cloud key"))
        key_btn.clicked.connect(self._on_add_key)
        key_btn.setVisible(self._open_setup is not None)
        layout.addLayout(group([self._brain_row]))
        layout.addWidget(_muted(
            f"This PC has {resources.total_ram_gb():.0f} GB of memory, so a cloud key works better here than a brain on the PC."
            if self._low_ram else
            "Commands like timers, music and opening apps work without a brain. Free conversation needs one: "
            "the on-device brain above, or a cloud key."))
        layout.addStretch()
        return page

    def _page_ready(self) -> QWidget:
        from nikki.interaction import talk_hotkey

        spec = talk_hotkey.spec_from_env()
        hotkey = talk_hotkey.display(spec) if spec else ""
        page, layout = self._page("You're all set", "Here's how to talk to me.")
        rows = [Row("talk", "green", "Click me", "Wait for the listening glow, then speak.")]
        if hotkey:
            rows.append(Row("keyboard", "blue", f"Press {hotkey}", "Works from any app."))
        rows.append(Row("chat", "purple", "Type instead", "Double-click me, or use Chat in the Hub."))
        self._ready_downloads = Row("download", "blue", "Still downloading", "")
        layout.addLayout(group([self._ready_downloads]))
        self._ready_downloads.hide()
        layout.addLayout(group(rows))
        layout.addWidget(section("Try saying"))
        layout.addLayout(group([
            Row("", "", "\"Hi Nikki, what can you do?\""),
            Row("", "", "\"Set a timer for 5 minutes\""),
            Row("", "", "\"Play some music\""),
        ]))
        hub = SwitchRow("home", "grey", "Open the Nikki Hub when Nikki starts", "Settings, chat and help in one window.")
        self._open_hub_box = hub.switch
        self._open_hub_box.setChecked(os.getenv("NIKKI_OPEN_APP", "true").strip().lower() in ("1", "true", "yes", "on"))
        layout.addLayout(group([hub]))
        layout.addWidget(_muted("Run this setup again any time from the Hub's Help tab."))
        layout.addStretch()
        return page

    def _go(self, index: int) -> None:
        index = max(0, min(index, self._stack.count() - 1))
        previous = self._stack.currentIndex()
        if previous == self.PERMISSIONS and index != previous:
            self._save_access()
        self._stack.setCurrentIndex(index)
        self._step_lbl.setText(f"{index + 1} of {self._stack.count()} · {self.PAGE_TITLES[index]}")
        for i, bar in enumerate(self._step_bars):
            bar.setValue(1 if i <= index else 0)
        self._back_btn.setVisible(index > 0)
        self._skip_btn.setVisible(index < self.READY)
        self._stop_meter()
        if index == self.PERMISSIONS:
            self._sync_windows_rows()
        elif index == self.MICROPHONE:
            self._fill_mics()
            self._start_meter()
        elif index == self.DOWNLOADS:
            self._load_catalog()
            self._check_brain()
        self._refresh_live()
        self._next_btn.setFocus() if index != self.WELCOME else self._name_edit.setFocus()

    def _on_next(self) -> None:
        index = self._stack.currentIndex()
        if index == self.READY:
            self._finish()
        elif index == self.DOWNLOADS and self._to_download():
            self._start_downloads()
        else:
            self._go(index + 1)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)

    def _set_access(self, keys) -> None:
        for key, box in self._access_boxes.items():
            box.setChecked(key in keys)

    def _save_access(self) -> None:
        perms = permissions.get_all_permissions()
        perms.update({key: box.isChecked() for key, box in self._access_boxes.items()})
        try:
            permissions.save_permissions(perms)
        except OSError as exc:
            print(f"Nikki: couldn't save permissions ({exc})", flush=True)

    def _allow_mic(self) -> None:
        self._access_boxes["mic_access"].setChecked(True)
        self._save_access()
        self._fill_mics()
        self._start_meter()

    def _windows_fix_row(self, layout: QVBoxLayout, device: str) -> Row:
        name = "microphone" if device == windows_privacy.MICROPHONE else "camera"
        row = Row("warning", "orange", f"Windows is blocking the {name}", "")
        open_btn = row.trail(_button("Open Windows Settings", "primary"))
        open_btn.clicked.connect(lambda: self._open_windows_settings(device))
        row.hide()
        layout.addLayout(group([row]))
        return row

    def _sync_windows_rows(self) -> None:
        for row, device, key in ((self._mic_fix, windows_privacy.MICROPHONE, "mic_access"),
                                 (self._camera_fix, windows_privacy.CAMERA, "camera_access")):
            status = self._windows_status(device)
            blocked = (self._access_boxes[key].isChecked()
                       and status not in (windows_privacy.ALLOWED, windows_privacy.UNKNOWN))
            if blocked:
                row.sub.setText(windows_privacy.explain(device, status))
                row.sub.show()
            if row.isHidden() == blocked:
                row.setVisible(blocked)

    def _sync_mic_ui(self) -> None:
        allowed = self._access_boxes["mic_access"].isChecked()
        self._mic_off.setVisible(not allowed)
        self._mic_combo.setEnabled(allowed)
        self._mic_test_btn.setEnabled(allowed)
        self._sync_windows_rows()

    def _fill_mics(self) -> None:
        from nikki.interaction import stt

        current = self._mic_combo.currentData() or os.getenv("NIKKI_MIC", "").strip()
        self._mic_combo.blockSignals(True)
        self._mic_combo.clear()
        default = "Windows default microphone" if sys.platform == "win32" else "System default microphone"
        self._mic_combo.addItem(default, "")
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
        if not self._access_boxes["mic_access"].isChecked() or os.environ.get("PYTEST_CURRENT_TEST"):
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
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_onboarding:739", _nikki_exc)
        self._mic_meter.setValue(0)

    def _poll_level(self) -> None:
        if self._level_meter is not None and self._level_meter.is_running:
            self._mic_meter.setValue(min(int(self._level_meter.level * 100), 100))

    def _on_test_mic(self) -> None:
        from nikki.interaction import stt

        self._mic_test_btn.setEnabled(False)
        _chip(self._mic_result, "busy", "Listening…")

        def run() -> None:
            try:
                text = stt.listen(phrase_time_limit=3.0, timeout=3.0)
                status = getattr(stt, "last_status", "")
                if text:
                    level, msg = "ok", f"I heard: \"{text}\""
                elif status == "blocked":
                    level, msg = "warn", "Windows is blocking the microphone"
                elif status == "no_mic":
                    level, msg = "warn", "That microphone won't open. Pick another one"
                elif status == "network":
                    level, msg = "warn", "The microphone works, but the internet is down"
                else:
                    level, msg = "warn", "I didn't catch any words. Try a bit louder"
            except Exception as exc:
                level, msg = "warn", f"The test failed: {exc}"
            self._signals.mic_tested.emit(level, msg)

        threading.Thread(target=run, name="onboarding-mic-test", daemon=True).start()

    def _on_mic_tested(self, level: str, msg: str) -> None:
        _chip(self._mic_result, level, msg)
        self._sync_mic_ui()

    def _load_catalog(self) -> None:
        if self._catalog_asked:
            return
        self._catalog_asked = True

        def run() -> None:
            try:
                items = setup_downloads.catalog()
                ready = {item.key: setup_downloads.is_ready(item.key) for item in items}
            except Exception as exc:
                self._signals.catalog_loaded.emit([], str(exc))
                return
            self._signals.catalog_loaded.emit(items, ready)

        threading.Thread(target=run, name="onboarding-catalog", daemon=True).start()

    def _show_catalog(self, items, ready) -> None:
        if not items:
            self._catalog_asked = False
            self._catalog_note.setText(f"I couldn't check the downloads ({ready}). Go back and try again.")
            return
        self._catalog_note.hide()
        for item in items:
            row = _DownloadRow(item, ready.get(item.key, False))
            row.switch.toggled.connect(lambda _on: self._refresh_live())
            row.retry.clicked.connect(lambda _checked=False, key=item.key: self._downloads.start([key]))
            self._download_rows[item.key] = row
        if self._access_boxes["camera_access"].isChecked() and "camera" in self._download_rows:
            self._download_rows["camera"].switch.setChecked(True)
        self._download_box.addLayout(group(list(self._download_rows.values())))
        self._refresh_live()

    def _to_download(self) -> list[str]:
        """Chosen, not here yet and not already on its way."""
        moving = {key for key, p in self._downloads.snapshot().items() if p.status in setup_downloads.ACTIVE
                  or p.status in (setup_downloads.PAUSED, setup_downloads.ERROR)}
        return [key for key, row in self._download_rows.items() if row.wanted() and key not in moving]

    def _start_downloads(self) -> None:
        self._downloads.start(self._to_download())
        self._refresh_live()

    def _on_pause(self) -> None:
        if self._downloads.busy():
            self._downloads.pause()
        else:
            self._downloads.resume()
        self._refresh_live()

    def _refresh_live(self) -> None:
        index = self._stack.currentIndex()
        if index in (self.PERMISSIONS, self.MICROPHONE):
            self._sync_windows_rows()
        progress = self._downloads.snapshot()
        for key, row in self._download_rows.items():
            row.show_progress(progress.get(key, setup_downloads.Progress()))
        busy = self._downloads.busy()
        paused = any(p.status == setup_downloads.PAUSED for p in progress.values())
        self._pause_btn.setVisible(busy or paused)
        self._pause_btn.setText("Pause" if busy else "Resume")
        chosen = self._to_download()
        size = sum(self._download_rows[key].item.size_mb for key in chosen) * 10**6
        self._download_total.setText(f"{size_text(size)} to download" if size else "")
        moving = [p for p in progress.values() if p.status in setup_downloads.ACTIVE]
        self._ready_downloads.setVisible(bool(moving))
        if moving:
            done, total = sum(p.done for p in moving), sum(p.total for p in moving)
            self._ready_downloads.sub.setText(
                (f"{size_text(done)} of {size_text(total)}. " if total else "")
                + "This carries on after you finish. I'll tell you when it's done.")
            self._ready_downloads.sub.show()
        label = "Finish" if index == self.READY else "Continue"
        if index == self.DOWNLOADS and chosen:
            label = f"Download {size_text(size)}" if size else "Turn on"
        self._next_btn.setText(label)

    def _check_brain(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return

        def run() -> None:
            try:
                state, line = brain_state()
            except Exception as exc:
                state, line = BRAIN_NONE, f"Couldn't check the brain ({exc}). Basic mode still works."
            self._signals.brain_checked.emit(state, line)

        threading.Thread(target=run, name="onboarding-brain-check", daemon=True).start()

    def _on_brain_checked(self, _state: str, line: str) -> None:
        self._brain_row.sub.setText(line)
        self._brain_row.sub.show()

    def _on_add_key(self) -> None:
        if self._open_setup is not None:
            self._open_setup()
            self._check_brain()

    def collect(self) -> dict:
        choices = {
            "permissions": {key: box.isChecked() for key, box in self._access_boxes.items()},
            "open_hub_on_start": self._open_hub_box.isChecked(),
            "name": self._name_edit.text().strip(),
            "city": self._city_edit.text().strip(),
        }
        if self._mic_combo.count():
            choices["mic"] = self._mic_combo.currentData() or ""
        return choices

    def _finish(self) -> None:
        self.choices = self.collect()
        finish(self.choices, memory=self._memory)
        ui_setup.mark_done(ui_setup.SETUP_MARKER)
        self.accept()

    def _on_skip(self) -> None:
        self.reject()

    def done(self, result: int) -> None:
        self._refresh_timer.stop()
        self._stop_meter()
        super().done(result)

    def reject(self) -> None:
        permissions.mark_prompted()
        if not ONBOARDING_MARKER.exists():
            mark_onboarded()
        if ui_setup.needs_setup(ui_setup.SETUP_MARKER):
            ui_setup.mark_done(ui_setup.SETUP_MARKER)
        super().reject()
