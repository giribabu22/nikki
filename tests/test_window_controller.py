"""Tests for targeted window controller and desktop browser automation."""
from __future__ import annotations

from unittest.mock import MagicMock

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


def test_focus_target(mock_win, monkeypatch):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win] if "chrome" in t else [])
    monkeypatch.setattr(window_controller.win32_windows, "focus_window", lambda h: True)

    ok, msg = window_controller.focus_target("chrome")
    assert ok is True
    assert "Google Chrome" in msg or "chrome" in msg.lower()


def test_snap_target(mock_win, monkeypatch):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win])
    snapped = []
    monkeypatch.setattr(window_controller.win32_windows, "snap_window", lambda hwnd, side: snapped.append((hwnd, side)) or True)

    ok, msg = window_controller.snap_target("chrome", side="left")
    assert ok is True
    assert snapped == [(9999, "left")]
    assert "left" in msg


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


def test_browser_controls(mock_win, monkeypatch):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win])
    monkeypatch.setattr(window_controller.win32_windows, "focus_window", lambda h: True)

    hotkeys = []
    writes = []
    fake_pag = MagicMock()
    fake_pag.hotkey = lambda *k: hotkeys.append(k)
    fake_pag.write = lambda t, **kw: writes.append(t)
    fake_pag.press = lambda k: hotkeys.append((k,))

    monkeypatch.setattr("nikki.interaction.system_control.pyautogui", fake_pag)

    # 1. New Tab
    ok, msg = window_controller.new_browser_tab(url="https://github.com", browser_app="chrome")
    assert ok is True
    assert ("ctrl", "t") in hotkeys
    assert "https://github.com" in writes

    # 2. Close Tab
    ok, msg = window_controller.close_browser_tab("chrome")
    assert ok is True
    assert ("ctrl", "w") in hotkeys

    # 3. Refresh Page
    ok, msg = window_controller.refresh_browser("chrome")
    assert ok is True
    assert ("ctrl", "r") in hotkeys

    # 4. Zoom Browser
    ok, msg = window_controller.zoom_browser("in", "chrome")
    assert ok is True
    assert ("ctrl", "+") in hotkeys

    # 5. Next Tab
    ok, msg = window_controller.next_browser_tab("chrome")
    assert ok is True
    assert ("ctrl", "tab") in hotkeys

    # 6. Previous Tab
    ok, msg = window_controller.previous_browser_tab("chrome")
    assert ok is True
    assert ("ctrl", "shift", "tab") in hotkeys

    # 7. Browser Back
    ok, msg = window_controller.browser_go_back("chrome")
    assert ok is True
    assert ("alt", "left") in hotkeys

    # 8. Browser Forward
    ok, msg = window_controller.browser_go_forward("chrome")
    assert ok is True
    assert ("alt", "right") in hotkeys

    # 9. Reopen Closed Tab
    ok, msg = window_controller.reopen_browser_tab("chrome")
    assert ok is True
    assert ("ctrl", "shift", "t") in hotkeys


def test_close_target(mock_win, monkeypatch):
    monkeypatch.setattr(window_controller.win32_windows, "close_app", lambda a: a == "notepad")
    ok, msg = window_controller.close_target("notepad")
    assert ok is True
    assert "Closed notepad" in msg

    ok_fail, msg_fail = window_controller.close_target("unknown_app")
    assert ok_fail is False
    assert "couldn't find" in msg_fail


def test_list_browser_tabs(mock_win, monkeypatch):
    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_win])
    monkeypatch.setattr(window_controller.ui_automation, "available", lambda: False)

    ok, tabs, msg = window_controller.list_browser_tabs("chrome")
    assert ok is True
    assert len(tabs) >= 1
    assert "open tab" in msg


def test_planner_multi_step_execution(mock_win, mock_terminal, monkeypatch):
    """Verify that AIPlanner can plan and execute targeted actions action-by-action."""
    from nikki.ai.planner import AIPlanner
    from nikki.core.state import NikkiState

    state = NikkiState()
    planner = AIPlanner(state=state)

    monkeypatch.setattr(window_controller.win32_windows, "find_windows", lambda t: [mock_terminal] if "powershell" in t or "terminal" in t else [mock_win])
    monkeypatch.setattr(window_controller.win32_windows, "focus_window", lambda h: True)
    monkeypatch.setattr(window_controller.win32_windows, "snap_window", lambda h, side="left": True)
    monkeypatch.setattr(window_controller.system_control, "send_keys_to_target", lambda t, c, press_enter=True: True)
    monkeypatch.setattr("nikki.automation.command_intents.win32_windows.find_windows", lambda t: [mock_terminal] if "powershell" in t or "terminal" in t else [mock_win])
    monkeypatch.setattr("nikki.automation.command_intents.system_control.send_keys_to_target", lambda t, c, press_enter=True: True)

    fake_pag = MagicMock()
    fake_pag.hotkey = MagicMock()
    fake_pag.write = MagicMock()
    fake_pag.press = MagicMock()
    monkeypatch.setattr("nikki.interaction.system_control.pyautogui", fake_pag)

    # Step 1: Focus PowerShell
    res1 = planner.execute_tool("focus_window", {"app_name": "powershell"})
    assert res1.ok is True
    assert res1.intent == "WINDOW_FOCUS"

    # Step 2: Run terminal command (Safety gate: Risk.MEDIUM triggers confirmation thread)
    res2 = planner.execute_tool("run_terminal_command", {"command": "git status"})
    assert res2.intent == "CONFIRM_REQUIRED"
    assert "terminal" in res2.speech.lower()

    # When confirmed by user dispatch:
    from nikki.core.intents import REGISTRY
    res2_confirmed = REGISTRY.dispatch(state, "in terminal run git status")
    assert res2_confirmed.ok is True
    assert res2_confirmed.intent == "TERMINAL_EXECUTE"

    # Step 3: Snap PowerShell to the left
    res3 = planner.execute_tool("snap_window", {"app_name": "powershell", "side": "left"})
    assert res3.ok is True
    assert res3.intent == "WINDOW_SNAP"

    # Step 4: Switch to GitHub browser tab
    monkeypatch.setattr(window_controller, "switch_browser_tab", lambda query, browser_app="chrome": (True, f"Switched to {query} tab."))
    res4 = planner.execute_tool("switch_browser_tab", {"tab_name": "github"})
    assert res4.ok is True
    assert res4.intent == "DESKTOP_BROWSER_TAB"

