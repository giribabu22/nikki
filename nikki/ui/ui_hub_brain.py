"""The Hub's AI Brain page: how Nikki thinks, remembers, speaks and listens,
as One UI cards. Builds the same widgets the app window's handlers drive."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from nikki.ui.ui_material import M, IconBadge, glyph_icon
from nikki.ui.ui_rows import Row, SwitchRow, group, regroup, scroll_page, section

PROVIDERS = (
    "Ollama: free and private, on this PC (recommended)",
    "LM Studio: if you already use it",
    "Google Gemini: cloud, needs a free API key",
    "Other AI server",
    "Built-in brain (experimental)",
)

QUICK_MODELS = (
    ("_btn_dl_smol", "SmolLM2 · 390 MB", "smollm2:360m-instruct-q8_0", "The lightest and fastest model"),
    ("_btn_dl_llama", "Llama 3.2 · 2 GB", "llama3.2:3b", "Fast and smart, a good fit for Nikki"),
    ("_btn_dl_qwen", "Qwen 2.5 · 1.9 GB", "qwen2.5:3b", "Strong at many languages"),
    ("_btn_dl_deepseek", "DeepSeek R1 · 1.1 GB", "deepseek-r1:1.5b", "A small reasoning model"),
)


def _button(text: str, variant: str = "", icon: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    if variant:
        button.setProperty("variant", variant)
    if icon:
        color = M["on_primary"] if variant == "primary" else M["primary"] if variant == "text" else M["on_sc"]
        button.setIcon(glyph_icon(icon, color, 16))
    return button


def _field_row(icon: str, tone: str, title: str, field: QWidget, *extra: QWidget) -> Row:
    row = Row(icon, tone, title)
    field.setMinimumWidth(260)
    row.trail(field)
    for widget in extra:
        row.trail(widget)
    return row


def _progress() -> QProgressBar:
    bar = QProgressBar()
    bar.setTextVisible(False)
    bar.setFixedHeight(8)
    bar.setVisible(False)
    return bar


def _box(layout) -> QWidget:
    holder = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    holder.setLayout(layout)
    return holder


def _hero(win) -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    line = QHBoxLayout(card)
    line.setContentsMargins(24, 20, 20, 20)
    line.setSpacing(16)
    line.addWidget(IconBadge("brain", "purple", 52))
    col = QVBoxLayout()
    col.setSpacing(4)
    title = QLabel("Nikki's AI brain")
    title.setObjectName("rowTitle")
    title.setStyleSheet("font-size: 19px; font-weight: 600;")
    win._hub_overview_lbl = QLabel("Choose how Nikki thinks, speaks and listens. Private options run on this PC.")
    win._hub_overview_lbl.setObjectName("rowSub")
    win._hub_overview_lbl.setWordWrap(True)
    col.addWidget(title)
    col.addWidget(win._hub_overview_lbl)
    line.addLayout(col, 1)
    refresh = _button("Refresh", "text", "sync")
    refresh.setToolTip("Check every part again")
    refresh.clicked.connect(win._check_all_model_statuses)
    line.addWidget(refresh, 0, Qt.AlignVCenter)
    return card


def _ollama_card(win) -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    col = QVBoxLayout(card)
    col.setContentsMargins(20, 16, 20, 18)
    col.setSpacing(12)
    top = QHBoxLayout()
    top.setSpacing(12)
    top.addWidget(IconBadge("flash", "green", 40))
    win._ollama_status_lbl = QLabel("Ollama: checking…")
    win._ollama_status_lbl.setObjectName("rowTitle")
    win._ollama_status_lbl.setWordWrap(True)
    top.addWidget(win._ollama_status_lbl, 1)
    win._start_ollama_btn = _button("Start Ollama", "primary")
    win._start_ollama_btn.setToolTip("Start the Ollama service on this PC")
    win._start_ollama_btn.clicked.connect(win._on_start_ollama_clicked)
    top.addWidget(win._start_ollama_btn)
    win._download_ollama_site_btn = _button("Install Ollama", "primary", "download")
    win._download_ollama_site_btn.setToolTip("Download the free Ollama installer")
    url = "https://ollama.com/download/OllamaSetup.exe" if sys.platform == "win32" else "https://ollama.com/download"
    win._download_ollama_site_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
    win._download_ollama_site_btn.hide()
    top.addWidget(win._download_ollama_site_btn)
    col.addLayout(top)

    pick = QLabel("Add a model with one click")
    pick.setObjectName("rowSub")
    col.addWidget(pick)
    chips = QHBoxLayout()
    chips.setSpacing(8)
    for attr, label, tag, tip in QUICK_MODELS:
        chip = QPushButton(label)
        chip.setProperty("chip", "true")
        chip.setIcon(glyph_icon("download", M["onv"], 16))
        chip.setCursor(Qt.PointingHandCursor)
        chip.setToolTip(tip)
        chip.clicked.connect(lambda _=False, t=tag: win._on_quick_download_model(t))
        setattr(win, attr, chip)
        chips.addWidget(chip)
    chips.addStretch()
    col.addLayout(chips)
    win._ollama_dl_progress = _progress()
    col.addWidget(win._ollama_dl_progress)
    win._ollama_dl_status_lbl = QLabel("")
    win._ollama_dl_status_lbl.setObjectName("rowSub")
    win._ollama_dl_status_lbl.setVisible(False)
    col.addWidget(win._ollama_dl_status_lbl)
    return card


def _thinking(win, col: QVBoxLayout) -> None:
    col.addWidget(section("Thinking"))
    win._llm_provider_combo = QComboBox()
    win._llm_provider_combo.addItems(PROVIDERS)
    win._llm_provider_combo.currentIndexChanged.connect(win._on_llm_provider_changed)
    provider = _field_row("brain", "purple", "Brain", win._llm_provider_combo)
    provider.sub.setText("Where Nikki thinks: on this PC, or in the cloud with a key")
    provider.sub.show()
    col.addLayout(group([provider]))

    win._ollama_card = _ollama_card(win)
    col.addWidget(win._ollama_card)

    win._llm_model_input = QLineEdit()
    win._llm_model_input.setPlaceholderText("e.g. llama3.2:3b or gemini-2.5-flash")
    win._detect_models_btn = _button("Pick", "text", "search")
    win._detect_models_btn.setToolTip("Find the models installed in Ollama or LM Studio")
    win._detect_models_btn.clicked.connect(win._on_fetch_local_models)
    model = _field_row("chat", "blue", "Model", win._llm_model_input, win._detect_models_btn)

    win._api_key_input = QLineEdit()
    win._api_key_input.setEchoMode(QLineEdit.Password)
    win._api_key_input.setPlaceholderText("Not needed for Ollama")
    win._get_key_btn = _button("Get a free key", "text", "open")
    win._get_key_btn.setToolTip("Open Google AI Studio to get a free Gemini key")
    win._get_key_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://aistudio.google.com/app/apikey")))
    key = _field_row("lock", "orange", "API key", win._api_key_input, win._get_key_btn)

    win._response_length_combo = QComboBox()
    win._response_length_combo.addItem("Short (1-2 sentences)", "short")
    win._response_length_combo.addItem("Medium", "balanced")
    win._response_length_combo.addItem("Detailed", "detailed")
    win._response_length_combo.activated.connect(
        lambda _i: win._persist_env_value("NIKKI_RESPONSE_LENGTH", win._response_length_combo.currentData() or "short"))
    length = _field_row("note", "teal", "Reply length", win._response_length_combo)

    win._llm_url_input = QLineEdit()
    win._llm_url_input.setPlaceholderText("http://127.0.0.1:11434/v1")
    url = _field_row("open", "grey", "Server address", win._llm_url_input)

    win._llm_backend_combo = QComboBox()
    win._llm_backend_combo.addItem("Use the brain chosen above", "cloud")
    win._llm_backend_combo.addItem("Use the built-in brain", "local")
    win._llm_backend_combo.addItem("Brain above, built-in as backup", "hybrid")
    backup = _field_row("shield", "grey", "Backup brain", win._llm_backend_combo)

    builtin = Row("flash", "pink", "Built-in brain", "Built-in brain: off")
    win._local_brain_status_lbl = builtin.sub
    win._toggle_local_brain_btn = builtin.trail(_button("Start"))
    win._toggle_local_brain_btn.clicked.connect(win._on_toggle_local_brain)

    win._advanced_chk = QCheckBox()
    advanced = SwitchRow("settings", "grey", "Advanced settings",
                         "Server address, backup brain and extra components", switch=win._advanced_chk)

    rows = [model, key, length, url, backup, builtin, advanced]
    win._brain_rows = rows
    col.addLayout(group(rows))
    win._advanced_widgets = [url, win._llm_url_input, backup]
    win._builtin_brain_widgets = [builtin]

    actions = QHBoxLayout()
    actions.setSpacing(10)
    win._test_llm_btn = _button("Test", "", "sync")
    win._test_llm_btn.clicked.connect(win._on_test_llm_connection)
    win._save_llm_btn = _button("Save", "primary", "check")
    win._save_llm_btn.clicked.connect(win._on_save_llm_config)
    win._llm_feedback_lbl = QLabel("Choose a brain, then press Test and Save.")
    win._llm_feedback_lbl.setObjectName("rowSub")
    win._llm_feedback_lbl.setWordWrap(True)
    actions.addWidget(win._llm_feedback_lbl, 1)
    actions.addWidget(win._test_llm_btn)
    actions.addWidget(win._save_llm_btn)
    col.addLayout(actions)

    win._advanced_chk.toggled.connect(lambda _on: win._apply_advanced())
    win._llm_provider_combo.currentIndexChanged.connect(lambda _i: win._apply_advanced())


def _status_row(icon: str, tone: str, title: str, status: str) -> Row:
    row = Row(icon, tone, title, status)
    row.sub.setAttribute(Qt.WA_TransparentForMouseEvents, False)
    return row


def _memory(win, col: QVBoxLayout) -> None:
    col.addWidget(section("Memory"))
    win._embed_recall_chk = QCheckBox()
    win._embed_recall_chk.setChecked(os.getenv("NIKKI_EMBED_RECALL", "false").strip().lower() == "true")
    win._embed_recall_chk.toggled.connect(lambda val: win._persist_env_toggle("NIKKI_EMBED_RECALL", val))
    recall = SwitchRow("history", "purple", "Recall past conversations",
                       "Runs privately on this PC", switch=win._embed_recall_chk)
    model = _status_row("download", "blue", "Memory model", "Checking…")
    win._embed_status_lbl = model.sub
    win._embed_download_btn = model.trail(_button("Download · 87 MB"))
    win._embed_download_btn.clicked.connect(win._on_download_embed_model)
    col.addLayout(group([recall, model]))


_STT_MODES = (
    ("whisper", "base.en", "cpu", "Local: base.en (CPU, fast)"),
    ("whisper", "small.en", "cpu", "Local: small.en (CPU, clearer)"),
    ("whisper", "small.en", "cuda", "Local: small.en (GPU, fast & clear)"),
    ("whisper", "medium.en", "cuda", "Local: medium.en (GPU, most accurate)"),
    ("google", "", "", "Cloud: Google Web Speech"),
)


def stt_mode_index() -> int:
    backend = os.getenv("NIKKI_STT_BACKEND", "google").strip().lower()
    model = os.getenv("NIKKI_STT_MODEL", "base.en").strip()
    device = os.getenv("NIKKI_STT_DEVICE", "cpu").strip().lower()
    if backend == "google":
        return len(_STT_MODES) - 1
    for i, (b, m, d, _l) in enumerate(_STT_MODES):
        if b == "whisper" and m == model and d == device:
            return i
    return 0


_STT_LANGUAGES = (
    ("en", "English"),
    ("en,hi", "English and Hindi"),
    ("en,te", "English and Telugu"),
    ("en,te,hi", "English, Telugu and Hindi"),
    ("auto", "Any language"),
)


def stt_language_index() -> int:
    current = os.getenv("NIKKI_STT_LANGUAGE", "").strip().lower().replace(" ", "") or "en"
    for i, (code, _label) in enumerate(_STT_LANGUAGES):
        if code == current:
            return i
    return -1


def stt_language_status() -> str:
    from nikki.core import language
    from nikki.interaction import stt

    wanted = language.listen_languages(stt.STT_LANGUAGE)
    if language.english_only(wanted):
        return "English only"
    heard = "any language" if wanted is None else ", ".join(language.name(code) for code in wanted)
    engine = "Google" if stt.STT_BACKEND == "google" else f"Whisper {stt.STT_MODEL}"
    return f"Listening for {heard} with {engine}; she answers in the language you use"


def _stt_languages(win) -> Row:
    row = _status_row("chat", "teal", "Languages she understands", stt_language_status())
    win._stt_language_lbl = row.sub
    win._stt_language_combo = QComboBox()
    for _code, label in _STT_LANGUAGES:
        win._stt_language_combo.addItem(label)
    index = stt_language_index()
    if index < 0:
        win._stt_language_combo.addItem(os.getenv("NIKKI_STT_LANGUAGE", "").strip())
        index = win._stt_language_combo.count() - 1
    win._stt_language_combo.setCurrentIndex(index)

    def _on_language(i: int) -> None:
        if i < 0 or i >= len(_STT_LANGUAGES):
            return
        persist = getattr(win, "_persist_env_value", None)
        if persist is not None:
            persist("NIKKI_STT_LANGUAGE", _STT_LANGUAGES[i][0])
        from nikki.interaction import stt

        stt.reload_config()
        row.sub.setText(stt_language_status())

    win._stt_language_combo.currentIndexChanged.connect(_on_language)
    row.trail(win._stt_language_combo)
    return row


def _voice(win, col: QVBoxLayout) -> None:
    col.addWidget(section("Speaking and listening"))
    voice = _status_row("speaker", "pink", "Nikki's voice", "Checking…")
    win._tts_status_lbl = voice.sub
    win._tts_download_btn = voice.trail(_button("Download"))
    win._tts_download_btn.clicked.connect(win._on_download_tts)
    win._tts_test_btn = voice.trail(_button("Test", "text", "speaker"))
    win._tts_test_btn.clicked.connect(win._on_test_voice)
    stt_row = _status_row("mic", "green", "Understanding your speech", "Checking…")
    win._stt_status_lbl = stt_row.sub
    win._stt_mode_combo = QComboBox()
    for _b, _m, _d, label in _STT_MODES:
        win._stt_mode_combo.addItem(label)
    win._stt_mode_combo.setCurrentIndex(stt_mode_index())

    def _on_stt_mode(i: int) -> None:
        if i < 0 or i >= len(_STT_MODES):
            return
        b, m, d, label = _STT_MODES[i]
        persist = getattr(win, "_persist_env_value", None)
        if persist is not None:
            persist("NIKKI_STT_BACKEND", b)
            if m:
                persist("NIKKI_STT_MODEL", m)
            if d:
                persist("NIKKI_STT_DEVICE", d)
        from nikki.interaction import stt

        stt.reload_config()
        sync = getattr(win, "_sync_stt_widgets", None)
        if callable(sync):
            sync()
        win._stt_status_lbl.setText(f"Switched to {label}")

    win._stt_mode_combo.currentIndexChanged.connect(_on_stt_mode)
    stt_row.trail(win._stt_mode_combo)
    win._stt_download_btn = stt_row.trail(_button("Download"))
    win._stt_download_btn.clicked.connect(win._on_download_stt)
    col.addLayout(group([voice, stt_row, _stt_languages(win)]))
    win._tts_progress = _progress()
    win._stt_progress = _progress()
    col.addWidget(win._tts_progress)
    col.addWidget(win._stt_progress)
    note = QLabel("Your voice is turned into text on this PC and never sent online. "
                  "Until her voice is downloaded, Nikki uses the Windows voice.")
    note.setObjectName("rowSub")
    note.setWordWrap(True)
    col.addWidget(note)


def _extras(win, col: QVBoxLayout) -> QWidget:
    box = QVBoxLayout()
    box.setSpacing(8)
    box.addWidget(section("Extra components"))
    deps = _status_row("repair", "orange", "Missing components", "Ready")
    deps.sub.setText("Only needed if Nikki says something is missing. No typing commands.")
    win._deps_status_lbl = deps.sub
    install = deps.trail(_button("Install", "primary"))
    install.clicked.connect(win._on_run_bootstrapper)
    box.addLayout(group([deps]))
    win._deps_progress = _progress()
    box.addWidget(win._deps_progress)
    holder = _box(box)
    col.addWidget(holder)
    return holder


def _hardware_tip(col: QVBoxLayout) -> None:
    from nikki.ai import ollama_manager

    rec = ollama_manager.get_hardware_recommendation()
    tip = Row("bulb", "gold", f"Best for this PC: {rec['title']}", rec["reason"])
    col.addLayout(group([tip]))


def build(win) -> QWidget:
    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 0, 10, 16)
    col.setSpacing(8)
    col.addWidget(_hero(win))
    _hardware_tip(col)
    col.addSpacing(8)
    _thinking(win, col)
    col.addSpacing(8)
    from nikki.ui import ui_hub_runtime

    ui_hub_runtime.add_section(win, col)
    col.addSpacing(8)
    from nikki.ui import ui_hub_routing

    ui_hub_routing.add_section(win, col)
    col.addSpacing(8)
    _memory(win, col)
    col.addSpacing(8)
    _voice(win, col)
    col.addSpacing(8)
    win._advanced_widgets.append(_extras(win, col))
    col.addStretch()
    win._apply_advanced()
    return scroll_page(body)


def regroup_rows(win) -> None:
    rows = getattr(win, "_brain_rows", None)
    if rows:
        regroup(rows)
