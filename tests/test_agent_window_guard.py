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


REAL_FOREGROUND_WINDOW = window_guard.foreground_window
DESKTOP = {
    501: WindowInfo(501, "Reading list - Google Chrome (Incognito)", "chrome.exe", 7001, "Chrome_WidgetWin_1", False),
    502: WindowInfo(502, "Family.kdbx", "keepassxc.exe", 7002, "Qt", False),
    503: WindowInfo(503, "Do you want to allow this?", "consent.exe", 7003, "$$$Secure UAP", False),
    504: WindowInfo(504, "Enter your PIN", "explorer.exe", 7004, "Credential Dialog Xaml Host", False),
    505: WindowInfo(505, "Untitled - Notepad", "notepad.exe", 7005, "Notepad", False),
    506: WindowInfo(506, "Start page - InPrivate - Microsoft Edge", "msedge.exe", 7006, "Chrome_WidgetWin_1", False),
    507: WindowInfo(507, "Services", "mmc.exe", 7007, "MMCMainFrame", False),
    508: WindowInfo(508, "Statement - Chase Bank", "firefox.exe", 7008, "MozillaWindowClass", False),
    509: WindowInfo(509, "credentials.json - Visual Studio Code", "code.exe", 7009, "Chrome_WidgetWin_1", False),
}


class TitledString(str):
    title = "Untitled - Notepad"
    process = "notepad.exe"


@pytest.fixture
def desktop(monkeypatch):
    windows = dict(DESKTOP)
    monkeypatch.setattr(window_guard.win32_windows, "window_info", windows.get)
    monkeypatch.setattr(window_guard.win32_windows, "list_windows", lambda include_minimized=True: list(windows.values()))
    monkeypatch.setattr(window_guard, "foreground_window", lambda: windows.get(505))
    return windows


@pytest.mark.parametrize("as_target", [int, str, lambda h: str(h).encode(), lambda h: bytearray(str(h).encode()),
                                       lambda h: f"  {h} ", lambda h: TitledString(h)])
@pytest.mark.parametrize("hwnd, category", [
    (501, "private_browsing"), (506, "private_browsing"), (502, "password_manager"),
    (503, "blocked_process"), (504, "blocked_process"), (507, "system_admin"),
])
def test_a_handle_is_resolved_to_the_real_window_whatever_type_it_arrives_in(desktop, as_target, hwnd, category):
    status = window_guard.inspect_target_window(as_target(hwnd), block_private=True)
    assert (status.sensitive, status.blocked, status.category) == (True, True, category)
    assert "built-in method" not in status.app


@pytest.mark.parametrize("name, category", [
    ("Family.kdbx", "password_manager"), ("keepassxc", "password_manager"), ("KEEPASSXC.EXE", "password_manager"),
    ("Do you want to allow this?", "blocked_process"), ("consent.exe", "blocked_process"),
    ("Enter your PIN", "blocked_process"), ("mmc", "system_admin"),
    ("Reading list", "private_browsing"), ("chrome", "private_browsing"), ("chrome.exe", "private_browsing"),
    ("msedge", "private_browsing"), ("incognito", "private_browsing"), ("InPrivate", "private_browsing"),
])
def test_titles_and_process_names_are_resolved_to_the_real_window(desktop, name, category):
    for target in (name, name.encode(), TitledString(name)):
        status = window_guard.inspect_target_window(target, block_private=True)
        assert (status.sensitive, status.blocked, status.category) == (True, True, category)


def test_ordinary_windows_stay_reachable_by_handle_title_process_object_and_mapping(desktop):
    notepad = desktop[505]
    mapping = {"hwnd": 505, "title": notepad.title, "process_name": "notepad.exe"}
    for target in (505, "505", b"505", "Untitled - Notepad", "notepad", "notepad.exe", notepad, mapping):
        status = window_guard.inspect_target_window(target, block_private=True)
        assert (status.sensitive, status.blocked, status.app) == (False, False, "Notepad"), target


@pytest.mark.parametrize("target, category", [("508", "banking_auth"), (508, "banking_auth"),
                                              ("509", "secret_editor"), ("credentials.json", "secret_editor")])
def test_banking_and_secret_files_are_flagged_but_not_blocked(desktop, target, category):
    status = window_guard.inspect_target_window(target, block_private=True)
    assert (status.sensitive, status.category, status.blocked) == (True, category, False)


def test_window_objects_and_mappings_keep_their_own_classification(desktop):
    for hwnd in (501, 506):
        win = desktop[hwnd]
        for target in (win, {"title": win.title, "process": win.process}):
            assert window_guard.inspect_target_window(target).blocked is False
            assert window_guard.inspect_target_window(target, block_private=True).blocked is True
    for hwnd in (502, 503, 504, 507):
        assert window_guard.inspect_target_window(desktop[hwnd]).blocked is True


@pytest.mark.parametrize("target", [None, "", "   ", b"", b"\xff\xfe\x00", True, False, 3.5, object(), [], ["505"], {},
                                    {"hwnd": 505}, {"title": None, "process": None}, SimpleNamespace(hwnd=505),
                                    SimpleNamespace(title=str.title, process=None)])
def test_anything_that_does_not_identify_a_window_is_blocked(desktop, target):
    status = window_guard.inspect_target_window(target, block_private=True)
    assert (status.sensitive, status.blocked, status.category) == (True, True, window_guard.UNVERIFIED)


@pytest.mark.parametrize("target", [999999, "999999", "-1", -1, 0, "9" * 40, "No Such Window", b"no such window"])
def test_a_window_that_is_not_open_is_never_reported_as_safe(desktop, target):
    status = window_guard.inspect_target_window(target)
    assert (status.sensitive, status.blocked, status.category) == (True, True, window_guard.NOT_FOUND)


@pytest.mark.parametrize("target", [505, "505", "notepad", "Untitled - Notepad", b"notepad"])
def test_a_failing_lookup_is_never_reported_as_safe(monkeypatch, target):
    def broken(*args, **kwargs):
        raise OSError("lookup failed")

    monkeypatch.setattr(window_guard.win32_windows, "window_info", broken)
    monkeypatch.setattr(window_guard.win32_windows, "list_windows", broken)
    status = window_guard.inspect_target_window(target)
    assert (status.sensitive, status.blocked, status.category) == (True, True, window_guard.UNVERIFIED)


def test_a_string_is_never_read_as_a_window_object():
    for value in ("501", b"501", TitledString("501"), str("Family.kdbx")):
        status = window_guard.classify_window(value)
        assert (status.sensitive, status.blocked, status.category) == (True, True, window_guard.UNVERIFIED)


def test_a_window_whose_program_is_unknown_is_blocked_without_repeating_its_title():
    status = window_guard.classify_window(WindowInfo(9, "My diary", "", 40, "SomeClass", False))
    assert (status.sensitive, status.blocked, status.app) == (True, True, "")
    private = window_guard.classify_window(WindowInfo(9, "My diary (Incognito)", "", 40, "X", False), block_private=True)
    assert private.blocked and "diary" not in f"{private.app} {private.reason}".lower()


@pytest.mark.parametrize("name", ["this window", "Current Window", "active window", "the window", "window"])
def test_words_for_the_active_window_mean_the_window_in_front(desktop, monkeypatch, name):
    del desktop[503]
    assert window_guard.inspect_target_window(name, block_private=True).blocked is False
    monkeypatch.setattr(window_guard, "foreground_window", lambda: desktop[501])
    assert window_guard.inspect_target_window(name, block_private=True).category == "private_browsing"


def test_every_window_a_name_could_mean_has_to_be_safe(desktop):
    assert window_guard.foreground_window() is desktop[505]
    assert window_guard.win32_windows.find_windows("this window")[0] is desktop[503]
    assert window_guard.inspect_target_window("this window").category == "blocked_process"


def test_every_window_an_action_reaches_is_checked_with_the_named_one(desktop):
    private = {"hwnd": 9001, "title": "Holiday plans (Incognito)", "process_name": "chrome.exe", "process": "chrome"}
    ordinary = {"hwnd": 9002, "title": "Docs - Google Chrome", "process_name": "chrome.exe", "process": "chrome"}
    assert window_guard.first_blocked(["Holiday plans"], [private]).category == "private_browsing"
    assert window_guard.first_blocked(["Docs"], [ordinary, private]).category == "private_browsing"
    assert window_guard.first_blocked([], [desktop[501]]).category == "private_browsing"
    assert window_guard.first_blocked(["Family.kdbx"], [ordinary]).category == "password_manager"
    assert window_guard.first_blocked(["Docs"], [ordinary]) is None
    assert window_guard.first_blocked(["notepad"], []) is None
    assert window_guard.first_blocked([], [None]) is None
    assert window_guard.first_blocked(["Docs"], [None]).category == window_guard.NOT_FOUND
    assert window_guard.first_blocked(["Docs"], [{"hwnd": 9002}]).category == window_guard.UNVERIFIED


def test_the_top_match_decides_and_a_private_tab_naming_an_app_does_not_block_that_app(monkeypatch):
    regular = WindowInfo(1, "Docs - Google Chrome", "chrome.exe", 10, "Chrome_WidgetWin_1", False)
    private = WindowInfo(2, "notepad tricks - Google Chrome (Incognito)", "chrome.exe", 10, "Chrome_WidgetWin_1", False)
    notepad = WindowInfo(3, "Untitled - Notepad", "notepad.exe", 11, "Notepad", False)
    order = [private, regular, notepad]
    monkeypatch.setattr(window_guard.win32_windows, "list_windows", lambda include_minimized=True: list(order))
    assert window_guard.inspect_target_window("chrome", block_private=True).blocked is True
    assert window_guard.inspect_target_window("notepad", block_private=True).blocked is False
    assert window_guard.inspect_target_window("Docs", block_private=True).blocked is False
    order.reverse()
    assert window_guard.inspect_target_window("chrome", block_private=True).blocked is False


def test_a_foreground_window_that_cannot_be_read_is_blocked(monkeypatch):
    win32gui = pytest.importorskip("win32gui")
    monkeypatch.setattr(window_guard, "foreground_window", REAL_FOREGROUND_WINDOW)
    monkeypatch.setattr(window_guard.win32_windows, "window_info", lambda hwnd: None)
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 505)
    assert window_guard.foreground_window().hwnd == 505
    assert window_guard.inspect_foreground().blocked is True

    def broken():
        raise OSError("no desktop access")

    monkeypatch.setattr(win32gui, "GetForegroundWindow", broken)
    assert window_guard.inspect_foreground().blocked is True
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 0)
    assert window_guard.foreground_window() is None
    assert window_guard.inspect_foreground().blocked is False


def test_the_reason_names_the_target_not_the_foreground(desktop):
    assert "foreground" not in window_guard.inspect_target_window("501", block_private=True).reason
    assert "foreground" in window_guard.classify_window(desktop[501], block_private=True).reason
