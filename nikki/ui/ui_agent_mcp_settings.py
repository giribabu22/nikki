"""Advanced Agent and MCP configuration for the Nikki Hub.

The normal desktop controls stay simple.  This panel is the UI counterpart
for the operational settings that previously required editing .env or
mcp_servers.json by hand.
"""
from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from nikki.core import config, settings
from nikki.core.mcp.server_config import MCPServerConfig

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_BUILT_INS = frozenset({"windows_automation", "browser_automation", "dev_tools"})


def _read_document(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"mcpServers": {}}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"mcpServers": {}}
    return loaded if isinstance(loaded, dict) else {"mcpServers": {}}


def _server_map(document: dict[str, Any]) -> dict[str, Any]:
    servers = document.get("mcpServers")
    if not isinstance(servers, dict):
        servers = document.get("servers")
    return dict(servers) if isinstance(servers, dict) else {}


def _write_document(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


class AgentMCPSettings(QGroupBox):
    """Editable Agent runtime and external MCP-server settings."""

    def __init__(
        self,
        config_path: Path | None = None,
        save_setting: Callable[[str, object], bool] = settings.save,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Agent & MCP configuration", parent)
        self._path = config_path or (config.DATA_DIR / "mcp_servers.json")
        self._save_setting = save_setting
        self.setAccessibleName("Agent and MCP configuration")

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Configure how Nikki's task agent runs and which trusted MCP tool servers she may use. "
            "Agent, API, and server-process changes take effect after Nikki restarts."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        agent_title = QLabel("Agent runtime")
        agent_title.setStyleSheet("font-weight: 700; margin-top: 6px;")
        layout.addWidget(agent_title)
        agent_form = QFormLayout()
        self.browser_combo = QComboBox()
        from nikki.core import default_browser

        for label, value in ((f"My default browser: {default_browser.describe()}", "default"),
                             ("Microsoft Edge", "msedge"), ("Google Chrome", "chrome"),
                             ("Playwright Chromium", "chromium")):
            self.browser_combo.addItem(label, value)
        browser_value = (settings.get_str("NIKKI_AGENT_BROWSER_CHANNEL") or "default").lower()
        if browser_value in default_browser.FOLLOW_OS:
            browser_value = "default"
        self.browser_combo.setCurrentIndex(max(0, self.browser_combo.findData(browser_value)))
        self.browser_combo.setAccessibleName("Browser used for agent tasks")
        agent_form.addRow("Task browser", self.browser_combo)

        self.sandbox_combo = QComboBox()
        self.sandbox_combo.addItem("On this PC", "local")
        self.sandbox_combo.addItem("Docker sandbox", "docker")
        sandbox_value = settings.get_str("NIKKI_AGENT_SANDBOX") or "local"
        self.sandbox_combo.setCurrentIndex(max(0, self.sandbox_combo.findData(sandbox_value)))
        self.sandbox_combo.setAccessibleName("Where agent commands run")
        agent_form.addRow("Run commands", self.sandbox_combo)

        self.desktop_backend_combo = QComboBox()
        self.desktop_backend_combo.addItem("Python (default)", "python")
        self.desktop_backend_combo.addItem("Native Rust (nikki-ctl)", "native")
        backend_value = (settings.get_str("NIKKI_COMPUTER_BACKEND") or "python").strip().lower()
        self.desktop_backend_combo.setCurrentIndex(max(0, self.desktop_backend_combo.findData(backend_value)))
        self.desktop_backend_combo.setAccessibleName("Windows desktop control engine")
        agent_form.addRow("Desktop engine", self.desktop_backend_combo)

        self.user_browser_combo = QComboBox()
        self.user_browser_combo.addItem("Off", "off")
        self.user_browser_combo.addItem("Native Rust UIA tabs (nikki-ctl)", "uia")
        self.user_browser_combo.addItem("Playwright extension", "extension")
        user_browser_value = (settings.get_str("NIKKI_USER_BROWSER") or "off").strip().lower()
        self.user_browser_combo.setCurrentIndex(max(0, self.user_browser_combo.findData(user_browser_value)))
        self.user_browser_combo.setAccessibleName("How Nikki reads your browser tabs")
        agent_form.addRow("User browser tabs", self.user_browser_combo)

        engine_row = QHBoxLayout()
        self.ctl_check_btn = QPushButton("Check Rust engine")
        self.ctl_check_btn.clicked.connect(self.check_rust_engine)
        self.ctl_status_label = QLabel("")
        self.ctl_status_label.setWordWrap(True)
        engine_row.addWidget(self.ctl_check_btn)
        engine_row.addWidget(self.ctl_status_label, 1)
        agent_form.addRow("", engine_row)

        self.max_tabs_spin = QSpinBox()
        self.max_tabs_spin.setRange(1, 20)
        self.max_tabs_spin.setValue(settings.get_int("NIKKI_AGENT_MAX_TABS"))
        agent_form.addRow("Maximum browser tabs", self.max_tabs_spin)

        self.browser_idle_spin = QSpinBox()
        self.browser_idle_spin.setRange(0, 120)
        self.browser_idle_spin.setSuffix(" min")
        self.browser_idle_spin.setSpecialValueText("Keep open")
        self.browser_idle_spin.setValue(settings.get_int("NIKKI_AGENT_IDLE_CLOSE_MIN"))
        agent_form.addRow("Close idle task browser", self.browser_idle_spin)
        layout.addLayout(agent_form)

        connections_title = QLabel("Built-in connections")
        connections_title.setStyleSheet("font-weight: 700; margin-top: 8px;")
        layout.addWidget(connections_title)
        self.dev_tools = QCheckBox("Developer tools (project status and tests)")
        self.dev_tools.setChecked(settings.get_bool("NIKKI_DEV_TOOLS"))
        self.browser_helper = QCheckBox("Run browser-tab tools as a separate helper")
        self.browser_helper.setChecked(settings.get_bool("NIKKI_BROWSER_MCP_EXTERNAL"))
        self.local_api = QCheckBox("Allow other apps on this PC to connect to Nikki")
        self.local_api.setChecked(settings.get_bool("NIKKI_LOCAL_API"))
        for checkbox in (self.dev_tools, self.browser_helper, self.local_api):
            layout.addWidget(checkbox)

        idle_row = QHBoxLayout()
        idle_row.addWidget(QLabel("Stop unused MCP helpers after"))
        self.mcp_idle_spin = QSpinBox()
        self.mcp_idle_spin.setRange(0, 120)
        self.mcp_idle_spin.setSuffix(" min")
        self.mcp_idle_spin.setSpecialValueText("Keep running")
        self.mcp_idle_spin.setValue(max(0, settings.get_int("NIKKI_MCP_IDLE_S") // 60))
        idle_row.addWidget(self.mcp_idle_spin)
        idle_row.addStretch()
        layout.addLayout(idle_row)

        save_runtime = QPushButton("Save agent settings")
        save_runtime.setProperty("variant", "primary")
        save_runtime.clicked.connect(self._save_runtime)
        self.runtime_note = QLabel("")
        self.runtime_note.setWordWrap(True)
        runtime_actions = QHBoxLayout()
        runtime_actions.addWidget(save_runtime)
        runtime_actions.addWidget(self.runtime_note, 1)
        layout.addLayout(runtime_actions)

        server_title = QLabel("Extra MCP servers")
        server_title.setStyleSheet("font-weight: 700; margin-top: 12px;")
        layout.addWidget(server_title)
        warning = QLabel(
            "Only add servers you trust: their tools can act through Nikki. Authentication headers are not "
            "stored here; use the server's secure credential setup. Remote servers must use HTTPS or localhost."
        )
        warning.setWordWrap(True)
        warning.setStyleSheet("color: #f59e0b; font-size: 12px;")
        layout.addWidget(warning)

        self.server_list = QListWidget()
        self.server_list.setMaximumHeight(120)
        self.server_list.setAccessibleName("Configured extra MCP servers")
        self.server_list.currentTextChanged.connect(self._load_selected)
        layout.addWidget(self.server_list)

        server_form = QFormLayout()
        self.server_name = QLineEdit()
        self.server_name.setPlaceholderText("example_server")
        self.server_name.setAccessibleName("MCP server name")
        server_form.addRow("Name", self.server_name)
        self.transport_combo = QComboBox()
        self.transport_combo.addItem("Local program", "stdio")
        self.transport_combo.addItem("HTTPS or localhost", "http")
        self.transport_combo.addItem("SSE server (legacy)", "sse")
        self.transport_combo.currentIndexChanged.connect(self._transport_changed)
        server_form.addRow("Connection", self.transport_combo)
        self.endpoint_edit = QLineEdit()
        self.endpoint_edit.setAccessibleName("MCP command or URL")
        server_form.addRow("Command or URL", self.endpoint_edit)
        self.args_edit = QLineEdit()
        self.args_edit.setPlaceholderText("Optional command arguments")
        self.args_edit.setAccessibleName("MCP command arguments")
        server_form.addRow("Arguments", self.args_edit)
        self.server_enabled = QCheckBox("Enabled")
        self.server_enabled.setChecked(True)
        server_form.addRow("", self.server_enabled)
        layout.addLayout(server_form)

        server_actions = QHBoxLayout()
        self.save_server_btn = QPushButton("Add or update server")
        self.save_server_btn.clicked.connect(self._save_server)
        self.remove_server_btn = QPushButton("Remove selected server")
        self.remove_server_btn.clicked.connect(self._remove_server)
        server_actions.addWidget(self.save_server_btn)
        server_actions.addWidget(self.remove_server_btn)
        server_actions.addStretch()
        layout.addLayout(server_actions)
        self.server_note = QLabel("")
        self.server_note.setWordWrap(True)
        layout.addWidget(self.server_note)

        self.refresh_servers()
        self._transport_changed()

    def check_rust_engine(self) -> None:
        """Probe the compiled nikki-ctl sidecar via ping/shutdown without touching desktop UI."""
        try:
            from nikki.agent.drivers.rust_ctl import RustControlDriver, default_sidecar_path

            exe = default_sidecar_path()
            if not exe.is_file():
                self.ctl_status_label.setText(f"Missing: {exe.name} not found.")
                return
            drv = RustControlDriver()
            try:
                pong = drv.ping(timeout_s=2.0)
                ver = pong.get("version", "?")
                proto = pong.get("protocol_version", "?")
                self.ctl_status_label.setText(f"Ready: v{ver} (protocol {proto})")
            finally:
                drv.shutdown()
        except Exception as exc:
            self.ctl_status_label.setText(f"Unavailable: {exc}")

    def _save_runtime(self) -> None:
        values = {
            "NIKKI_AGENT_BROWSER_CHANNEL": self.browser_combo.currentData() or "default",
            "NIKKI_AGENT_SANDBOX": self.sandbox_combo.currentData() or "local",
            "NIKKI_COMPUTER_BACKEND": self.desktop_backend_combo.currentData() or "python",
            "NIKKI_USER_BROWSER": self.user_browser_combo.currentData() or "off",
            "NIKKI_AGENT_MAX_TABS": self.max_tabs_spin.value(),
            "NIKKI_AGENT_IDLE_CLOSE_MIN": self.browser_idle_spin.value(),
            "NIKKI_DEV_TOOLS": self.dev_tools.isChecked(),
            "NIKKI_BROWSER_MCP_EXTERNAL": self.browser_helper.isChecked(),
            "NIKKI_LOCAL_API": self.local_api.isChecked(),
            "NIKKI_MCP_IDLE_S": self.mcp_idle_spin.value() * 60,
        }
        ok = all(self._save_setting(key, value) for key, value in values.items())
        self.runtime_note.setText(
            "Saved. Restart Nikki to reload agent and MCP services." if ok else "Some settings could not be saved."
        )

    def _transport_changed(self, _index: int = -1) -> None:
        remote = self.transport_combo.currentData() in ("http", "sse")
        self.endpoint_edit.setPlaceholderText("https://server.example/mcp" if remote else "python or an executable path")
        self.args_edit.setVisible(not remote)

    def refresh_servers(self, select: str = "") -> None:
        servers = _server_map(_read_document(self._path))
        self.server_list.clear()
        self.server_list.addItems(sorted(servers))
        if select:
            matches = self.server_list.findItems(select, Qt.MatchExactly)
            if matches:
                self.server_list.setCurrentItem(matches[0])
        self.remove_server_btn.setEnabled(bool(servers))

    def _load_selected(self, name: str) -> None:
        spec = _server_map(_read_document(self._path)).get(name)
        if not isinstance(spec, dict):
            return
        self.server_name.setText(name)
        transport = str(spec.get("transport") or ("http" if spec.get("url") else "stdio"))
        self.transport_combo.setCurrentIndex(max(0, self.transport_combo.findData(transport)))
        self.endpoint_edit.setText(str(spec.get("url") if transport == "http" else spec.get("command") or ""))
        args = spec.get("args") if isinstance(spec.get("args"), list) else []
        self.args_edit.setText(shlex.join(str(arg) for arg in args))
        self.server_enabled.setChecked(bool(spec.get("enabled", True)))

    def _validated_spec(self) -> tuple[str, dict[str, Any]]:
        name = self.server_name.text().strip()
        if not _SAFE_NAME.fullmatch(name):
            raise ValueError("Use 1-64 letters, numbers, dots, dashes, or underscores for the server name.")
        if name in _BUILT_INS:
            raise ValueError("Built-in servers are configured with the switches above.")
        endpoint = self.endpoint_edit.text().strip()
        transport = str(self.transport_combo.currentData() or "stdio")
        if transport == "stdio":
            args = shlex.split(self.args_edit.text().strip()) if self.args_edit.text().strip() else []
            config_obj = MCPServerConfig(name=name, command=endpoint, args=args, enabled=self.server_enabled.isChecked())
            if not config_obj.command:
                raise ValueError("Choose the trusted program that starts this MCP server.")
            spec: dict[str, Any] = {"transport": "stdio", "command": endpoint, "args": args}
        else:
            config_obj = MCPServerConfig(name=name, transport=transport, url=endpoint,
                                         enabled=self.server_enabled.isChecked())
            spec = {"transport": transport, "url": config_obj.url}
        spec["enabled"] = self.server_enabled.isChecked()
        return name, spec

    def _save_server(self) -> None:
        try:
            name, spec = self._validated_spec()
            document = _read_document(self._path)
            servers = _server_map(document)
            servers[name] = spec
            document["mcpServers"] = servers
            document.pop("servers", None)
            _write_document(self._path, document)
        except (OSError, ValueError) as exc:
            self.server_note.setText(str(exc))
            return
        self.server_note.setText(f"Saved {name}. Restart Nikki to load this connection.")
        self.refresh_servers(name)

    def _remove_server(self) -> None:
        name = self.server_list.currentItem().text() if self.server_list.currentItem() is not None else ""
        if not name:
            self.server_note.setText("Select a server to remove.")
            return
        try:
            document = _read_document(self._path)
            servers = _server_map(document)
            servers.pop(name, None)
            document["mcpServers"] = servers
            document.pop("servers", None)
            _write_document(self._path, document)
        except OSError as exc:
            self.server_note.setText(f"Could not remove {name}: {exc}")
            return
        self.server_note.setText(f"Removed {name}. Restart Nikki to unload it.")
        self.refresh_servers()

