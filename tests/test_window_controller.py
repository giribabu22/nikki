"""Tests for targeted window controller and desktop browser automation."""
from __future__ import annotations

import pytest

from nikki.automation import window_controller
from nikki.perception.win32_windows import WindowInfo


@pytest.fixture
def mock_win():
    return WindowInfo(
        hwnd=9999,
        title="GitHub - mukul975/mcp-windows-automation - Google Chrome",
        process="chrome.exe",
        pid=1234,
        class_name="Chrome_WidgetWin_1",
        minimized=False,
    )


@pytest.fixture
def mock_terminal():
    return WindowInfo(
        hwnd=8888,
        title="Admin: Windows PowerShell",
        process="powershell.exe",
        pid=5678,
        class_name="ConsoleWindowClass",
        minimized=False,
    )


def test_focus_target(mock_win, monkeypatch, engine):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win] if "chrome" in t else [])

    ok, msg = window_controller.focus_target("chrome")
    assert ok is True and "chrome" in msg.lower()
    assert engine.calls == [("focus", ("9999",), {})]


def test_snap_target(mock_win, monkeypatch, engine):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win])

    ok, msg = window_controller.snap_target("chrome", side="left")
    assert ok is True and "left" in msg
    assert engine.calls == [("manage_window", ("9999", "snap"), {"side": "left"})]


def test_save_in_target(monkeypatch):
    saved = []
    monkeypatch.setattr(window_controller.system_control, "save_file", lambda t: saved.append(t) or True)

    ok, msg = window_controller.save_in_target("vs code")
    assert ok is True
    assert saved == ["vs code"]
    assert "Saved" in msg


def test_execute_in_terminal(mock_terminal, monkeypatch):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_terminal] if "powershell" in t else [])
    executed = []
    monkeypatch.setattr(
        window_controller.system_control,
        "send_keys_to_target",
        lambda target, cmd, press_enter=True: executed.append((target, cmd, press_enter)) or True,
    )

    ok, msg = window_controller.execute_in_terminal("pytest")
    assert ok is True
    assert executed == [("powershell", "pytest", True)]
    assert "pytest" in msg


def test_interrupt_terminal(mock_terminal, monkeypatch):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_terminal] if "powershell" in t else [])
    hotkeys = []
    monkeypatch.setattr(
        window_controller.system_control,
        "send_hotkey",
        lambda target, keys: hotkeys.append((target, keys)) or True,
    )

    ok, msg = window_controller.interrupt_terminal()
    assert ok is True
    assert hotkeys == [("powershell", ["ctrl", "c"])]


def test_browser_controls(mock_win, monkeypatch, engine):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win])
    sent = []
    engine.result["find_browser"] = {"hwnd": 9999, "pid": 1234, "title": mock_win.title, "process_name": "chrome.exe", "is_minimized": False}
    engine.browser_command = lambda window, command, text="", **_kw: sent.append((window, command, text)) or {"verified": True}
    steps = [
        lambda: window_controller.new_browser_tab(url="https://github.com", browser_app="chrome"),
        lambda: window_controller.close_browser_tab("chrome"),
        lambda: window_controller.refresh_browser("chrome"),
        lambda: window_controller.zoom_browser("in", "chrome"),
        lambda: window_controller.next_browser_tab("chrome"),
        lambda: window_controller.previous_browser_tab("chrome"),
        lambda: window_controller.browser_go_back("chrome"),
        lambda: window_controller.browser_go_forward("chrome"),
        lambda: window_controller.reopen_browser_tab("chrome"),
    ]
    assert all(step()[0] is True for step in steps)
    assert len(sent) == len(steps) and {s[0] for s in sent} == {"9999"}
    assert sent[0][2] == "https://github.com" and len({s[1] for s in sent}) == len(steps)


def test_close_target(mock_win, monkeypatch, engine):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win] if t == "chrome" else [])
    ok, msg = window_controller.close_target("chrome")
    assert ok is True and "Closed chrome" in msg
    assert engine.calls == [("close_app", ("9999",), {})]

    ok_fail, msg_fail = window_controller.close_target("unknown_app")
    assert ok_fail is False and "couldn't find" in msg_fail


def test_planner_multi_step_execution(mock_win, mock_terminal, monkeypatch):
    """Verify that AIPlanner can plan and execute targeted actions action-by-action."""
    from nikki.ai.planner import AIPlanner
    from nikki.core.state import NikkiState

    state = NikkiState()
    planner = AIPlanner(state=state)

    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_terminal] if "powershell" in t or "terminal" in t else [mock_win])
    monkeypatch.setattr(window_controller.system_control, "send_keys_to_target", lambda t, c, press_enter=True: True)
    monkeypatch.setattr("nikki.automation.command_intents.win32_windows.find_windows", lambda t: [mock_terminal] if "powershell" in t or "terminal" in t else [mock_win])
    monkeypatch.setattr("nikki.automation.command_intents.system_control.send_keys_to_target", lambda t, c, **kw: True)

    res2 = planner.execute_tool("run_terminal_command", {"command": "git push"})
    assert res2.intent == "CONFIRM_REQUIRED"
    assert "git push" in res2.speech
    assert "terminal" in res2.speech.lower()

    from nikki.core.intents import REGISTRY
    res2_confirmed = REGISTRY.dispatch(state, "in terminal run git status", confirmed=True)
    assert res2_confirmed.ok is True
    assert res2_confirmed.intent == "TERMINAL_EXECUTE"

    monkeypatch.setattr(window_controller, "switch_browser_tab", lambda query, browser_app="chrome": (True, f"Switched to {query} tab."))
    res4 = planner.execute_tool("switch_browser_tab", {"tab_name": "github"})
    assert res4.ok is True
    assert res4.intent == "DESKTOP_BROWSER_TAB"


def test_active_window_intents_route_through_window_controller(monkeypatch):
    from nikki.agent import drivers
    from nikki.automation import command_intents
    from nikki.core import permissions
    from nikki.core.intents import REGISTRY
    from nikki.core.state import NikkiState

    state = NikkiState()
    monkeypatch.setattr(drivers, "native_selected", lambda: False)
    monkeypatch.setattr(command_intents.tts, "say", lambda *a, **k: None)
    monkeypatch.setattr(permissions, "is_granted", lambda _perm: True)
    routed = []
    monkeypatch.setattr(window_controller, "close_target", lambda t: routed.append(("close", t)) or (True, "Closed the active window."))
    monkeypatch.setattr(window_controller, "minimize_target", lambda t: routed.append(("minimize", t)) or (True, "Minimized the active window."))
    monkeypatch.setattr(window_controller, "maximize_target", lambda t: routed.append(("maximize", t)) or (True, "Maximized the active window."))

    r1 = REGISTRY.dispatch(state, "close this window", confirmed=True)
    r2 = REGISTRY.dispatch(state, "minimize this window", confirmed=True)
    r3 = REGISTRY.dispatch(state, "maximize this window", confirmed=True)
    assert r1.ok and r2.ok and r3.ok
    assert routed == [("close", "window"), ("minimize", "window"), ("maximize", "window")]
