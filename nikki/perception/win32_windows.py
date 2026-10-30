"""Shared win32gui window enumeration -- window_avoid.py and window_watch.py
each used to hand-roll their own EnumWindows callback with identical
filtering (visible, non-minimized, not our own process, not the desktop/
taskbar shell); this is that one implementation, reused by both instead of
duplicated. win32gui/win32process are imported lazily so this module still
loads on non-Windows machines.
"""
from __future__ import annotations


def enumerate_windows() -> list[tuple[str, tuple[int, int, int, int]]]:
    """(title, (left, top, right, bottom)) pairs for every visible,
    non-minimized top-level window, excluding our own process and the
    desktop/taskbar shell. Empty (never raises) if win32gui isn't
    importable or the enumeration itself fails -- callers are expected to
    have already gated on their own available() check."""
    try:
        import win32gui
        import win32process  # GetWindowThreadProcessId lives here, not in win32gui
    except ImportError:
        return []
    import ctypes

    self_pid = ctypes.windll.kernel32.GetCurrentProcessId()  # noqa: PLW1508
    out: list[tuple[str, tuple[int, int, int, int]]] = []

    def _cb(hwnd, _extra):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            if win32gui.IsIconic(hwnd):
                return
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == self_pid:
                return
            title = win32gui.GetWindowText(hwnd)
            if not title:
                return
            cls = win32gui.GetClassName(hwnd)
            if cls in ("Progman", "Shell_TrayWnd", "WorkerW"):
                return
            out.append((title, win32gui.GetWindowRect(hwnd)))
        except Exception:
            pass

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        return []
    return out
