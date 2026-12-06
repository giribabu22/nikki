from __future__ import annotations

import asyncio
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from nikki.core.mcp import tool_executor
from nikki.core.mcp.servers import browser_mcp_server
from nikki.ui import ui_hub_runtime as rt


def test_inprocess_browser_tools_run_without_subprocess(monkeypatch):
    monkeypatch.setattr(browser_mcp_server, "open_url_in_browser", lambda url: f"Opened {url} in your browser.")
    ex = tool_executor.ToolExecutor(connection_manager=SimpleNamespace(call_tool=lambda *a, **k: None))
    out = asyncio.run(ex.execute("open_url_in_browser", {"url": "https://example.com"}, confirmed=True))
    assert "Opened https://example.com" in out


def test_hub_runtime_shows_fix_and_external_ollama_restart(monkeypatch):
    QApplication.instance() or QApplication([])
    info = {
        "chat": "nikki-smollm2-360m",
        "tools": "",
        "preferred": "",
        "choices": [],
        "low_memory": True,
        "low_memory_setting": "true",
        "external_ollama": True,
        "ram_gb": 8,
        "ceiling_gb": 1.8,
        "cloud_escalate": False,
    }
    sec = rt.RuntimeSection(summary=lambda: info, servers=lambda: {}, background=False)
    assert "started outside Nikki" in sec.memory_row.sub.text()
    assert not sec.tools_fix_btn.isHidden()
    assert not sec.memory_fix_btn.isHidden()
    sec.deleteLater()
