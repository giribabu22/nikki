"""First-run setup (M8): name, home city, an optional AI key and the
privacy switches, without editing .env by hand. Shown once on the first
start (and from the right-click menu's "Setup..."). The name and city also
go straight into semantic memory, so Nikki uses them immediately; the key
and switches are read at startup and apply after a restart.

save_setup() holds the logic and is testable without a window;
SetupDialog is only the form."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from nikki.core import crash_reporter, keystore
from nikki.core.config import DATA_DIR, PROJECT_ROOT, WRITABLE_ROOT
from nikki.core.env_file import read_env, update_env
from nikki.core.save import save_json_atomic
from nikki.ui import theme

SETUP_MARKER = DATA_DIR / "setup_done.json"
ENV_PATH = WRITABLE_ROOT / ".env"
ENV_TEMPLATE = PROJECT_ROOT / ".env.example"
_DEFAULT_NAME = "Boss"


def needs_setup(marker: Path = SETUP_MARKER) -> bool:
    return not Path(marker).exists()


def mark_done(marker: Path = SETUP_MARKER) -> None:
    save_json_atomic(marker, {"done": True, "at": datetime.now().isoformat(timespec="seconds")})


def save_setup(values: dict, state, env_path: Path = ENV_PATH, template: Path = ENV_TEMPLATE,
               marker: Path = SETUP_MARKER, secrets_path: Path | None = None) -> str:
    """Writes the form to .env, teaches semantic memory the name and city,
    marks setup done, and returns what Nikki should say."""
    name = (values.get("name") or "").strip()
    city = (values.get("city") or "").strip()
    key = (values.get("api_key") or "").strip()
    updates = {
        "NIKKI_APP_AWARENESS": "true" if values.get("app_awareness") else "false",
        "NIKKI_PRESENCE_SCAN": "true" if values.get("presence_scan") else "false",
        "NIKKI_PASSIVE_MEMORY": "true" if values.get("learn_from_talk") else "false",
        "NIKKI_ACTIVITY_INSIGHTS": "true" if values.get("activity_insights") else "false",
        "NIKKI_UI_AUTOMATION": "true" if values.get("work_inside_apps") else "false",

    }
    memory = getattr(state, "semantic_memory", None)
    if name:
        updates["NIKKI_OWNER_NAME"] = name
        if memory is not None:
            memory.remember("name", name)
    if city:
        updates["NIKKI_HOME_LOCATION"] = city
        if memory is not None:
            memory.remember("lives_in", city)
    if "calendar_ics" in values:
        updates["NIKKI_CALENDAR_ICS"] = (values.get("calendar_ics") or "").strip()
    if "vision_model" in values:
        updates["NIKKI_VISION_MODEL"] = (values.get("vision_model") or "").strip()
    if "crash_opt_in" in values:
        opt = bool(values.get("crash_opt_in"))
        updates["NIKKI_CRASH_REPORTS"] = "true" if opt else "false"
        crash_reporter.get_reporter().set_opt_in(opt)
    if key:  # blank keeps whatever key is already there
        # Encrypted store first; the plaintext .env is only the fallback
        # for when encryption isn't available.
        updates["NIKKI_LLM_API_KEY"] = "" if keystore.set_secret(keystore.API_KEY, key, secrets_path) else key
    update_env(env_path, updates, template)
    mark_done(marker)
    greeting = f"Thanks, {name}!" if name else "Thanks!"
    return f"{greeting} Saved. The AI key and privacy switches take effect next time I start."


def prefill(current: dict[str, str], key_in_store: bool = False) -> dict:
    """What the form starts with, from the current .env. The key itself is
    never shown -- only whether one is set (in .env or the encrypted store)."""
    name = current.get("NIKKI_OWNER_NAME", "")
    return {
        "name": "" if name == _DEFAULT_NAME else name,
        "city": current.get("NIKKI_HOME_LOCATION", ""),

        "key_is_set": bool(current.get("NIKKI_LLM_API_KEY")) or key_in_store,
        "app_awareness": current.get("NIKKI_APP_AWARENESS", "false").lower() == "true",
        "presence_scan": current.get("NIKKI_PRESENCE_SCAN", "false").lower() == "true",
        "learn_from_talk": current.get("NIKKI_PASSIVE_MEMORY", "false").lower() == "true",
        "activity_insights": current.get("NIKKI_ACTIVITY_INSIGHTS", "false").lower() == "true",
        "work_inside_apps": current.get("NIKKI_UI_AUTOMATION", "false").lower() == "true",
    }


class SetupDialog(QDialog):
    def __init__(self, env_path: Path = ENV_PATH) -> None:
        super().__init__()
        self.setWindowTitle("Nikki Setup & Preferences")
        self.resize(580, 640)

        pal = theme.current()
        env_values = read_env(env_path)
        start = prefill(env_values, key_in_store=bool(keystore.get_secret(keystore.API_KEY)))

        # Widget styling
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {pal.surface_alt};
                color: {pal.text};
                font-family: 'Segoe UI', sans-serif;
            }}
            QTabWidget::pane {{
                border: 1px solid {pal.border};
                border-radius: 8px;
                background-color: {pal.surface};
                padding: 16px;
            }}
            QTabBar::tab {{
                background-color: {pal.control};
                color: {pal.text_muted};
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 8px 18px;
                font-size: 13px;
                font-weight: 600;
                margin-right: 4px;
            }}
            QTabBar::tab:selected {{
                background-color: {pal.accent};
                color: {pal.on_accent};
            }}
            QTabBar::tab:hover:!selected {{
                background-color: {pal.control_hover};
                color: {pal.text};
            }}
            QLineEdit {{
                background-color: {pal.surface_alt};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 6px;
                padding: 8px 12px;
                font-size: 13px;
            }}
            QLineEdit:focus {{
                border: 2px solid {pal.accent};
                background-color: {pal.surface};
            }}
            QLabel {{
                color: {pal.text};
                font-size: 13px;
            }}
            QCheckBox {{
                color: {pal.text};
                font-size: 13px;
                spacing: 8px;
            }}
            QCheckBox::indicator {{
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid {pal.border};
                background-color: {pal.surface_alt};
            }}
            QCheckBox::indicator:checked {{
                background-color: {pal.accent};
                border-color: {pal.accent};
            }}
        """)

        # Main Layout
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(20, 20, 20, 20)
        root_layout.setSpacing(14)

        # Hero Banner
        header = QFrame()
        header.setStyleSheet(f"""
            QFrame {{
                background-color: {pal.surface};
                border: 1px solid {pal.border};
                border-radius: 8px;
                padding: 12px;
            }}
        """)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 8, 12, 8)
        header_layout.setSpacing(14)

        icon_lbl = QLabel("🌸")
        icon_lbl.setStyleSheet("font-size: 32px;")
        header_layout.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Welcome to Nikki")
        title_lbl.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {pal.text};")
        subtitle_lbl = QLabel("Configure your personal desktop companion. All settings can be changed later.")
        subtitle_lbl.setStyleSheet(f"font-size: 12px; color: {pal.text_muted};")
        title_col.addWidget(title_lbl)
        title_col.addWidget(subtitle_lbl)
        header_layout.addLayout(title_col, stretch=1)
        root_layout.addWidget(header)

        # Tab Widget
        tabs = QTabWidget()

        # ==========================================
        # TAB 1: Profile & Schedule
        # ==========================================
        tab_profile = QWidget()
        profile_layout = QVBoxLayout(tab_profile)
        profile_layout.setContentsMargins(10, 14, 10, 14)
        profile_layout.setSpacing(16)

        self._name = QLineEdit(start["name"])
        self._name.setPlaceholderText("What should I call you? (e.g. Alex)")
        name_group = QVBoxLayout()
        name_group.setSpacing(4)
        name_lbl = QLabel("<b>Your Name:</b>")
        name_desc = QLabel("How Nikki greets and addresses you in conversations.")
        name_desc.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")
        name_group.addWidget(name_lbl)
        name_group.addWidget(self._name)
        name_group.addWidget(name_desc)
        profile_layout.addLayout(name_group)

        self._city = QLineEdit(start["city"])
        self._city.setPlaceholderText("e.g. San Francisco, London, Hyderabad")
        city_group = QVBoxLayout()
        city_group.setSpacing(4)
        city_lbl = QLabel("<b>Home City:</b>")
        city_desc = QLabel("Used for live weather forecasts and morning briefings.")
        city_desc.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")
        city_group.addWidget(city_lbl)
        city_group.addWidget(self._city)
        city_group.addWidget(city_desc)
        profile_layout.addLayout(city_group)

        self._calendar = QLineEdit(env_values.get("NIKKI_CALENDAR_ICS", ""))
        self._calendar.setPlaceholderText("Local path to .ics file or webcal / https URL")
        cal_group = QVBoxLayout()
        cal_group.setSpacing(4)
        cal_lbl = QLabel("<b>Calendar Feed (.ics):</b>")
        cal_desc = QLabel("Allows Nikki to remind you of upcoming schedule events.")
        cal_desc.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")
        cal_row = QHBoxLayout()
        cal_row.addWidget(self._calendar, stretch=1)
        browse_btn = QPushButton("Browse...")
        browse_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.control};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 6px;
                padding: 7px 14px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {pal.control_hover};
            }}
        """)
        browse_btn.clicked.connect(self._browse_calendar)
        cal_row.addWidget(browse_btn)
        cal_group.addWidget(cal_lbl)
        cal_group.addLayout(cal_row)
        cal_group.addWidget(cal_desc)
        profile_layout.addLayout(cal_group)
        profile_layout.addStretch(1)

        # ==========================================
        # TAB 2: AI Brain & Vision
        # ==========================================
        tab_ai = QWidget()
        ai_layout = QVBoxLayout(tab_ai)
        ai_layout.setContentsMargins(10, 14, 10, 14)
        ai_layout.setSpacing(16)

        # API Key
        key_group = QVBoxLayout()
        key_group.setSpacing(4)
        key_lbl = QLabel("<b>AI API Key (OpenRouter / OpenAI):</b>")
        self._key = QLineEdit()
        self._key.setEchoMode(QLineEdit.Password)
        self._key.setPlaceholderText(
            "Already configured securely — leave blank to keep it" if start["key_is_set"] else "Enter API key for unlimited AI intelligence"
        )
        key_row = QHBoxLayout()
        key_row.addWidget(self._key, stretch=1)
        self._toggle_key_btn = QPushButton("👁️ Show")
        self._toggle_key_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.control};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 6px;
                padding: 7px 12px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {pal.control_hover};
            }}
        """)
        self._toggle_key_btn.clicked.connect(self._toggle_key_visibility)
        key_row.addWidget(self._toggle_key_btn)

        status_text = "🔒 Stored securely in Windows Credential Store." if start["key_is_set"] else "Saved encrypted locally. Get free keys from openrouter.ai"
        key_desc = QLabel(status_text)
        key_desc.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")

        key_group.addWidget(key_lbl)
        key_group.addLayout(key_row)
        key_group.addWidget(key_desc)
        ai_layout.addLayout(key_group)

        # Vision Model
        vision_group = QVBoxLayout()
        vision_group.setSpacing(4)
        vision_lbl = QLabel("<b>Screen Vision Model:</b>")
        self._vision = QLineEdit(env_values.get("NIKKI_VISION_MODEL", ""))
        self._vision.setPlaceholderText("e.g. meta-llama/llama-3.2-11b-vision-instruct:free")

        vision_desc = QLabel("Powers visual understanding when you say <i>'look at my screen'</i> or click <i>'Look at Screen'</i>.")
        vision_desc.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")

        # Quick preset chips
        presets_layout = QHBoxLayout()
        presets_layout.setSpacing(6)
        presets_lbl = QLabel("Quick Presets:")
        presets_lbl.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {pal.text_muted};")
        presets_layout.addWidget(presets_lbl)

        presets = [
            ("Llama 3.2 11B (Free)", "meta-llama/llama-3.2-11b-vision-instruct:free"),
            ("Gemini 2.0 Flash", "google/gemini-2.0-flash-001"),
            ("Qwen 2.5 VL (Free)", "qwen/qwen-2.5-vl-72b-instruct:free"),
        ]
        chip_style = f"""
            QPushButton {{
                background-color: {pal.control};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 10px;
                padding: 3px 8px;
                font-size: 11px;
            }}
            QPushButton:hover {{
                background-color: {pal.control_hover};
                border-color: {pal.accent};
            }}
        """
        for label, model_id in presets:
            btn = QPushButton(label)
            btn.setStyleSheet(chip_style)
            btn.clicked.connect(lambda _, m=model_id: self._vision.setText(m))
            presets_layout.addWidget(btn)
        presets_layout.addStretch(1)

        vision_group.addWidget(vision_lbl)
        vision_group.addWidget(self._vision)
        vision_group.addLayout(presets_layout)
        vision_group.addWidget(vision_desc)
        ai_layout.addLayout(vision_group)
        ai_layout.addStretch(1)

        # ==========================================
        # TAB 3: Privacy & Permissions
        # ==========================================
        tab_privacy = QWidget()
        scroll = QScrollArea(tab_privacy)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll_content = QWidget()
        privacy_layout = QVBoxLayout(scroll_content)
        privacy_layout.setContentsMargins(4, 4, 4, 4)
        privacy_layout.setSpacing(10)

        card_style = f"""
            QFrame {{
                background-color: {pal.surface_alt};
                border: 1px solid {pal.border};
                border-radius: 6px;
                padding: 8px 10px;
            }}
        """

        def _make_card(checkbox: QCheckBox, desc_text: str) -> QFrame:
            frame = QFrame()
            frame.setStyleSheet(card_style)
            fl = QVBoxLayout(frame)
            fl.setContentsMargins(6, 4, 6, 4)
            fl.setSpacing(2)
            checkbox.setStyleSheet(f"font-weight: 600; color: {pal.text};")
            desc = QLabel(desc_text)
            desc.setWordWrap(True)
            desc.setStyleSheet(f"font-size: 11px; color: {pal.text_muted}; margin-left: 26px;")
            fl.addWidget(checkbox)
            fl.addWidget(desc)
            return frame

        self._apps = QCheckBox("Application Awareness")
        self._apps.setChecked(start["app_awareness"])
        privacy_layout.addWidget(_make_card(
            self._apps,
            "Notice which app you are currently using for smart context (window titles only, no file content saved)."
        ))

        self._presence = QCheckBox("Ambient Presence Detection")
        self._presence.setChecked(start["presence_scan"])
        privacy_layout.addWidget(_make_card(
            self._presence,
            "Notice when you sit down at your PC using lightweight webcam face detection (never saves or transmits pictures)."
        ))

        self._learn = QCheckBox("Conversational Memory & Learning")
        self._learn.setChecked(start["learn_from_talk"])
        privacy_layout.addWidget(_make_card(
            self._learn,
            "Remember your interests, plans, and conversation context across sessions (stored locally on this PC; wiped anytime)."
        ))

        self._insights = QCheckBox("Daily Activity Insights")
        self._insights.setChecked(start["activity_insights"])
        privacy_layout.addWidget(_make_card(
            self._insights,
            "Keep an aggregate daily summary of time spent across apps and projects (hours and app names only)."
        ))

        self._inside_apps = QCheckBox("In-App Desktop Automation")
        self._inside_apps.setChecked(start["work_inside_apps"])
        self._inside_apps.setToolTip(
            'Lets you say "click save in notepad" or "type hello into notepad". Nikki asks before every action.'
        )
        privacy_layout.addWidget(_make_card(
            self._inside_apps,
            "Permit Nikki to assist inside Notepad, File Explorer, and VS Code. Nikki always asks for confirmation before clicking or typing."
        ))

        self._crash_opt_in = QCheckBox("Anonymous Diagnostic Crash Reports")
        self._crash_opt_in.setChecked(crash_reporter.get_reporter().opt_in)
        privacy_layout.addWidget(_make_card(
            self._crash_opt_in,
            "Help resolve stability issues by submitting anonymized crash logs without personal data (opt-in)."
        ))

        privacy_layout.addStretch(1)
        scroll.setWidget(scroll_content)
        tab_privacy_layout = QVBoxLayout(tab_privacy)
        tab_privacy_layout.setContentsMargins(0, 0, 0, 0)
        tab_privacy_layout.addWidget(scroll)

        # Assemble Tabs
        tabs.addTab(tab_profile, "👤 Profile")
        tabs.addTab(tab_ai, "🧠 AI & Vision")
        tabs.addTab(tab_privacy, "🔒 Privacy & Permissions")
        root_layout.addWidget(tabs, stretch=1)

        # Action Buttons Footer
        footer = QHBoxLayout()
        footer.setSpacing(10)

        note_lbl = QLabel("✨ All preferences take effect on next launch.")
        note_lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")
        footer.addWidget(note_lbl, stretch=1)

        skip_btn = QPushButton("Skip for Now")
        skip_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.control};
                color: {pal.text};
                border: 1px solid {pal.border};
                border-radius: 6px;
                padding: 8px 18px;
                font-size: 13px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: {pal.control_hover};
            }}
        """)
        skip_btn.clicked.connect(self.reject)
        footer.addWidget(skip_btn)

        save_btn = QPushButton("💾 Save Settings")
        save_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.accent};
                color: {pal.on_accent};
                border: none;
                border-radius: 6px;
                padding: 8px 22px;
                font-size: 13px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {pal.accent_hover};
            }}
            QPushButton:pressed {{
                background-color: {pal.accent_pressed};
            }}
        """)
        save_btn.clicked.connect(self.accept)
        footer.addWidget(save_btn)

        root_layout.addLayout(footer)

    def _browse_calendar(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select iCalendar File",
            "",
            "iCalendar files (*.ics);;All files (*.*)"
        )
        if file_path:
            self._calendar.setText(file_path)

    def _toggle_key_visibility(self) -> None:
        if self._key.echoMode() == QLineEdit.Password:
            self._key.setEchoMode(QLineEdit.Normal)
            self._toggle_key_btn.setText("🔒 Hide")
        else:
            self._key.setEchoMode(QLineEdit.Password)
            self._toggle_key_btn.setText("👁️ Show")

    def values(self) -> dict:
        return {
            "name": self._name.text(),
            "city": self._city.text(),
            "calendar_ics": self._calendar.text(),
            "api_key": self._key.text(),
            "vision_model": self._vision.text(),
            "app_awareness": self._apps.isChecked(),
            "presence_scan": self._presence.isChecked(),
            "learn_from_talk": self._learn.isChecked(),
            "activity_insights": self._insights.isChecked(),
            "work_inside_apps": self._inside_apps.isChecked(),
            "crash_opt_in": self._crash_opt_in.isChecked(),
        }
