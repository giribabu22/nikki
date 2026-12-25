"""Regression tests for public-release hardening, permissions, frozen paths, and Hub UI."""
from __future__ import annotations

import sys
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from nikki.ai.planner import _select_static_tools
from nikki.companion import calendar_ics, gold_opportunity, info
from nikki.core import config, keystore, permissions, settings
from nikki.core.intents import REGISTRY
from nikki.core.mcp.client import MCPClient
from nikki.core.mcp.security.permission_manager import PermissionManager
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode
from nikki.core.mcp.server_config import load_external_server_configs
from nikki.core.mcp.servers import browser_mcp_server, dev_tools_server, windows_automation_server
from nikki.core.state import NikkiState
from nikki.interaction import face_auth, stt, tts, voice_interrupt
from nikki.perception import audio_level, proactive_vision as pv
from nikki.ui.ui_app_window import NikkiAppWindow


def test_calendar_ics_blocks_ssrf_and_respects_personal_info(monkeypatch, network_lookup_permission):
    calendar_ics.clear_cache()
    calls = []
    monkeypatch.setattr(calendar_ics.requests, "get", lambda *a, **k: calls.append(a) or SimpleNamespace(text="", status_code=200, raise_for_status=lambda: None))

    assert calendar_ics.read_ics_text("http://127.0.0.1/cal.ics") == ""
    assert calendar_ics.read_ics_text("http://169.254.169.254/latest/meta-data/") == ""
    assert calendar_ics.read_ics_text("http://localhost:8080/private.ics") == ""
    assert calls == []

    monkeypatch.setattr(permissions, "is_granted", lambda name: False if name == "personal_info" else True)
    assert calendar_ics.read_ics_text("https://example.com/team.ics") == ""
    assert calls == []


def test_hardware_and_vision_permissions_are_enforced(monkeypatch):
    monkeypatch.setattr(permissions, "is_granted", lambda _name: False)

    assert stt.calibrate() is None
    assert stt.listen(timeout=0.1) is None
    assert stt.last_status == "denied"

    vi = voice_interrupt.VoiceInterruptListener(lambda: None)
    vi.start()
    assert vi._stream is None

    meter = audio_level.LevelMeter()
    meter.start()
    assert meter.is_running is False

    assert pv.capture_screen_jpeg() == b""
    assert "disabled" in pv.analyze_screen("what is this error?").lower()
    mon = pv.ProactiveVisionMonitor(bus=None)
    assert mon.check_once(now=1000.0) is None

    assert PermissionManager.validate_tool_call("read_file", {"file_path": "notes.txt"})[0] is False
    assert PermissionManager.validate_tool_call("fetch_webpage_summary", {"url": "https://example.com"})[0] is False
    assert PermissionManager.validate_tool_call("diagnose_terminal_error", {})[0] is False
    assert "disabled" in browser_mcp_server.get_open_browser_tabs().lower()


def test_sensitive_paths_and_backup_risk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "secrets.json").write_text('{"k":"v"}', encoding="utf-8")
    (tmp_path / "cert.pem").write_text("PRIVATE KEY", encoding="utf-8")
    (tmp_path / "safe.txt").write_text("public note", encoding="utf-8")

    assert "Cannot access or find file" in windows_automation_server.read_file("data/secrets.json")
    assert "Cannot access or find file" in windows_automation_server.read_file("cert.pem")
    assert "public note" in windows_automation_server.read_file("safe.txt")
    assert RiskEngine.evaluate("create_folder_backup", {"source_dir": "Documents"}) == RiskMode.REVERSIBLE


def test_face_auth_reads_passphrase_from_keystore(tmp_path, monkeypatch):
    monkeypatch.setattr(face_auth, "MODEL_FILE", tmp_path / "missing_model.yml")
    monkeypatch.setattr(tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(keystore, "get_secret", lambda name: "open sesame" if name == keystore.PASSPHRASE_KEY else None)
    monkeypatch.delenv("NIKKI_FALLBACK_PASSPHRASE", raising=False)
    res = face_auth.identify_or_passphrase(lambda **_k: "open sesame")
    assert res is not None


def test_system_terminal_command_requires_confirmation_even_by_voice(monkeypatch):
    from nikki.automation import command_intents, commands

    command_intents.register_all_intents(commands)
    monkeypatch.setattr(command_intents.win32_windows, "find_windows", lambda name: [])
    res = REGISTRY.dispatch(NikkiState(), "in terminal run git push", source="voice")
    assert res is not None and res.intent == "CONFIRM_REQUIRED"
    assert "git push" in res.speech


def test_mcp_dev_tools_disabled_by_default_and_frozen_safe(tmp_path, monkeypatch):
    monkeypatch.delenv("NIKKI_DEV_TOOLS", raising=False)
    client = MCPClient()
    assert "dev_tools" not in client.connections
    assert not client.is_mcp_tool("get_git_status")
    schemas = [s["function"]["name"] for s in client.get_tool_schemas("git status")]
    assert "get_git_status" not in schemas

    # Isolated DATA_DIR override controls external mcp_servers.json rather than PROJECT_ROOT/data
    monkeypatch.setattr("nikki.core.mcp.server_config.DATA_DIR", tmp_path)
    assert load_external_server_configs() == {}

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(dev_tools_server.shutil, "which", lambda _name: None)
    assert "standalone app" in dev_tools_server.run_project_tests()


def test_gold_off_by_default_and_frozen_paths(tmp_path, monkeypatch):
    monkeypatch.delenv("NIKKI_GOLD_FEATURES", raising=False)
    assert settings.get_bool("NIKKI_GOLD_FEATURES") is False
    names = {t["function"]["name"] for t in _select_static_tools("")}
    assert "gold_dashboard" not in names
    assert gold_opportunity.DATA_DIR == config.DATA_DIR
    assert info._TRANSLATE_TARGET  # default valid code


def test_hub_ui_hardening_and_defaults(tmp_path, monkeypatch):
    for k in ("NIKKI_HOME_LOCATION", "NIKKI_LLM_BASE_URL", "NIKKI_LLM_MODEL", "NIKKI_LLM_API_KEY", "NIKKI_LLM_BACKEND", "NIKKI_VOICE_INTERRUPT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(keystore, "get_secret", lambda *_a, **_k: None)

    app = QApplication.instance() or QApplication([])
    win = NikkiAppWindow()
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel

        for idx in (0, 2, 3):
            win.tabs.setCurrentIndex(idx)

        win._append_chat_message("user", "<script>alert(1)</script> & Hello")
        assert win._chat_history.texts()[-1] == "<script>alert(1)</script> & Hello"
        shown = win._chat_history.widget().findChildren(QLabel, "bubbleText")
        assert shown and all(label.textFormat() == Qt.PlainText for label in shown)

        assert win._city_input.text() == ""
        assert win._voice_interrupt_chk.isChecked() is True
        # With empty config, Gemini must not be shown alongside localhost Ollama URL
        assert win._llm_provider_combo.currentIndex() == 0
        assert "11434" in win._llm_url_input.text()
    finally:
        win.close()
        app.processEvents()


def test_populate_bundle_extras_separates_installed_vs_portable(tmp_path):
    from scripts.build_package import populate_bundle_extras

    dist_dir = tmp_path / "Nikki_App"
    dist_dir.mkdir()
    (dist_dir / "portable.txt").write_text("stale", encoding="utf-8")
    (dist_dir / "data").mkdir()
    (dist_dir / "data" / "models_ready.json").write_text('{"models":{"tts":"ready"}}', encoding="utf-8")

    populate_bundle_extras(dist_dir, portable=False)
    assert not (dist_dir / "portable.txt").exists()
    assert not (dist_dir / "Launch_Nikki.bat").exists()
    assert not (dist_dir / "data").exists()
    assert (dist_dir / "THIRD_PARTY_NOTICES.md").is_file()

    populate_bundle_extras(dist_dir, portable=True)
    assert (dist_dir / "portable.txt").is_file()
    assert (dist_dir / "data" / "appearance.json").is_file()
    assert '"robot"' in (dist_dir / "data" / "appearance.json").read_text(encoding="utf-8")
    assert not (dist_dir / "data" / "models_ready.json").exists()
