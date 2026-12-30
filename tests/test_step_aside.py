"""Nikki gets out of the way of her own dialogs: beside them, behind them, and
back on top once they close."""
from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QWidget

from nikki.perception import win32_windows
from nikki.ui import ui_step_aside as aside

AREA = QRect(0, 0, 1920, 1040)
SHE = QRect(900, 400, 120, 180)


@pytest.mark.parametrize(("front", "x"), [
    (QRect(580, 180, 760, 680), 1356),
    (QRect(1160, 180, 760, 680), 1024),
])
def test_she_stands_beside_the_window_on_the_ground(front, x):
    spot = aside.spot_beside(SHE, front, AREA)
    assert (spot.x(), spot.y()) == (x, 860)
    assert not QRect(spot, SHE.size()).intersects(front)


def test_a_full_width_window_leaves_her_in_a_corner_on_screen():
    spot = aside.spot_beside(SHE, QRect(0, 0, 1900, 1040), AREA)
    assert (spot.x(), spot.y()) == (1800, 860)


class Pet(aside.StepAsideMixin, QWidget):
    _avatar_3d = None

    def __init__(self):
        super().__init__()
        self.log = []

    def bring_to_top(self):
        self.log.append("top")

    def _pause_before_wandering(self):
        self.log.append("wander")

    def _halt_activity(self):
        self.log.append("halt")


def test_she_yields_while_a_dialog_is_open_and_returns_after(monkeypatch):
    app = QApplication.instance() or QApplication([])
    pet, dialog = Pet(), QWidget()
    dialog.setProperty(aside.FRONT_PROPERTY, True)
    monkeypatch.setattr(pet, "_stay_behind", lambda front: pet.log.append("behind"))
    pet.setGeometry(300, 300, 120, 180)
    dialog.setGeometry(200, 200, 400, 400)
    pet.show()
    pet._check_dialogs()
    assert pet.log == [] and not pet.stepping_aside()
    dialog.show()
    app.processEvents()
    pet._check_dialogs()
    assert pet.log == ["halt", "behind"] and pet.stepping_aside()
    moved = pet.pos()
    pet._check_dialogs()
    assert pet.pos() == moved and pet.log == ["halt", "behind", "behind"]
    dialog.hide()
    pet._check_dialogs()
    assert pet.log[-2:] == ["top", "wander"] and not pet.stepping_aside()
    pet.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 window order")
def test_place_behind_really_puts_a_topmost_window_under_a_normal_one():
    from PySide6.QtCore import Qt

    app = QApplication.instance() or QApplication([])
    if app.platformName() != "windows":
        pytest.skip("needs real windows")
    top, normal = QWidget(None, Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus), QWidget()
    for w in (top, normal):
        w.setAttribute(Qt.WA_ShowWithoutActivating)
        w.setGeometry(50, 50, 80, 80)
        w.show()
    app.processEvents()
    hwnd, front = int(top.winId()), int(normal.winId())
    assert not win32_windows.is_behind(hwnd, front)
    assert win32_windows.place_behind(hwnd, front) and win32_windows.is_behind(hwnd, front)
    top.close()
    normal.close()
