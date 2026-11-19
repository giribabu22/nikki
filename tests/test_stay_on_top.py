"""She stays above every window: when another program's always-on-top
window covers her, she goes back on top -- without taking the keyboard
focus, never over a fullscreen game or video, and her own speech bubble and
chat bar stay above her. No taskbar button."""
import inspect
import os
import sys
import types
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from nikki.perception import win32_windows
from nikki.ui import bubble

ME = 100  # her window
MY_RECT = (500, 500, 620, 680)


def _fake_win32(monkeypatch, above: list[dict]):
    """`above` = the windows above hers, nearest first: pid, rect, and
    optional visible/iconic/cls/cloaked."""
    chain = {ME: 0 if not above else 1}
    for i, _w in enumerate(above, start=1):
        chain[i] = i + 1 if i < len(above) else 0
    windows = {i: w for i, w in enumerate(above, start=1)}
    gui = types.SimpleNamespace(
        GetWindowRect=lambda h: MY_RECT if h == ME else windows[h]["rect"],
        GetWindow=lambda h, _rel: chain[h],
        IsWindowVisible=lambda h: windows[h].get("visible", True),
        IsIconic=lambda h: windows[h].get("iconic", False),
        GetClassName=lambda h: windows[h].get("cls", "SomeApp"),
    )
    process = types.SimpleNamespace(GetWindowThreadProcessId=lambda h: (0, windows[h]["pid"]))
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32process", process)
    monkeypatch.setattr(win32_windows, "_cloaked", lambda h: windows[h].get("cloaked", False))


OTHER = 4242
OVERLAPPING = (550, 550, 900, 900)
ELSEWHERE = (0, 0, 300, 300)


def test_another_programs_window_on_top_of_her_counts(monkeypatch):
    _fake_win32(monkeypatch, [{"pid": OTHER, "rect": OVERLAPPING}])
    assert win32_windows.covered_by_other_program(ME)


@pytest.mark.parametrize("window", [
    {"pid": os.getpid(), "rect": OVERLAPPING},  # her own speech bubble / chat bar
    {"pid": OTHER, "rect": ELSEWHERE},  # above her in z-order but not over her
    {"pid": OTHER, "rect": OVERLAPPING, "visible": False},
    {"pid": OTHER, "rect": OVERLAPPING, "iconic": True},
    {"pid": OTHER, "rect": OVERLAPPING, "cloaked": True},  # a suspended store app
    {"pid": OTHER, "rect": OVERLAPPING, "cls": "Shell_TrayWnd"},
])
def test_windows_that_do_not_really_cover_her(monkeypatch, window):
    _fake_win32(monkeypatch, [window])
    assert not win32_windows.covered_by_other_program(ME)


def test_nothing_above_her(monkeypatch):
    _fake_win32(monkeypatch, [])
    assert not win32_windows.covered_by_other_program(ME)


def test_a_cover_further_up_the_stack_still_counts(monkeypatch):
    _fake_win32(monkeypatch, [{"pid": os.getpid(), "rect": OVERLAPPING}, {"pid": OTHER, "rect": ELSEWHERE},
                              {"pid": OTHER, "rect": OVERLAPPING}])
    assert win32_windows.covered_by_other_program(ME)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 call")
def test_raising_never_takes_the_keyboard_focus(monkeypatch):
    import ctypes

    calls = []
    monkeypatch.setattr(ctypes.windll.user32, "SetWindowPos", lambda *a: calls.append(a) or 1)
    assert win32_windows.raise_topmost(ME)
    flags = calls[0][-1]
    assert flags & win32_windows._SWP_NOACTIVATE
    assert ctypes.c_ssize_t(calls[0][1].value).value == win32_windows._HWND_TOPMOST


# -- the pet ------------------------------------------------------------------------


class _Widget:
    def __init__(self, visible=True, on_top=True):
        self._visible, self._on_top, self.raised = visible, on_top, 0

    def isVisible(self):
        return self._visible

    def windowFlags(self):
        return Qt.WindowStaysOnTopHint if self._on_top else Qt.Widget

    def raise_(self):
        self.raised += 1


def _pet(monkeypatch, covered=True, focus_mode="normal", visible=True):
    raised = []
    monkeypatch.setattr(bubble.sys, "platform", "win32")
    monkeypatch.setattr(bubble.win32_windows, "covered_by_other_program", lambda hwnd: covered)
    monkeypatch.setattr(bubble.win32_windows, "raise_topmost", lambda hwnd: raised.append(hwnd) or True)
    pet = SimpleNamespace(
        isVisible=lambda: visible, winId=lambda: ME, _focus_mode=focus_mode, _avatar_3d=None,
        activateWindow=lambda: (_ for _ in ()).throw(AssertionError("stole the focus")),
    )
    speech, chat, hidden = _Widget(), _Widget(), _Widget(visible=False)
    monkeypatch.setattr(bubble.QApplication, "topLevelWidgets", staticmethod(lambda: [pet, speech, chat, hidden]))
    return pet, raised, (speech, chat, hidden)


def test_covered_she_goes_back_on_top_under_her_own_windows(monkeypatch):
    pet, raised, (speech, chat, hidden) = _pet(monkeypatch)
    bubble.Bubble._keep_on_top(pet)
    assert raised == [ME]
    assert speech.raised == chat.raised == 1 and hidden.raised == 0


@pytest.mark.parametrize("kwargs", [{"covered": False}, {"focus_mode": "fullscreen"}, {"visible": False}])
def test_she_leaves_the_stack_alone_otherwise(monkeypatch, kwargs):
    pet, raised, _ = _pet(monkeypatch, **kwargs)
    bubble.Bubble._keep_on_top(pet)
    assert raised == []


def test_the_hotkey_brings_her_up_without_stealing_focus(monkeypatch):
    pet, raised, _ = _pet(monkeypatch)
    bubble.Bubble.bring_to_top(pet)
    assert raised == [ME]


def test_no_taskbar_button_and_the_check_runs_on_a_timer():
    source = inspect.getsource(bubble.Bubble.__init__)
    assert "Qt.WindowStaysOnTopHint | Qt.Tool" in source
    assert "self._top_timer.start(_TOP_CHECK_MS)" in source
    assert bubble._TOP_CHECK_MS <= 3000
