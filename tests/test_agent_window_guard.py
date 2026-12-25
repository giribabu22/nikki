from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from nikki.agent import window_guard
from nikki.perception.win32_windows import WindowInfo


@pytest.mark.parametrize(
    "win,expected_sensitive,expected_cat,expected_blocked",
    [
        (None, False, "", False),
        (WindowInfo(1, "Untitled - Notepad", "notepad.exe", 111, "Notepad", False), False, "", False),
        (WindowInfo(2, "Nikki Hub", "python.exe", os.getpid(), "Qt", False), False, "self", False),
        (WindowInfo(3, "User Account Control", "consent.exe", 222, "Credential Dialog", False), True, "blocked_process", True),
        (WindowInfo(4, "Lock Screen", "lockapp.exe", 223, "Lock", False), True, "blocked_process", True),
        (WindowInfo(5, "Task Manager", "taskmgr.exe", 224, "TaskManagerWindow", False), True, "system_admin", True),
        (WindowInfo(6, "1Password", "1password.exe", 225, "Chrome_WidgetWin_1", False), True, "password_manager", True),
        (WindowInfo(7, "Unlock Bitwarden Vault", "chrome.exe", 226, "Chrome_WidgetWin_1", False), True, "password_manager", True),
        (WindowInfo(8, "Search - InPrivate", "msedge.exe", 227, "Chrome_WidgetWin_1", False), True, "private_browsing", False),
        (WindowInfo(9, "Google Chrome Incognito", "chrome.exe", 228, "Chrome_WidgetWin_1", False), True, "private_browsing", False),
        (WindowInfo(10, ".env - Visual Studio Code", "code.exe", 229, "Chrome_WidgetWin_1", False), True, "secret_editor", False),
        (WindowInfo(11, "secrets.json - Notepad", "notepad.exe", 230, "Notepad", False), True, "secret_editor", False),
        (WindowInfo(12, "Chase Bank - Sign In", "chrome.exe", 231, "Chrome_WidgetWin_1", False), True, "banking_auth", False),
        (WindowInfo(13, "Two-Factor Verification Code", "msedge.exe", 232, "Chrome_WidgetWin_1", False), True, "banking_auth", False),
    ],
)
def test_classify_window_categories(win, expected_sensitive, expected_cat, expected_blocked):
    status = window_guard.classify_window(win)
    assert isinstance(status, window_guard.SensitiveStatus)
    assert status.sensitive is expected_sensitive
    assert status.category == expected_cat
    assert status.blocked is expected_blocked
    as_dict = status.to_dict()
    assert set(as_dict) == {"sensitive", "category", "app", "reason", "blocked"}


def test_classify_window_accepts_mapping_and_inspect_foreground(monkeypatch):
    st = window_guard.classify_window({"title": "KeePassXC Database", "process": "keepassxc.exe", "pid": 9999})
    assert st.sensitive is True and st.blocked is True and st.category == "password_manager"

    fg_win = WindowInfo(77, ".env.local - code", "code.exe", 888, "Chrome_WidgetWin_1", False)
    monkeypatch.setattr(window_guard, "foreground_window", lambda: fg_win)
    res = window_guard.inspect_foreground()
    assert res.sensitive is True
    assert res.category == "secret_editor"
    assert res.blocked is False

    monkeypatch.setattr(window_guard, "foreground_window", lambda: None)
    clear = window_guard.inspect_foreground()
    assert clear.sensitive is False and clear.blocked is False
