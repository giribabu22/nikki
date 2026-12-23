"""Verification suite for next-level upgrades across P10 MCP, local OCR, continuity, STT, and Control Hub."""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image
from PySide6.QtWidgets import QApplication, QMessageBox

from nikki.ai import llm
from nikki.ai.session_journal import SessionJournal
from nikki.companion import daily
from nikki.core import keystore
from nikki.core.mcp import tool_executor
from nikki.core.mcp.security.permission_manager import PermissionManager
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode
from nikki.core.mcp.server_config import get_default_server_configs
from nikki.core.mcp.servers import browser_mcp_server, dev_tools_server
from nikki.core.mcp.tool_registry import ToolRegistry
from nikki.interaction import stt_filter
from nikki.mind.digests import DigestStore, build_digest
from nikki.perception import ocr, proactive_vision as pv, screen_inspector
from nikki.perception.screen_inspector import ScreenInspection
from nikki.ui.ui_app_window import NikkiAppWindow


def test_diagnose_terminal_error_handles_screen_inspection_types(monkeypatch):
    insp = ScreenInspection(
        active_app="Windows Terminal",
        active_title="PowerShell",
        detected_errors=["TypeError: expected str, got int"],
    )
    monkeypatch.setattr(screen_inspector, "inspect_screen", lambda: insp)
    out = dev_tools_server.diagnose_terminal_error()
    assert "TypeError: expected str, got int" in out
    assert "Windows Terminal" in out

    insp_term = ScreenInspection(
        active_app="VS Code",
        active_title="main.py",
        terminal_info=("PowerShell", "line 1\nModuleNotFoundError: No module named 'foo'\n"),
    )
    monkeypatch.setattr(screen_inspector, "inspect_screen", lambda: insp_term)
    out_term = dev_tools_server.diagnose_terminal_error()
    assert "ModuleNotFoundError" in out_term


def test_browser_mcp_server_ssrf_and_tools(monkeypatch, network_lookup_permission):
    assert not PermissionManager.validate_http_url("file:///C:/Windows/win.ini")[0]
    assert not PermissionManager.validate_http_url("http://localhost:9379/v1")[0]
    assert not PermissionManager.validate_http_url("http://127.0.0.1:8000")[0]
    assert not PermissionManager.validate_http_url("http://169.254.169.254/latest")[0]
    assert not PermissionManager.validate_http_url("http://192.168.1.10/admin")[0]
    assert PermissionManager.validate_http_url("https://example.com/docs")[0]

    assert not PermissionManager.validate_tool_call("fetch_webpage_summary", {"url": "http://127.0.0.1"})[0]
    assert "Blocked URL" in browser_mcp_server.fetch_webpage_summary("http://127.0.0.1/secret")
    assert "Refused unsafe URL" in browser_mcp_server.open_url_in_browser("file:///etc/passwd")

    monkeypatch.setattr(
        screen_inspector,
        "inspect_screen",
        lambda: ScreenInspection(browser_tabs=["Docs - Chrome", "GitHub - Edge"]),
    )
    tabs_out = browser_mcp_server.get_open_browser_tabs()
    assert "Docs - Chrome" in tabs_out
    assert "GitHub - Edge" in tabs_out

    monkeypatch.setattr(browser_mcp_server.socket, "getaddrinfo", lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))])
    fake_resp = MagicMock(
        status_code=200,
        headers={},
        text="<html><head><title>Example Docs</title><script>bad()</script></head><body><h1>Guide</h1><p>Hello world from Nikki.</p></body></html>",
    )
    monkeypatch.setattr(browser_mcp_server.requests, "get", lambda *a, **k: fake_resp)
    summary = browser_mcp_server.fetch_webpage_summary("https://example.com/guide")
    assert "Example Docs" in summary
    assert "Hello world from Nikki." in summary
    assert "bad()" not in summary

    monkeypatch.setattr(browser_mcp_server.webbrowser, "open", lambda u: True)
    assert "Opened https://example.com" in browser_mcp_server.open_url_in_browser("https://example.com")


def test_mcp_browser_registration_risk_and_timeouts():
    cfgs = get_default_server_configs()
    assert "browser_automation" in cfgs
    assert cfgs["browser_automation"].enabled is False

    reg = ToolRegistry()
    schemas = reg.get_dynamic_schemas("read the webpage link in my browser")
    names = {s["function"]["name"] for s in schemas}
    assert {"get_open_browser_tabs", "fetch_webpage_summary", "open_url_in_browser"}.issubset(names)

    assert RiskEngine.evaluate("get_open_browser_tabs", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("fetch_webpage_summary", {"url": "https://example.com"}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("open_url_in_browser", {"url": "https://example.com"}) == RiskMode.REVERSIBLE
    assert tool_executor._OPERATION_TIMEOUTS["run_project_tests"] >= 120.0


def test_local_ocr_enriches_screen_analysis(monkeypatch):
    monkeypatch.setattr(llm, "vision_available", lambda: False)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: None)
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(pv, "_grab", lambda: Image.new("RGB", (200, 100), "white"))
    monkeypatch.setattr(ocr, "ocr_image", lambda img: "SyntaxError: unexpected EOF while parsing")

    insp = ScreenInspection(active_app="Chrome", active_title="CodePen")
    monkeypatch.setattr(screen_inspector, "inspect_screen", lambda: insp)

    res = pv.analyze_screen("What is this error?")
    assert "SyntaxError: unexpected EOF" in res
    assert "On-Screen OCR Text (Offline)" in insp.to_prompt("What error?")


def test_yesterday_tough_day_continuity(tmp_path, monkeypatch):
    monkeypatch.setattr(daily.meetings, "today_agenda", lambda _n: [])
    monkeypatch.setattr(daily, "_weather_line", lambda: None)
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)

    morning = datetime(2026, 12, 2, 8, 30)
    yday = (morning - timedelta(days=1)).date()
    yday_noon = datetime.combine(yday, datetime.min.time()).timestamp() + 12 * 3600

    j = SessionJournal(tmp_path / "j", now=yday_noon)
    j.record("feeling", "user sounded overwhelmed", {"mood": "nervous", "cause": "user_distress"}, now=yday_noon)
    digest = build_digest(j, yday, now=yday_noon)
    assert digest is not None and digest["tough_day"] is True

    d_store = DigestStore(tmp_path / "digests")
    d_store.save(digest)

    from nikki.companion.reminders import ReminderStore
    state = SimpleNamespace(
        reminders=ReminderStore(tmp_path / "r.json"),
        journal=SessionJournal(tmp_path / "j2", now=morning.timestamp()),
        digests=d_store,
    )
    brief = daily.morning_briefing(state, now=morning)
    assert "gentle pace" in brief.lower()


def test_stt_filter_garbled_segment():
    assert not stt_filter.keep_segment(0.1, -1.9, 1.5)
    assert stt_filter.keep_segment(0.1, -1.4, 1.5)


def test_app_window_next_level_controls(monkeypatch, tmp_path):
    for k in ("NIKKI_LLM_BACKEND", "NIKKI_RESPONSE_LENGTH", "NIKKI_OWNER_NAME", "NIKKI_HOME_LOCATION", "NIKKI_LLM_BASE_URL", "NIKKI_LLM_MODEL", "NIKKI_EMBED_RECALL"):
        if k in os.environ:
            monkeypatch.setenv(k, os.environ[k])
        else:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(keystore, "ENV_PATH", tmp_path / ".env")
    (tmp_path / ".env").write_text("", encoding="utf-8")

    app = QApplication.instance() or QApplication([])
    win = NikkiAppWindow()
    win.tabs.setCurrentIndex(2)
    win.tabs.setCurrentIndex(3)

    idx_hybrid = win._llm_backend_combo.findData("hybrid")
    idx_bal = win._response_length_combo.findData("balanced")
    assert idx_hybrid >= 0 and idx_bal >= 0
    win._llm_backend_combo.setCurrentIndex(idx_hybrid)
    win._response_length_combo.setCurrentIndex(idx_bal)
    win._on_save_llm_config()

    assert os.environ.get("NIKKI_LLM_BACKEND") == "hybrid"
    assert os.environ.get("NIKKI_RESPONSE_LENGTH") == "balanced"
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "NIKKI_LLM_BACKEND=hybrid" in env_text
    assert "NIKKI_RESPONSE_LENGTH=balanced" in env_text

    win._user_name_input.setText("Durga")
    win._city_input.setText("Hyderabad")
    win._on_save_profile()
    assert "NIKKI_OWNER_NAME=Durga" in (tmp_path / ".env").read_text(encoding="utf-8")

    win.embed_finished.emit(True, "Semantic Recall Model ready (all-MiniLM-L6-v2)!")
    app.processEvents()
    assert "all-MiniLM-L6-v2" in win._embed_status_lbl.text()
    assert win._embed_recall_chk.isChecked()
    win.close()
