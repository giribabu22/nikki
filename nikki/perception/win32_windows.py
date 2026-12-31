"""Shared win32gui window enumeration -- window_avoid.py and window_watch.py
each used to hand-roll their own EnumWindows callback with identical
filtering (visible, non-minimized, not our own process, not the desktop/
taskbar shell); this is that one implementation, reused by both instead of
duplicated. win32gui/win32process are imported lazily so this module still
loads on non-Windows machines.

M9 (docs/NIKKI_UI_AUTOMATION_PLAN.md) adds window *lookup* on the same walk:
list_windows/find_windows return handle, title and owning process, so UI
automation can resolve "notepad" or "file explorer" to one window without a
second enumeration of its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_SHELL_CLASSES = ("Progman", "Shell_TrayWnd", "WorkerW")

PROCESS_ALIASES = {
    "file explorer": "explorer",
    "files": "explorer",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "edge": "msedge",
    "word": "winword",
    "terminal": "windowsterminal",
    "windows terminal": "windowsterminal",
    "powershell": "powershell",
    "cmd": "cmd",
    "command prompt": "cmd",
    "chrome": "chrome",
    "google chrome": "chrome",
    "browser": "chrome",
    "calculator": "calculatorapp",
}


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    process: str
    pid: int
    class_name: str
    minimized: bool


def _top_level(include_minimized: bool, *, strict: bool = False) -> list[tuple[int, str, int, str, bool]]:
    """(hwnd, title, pid, class, minimized) for every visible, titled
    top-level window, excluding our own process and the desktop/taskbar
    shell. Empty (never raises) without win32gui or if the walk fails unless
    strict=True."""
    try:
        import win32gui
        import win32process
    except ImportError:
        if strict:
            raise
        return []
    import ctypes

    self_pid = ctypes.windll.kernel32.GetCurrentProcessId()
    out: list[tuple[int, str, int, str, bool]] = []

    def _cb(hwnd, _extra):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            minimized = bool(win32gui.IsIconic(hwnd))
            if minimized and not include_minimized:
                return
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == self_pid:
                return
            title = win32gui.GetWindowText(hwnd)
            if not title:
                return
            cls = win32gui.GetClassName(hwnd)
            if cls in _SHELL_CLASSES:
                return
            out.append((hwnd, title, pid, cls, minimized))
        except Exception:
            if strict:
                raise

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        if strict:
            raise
        return []
    return out


def enumerate_windows() -> list[tuple[str, tuple[int, int, int, int]]]:
    """(title, (left, top, right, bottom)) pairs for every visible,
    non-minimized top-level window, excluding our own process and the
    desktop/taskbar shell. Empty (never raises) if win32gui isn't
    importable or the enumeration itself fails -- callers are expected to
    have already gated on their own available() check."""
    try:
        import win32gui
    except ImportError:
        return []
    out: list[tuple[str, tuple[int, int, int, int]]] = []
    for hwnd, title, _pid, _cls, _min in _top_level(include_minimized=False):
        try:
            out.append((title, win32gui.GetWindowRect(hwnd)))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("perception.win32_windows:111", _nikki_exc)
    return out


def _process_name(pid: int, cache: dict[int, str]) -> str:
    if pid not in cache:
        try:
            import psutil

            cache[pid] = psutil.Process(pid).name().lower()
        except Exception:
            cache[pid] = ""
    return cache[pid]


FRAME_HOST = "applicationframehost.exe"
_CORE_WINDOW_CLASS = "Windows.UI.Core.CoreWindow"


def _child_windows(hwnd: int) -> list[tuple[int, str, int]]:
    try:
        import win32gui
        import win32process
    except ImportError:
        return []
    found: list[tuple[int, str, int]] = []

    def _cb(child, _extra):
        try:
            _, child_pid = win32process.GetWindowThreadProcessId(child)
            found.append((child, win32gui.GetClassName(child), child_pid))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("perception.win32_windows:143", _nikki_exc)
        return True

    try:
        win32gui.EnumChildWindows(hwnd, _cb, None)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:149", _nikki_exc)
        return []
    return found


def hosted_app(hwnd: int, pid: int, process: str, cache: dict[int, str]) -> tuple[int, str]:
    """(pid, process) of the packaged app a Windows frame window hosts.

    Windows 11 built-in apps (Calculator, Settings, ...) draw inside a frame
    owned by ApplicationFrameHost.exe; the app itself owns a CoreWindow child.
    Other windows, and frames whose app is suspended, are returned unchanged.
    """
    if process != FRAME_HOST:
        return pid, process
    for _child, cls, child_pid in _child_windows(hwnd):
        if cls == _CORE_WINDOW_CLASS and child_pid and child_pid != pid:
            name = _process_name(child_pid, cache)
            if name and name != FRAME_HOST:
                return child_pid, name
    return pid, process


def _info(hwnd: int, title: str, pid: int, cls: str, minimized: bool, cache: dict[int, str]) -> WindowInfo:
    app_pid, process = hosted_app(hwnd, pid, _process_name(pid, cache), cache)
    return WindowInfo(hwnd, title, process, app_pid, cls, minimized)


def list_windows(include_minimized: bool = True, *, strict: bool = False) -> list[WindowInfo]:
    """Every window enumerate_windows would see (plus minimized ones by
    default), with handle and owning process, in z-order: topmost first."""
    cache: dict[int, str] = {}
    rows = _top_level(include_minimized, strict=True) if strict else _top_level(include_minimized)
    return [
        _info(hwnd, title, pid, cls, minimized, cache)
        for hwnd, title, pid, cls, minimized in rows
    ]


@dataclass(frozen=True)
class WindowGeometry:
    """Where one window is right now, in native (physical) pixels."""

    rect: tuple[int, int, int, int]
    visible: bool
    minimized: bool
    maximized: bool


def visible_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """A window's visible frame. GetWindowRect includes the invisible resize
    border Windows 10/11 draws around a window (about 7 px at left, right and
    bottom), so a pet sitting on "the top edge" of that rectangle floats or
    sinks; DWM's extended frame bounds are what the eye sees. Falls back to
    GetWindowRect."""
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)) == 0:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:210", _nikki_exc)
    try:
        import win32gui

        return tuple(win32gui.GetWindowRect(hwnd))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:216", _nikki_exc)
        return None


def window_geometry(hwnd: int) -> WindowGeometry | None:
    """WindowGeometry for one handle, or None once the window is gone."""
    try:
        import win32con
        import win32gui
    except ImportError:
        return None
    try:
        if not hwnd or not win32gui.IsWindow(hwnd):
            return None
        rect = visible_rect(hwnd)
        if rect is None:
            return None
        maximized = win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED
        return WindowGeometry(
            rect=rect,
            visible=bool(win32gui.IsWindowVisible(hwnd)),
            minimized=bool(win32gui.IsIconic(hwnd)),
            maximized=maximized,
        )
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:240", _nikki_exc)
        return None


def root_window_at(x: int, y: int) -> int | None:
    """The top-level window under a native screen point, or None."""
    try:
        import win32gui

        child = win32gui.WindowFromPoint((int(x), int(y)))
        return win32gui.GetAncestor(child, 2) if child else None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:251", _nikki_exc)
        return None


def window_info(hwnd: int) -> WindowInfo | None:
    """WindowInfo for one handle, or None once the window is gone. No
    visibility filtering -- callers already chose this window."""
    try:
        import win32gui
        import win32process
    except ImportError:
        return None
    try:
        if not win32gui.IsWindow(hwnd):
            return None
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return _info(
            hwnd,
            win32gui.GetWindowText(hwnd),
            pid,
            win32gui.GetClassName(hwnd),
            bool(win32gui.IsIconic(hwnd)),
            {},
        )
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:275", _nikki_exc)
        return None


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9+]+", text.lower()) if w]


def find_windows(query: str) -> list[WindowInfo]:
    """Windows matching a spoken app or window name, best first: the owning
    process ("notepad" -> notepad.exe, "file explorer" -> explorer.exe)
    beats the query as whole words of the title, which beats a plain title
    substring. Ties keep z-order, so the window the user last had on top
    wins. Empty for an empty query or no match."""
    q = " ".join(_words(query))
    if q.endswith((" window", " app")):
        q = q.rsplit(" ", 1)[0]
    if not q:
        return []
    proc = PROCESS_ALIASES.get(q, q.replace(" ", ""))
    scored: list[tuple[int, int, WindowInfo]] = []
    for order, win in enumerate(list_windows()):
        stem = win.process.removesuffix(".exe")
        title = " ".join(_words(win.title))
        if stem == proc:
            score = 3
        elif f" {q} " in f" {title} ":
            score = 2
        elif q in win.title.lower():
            score = 1
        else:
            continue
        scored.append((-score, order, win))
    return [win for _s, _o, win in sorted(scored)]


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
        hwnd = win32gui.GetAncestor(child, 2) if child else 0
        title = win32gui.GetWindowText(hwnd) if hwnd else ""
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:324", _nikki_exc)
        return None
    if not hwnd or not title or title in ("Program Manager",):
        return None
    return hwnd, title


def focus_window(hwnd: int) -> bool:
    """Brings a top-level window to the front, un-minimizing it if needed."""
    try:
        import ctypes
        import win32gui

        if not hwnd or not win32gui.IsWindow(hwnd):
            return False

        if win32gui.IsIconic(hwnd):
            ctypes.windll.user32.ShowWindow(hwnd, 9)

        ctypes.windll.user32.ShowWindow(hwnd, 5)
        win32gui.SetForegroundWindow(hwnd)
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:346", _nikki_exc)
        return False


def close_window(hwnd: int) -> bool:
    """Send WM_CLOSE to gracefully close a window."""
    try:
        import ctypes

        WM_CLOSE = 0x0010
        ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:358", _nikki_exc)
        return False


def minimize_window(hwnd: int) -> bool:
    """Minimize a window."""
    try:
        import ctypes

        SW_MINIMIZE = 6
        ctypes.windll.user32.ShowWindow(hwnd, SW_MINIMIZE)
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:370", _nikki_exc)
        return False


def maximize_window(hwnd: int) -> bool:
    """Maximize a window."""
    try:
        import ctypes

        SW_MAXIMIZE = 3
        ctypes.windll.user32.ShowWindow(hwnd, SW_MAXIMIZE)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:383", _nikki_exc)
        return False


def focus_app(app_name: str) -> bool:
    """Find and bring an app's window to the front."""
    wins = find_windows(app_name)
    if wins:
        return focus_window(wins[0].hwnd)
    return False


_GW_HWNDPREV = 3
_DWMWA_CLOAKED = 14
_HWND_TOPMOST = -1
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOACTIVATE, _SWP_SHOWWINDOW = 0x0001, 0x0002, 0x0010, 0x0040


def _cloaked(hwnd: int) -> bool:
    """Windows keeps many "visible" windows cloaked (suspended store apps,
    other virtual desktops); they draw nothing and cover nothing."""
    try:
        import ctypes
        from ctypes import wintypes

        value = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), _DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)
        )
        return value.value != 0
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:413", _nikki_exc)
        return False


def covered_by_other_program(hwnd: int, limit: int = 400) -> bool:
    """Whether a visible window of another program sits above `hwnd` in the
    z-order and overlaps it -- another always-on-top window covering the
    pet. Our own windows (her speech bubble, the chat bar) don't count.
    False off Windows or on any error."""
    try:
        import os

        import win32gui
        import win32process
    except ImportError:
        return False
    try:
        own_pid = os.getpid()
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        above = win32gui.GetWindow(hwnd, _GW_HWNDPREV)
        for _ in range(limit):
            if not above:
                return False
            if win32gui.IsWindowVisible(above) and not win32gui.IsIconic(above):
                _, pid = win32process.GetWindowThreadProcessId(above)
                if pid != own_pid and win32gui.GetClassName(above) not in _SHELL_CLASSES and not _cloaked(above):
                    l2, t2, r2, b2 = win32gui.GetWindowRect(above)
                    if l2 < right and r2 > left and t2 < bottom and b2 > top:
                        return True
            above = win32gui.GetWindow(above, _GW_HWNDPREV)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:443", _nikki_exc)
        return False
    return False


def is_behind(hwnd: int, front: int, limit: int = 400) -> bool:
    """Whether `front` sits somewhere above `hwnd` in the window order."""
    try:
        import ctypes
        from ctypes import wintypes

        get_window = ctypes.windll.user32.GetWindow
        get_window.restype = wintypes.HWND
        above = get_window(wintypes.HWND(hwnd), _GW_HWNDPREV)
        for _ in range(limit):
            if not above:
                return False
            if int(above) == int(front):
                return True
            above = get_window(wintypes.HWND(above), _GW_HWNDPREV)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:463", _nikki_exc)
    return False


def place_behind(hwnd: int, front: int) -> bool:
    """Put `hwnd` right under `front`, without focus. Under a normal window
    this also takes it out of the always-on-top band."""
    try:
        import ctypes
        from ctypes import wintypes

        return bool(ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd), wintypes.HWND(front), 0, 0, 0, 0, _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOACTIVATE,
        ))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:478", _nikki_exc)
        return False


def raise_topmost(hwnd: int) -> bool:
    """Put `hwnd` at the top of the always-on-top band without taking the
    keyboard focus from whatever you're typing in."""
    try:
        import ctypes
        from ctypes import wintypes

        return bool(ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd), wintypes.HWND(_HWND_TOPMOST), 0, 0, 0, 0,
            _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOACTIVATE | _SWP_SHOWWINDOW,
        ))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.win32_windows:493", _nikki_exc)
        return False
