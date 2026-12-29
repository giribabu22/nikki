"""Conversation through a signed-in AI app (nikki/ai/cli_brain.py)."""
from __future__ import annotations

import json
import os
import sys
import time

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from nikki.ai import cli_brain, llm, provider_auth
from nikki.core import keystore

FAKE = '''
import json, os, sys, time
slug, mode, seen = sys.argv[1:4]
asked = sys.stdin.readline() if slug == "antigravity" else sys.stdin.read()
json.dump({"asked": asked, "env": sorted(os.environ), "cwd": os.getcwd()}, open(seen, "w"))
def out(data):
    print(json.dumps(data), flush=True)
def delta(text):
    if slug == "claude":
        out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}})
    elif slug == "antigravity":
        out({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": text}})
    else:
        out({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
def end(ok, text):
    if slug == "claude":
        out({"type": "result", "is_error": not ok, "result": text})
    elif slug == "antigravity":
        out({"event": "result", "result": {"status": "SUCCESS" if ok else "ERROR", "response": text, "error": text}})
    else:
        out({"type": "turn.completed"} if ok else {"type": "turn.failed", "error": {"message": text}})
if mode == "ok":
    print("not json")
    delta("Hello "); delta("there"); end(True, "Hello there")
elif mode == "limit":
    end(False, "You've hit your usage limit.")
elif mode == "crash":
    sys.stderr.write("unknown flag"); sys.exit(2)
elif mode == "hang":
    time.sleep(30)
'''


@pytest.fixture
def fake_cli(monkeypatch, tmp_path):
    script, seen = tmp_path / "fake.py", tmp_path / "seen.json"
    script.write_text(FAKE, encoding="utf-8")
    cli_brain.clear_errors()
    monkeypatch.setattr(cli_brain.shutil, "which", lambda name: f"C:/fake/{name}.exe")
    monkeypatch.setattr(cli_brain, "prewarm_in_background", lambda: None)

    def use(slug, mode="ok"):
        monkeypatch.setenv("NIKKI_LLM_PROVIDER", slug)
        monkeypatch.setattr(
            cli_brain, "command", lambda *_a, **_k: [sys.executable, str(script), slug, mode, str(seen)])
        return seen

    yield use
    cli_brain.clear_errors()


@pytest.fixture
def local_only(monkeypatch):
    calls = []
    local = llm._Endpoint("http://127.0.0.1:11434/v1", "gemma3:4b", "ollama", True)
    monkeypatch.setattr(llm, "_endpoints", lambda: [local])
    monkeypatch.setattr(llm, "_work_endpoints", lambda _action: [local])

    def answer(endpoint, _payload, _timeout, action):
        calls.append((endpoint.model, action))
        return {"role": "assistant", "content": "local answer"}

    monkeypatch.setattr(llm, "_complete_message_at", answer)
    return calls


@pytest.mark.parametrize("slug", cli_brain.CHAT_PROVIDERS)
def test_reply_streams_from_the_signed_in_app(fake_cli, local_only, monkeypatch, slug):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-private")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    monkeypatch.setenv("GEMINI_API_KEY", "g-x")
    seen = fake_cli(slug)
    messages = [
        {"role": "system", "content": "You are Nikki."},
        {"role": "assistant", "content": "Hi."},
        {"role": "user", "content": "my secret plan"},
    ]
    assert "".join(llm.chat_stream(messages)) == "Hello there"
    sent = json.loads(seen.read_text())
    asked = json.loads(sent["asked"])["message"]["content"] if slug == "antigravity" else sent["asked"]
    assert "You are Nikki." in asked and "Nikki: Hi." in asked and "User: my secret plan" in asked
    assert "NIKKI_LLM_API_KEY" not in sent["env"]
    assert not set(provider_auth._API_KEY_NAMES[slug]) & set(sent["env"])
    assert os.path.basename(sent["cwd"]) == "nikki-ai-app"
    assert local_only == []


def test_background_and_computer_control_stay_on_the_other_brain(fake_cli, local_only):
    fake_cli("antigravity")
    ask = [{"role": "user", "content": "hi"}]
    assert llm.chat(ask) == "local answer"
    with llm.interactive_turn():
        assert llm.chat(ask) == "Hello there"
        assert llm.chat(ask, work=True) == "local answer"
        assert llm.chat_with_tools(ask, [])["content"] == "local answer"
    assert [action for _model, action in local_only] == ["chat", "work", "tools"]


def test_it_answers_when_it_is_the_only_brain(fake_cli, monkeypatch):
    fake_cli("claude")
    monkeypatch.setattr(llm, "_endpoints", lambda: [])
    assert llm.available() is True
    assert llm.chat([{"role": "user", "content": "hi"}]) == "Hello there"


@pytest.mark.parametrize("mode, words", [
    ("limit", "out of usage"), ("crash", "unknown flag"),
])
def test_failure_hands_over_and_is_not_retried_every_turn(fake_cli, local_only, mode, words):
    fake_cli("codex", mode)
    ask = [{"role": "user", "content": "hi"}]
    with llm.interactive_turn():
        assert llm.chat(ask) == "local answer"
    assert words in cli_brain.last_error("codex")
    assert cli_brain.endpoint() is None


def test_a_hung_app_is_stopped_in_time(fake_cli):
    fake_cli("claude", "hang")
    started = time.monotonic()
    with pytest.raises(cli_brain.CliError, match="no complete answer"):
        list(cli_brain.stream(cli_brain.endpoint(), [{"role": "user", "content": "hi"}], 1.0))
    assert time.monotonic() - started < 5


def test_commands_switch_tools_off_and_never_carry_the_conversation(monkeypatch):
    claude = cli_brain.command("claude", "claude", "sonnet")
    assert claude[claude.index("--tools") + 1] == "" and "--safe-mode" in claude and "--strict-mcp-config" in claude
    agy = cli_brain.command("antigravity", "agy", "gemini-helium", "high")
    denied = json.loads(agy[agy.index("--settings") + 1])["permissions"]["deny"]
    assert {"command(*)", "read_file(*)", "write_file(*)", "mcp(*)"} <= set(denied)
    assert "--sandbox" in agy and "--dangerously-skip-permissions" not in agy
    assert agy[agy.index("--effort") + 1] == "high"
    codex = cli_brain.command("codex", "codex", "default")
    assert codex[codex.index("--sandbox") + 1] == "read-only" and "shell_tool" in codex and "--model" not in codex
    with pytest.raises(cli_brain.CliError):
        cli_brain.command("claude", "claude", "--dangerously-skip-permissions")
    with pytest.raises(cli_brain.CliError):
        cli_brain.command("grok", "grok", "default")


def test_claude_sign_in_is_not_offered_in_the_installed_app(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_PROVIDER", "claude")
    assert cli_brain.selected().slug == "claude"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert cli_brain.selected() is None
    assert cli_brain.can_chat("antigravity") is True


def test_settings_tests_and_saves_the_selected_app(fake_cli, monkeypatch, tmp_path):
    from nikki.ui import ui_buadive_providers as bp
    from nikki.ui.ui_app_window import NikkiAppWindow

    fake_cli("")
    boxes, asked = [], []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **_k: boxes.append(a[2]))
    monkeypatch.setattr(keystore, "get_secret", lambda *_a, **_k: "")
    monkeypatch.setattr(keystore, "set_secret", lambda *_a, **_k: True)
    env_file = tmp_path / ".env"
    env_file.write_text("NIKKI_LLM_MODEL=gemma3:4b\n", encoding="utf-8")
    monkeypatch.setattr(keystore, "ENV_PATH", env_file)
    monkeypatch.setattr(bp, "scan_cli_providers", lambda: {"antigravity": "C:/fake/agy.exe"})
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("NIKKI_LLM_MODEL", "gemma3:4b")
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "local")
    monkeypatch.setenv("NIKKI_REASONING_EFFORT", "")
    monkeypatch.setenv("NIKKI_RESPONSE_LENGTH", "short")
    monkeypatch.setenv("NIKKI_CLI_MODEL", "")
    monkeypatch.setattr(cli_brain, "test", lambda slug, model, effort: asked.append((slug, model)) or (True, "answered"))

    app = QApplication.instance() or QApplication([])
    win = NikkiAppWindow()
    try:
        win.tabs.setCurrentIndex(2)
        app.processEvents()
        win._provider_pill_buttons["antigravity"].click()
        win._quick_model_buttons["gemini-helium"].click()
        win._test_llm_btn.click()
        for _ in range(100):
            app.processEvents()
            if boxes:
                break
            time.sleep(0.02)
        assert asked == [("antigravity", "gemini-helium")]
        assert "Antigravity" in boxes[0] and "Ollama" not in boxes[0]

        win._on_save_llm_config()
        assert os.environ["NIKKI_LLM_PROVIDER"] == "antigravity"
        assert os.environ["NIKKI_CLI_MODEL"] == "gemini-helium"
        assert os.environ["NIKKI_LLM_MODEL"] == "gemma3:4b"
        saved = env_file.read_text(encoding="utf-8")
        assert "NIKKI_LLM_PROVIDER=antigravity" in saved and "NIKKI_LLM_MODEL=gemma3:4b" in saved

        win._sync_brain_config()
        assert win._provider_pill_buttons["antigravity"].isChecked()
        assert win._llm_model_input.text() == "gemini-helium"
        assert win._provider_status_chips["ollama"].text() != "Active"
        assert win._cli_provider_rows["antigravity"][1].text() == "In use"
        assert win._active_brain_row.title.text() == "Other brain"
        win._apply_model_statuses({"ollama": True, "llm": True})
        assert "Antigravity" in win._header_brain_pill.text()

        win._provider_pill_buttons["grok"].click()
        win._on_save_llm_config()
        assert os.environ["NIKKI_LLM_PROVIDER"] == "antigravity"

        win._provider_pill_buttons["ollama"].click()
        win._on_save_llm_config()
        assert os.environ["NIKKI_LLM_PROVIDER"] == "ollama"
        assert os.environ["NIKKI_LLM_MODEL"] == "gemma3:4b"
        assert win._active_brain_row.title.text() == "Active brain"
        assert cli_brain.endpoint() is None
    finally:
        win.close()
        win.deleteLater()
