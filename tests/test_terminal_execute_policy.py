from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.ai.threads import ThreadStore
from nikki.automation import command_intents, commands
from nikki.core.intents import REGISTRY
from nikki.interaction import system_control
from nikki.perception import win32_windows


@pytest.fixture
def terminal(monkeypatch):
    win = SimpleNamespace(hwnd=10, pid=42, process="powershell.exe")
    monkeypatch.setattr(win32_windows, "find_windows", lambda query: [win])
    monkeypatch.setattr(command_intents.permissions, "is_granted", lambda name: True)
    monkeypatch.setattr(commands.history, "record", Mock())
    send = Mock(return_value=True)
    monkeypatch.setattr(system_control, "send_keys_to_target", send)
    return SimpleNamespace(threads=ThreadStore(), muted=False, bus=None, win=win, send=send)


@pytest.mark.parametrize("source", ["voice", "text"])
def test_blocked_even_when_preconfirmed(terminal, source):
    result = REGISTRY.dispatch(terminal, "in terminal run Remove-Item -Recurse demo", source=source, confirmed=True)
    assert not result.ok and "blocked" in result.speech
    assert terminal.threads.active() is None
    terminal.send.assert_not_called()


@pytest.mark.parametrize("source", ["voice", "text"])
def test_read_runs_without_prompt(terminal, source):
    result = REGISTRY.dispatch(terminal, "run git status in terminal", source=source)
    assert result.ok and terminal.threads.active() is None
    assert terminal.send.call_args.args[1] == "git status"


@pytest.mark.parametrize("source", ["voice", "text"])
def test_compound_commands_cannot_use_the_read_bypass(terminal, source):
    commands.handle("in terminal run git status && git push", None, terminal, source=source)
    assert "git status && git push" in terminal.threads.active().question
    commands.handle("no", None, terminal, source=source)
    commands.handle("in terminal run git status && shutdown /s", None, terminal, source=source)
    assert terminal.threads.active() is None
    terminal.send.assert_not_called()


def test_a_title_match_is_not_a_terminal(terminal):
    terminal.win.process = "notepad.exe"
    result = REGISTRY.dispatch(terminal, "in terminal run git status")
    assert not result.ok
    terminal.send.assert_not_called()


@pytest.mark.parametrize("source", ["voice", "text"])
def test_approval_includes_the_exact_command(terminal, source):
    cmd = "git push Origin Feature/" + "A" * 110
    commands.handle("in terminal run " + cmd, None, terminal, source=source)
    assert cmd in terminal.threads.active().question
    terminal.send.assert_not_called()
    commands.handle("yes", None, terminal, source=source)
    terminal.send.assert_called_once_with("powershell.exe", cmd, press_enter=True, expected_window=terminal.win)


@pytest.mark.parametrize("change", ["cancel", "command", "args", "read", "window", "permission"])
def test_terminal_rechecks_before_sending(terminal, change, monkeypatch):
    res = REGISTRY.dispatch(terminal, "in terminal run pytest", confirmed=True)
    assert res.intent == "CONFIRM_REQUIRED"
    if change == "command":
        terminal.threads.active().context["text"] = "in terminal run git push"
    if change == "args":
        terminal.threads.active().context["match_info"]["command"] = "git push"
    if change == "read":
        terminal.threads.active().context["text"] = "in terminal run git status"
    if change == "window":
        terminal.win.hwnd += 1
    if change == "permission":
        monkeypatch.setattr(command_intents.permissions, "is_granted", lambda name: False)
    commands._resolve_open_thread("no" if change == "cancel" else "yes", terminal)
    terminal.send.assert_not_called()


def test_focus_loss_prevents_enter(monkeypatch):
    from nikki.agent import window_guard

    win = SimpleNamespace(hwnd=1, pid=2)
    keys = Mock()
    monkeypatch.setattr(system_control, "pyautogui", keys)
    monkeypatch.setattr(win32_windows, "focus_window", lambda hwnd: True)
    monkeypatch.setattr(window_guard, "foreground_window", Mock(side_effect=[win, None]))
    assert not system_control.send_keys_to_target("cmd", "git status", expected_window=win)
    keys.press.assert_not_called()


def test_router_asks_with_command_and_preserves_the_approved_target(terminal):
    from nikki.ai import request_router

    plan = request_router.Plan("ask", "TERMINAL_EXECUTE", "in terminal run git push Origin Topic")
    request_router._ask_first(terminal, plan, None, "text")
    assert "git push Origin Topic" in terminal.threads.active().question
    terminal.send.assert_not_called()
    commands._resolve_open_thread("yes", terminal)
    assert terminal.send.call_args.args[1] == "git push Origin Topic"
