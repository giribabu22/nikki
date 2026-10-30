"""Tests for nikki/win32_windows.py -- the shared EnumWindows helper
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
