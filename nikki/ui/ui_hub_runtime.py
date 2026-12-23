from __future__ import annotations

import os
import sys
import threading
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton, QVBoxLayout, QWidget

from nikki.ui.ui_rows import Row, SwitchRow, group, section

AUTO = "Best installed (automatic)"
MEMORY_MODES = (("", "Automatic"), ("true", "On: one model at a time, small prompts"), ("false", "Off"))


def _default_summary() -> dict:
    from nikki.ai import smol_brain

    return smol_brain.runtime_summary()


def _default_servers() -> dict:
    client_module = sys.modules.get("nikki.core.mcp.client")
    client = getattr(getattr(client_module, "MCPClient", None), "_instance", None)
    if client is not None:
        return client.server_status()
    from nikki.core.mcp.server_config import get_default_server_configs

    return {name: "idle" if cfg.enabled else "disabled" for name, cfg in get_default_server_configs().items()}


def _save_env(key: str, value: str) -> None:
    from nikki.core import settings

    settings.save(key, value)


def _repick() -> None:
    from nikki.ai import smol_brain

    smol_brain.repick_tools_model()


def chat_line(info: dict) -> str:
    return f"{info['chat']} answers first, on this PC" if info.get("chat") else "Not ready yet; Nikki uses her other brains"


def tools_line(info: dict) -> str:
    if info.get("tools"):
        return f"{info['tools']} plans tool calls and web tasks"
    if info.get("choices"):
        return "None picked yet"
    return "No installed model can use tools. Add Qwen 2.5 above."


def memory_line(info: dict) -> str:
    ram = f"{info['ram_gb']} GB RAM" if info.get("ram_gb") else "RAM unknown"
    if info.get("low_memory"):
        base = f"{ram}: one model loaded at a time, tool models up to {info['ceiling_gb']} GB, short prompts"
        if info.get("external_ollama"):
            return base + " (Ollama was started outside Nikki, so the one-model limit may not apply)"
        return base
    return f"{ram}: normal mode"


def servers_line(servers: dict) -> str:
    if not servers:
        return "None configured"
    names = {"windows_automation": "Windows", "browser_automation": "Browser tabs", "dev_tools": "Developer"}
    parts = [f"{names.get(n, n)} {state}" for n, state in servers.items() if state != "disabled"]
    return ", ".join(parts) + ". Idle helpers stop after a few minutes and start again when needed."


class _Bridge(QObject):
    loaded = Signal(dict, dict)


class RuntimeSection(QWidget):
    def __init__(
        self,
        summary: Callable[[], dict] = _default_summary,
        servers: Callable[[], dict] = _default_servers,
        save_env: Callable[[str, str], None] = _save_env,
        repick: Callable[[], None] = _repick,
        background: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._summary, self._servers, self._save_env, self._repick = summary, servers, save_env, repick
        self._background = background
        self._busy = False
        self._filling = False
        self._bridge = _Bridge()
        self._bridge.loaded.connect(self.show_info)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addWidget(section("How Nikki runs on this PC"))
        self.chat_row = Row("brain", "pink", "Chat model", "Checking…")
        self.tools_row = Row("tasks", "orange", "Tool and web-task model", "Checking…")
        self.tools_fix_btn = QPushButton("Fix")
        self.tools_fix_btn.setToolTip("Download a small tool-capable model (qwen2.5:1.5b)")
        self.tools_fix_btn.clicked.connect(self._fix_tools_model)
        self.tools_fix_btn.hide()
        self.tools_combo = QComboBox()
        self.tools_combo.setMinimumWidth(220)
        self.tools_combo.currentIndexChanged.connect(self._tools_picked)
        self.tools_row.trail(self.tools_fix_btn)
        self.tools_row.trail(self.tools_combo)
        self.memory_row = Row("flash", "green", "Low-memory mode", "Checking…")
        self.memory_fix_btn = QPushButton("Restart Ollama")
        self.memory_fix_btn.setToolTip("Restart Ollama under Nikki's one-model limit")
        self.memory_fix_btn.clicked.connect(self._restart_ollama)
        self.memory_fix_btn.hide()
        self.memory_combo = QComboBox()
        for _value, label in MEMORY_MODES:
            self.memory_combo.addItem(label)
        self.memory_combo.currentIndexChanged.connect(self._memory_picked)
        self.memory_row.trail(self.memory_fix_btn)
        self.memory_row.trail(self.memory_combo)
        self.cloud_chk = QCheckBox()
        self.cloud_chk.toggled.connect(self._cloud_toggled)
        self.cloud_row = SwitchRow(
            "flash", "blue", "Let hard tasks use the cloud brain",
            "When the PC's model gets stuck, a task may move to your cloud brain. Off: tasks stay on this PC.",
            switch=self.cloud_chk,
        )
        self.servers_row = Row("settings", "grey", "Tool helpers", "Checking…")
        col.addLayout(group([self.chat_row, self.tools_row, self.memory_row, self.cloud_row, self.servers_row]))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(10_000)
        self.refresh()

    def _tick(self) -> None:
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        if self._background:
            threading.Thread(target=self._load, name="hub-runtime", daemon=True).start()
        else:
            self._load()

    def _load(self) -> None:
        try:
            info = self._summary()
        except Exception:
            info = {}
        try:
            servers = self._servers()
        except Exception:
            servers = {}
        self._bridge.loaded.emit(info, servers)

    def show_info(self, info: dict, servers: dict) -> None:
        self._busy = False
        self._filling = True
        try:
            self.chat_row.sub.setText(chat_line(info))
            self.tools_row.sub.setText(tools_line(info))
            names = [AUTO] + [f"{name} · {size} GB" for name, size in info.get("choices", [])]
            if [self.tools_combo.itemText(i) for i in range(self.tools_combo.count())] != names:
                self.tools_combo.clear()
                self.tools_combo.addItems(names)
            preferred = info.get("preferred", "")
            index = next((i + 1 for i, (n, _s) in enumerate(info.get("choices", [])) if n == preferred), 0)
            self.tools_combo.setCurrentIndex(index)
            self.tools_fix_btn.setVisible(bool(info) and not info.get("tools") and not info.get("choices"))
            self.memory_row.sub.setText(memory_line(info))
            self.memory_fix_btn.setVisible(bool(info.get("low_memory") and info.get("external_ollama")))
            setting = info.get("low_memory_setting", "")
            mode = {"1": "true", "yes": "true", "on": "true", "0": "false", "no": "false", "off": "false"}.get(setting, setting)
            self.memory_combo.setCurrentIndex(next((i for i, (v, _l) in enumerate(MEMORY_MODES) if v == mode), 0))
            self.cloud_chk.setChecked(bool(info.get("cloud_escalate")))
            self.servers_row.sub.setText(servers_line(servers))
        finally:
            self._filling = False

    def _tools_picked(self, index: int) -> None:
        if self._filling or index < 0:
            return
        text = self.tools_combo.itemText(index)
        self._save_env("NIKKI_TOOLS_MODEL", "" if index == 0 else text.split(" · ", 1)[0])
        self._after_change()

    def _memory_picked(self, index: int) -> None:
        if self._filling or index < 0:
            return
        self._save_env("NIKKI_LOW_MEMORY", MEMORY_MODES[index][0])
        self._after_change()

    def _cloud_toggled(self, on: bool) -> None:
        if self._filling:
            return
        self._save_env("NIKKI_AGENT_CLOUD_ESCALATE", "true" if on else "false")

    def _fix_tools_model(self) -> None:
        def run() -> None:
            try:
                from nikki.ai import ollama_manager

                ollama_manager.pull_model("qwen2.5:1.5b")
                self._repick()
            finally:
                self._load()

        self.tools_fix_btn.setEnabled(False)
        self.tools_row.sub.setText("Downloading qwen2.5:1.5b…")
        threading.Thread(target=run, name="hub-fix-tools", daemon=True).start()

    def _restart_ollama(self) -> None:
        def run() -> None:
            try:
                from nikki.ai import ollama_manager

                ollama_manager.restart_ollama()
            finally:
                self._load()

        self.memory_fix_btn.setEnabled(False)
        self.memory_row.sub.setText("Restarting Ollama…")
        threading.Thread(target=run, name="hub-restart-ollama", daemon=True).start()

    def _after_change(self) -> None:
        def run() -> None:
            try:
                self._repick()
            finally:
                self._load()

        self._busy = True
        if self._background:
            threading.Thread(target=run, name="hub-runtime-pick", daemon=True).start()
        else:
            run()


def add_section(win, col: QVBoxLayout) -> RuntimeSection:
    section_widget = RuntimeSection()
    win._runtime_section = section_widget
    col.addWidget(section_widget)
    return section_widget
