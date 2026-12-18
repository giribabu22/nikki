from __future__ import annotations

import json

from PySide6.QtWidgets import QApplication

from nikki.ui.ui_agent_mcp_settings import AgentMCPSettings


def _app():
    return QApplication.instance() or QApplication([])


def test_agent_runtime_settings_save_from_ui(monkeypatch, tmp_path):
    _app()
    monkeypatch.setenv("NIKKI_AGENT_BROWSER_CHANNEL", "chrome")
    monkeypatch.setenv("NIKKI_AGENT_SANDBOX", "docker")
    saved = []
    panel = AgentMCPSettings(
        config_path=tmp_path / "mcp_servers.json",
        save_setting=lambda key, value: saved.append((key, value)) or True,
    )
    try:
        panel.browser_combo.setCurrentIndex(panel.browser_combo.findData("msedge"))
        panel.sandbox_combo.setCurrentIndex(panel.sandbox_combo.findData("local"))
        panel.max_tabs_spin.setValue(7)
        panel.mcp_idle_spin.setValue(4)
        panel.dev_tools.setChecked(True)
        save = next(button for button in panel.findChildren(type(panel.save_server_btn))
                    if button.text() == "Save agent settings")
        save.click()

        assert ("NIKKI_AGENT_BROWSER_CHANNEL", "msedge") in saved
        assert ("NIKKI_AGENT_SANDBOX", "local") in saved
        assert ("NIKKI_AGENT_MAX_TABS", 7) in saved
        assert ("NIKKI_MCP_IDLE_S", 240) in saved
        assert ("NIKKI_DEV_TOOLS", True) in saved
        assert "Restart Nikki" in panel.runtime_note.text()
    finally:
        panel.deleteLater()


def test_remote_mcp_server_can_be_added_loaded_and_removed(tmp_path):
    _app()
    path = tmp_path / "mcp_servers.json"
    panel = AgentMCPSettings(config_path=path, save_setting=lambda _key, _value: True)
    try:
        panel.server_name.setText("notes_server")
        panel.transport_combo.setCurrentIndex(panel.transport_combo.findData("http"))
        panel.endpoint_edit.setText("https://mcp.example.test/tools")
        panel.save_server_btn.click()

        document = json.loads(path.read_text(encoding="utf-8"))
        assert document["mcpServers"]["notes_server"] == {
            "enabled": True,
            "transport": "http",
            "url": "https://mcp.example.test/tools",
        }
        assert panel.server_list.count() == 1
        assert "Restart Nikki" in panel.server_note.text()

        panel.server_list.setCurrentRow(0)
        assert panel.server_name.text() == "notes_server"
        panel.remove_server_btn.click()
        assert json.loads(path.read_text(encoding="utf-8"))["mcpServers"] == {}
    finally:
        panel.deleteLater()


def test_mcp_ui_rejects_insecure_remote_and_builtin_override(tmp_path):
    _app()
    path = tmp_path / "mcp_servers.json"
    panel = AgentMCPSettings(config_path=path, save_setting=lambda _key, _value: True)
    try:
        panel.server_name.setText("unsafe")
        panel.transport_combo.setCurrentIndex(panel.transport_combo.findData("http"))
        panel.endpoint_edit.setText("http://example.test/mcp")
        panel.save_server_btn.click()
        assert "must use https" in panel.server_note.text()
        assert not path.exists()

        panel.server_name.setText("windows_automation")
        panel.endpoint_edit.setText("https://mcp.example.test/tools")
        panel.save_server_btn.click()
        assert "Built-in servers" in panel.server_note.text()
    finally:
        panel.deleteLater()
