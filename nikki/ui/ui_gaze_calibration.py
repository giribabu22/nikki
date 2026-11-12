"""Gaze calibration overlay (M5, G010): a click-through, always-on-top
layer over the primary screen that draws the dot to look at. It follows
GestureController's gaze_calibration_target events (published from the
camera thread; the bus delivers them here on the Qt thread) and hides on
gaze_calibration_done."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

_DOT_RADIUS = 14
_RING_RADIUS = 28


def target_pixel(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    """Normalized calibration target -> overlay pixel (pure, for tests)."""
    return round(x * width), round(y * height)


def target_radii(large_target: bool) -> tuple[int, int]:
    """(dot_radius, ring_radius) scaled when Large-Target Mode is on."""
    return (21, 42) if large_target else (_DOT_RADIUS, _RING_RADIUS)


class GazeCalibrationOverlay(QWidget):
    def __init__(self, large_target: bool = False) -> None:
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._target: tuple[float, float] | None = None
        self._label = ""
        self._large_target = bool(large_target)

    def set_large_target(self, on: bool) -> None:
        self._large_target = bool(on)
        self.update()

    def show_target(self, index: int, total: int, x: float, y: float, **_ignored) -> None:
        screen = QApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self._target = (x, y)
        self._label = f"{index + 1} / {total}"
        self.show()
        self.raise_()
        self.update()

    def finish(self, **_ignored) -> None:
        self._target = None
        self.hide()

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt override)
        if self._target is None:
            return
        px, py = target_pixel(*self._target, self.width(), self.height())
        dot_r, ring_r = target_radii(self._large_target)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 140, 0, 90))
        painter.drawEllipse(px - ring_r, py - ring_r, 2 * ring_r, 2 * ring_r)
        painter.setBrush(QColor(255, 140, 0))
        painter.drawEllipse(px - dot_r, py - dot_r, 2 * dot_r, 2 * dot_r)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(px - 20, py + ring_r + 18, self._label)
        painter.end()
