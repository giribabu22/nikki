"""The Hub's Devices page: microphone, speaker and camera as One UI rows,
with a live sound meter and a camera preview card."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from nikki.core import settings
from nikki.ui.ui_material import M, glyph_icon
from nikki.ui.ui_rows import Row, SwitchRow, group, repolish, scroll_page, section


def _button(text: str, variant: str = "", icon: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    if variant:
        button.setProperty("variant", variant)
    if icon:
        color = M["on_primary"] if variant == "primary" else M["primary"] if variant == "text" else M["on_sc"]
        button.setIcon(glyph_icon(icon, color, 16))
    return button


def _combo_row(icon: str, tone: str, title: str, sub: str, combo: QComboBox, *extra: QWidget) -> Row:
    row = Row(icon, tone, title, sub)
    combo.setMinimumWidth(280)
    row.trail(combo)
    for widget in extra:
        row.trail(widget)
    return row


def set_preview_running(button: QPushButton, running: bool) -> None:
    button.setText("Stop preview" if running else "Start preview")
    button.setProperty("variant", "danger" if running else "primary")
    repolish(button)


def _microphone(win, col: QVBoxLayout) -> None:
    col.addWidget(section("Microphone"))
    win._mic_combo = QComboBox()
    win._mic_combo.currentIndexChanged.connect(win._on_mic_device_changed)
    refresh = _button("", "text", "sync")
    refresh.setToolTip("Look for microphones and speakers again")
    refresh.setAccessibleName("Refresh devices")
    refresh.clicked.connect(win._refresh_mic_devices)
    mic = _combo_row("mic", "green", "Microphone", "The one you talk into", win._mic_combo, refresh)
    win._stt_backend_combo = QComboBox()
    win._stt_backend_combo.addItems(["On this PC (private, works offline)", "Google online (needs internet)"])
    win._stt_backend_combo.currentIndexChanged.connect(win._on_stt_backend_changed)
    stt = _combo_row("talk", "blue", "Speech recognition", "Where your words become text", win._stt_backend_combo)
    col.addLayout(group([mic, stt]))

    card = QFrame()
    card.setObjectName("card")
    inner = QVBoxLayout(card)
    inner.setContentsMargins(24, 18, 24, 20)
    inner.setSpacing(12)
    top = QHBoxLayout()
    title = QLabel("Test your microphone")
    title.setObjectName("cardTitle")
    top.addWidget(title)
    top.addStretch()
    win._test_mic_btn = _button("Test for 3 seconds", "primary", "mic")
    win._test_mic_btn.clicked.connect(win._on_test_microphone)
    top.addWidget(win._test_mic_btn)
    inner.addLayout(top)
    win._mic_meter = QProgressBar()
    win._mic_meter.setRange(0, 100)
    win._mic_meter.setValue(0)
    win._mic_meter.setTextVisible(False)
    win._mic_meter.setFixedHeight(10)
    win._mic_meter.setAccessibleName("Sound level")
    inner.addWidget(win._mic_meter)
    win._test_mic_result = QLabel("Press Test and say something. The bar moves when Nikki hears you.")
    win._test_mic_result.setObjectName("rowSub")
    win._test_mic_result.setWordWrap(True)
    inner.addWidget(win._test_mic_result)
    col.addWidget(card)


def _speaker(win, col: QVBoxLayout) -> None:
    col.addWidget(section("Speaker"))
    win._speaker_combo = QComboBox()
    win._speaker_combo.currentIndexChanged.connect(win._on_speaker_changed)
    play = _button("Play", "text", "speaker")
    play.setToolTip("Hear Nikki's voice on this speaker")
    play.clicked.connect(win._on_test_voice)
    col.addLayout(group([_combo_row("speaker", "pink", "Speaker", "Where Nikki's voice plays", win._speaker_combo, play)]))


def _camera(win, col: QVBoxLayout) -> None:
    from nikki.ui.ui_app_window import _CameraPreviewWidget

    col.addWidget(section("Camera"))
    card = QFrame()
    card.setObjectName("card")
    inner = QVBoxLayout(card)
    inner.setContentsMargins(20, 20, 20, 20)
    inner.setSpacing(14)
    win._cam_preview = _CameraPreviewWidget()
    win._cam_preview.setFixedHeight(300)
    inner.addWidget(win._cam_preview, 1)
    buttons = QHBoxLayout()
    buttons.setSpacing(10)
    win._cam_preview_btn = _button("Start preview", "primary", "camera")
    win._cam_preview_btn.clicked.connect(win._toggle_camera_preview)
    buttons.addWidget(win._cam_preview_btn)
    rescan = _button("Look for cameras", "text", "sync")
    rescan.clicked.connect(win._refresh_camera_devices)
    buttons.addWidget(rescan)
    buttons.addStretch()
    inner.addLayout(buttons)
    col.addWidget(card)

    win._cam_combo = QComboBox()
    win._cam_combo.currentIndexChanged.connect(win._on_camera_device_changed)
    win._cam_backend_combo = QComboBox()
    for label, code in (
        ("Standard (recommended)", "dshow"),
        ("Modern Windows", "msmf"),
        ("Automatic", "any"),
    ):
        win._cam_backend_combo.addItem(label, code)
    saved = settings.get_str("NIKKI_CAMERA_BACKEND").lower()
    saved_idx = win._cam_backend_combo.findData(saved)
    if saved_idx >= 0:
        win._cam_backend_combo.setCurrentIndex(saved_idx)
    win._cam_backend_combo.currentTextChanged.connect(win._on_camera_backend_changed)
    col.addLayout(group([
        _combo_row("camera", "orange", "Camera", "Optional. Nikki only looks when you ask.", win._cam_combo),
        _combo_row("settings", "grey", "Camera driver", "Only change this if your camera preview looks black", win._cam_backend_combo),
    ]))

    col.addWidget(section("What Nikki does with the camera"))
    win._gesture_chk = QCheckBox()
    win._gesture_chk.toggled.connect(win._on_toggle_gesture_control)
    win._presence_chk = QCheckBox()
    win._presence_chk.toggled.connect(win._on_toggle_presence)
    win._proactive_chk = QCheckBox()
    win._proactive_chk.toggled.connect(win._on_toggle_proactive_vision)
    col.addLayout(group([
        SwitchRow("hand", "teal", "Gesture control", "Control Nikki with head and hand gestures", switch=win._gesture_chk),
        SwitchRow("person", "purple", "Say hi when I sit down", "She greets you when you come back to the PC", switch=win._presence_chk),
        SwitchRow("screen", "blue", "Watch for errors on screen", "She offers help when something breaks", switch=win._proactive_chk),
    ]))


_PACK_ICONS = {"camera": ("camera", "orange"), "gestures": ("hand", "teal")}


def _pack_status(name: str, installed: bool | None = None) -> str:
    from nikki.core import packs

    pack = packs.PACKS[name]
    if installed is None:
        installed = packs.installed(name)
    if installed:
        return f"Installed. Used for {pack.purpose}."
    return f"Not downloaded (about {packs.download_mb(name)} MB). Used for {pack.purpose}."


def _addons(win, col: QVBoxLayout) -> None:
    from nikki.core import packs
    from nikki.ui import ui_packs

    col.addWidget(section("Optional extras"))
    rows = []
    win._pack_rows = {}
    updaters = []
    for name, pack in packs.PACKS.items():
        if name not in _PACK_ICONS:
            continue
        icon, tone = _PACK_ICONS.get(name, ("download", "grey"))
        row = Row(icon, tone, pack.title, "Checking…")
        button = _button("Download", "text", "download")
        button.setVisible(False)

        def refresh(_ok=True, _msg="", name=name, row=row, button=button) -> None:
            installed = packs.installed(name)
            row.sub.setText(_pack_status(name, installed))
            button.setVisible(not installed)
            button.setEnabled(True)

        def start(_checked=False, name=name, row=row, button=button, refresh=refresh) -> None:
            button.setEnabled(False)
            row.sub.setText("Downloading…")
            ui_packs.download(name, refresh)

        button.clicked.connect(start)
        row.trail(button)
        win._pack_rows[name] = row
        rows.append(row)
        updaters.append(refresh)
    col.addLayout(group(rows))

    def _populate() -> None:
        for fn in updaters:
            fn()

    populate_timer = QTimer(win._pack_rows[next(iter(win._pack_rows))] if win._pack_rows else None)
    populate_timer.setSingleShot(True)
    populate_timer.timeout.connect(_populate)
    populate_timer.start(0)


def build(win) -> QWidget:
    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 0, 10, 16)
    col.setSpacing(8)
    _microphone(win, col)
    col.addSpacing(8)
    _speaker(win, col)
    col.addSpacing(8)
    _camera(win, col)
    col.addSpacing(8)
    _addons(win, col)
    col.addStretch()
    return scroll_page(body)
