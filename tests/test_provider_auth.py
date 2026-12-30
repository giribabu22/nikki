"""Tests for unified AI provider auth module and Hub/Settings/LLM integration."""
from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMessageBox

from nikki.ai import llm, provider_auth as pa
from nikki.core import keystore
from nikki.ui import ui_buadive_providers as bp
from nikki.ui import ui_onboarding
from nikki.ui.ui_app_window import NikkiAppWindow


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_ui_wrapper_reexports_backend_module():
    assert bp.PROVIDER_SPECS is pa.PROVIDER_SPECS
    assert bp.probe_cli_auth is pa.probe_cli_auth
    assert bp.scan_all_providers is pa.scan_all_providers


def test_resolve_api_key_and_llm_env_fallback(monkeypatch):
    env = {
        "NIKKI_LLM_BASE_URL": "https://api.openai.com/v1",
        "OPENAI_API_KEY": "sk-env-openai-key",
        "ANTHROPIC_API_KEY": "sk-ant-env-key",
        "GEMINI_API_KEY": "AIza-env-gemini-key",
    }
    key, src = pa.resolve_api_key_with_source("https://api.openai.com/v1", environ=env, get_secret_fn=lambda _k: "")
    assert key == "sk-env-openai-key"
    assert src == "OPENAI_API_KEY"

    # Explicit slug queries matching provider env var even when another provider is active
    g_key, g_src = pa.resolve_api_key_with_source(slug="gemini", environ=env, get_secret_fn=lambda _k: "")
    assert g_key == "AIza-env-gemini-key"
    assert g_src == "GEMINI_API_KEY"

    a_key, a_src = pa.resolve_api_key_with_source(slug="anthropic", environ=env, get_secret_fn=lambda _k: "")
    assert a_key == "sk-ant-env-key"
    assert a_src == "ANTHROPIC_API_KEY"

    # llm._cloud_available() & _config() fall back seamlessly when NIKKI_LLM_API_KEY is unset
    monkeypatch.delenv("NIKKI_LLM_API_KEY", raising=False)
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("NIKKI_LLM_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-openai-key")
    assert llm._cloud_available() is True
    assert llm._config()[2] == "sk-env-openai-key"

    # Local placeholder keys never count as a cloud API key
    local_env = {"NIKKI_LLM_BASE_URL": "https://api.openai.com/v1", "NIKKI_LLM_API_KEY": "ollama"}
    assert pa.resolve_api_key(slug="openai", environ=local_env, get_secret_fn=lambda _k: "") == ""


def test_scan_all_providers_and_summary_counts():
    env = {"OPENAI_API_KEY": "sk-test-123456"}
    fake_which = lambda name: r"C:\tools\agy.exe" if name == "agy" else None
    fake_runner = lambda cmd, _t: SimpleNamespace(returncode=0, stdout="Signed in as me@example.com", stderr="")

    statuses = pa.scan_all_providers(
        probe_cli=True,
        which_fn=fake_which,
        runner=fake_runner,
        environ=env,
        get_secret_fn=lambda _k: "",
        ollama_running_fn=lambda: True,
        local_ready_fn=lambda: False,
    )
    assert len(statuses) == 15
    assert statuses["ollama"].state == "local_ready"
    assert statuses["builtin"].state == "local_offline"
    assert statuses["openai"].state == "configured"
    assert statuses["openai"].source == "OPENAI_API_KEY"
    assert "sk-test" not in statuses["openai"].detail
    assert statuses["gemini"].state == "missing_key"
    assert statuses["antigravity"].state == "signed_in"
    assert statuses["antigravity"].account == "me@example.com"
    assert statuses["codex"].state == "not_installed"

    summary = pa.summary_counts(statuses)
    assert "1 local ready" in summary
    assert "1 API key" in summary
    assert "1 CLI signed in" in summary


def test_launch_cli_auth_command_uses_hardcoded_args():
    agy = pa.SPECS_BY_SLUG["antigravity"]
    launched = []
    ok, msg = pa.launch_cli_auth_command(
        agy,
        "login",
        which_fn=lambda _b: r"C:\tools\agy.exe",
        popen_fn=lambda cmd: launched.append(cmd),
    )
    assert ok is True
    assert launched == [[r"C:\tools\agy.exe", "login"]]
    assert "Sign-in started" in msg

    ok_miss, _ = pa.launch_cli_auth_command(agy, "login", which_fn=lambda _b: None)
    assert ok_miss is False

    pi = pa.SPECS_BY_SLUG["pi"]
    ok_pi, _ = pa.launch_cli_auth_command(pi, "logout", which_fn=lambda _b: r"C:\tools\pi.exe")
    assert ok_pi is False


def test_onboarding_brain_state_names_active_provider(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "cloud")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("NIKKI_LLM_PROVIDER", "openai")
    monkeypatch.delenv("NIKKI_LLM_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-key-999")
    monkeypatch.setattr(keystore, "get_secret", lambda *_a, **_k: "")
    state, line = ui_onboarding.brain_state()
    assert state == ui_onboarding.BRAIN_READY
    assert "OpenAI" in line
    assert "OPENAI_API_KEY" in line


def test_settings_row_header_pill_and_logout_confirmation(monkeypatch):
    _app()
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("NIKKI_LLM_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("NIKKI_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-key-999")
    monkeypatch.delenv("NIKKI_LLM_API_KEY", raising=False)
    monkeypatch.setattr(keystore, "get_secret", lambda *_a, **_k: "")

    win = NikkiAppWindow()
    try:
        win.tabs.setCurrentIndex(3)
        assert hasattr(win, "_settings_providers_row")
        win._refresh_settings_providers_summary()
        assert "1 API key" in win._settings_providers_row.sub.text()

        # Clicking the Settings row navigates straight to AI setup -> Providers
        win._settings_providers_row.click()
        assert win.tabs.currentIndex() == 2
        assert win._brain_stack.currentIndex() == 3

        # Header brain pill shows exact active provider + model
        win._apply_model_statuses({"ollama": False, "local_brain": False, "llm": True})
        assert "OpenAI: gpt-4o-mini" in win._header_brain_pill.toolTip()

        # Logout requires explicit Yes confirmation
        calls = []
        monkeypatch.setattr(pa, "launch_cli_auth_command", lambda spec, action: calls.append((spec.slug, action)) or (True, "ok"))
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
        win._on_cli_auth_action("logout", slug="antigravity")
        assert calls == []

        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
        win._on_cli_auth_action("logout", slug="antigravity")
        assert calls == [("antigravity", "logout")]
    finally:
        win.close()
        win.deleteLater()
