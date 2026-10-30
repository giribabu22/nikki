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


def window_at_point(x: int, y: int) -> tuple[int, str] | None:
    """(handle, title) of the top-level window under a screen point (M7:
    "what am I looking at", "switch to this window"), or None off Windows /
    over the desktop. WindowFromPoint returns the innermost child; its root
    ancestor is the window a person means."""
    try:
        import win32gui
    except ImportError:
        return None
    try:
        child = win32gui.WindowFromPoint((int(x), int(y)))
        hwnd = win32gui.GetAncestor(child, 2) if child else 0  # GA_ROOT
        title = win32gui.GetWindowText(hwnd) if hwnd else ""
    except Exception:
        return None
    if not hwnd or not title or title in ("Program Manager",):
        return None
    return hwnd, title


def focus_window(hwnd: int) -> bool:
    """Brings a top-level window to the front. Windows may refuse focus
    stealing; False then, never raises."""
    try:
        import win32gui

        win32gui.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False
