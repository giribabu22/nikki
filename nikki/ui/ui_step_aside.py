"""Bubble mixin: while one of Nikki's own dialogs is open, she gets out of
its way.

She normally floats above every window, which put her on top of the setup
wizard and its buttons, and a modal dialog also stops her being dragged. So
for as long as a dialog is up she walks off to the side of it and is kept
behind it in the window order; when it closes she floats on top again. A
window opts in without being modal by setting the "nikki_front" property."""
from __future__ import annotations

import sys

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QWidget

from nikki.perception import win32_windows

FRONT_PROPERTY = "nikki_front"
CHECK_MS = 200
_GAP = 16


def spot_beside(avatar: QRect, front: QRect, area: QRect) -> QPoint:
    """Where she stands so `front` stays clear: on the ground to the right of
    it, else to the left, else the bottom corner that hides least of her."""
    ground = area.y() + area.height() - avatar.height()
    right = front.x() + front.width() + _GAP
    left = front.x() - _GAP - avatar.width()
    far_right = area.x() + area.width() - avatar.width()
    if right <= far_right:
        return QPoint(right, ground)
    if left >= area.x():
        return QPoint(left, ground)

    def hidden(x: int) -> int:
        covered = QRect(x, ground, avatar.width(), avatar.height()).intersected(front)
        return covered.width() * covered.height() if not covered.isEmpty() else 0

    return QPoint(min((far_right, area.x()), key=hidden), ground)


def front_window() -> QWidget | None:
    modal = QApplication.activeModalWidget()
    if modal is not None and modal.isVisible() and not modal.isMinimized():
        return modal
    for widget in QApplication.topLevelWidgets():
        if widget.property(FRONT_PROPERTY) and widget.isVisible() and not widget.isMinimized():
            return widget
    return None


class StepAsideMixin:
    _aside_for: QWidget | None = None

    def stepping_aside(self) -> bool:
        return self._aside_for is not None

    def _check_dialogs(self) -> None:
        front = front_window()
        if front is None:
            if self._aside_for is not None:
                self._aside_for = None
                if self.isVisible():
                    self.bring_to_top()
                    self._pause_before_wandering()
            return
        if not self.isVisible():
            return
        if front is not self._aside_for:
            self._aside_for = front
            self._step_aside(front)
        self._stay_behind(front)

    def _step_aside(self, front: QWidget) -> None:
        mine, theirs = self.frameGeometry(), front.frameGeometry()
        if not mine.intersects(theirs):
            return
        self._halt_activity()
        self._falling = False
        self._drag_offset = None
        screen = front.screen() or self.screen()
        self.move(spot_beside(mine, theirs, screen.availableGeometry()))

    def _stay_behind(self, front: QWidget) -> None:
        own = [self, self._avatar_3d, getattr(self, "_speech", None), getattr(self, "_chat_bar", None)]
        shown = [w for w in own if w is not None and w is not front and w.isVisible()]
        if sys.platform != "win32":
            front.raise_()
            return
        front_hwnd = int(front.winId())
        for widget in shown:
            hwnd = int(widget.winId())
            if not win32_windows.is_behind(hwnd, front_hwnd):
                win32_windows.place_behind(hwnd, front_hwnd)
