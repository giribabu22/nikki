"""Tests for nikki/perception/win32_windows.py -- the shared EnumWindows helper
extracted out of window_avoid.py and window_watch.py (they used to each
hand-roll an identical callback). Only the import-failure/empty-result
path is testable without a live Windows desktop; the real enumeration
itself is exercised indirectly via test_window_avoid.py/test_window_watch.py
on an actual Windows box."""
import builtins

from nikki.perception import win32_windows


def test_enumerate_windows_returns_list():
    # On this Windows box with win32gui present it should be a non-empty-
    # shaped list (may be empty in headless contexts); on other platforms
    # or without win32gui it must still be a list, never raise.
    result = win32_windows.enumerate_windows()
    assert isinstance(result, list)


def test_enumerate_windows_empty_without_win32gui(monkeypatch):
    real_import = builtins.__import__

    def _blocked(name, *args, **kwargs):
        if name == "win32gui":
            raise ImportError
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked)
    assert win32_windows.enumerate_windows() == []


def test_list_windows_sees_everything_enumerate_windows_does():
    listed = {w.title for w in win32_windows.list_windows()}
    assert {title for title, _rect in win32_windows.enumerate_windows()} <= listed


# -- find_windows (M9) -------------------------------------------------------


def _desktop(monkeypatch, *rows):
    """rows: (title, process, class) in z-order, topmost first."""
    procs = {i: proc for i, (_t, proc, _c) in enumerate(rows)}
    monkeypatch.setattr(win32_windows, "_top_level", lambda include_minimized: [
        (1000 + i, title, i, cls, False) for i, (title, _p, cls) in enumerate(rows)])
    monkeypatch.setattr(win32_windows, "_process_name", lambda pid, cache: procs[pid])


def test_owning_process_beats_a_title_mention(monkeypatch):
    _desktop(monkeypatch,
             ("Notepad tips - Google Chrome", "chrome.exe", "Chrome_WidgetWin_1"),
             ("notes.txt - Notepad", "notepad.exe", "Notepad"))
    assert [w.process for w in win32_windows.find_windows("notepad")] == ["notepad.exe", "chrome.exe"]


def test_spoken_aliases_resolve_to_processes(monkeypatch):
    _desktop(monkeypatch,
             ("nikki - Visual Studio Code", "code.exe", "Chrome_WidgetWin_1"),
             ("Downloads - File Explorer", "explorer.exe", "CabinetWClass"))
    assert win32_windows.find_windows("file explorer")[0].process == "explorer.exe"
    assert win32_windows.find_windows("VS Code")[0].process == "code.exe"


def test_title_words_and_trailing_window_word(monkeypatch):
    _desktop(monkeypatch, ("budget.xlsx - Excel", "excel.exe", "XLMAIN"))
    assert win32_windows.find_windows("budget window")[0].title == "budget.xlsx - Excel"


def test_topmost_window_wins_a_tie(monkeypatch):
    _desktop(monkeypatch,
             ("a.txt - Notepad", "notepad.exe", "Notepad"),
             ("b.txt - Notepad", "notepad.exe", "Notepad"))
    assert win32_windows.find_windows("notepad")[0].title == "a.txt - Notepad"


def test_no_match_or_empty_query(monkeypatch):
    _desktop(monkeypatch, ("notes.txt - Notepad", "notepad.exe", "Notepad"))
    assert win32_windows.find_windows("paint") == []
    assert win32_windows.find_windows("  ") == []
