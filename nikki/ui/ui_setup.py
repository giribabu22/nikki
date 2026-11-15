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

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout

from nikki.core import crash_reporter, keystore
from nikki.core.config import DATA_DIR, PROJECT_ROOT, WRITABLE_ROOT
from nikki.core.env_file import read_env, update_env
from nikki.core.save import save_json_atomic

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
        self.setWindowTitle("Set up Nikki")
        env_values = read_env(env_path)
        start = prefill(env_values, key_in_store=bool(keystore.get_secret(keystore.API_KEY)))
        self._name = QLineEdit(start["name"])
        self._name.setPlaceholderText("What should I call you?")
        self._city = QLineEdit(start["city"])
        self._city.setPlaceholderText("For weather and the morning briefing")
        self._calendar = QLineEdit(env_values.get("NIKKI_CALENDAR_ICS", ""))
        self._calendar.setPlaceholderText("Optional: path to .ics file or webcal/https feed")
        self._key = QLineEdit()
        self._key.setEchoMode(QLineEdit.Password)
        self._key.setPlaceholderText(
            "Already set -- leave blank to keep it" if start["key_is_set"] else "Optional: lets me answer anything"
        )
        self._apps = QCheckBox("Notice which app you're using (window titles only, nothing stored)")
        self._apps.setChecked(start["app_awareness"])
        self._presence = QCheckBox("Notice when you sit down (camera, face detection only, nothing saved)")
        self._presence.setChecked(start["presence_scan"])
        self._learn = QCheckBox(
            "Remember what we talk about -- your interests, plans, how things went (stored on this PC; "
            "\"clear all Nikki memory\" wipes it)"
        )
        self._learn.setChecked(start["learn_from_talk"])
        self._insights = QCheckBox(
            "Keep a daily summary of which apps and projects you work in (needs the app option above; "
            "names and minutes only, never window titles or contents)"
        )
        self._insights.setChecked(start["activity_insights"])
        self._inside_apps = QCheckBox("Work inside Notepad, File Explorer and VS Code (I always ask first)")
        self._inside_apps.setToolTip(
            'Lets you say "click save in notepad" or "type hello into notepad". I ask before every '
            "click or typing, never touch passwords, and never type over text unless you say replace."
        )
        self._inside_apps.setChecked(start["work_inside_apps"])
        self._crash_opt_in = QCheckBox("Send anonymous crash reports to help fix bugs (opt-in; off by default)")
        self._crash_opt_in.setChecked(crash_reporter.get_reporter().opt_in)

        form = QFormLayout()
        form.addRow("Your name", self._name)
        form.addRow("Home city", self._city)
        form.addRow("Calendar (.ics)", self._calendar)
        form.addRow("AI key", self._key)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Cancel).setText("Skip")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Everything here is optional, and you can change it later from my menu."))
        layout.addLayout(form)
        layout.addWidget(self._apps)
        layout.addWidget(self._presence)
        layout.addWidget(self._learn)
        layout.addWidget(self._insights)
        layout.addWidget(self._inside_apps)
        layout.addWidget(self._crash_opt_in)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "name": self._name.text(),
            "city": self._city.text(),
            "calendar_ics": self._calendar.text(),
            "api_key": self._key.text(),
            "app_awareness": self._apps.isChecked(),
            "presence_scan": self._presence.isChecked(),
            "learn_from_talk": self._learn.isChecked(),
            "activity_insights": self._insights.isChecked(),
            "work_inside_apps": self._inside_apps.isChecked(),
            "crash_opt_in": self._crash_opt_in.isChecked(),
        }
