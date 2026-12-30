"""Tests for BUA Dive-style Settings UI in Nikki's AI Brain page."""
from __future__ import annotations

import os
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication, QMessageBox

from nikki.ai import llm
from nikki.core import keystore, settings
from nikki.ui import ui_buadive_providers as bp
from nikki.ui.ui_app_window import NikkiAppWindow


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_provider_catalog_and_cli_detection():
    expected_cli = {"antigravity", "codex", "claude", "cursor", "opencode", "grok", "kiro", "pi"}
    cli_slugs = {s.slug for s in bp.PROVIDER_SPECS if s.kind == "cli"}
    assert expected_cli == cli_slugs
    for idx in range(7):
        assert bp.spec_for_combo_index(idx).combo_index == idx

    fake_paths = {"agy": r"C:\tools\agy.exe", "claude": "/usr/local/bin/claude"}
    detected = bp.scan_cli_providers(which_fn=lambda name: fake_paths.get(name))
    assert detected["antigravity"] == r"C:\tools\agy.exe"
    assert detected["claude"] == "/usr/local/bin/claude"
    assert detected["codex"] is None

    assert bp.infer_combo_index("https://api.openai.com/v1") == 5
    assert bp.infer_combo_index("https://api.anthropic.com/v1") == 6
    assert bp.infer_combo_index("", saved_slug="gemini") == 2
    assert bp.infer_combo_index("") == 0
    assert bp.normalize_effort("XHigh") == "xhigh"
    assert bp.normalize_effort("invalid") == ""


def test_reasoning_effort_applies_only_to_cloud_requests(monkeypatch):
    cloud = llm._Endpoint("https://api.openai.com/v1", "o4-mini", "sk-test", False)
    local = llm._Endpoint("http://127.0.0.1:11434/v1", "llama3.2:3b", "ollama", True)

    monkeypatch.setenv("NIKKI_REASONING_EFFORT", "")
    assert "reasoning_effort" not in llm._apply_reasoning_effort(cloud, {"model": "o4-mini"})

    monkeypatch.setenv("NIKKI_REASONING_EFFORT", "xhigh")
    assert llm._apply_reasoning_effort(cloud, {"model": "o4-mini"})["reasoning_effort"] == "xhigh"
    assert "reasoning_effort" not in llm._apply_reasoning_effort(local, {"model": "llama3.2:3b"})


def test_buadive_subtabs_pills_quick_models_and_save(monkeypatch, tmp_path):
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(keystore, "get_secret", lambda *_a, **_k: "")
    monkeypatch.setattr(keystore, "set_secret", lambda *_a, **_k: True)
    env_file = tmp_path / ".env"
    env_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(keystore, "ENV_PATH", env_file)
    for key in (
        "NIKKI_LLM_BASE_URL",
        "NIKKI_LLM_MODEL",
        "NIKKI_LLM_API_KEY",
        "NIKKI_LLM_PROVIDER",
        "NIKKI_REASONING_EFFORT",
        "NIKKI_LLM_BACKEND",
    ):
        monkeypatch.delenv(key, raising=False)

    app = _app()
    win = NikkiAppWindow()
    try:
        win.tabs.setCurrentIndex(2)
        app.processEvents()

        # 5 BUA Dive-style sub-tabs exist.
        assert list(win._brain_subtab_buttons.keys()) == ["model", "voice", "controls", "providers", "updates"]
        for i in range(5):
            win._brain_subtab_buttons[("model", "voice", "controls", "providers", "updates")[i]].click()
            assert win._brain_stack.currentIndex() == i
        win._brain_subtab_buttons["model"].click()

        # Select Gemini pill -> updates combo, URL, model, quick chips, and key controls.
        win._provider_pill_buttons["gemini"].click()
        assert win._llm_provider_combo.currentIndex() == 2
        assert "googleapis.com" in win._llm_url_input.text()
        assert "gemini-4-hydrogen" in win._quick_model_buttons
        win._quick_model_buttons["gemini-4-hydrogen"].click()
        assert win._llm_model_input.text() == "gemini-4-hydrogen"

        # Select OpenAI pill -> updates combo and URL.
        win._provider_pill_buttons["openai"].click()
        assert win._llm_provider_combo.currentIndex() == 5
        assert "api.openai.com" in win._llm_url_input.text()
        assert "o4-mini" in win._quick_model_buttons
        win._quick_model_buttons["o4-mini"].click()

        # Reasoning Effort toggle saves and clears cleanly.
        win._effort_buttons["high"].click()
        assert win._selected_reasoning_effort == "high"
        win._api_key_input.setText("sk-demo-key")
        win._on_save_llm_config()
        assert os.environ.get("NIKKI_LLM_PROVIDER") == "openai"
        assert os.environ.get("NIKKI_LLM_MODEL") == "o4-mini"
        assert os.environ.get("NIKKI_REASONING_EFFORT") == "high"
        assert settings.get_str("NIKKI_REASONING_EFFORT") == "high"

        # Toggle active effort off clears it.
        win._effort_buttons["high"].click()
        assert win._selected_reasoning_effort == ""

        # Looking at a signed-in app does NOT clobber the OpenAI config.
        monkeypatch.setattr(bp, "scan_cli_providers", lambda: {"antigravity": r"C:\tools\agy.exe"})
        win._last_cli_providers = None
        win._provider_pill_buttons["antigravity"].click()
        assert not win._cli_banner_holder.isHidden()
        assert "detected at" in win._cli_banner_lbl.text()
        assert win._llm_provider_combo.currentIndex() == 5
        assert win._llm_model_input.text() == "gemini-4-hydrogen"
        win._leave_cli_provider()
        assert win._llm_model_input.text() == "o4-mini"
        win._provider_pill_buttons["antigravity"].click()

        # Applying scanned auth status displays the signed-in account email on both tabs.
        win._on_cli_auth_scanned({
            "antigravity": bp.CliAuthStatus(
                "antigravity",
                r"C:\tools\agy.exe",
                "signed_in",
                account="user@example.com",
                detail="Signed in as user@example.com",
            )
        })
        assert win._cli_auth_chip.text() == "Signed in"
        assert "user@example.com" in win._cli_auth_account_lbl.text()
        row, chip = win._cli_provider_rows["antigravity"]
        assert chip.text() == "Signed in"
        assert "user@example.com" in row.sub.text()

        # Switching back to Anthropic works cleanly and hides CLI banner.
        win._provider_pill_buttons["anthropic"].click()
        assert win._cli_banner_holder.isHidden()
        assert win._llm_provider_combo.currentIndex() == 6
        assert "api.anthropic.com" in win._llm_url_input.text()

        # Clear key removes the entered key.
        win._api_key_input.setText("sk-ant-demo")
        win._on_clear_api_key()
        assert win._api_key_input.text() == ""
        assert "NIKKI_LLM_API_KEY" not in os.environ

        # Updates tab handles missing update feed honestly.
        monkeypatch.delenv("NIKKI_UPDATE_URL", raising=False)
        win._on_updates_checked(None, "no_feed")
        assert "No update feed URL configured" in win._update_status_lbl.text()
        win._on_updates_checked(MagicMock(version="9.9.9"), "")
        assert "9.9.9" in win._update_status_lbl.text()
    finally:
        win.close()
        win.deleteLater()


def test_probe_cli_auth_parses_json_text_timeout_and_redacts_secrets():
    import subprocess
    from types import SimpleNamespace

    # JSON output (Claude style)
    claude_spec = bp.SPECS_BY_SLUG["claude"]
    seen_cmds = []

    def json_runner(cmd, _timeout):
        seen_cmds.append(cmd)
        return SimpleNamespace(
            returncode=0,
            stdout='{"loggedIn": true, "email": "dev@example.com", "authMethod": "claude.ai"}',
            stderr="",
        )

    st = bp.probe_cli_auth(claude_spec, which_fn=lambda _b: r"C:\bin\claude.exe", runner=json_runner)
    assert seen_cmds[0] == [r"C:\bin\claude.exe", "auth", "status"]
    assert st.state == "signed_in"
    assert st.account == "dev@example.com"
    assert st.detail == "claude.ai"

    # Plain-text logged out
    codex_spec = bp.SPECS_BY_SLUG["codex"]
    st_out = bp.probe_cli_auth(
        codex_spec,
        which_fn=lambda _b: r"C:\bin\codex.exe",
        runner=lambda _c, _t: SimpleNamespace(returncode=1, stdout="Not logged in", stderr=""),
    )
    assert st_out.state == "signed_out"

    # Secret redaction in free-text output
    st_secret = bp.probe_cli_auth(
        codex_spec,
        which_fn=lambda _b: r"C:\bin\codex.exe",
        runner=lambda _c, _t: SimpleNamespace(
            returncode=0,
            stdout="Logged in with token sk-proj-abcdefghijklmnopqrstuvwxyz123456",
            stderr="",
        ),
    )
    assert st_secret.state == "signed_in"
    assert "sk-proj-" not in st_secret.detail
    assert "REDACTED" in st_secret.detail

    # Antigravity login --status exit code 0 without email
    agy_spec = bp.SPECS_BY_SLUG["antigravity"]
    st_agy = bp.probe_cli_auth(
        agy_spec,
        which_fn=lambda _b: r"C:\bin\agy.exe",
        runner=lambda _c, _t: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    assert st_agy.state == "signed_in"

    # Missing binary
    assert bp.probe_cli_auth(agy_spec, which_fn=lambda _b: None).state == "not_installed"

    # Timeout
    def timeout_runner(_cmd, _timeout):
        raise subprocess.TimeoutExpired(cmd="claude", timeout=5)

    assert bp.probe_cli_auth(claude_spec, which_fn=lambda _b: r"C:\bin\claude.exe", runner=timeout_runner).state == "timeout"

    # Pi has no confirmed status command
    pi_spec = bp.SPECS_BY_SLUG["pi"]
    assert bp.probe_cli_auth(pi_spec, which_fn=lambda _b: r"C:\bin\pi.exe").state == "unknown"
