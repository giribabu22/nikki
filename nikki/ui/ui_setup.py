"""First-run setup (M8): name, home city, an optional AI key and the two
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

from nikki.core.config import DATA_DIR, PROJECT_ROOT
from nikki.core.env_file import read_env, update_env
from nikki.core.save import save_json_atomic

SETUP_MARKER = DATA_DIR / "setup_done.json"
ENV_PATH = PROJECT_ROOT / ".env"
ENV_TEMPLATE = PROJECT_ROOT / ".env.example"
_DEFAULT_NAME = "Boss"


def needs_setup(marker: Path = SETUP_MARKER) -> bool:
    return not Path(marker).exists()


def mark_done(marker: Path = SETUP_MARKER) -> None:
    save_json_atomic(marker, {"done": True, "at": datetime.now().isoformat(timespec="seconds")})


def save_setup(values: dict, state, env_path: Path = ENV_PATH, template: Path = ENV_TEMPLATE,
               marker: Path = SETUP_MARKER) -> str:
    """Writes the form to .env, teaches semantic memory the name and city,
    marks setup done, and returns what Nikki should say."""
    name = (values.get("name") or "").strip()
    city = (values.get("city") or "").strip()
    key = (values.get("api_key") or "").strip()
    updates = {
        "NIKKI_APP_AWARENESS": "true" if values.get("app_awareness") else "false",
        "NIKKI_PRESENCE_SCAN": "true" if values.get("presence_scan") else "false",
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
    if key:  # blank keeps whatever key is already there
        updates["NIKKI_LLM_API_KEY"] = key
    update_env(env_path, updates, template)
    mark_done(marker)
    greeting = f"Thanks, {name}!" if name else "Thanks!"
    return f"{greeting} Saved. The AI key and privacy switches take effect next time I start."


def prefill(current: dict[str, str]) -> dict:
    """What the form starts with, from the current .env. The key itself is
    never shown -- only whether one is set."""
    name = current.get("NIKKI_OWNER_NAME", "")
    return {
        "name": "" if name == _DEFAULT_NAME else name,
        "city": current.get("NIKKI_HOME_LOCATION", ""),
        "key_is_set": bool(current.get("NIKKI_LLM_API_KEY")),
        "app_awareness": current.get("NIKKI_APP_AWARENESS", "false").lower() == "true",
        "presence_scan": current.get("NIKKI_PRESENCE_SCAN", "false").lower() == "true",
    }


class SetupDialog(QDialog):
    def __init__(self, env_path: Path = ENV_PATH) -> None:
        super().__init__()
        self.setWindowTitle("Set up Nikki")
        start = prefill(read_env(env_path))
        self._name = QLineEdit(start["name"])
        self._name.setPlaceholderText("What should I call you?")
        self._city = QLineEdit(start["city"])
        self._city.setPlaceholderText("For weather and the morning briefing")
        self._key = QLineEdit()
        self._key.setEchoMode(QLineEdit.Password)
        self._key.setPlaceholderText(
            "Already set -- leave blank to keep it" if start["key_is_set"] else "Optional: lets me answer anything"
        )
        self._apps = QCheckBox("Notice which app you're using (window titles only, nothing stored)")
        self._apps.setChecked(start["app_awareness"])
        self._presence = QCheckBox("Notice when you sit down (camera, face detection only, nothing saved)")
        self._presence.setChecked(start["presence_scan"])

        form = QFormLayout()
        form.addRow("Your name", self._name)
        form.addRow("Home city", self._city)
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
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "name": self._name.text(),
            "city": self._city.text(),
            "api_key": self._key.text(),
            "app_awareness": self._apps.isChecked(),
            "presence_scan": self._presence.isChecked(),
        }
