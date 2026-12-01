"""DebugHUD widget (Character 2.0 Phase 14): an always-visible, live-
updating "NIKKI DEBUG" panel -- the plan's own field layout (state/mood/
needs/affection/relationship/context/goal/last event/decision/reason),
replacing the Phase 0 QMessageBox snapshot's "reopen the menu to refresh"
limitation. Modeled on SpeechBubble (nikki/ui/ui_speech.py): a separate
frameless/translucent/always-on-top QWidget, refreshed by polling on the
existing anim tick (see MenuMixin._poll_debug_hud) -- no new timer."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

_PADDING = 10
_LINE_SPACING = 3
_MIN_WIDTH = 240
_MARGIN_FROM_CORNER = 16


class DebugHUD(QWidget):
    """Pinned to a fixed screen corner (not anchored to the pet, unlike
    SpeechBubble) -- a developer HUD that stays put and legible while the
    pet wanders around it."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._font = QFont("Consolas")
        self._font.setPointSize(9)
        self._lines: list[str] = []
        self.hide()

    def show_lines(self, lines: list[str]) -> None:
        """Repaints only when the content actually changed -- the poller
        calls this every anim tick (~30fps), but the underlying state
        (needs/mood/goal) moves far slower, so most calls are a no-op."""
        if lines == self._lines:
            return
        self._lines = lines
        metrics = QFontMetrics(self._font)
        width = max((metrics.horizontalAdvance(line) for line in lines), default=0) + _PADDING * 2
        height = len(lines) * (metrics.height() + _LINE_SPACING) + _PADDING * 2
        self.setFixedSize(max(width, _MIN_WIDTH), height)
        if not self.isVisible():
            self.move(_MARGIN_FROM_CORNER, _MARGIN_FROM_CORNER)
            self.show()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(12, 14, 12, 220))
        painter.setPen(QPen(QColor(80, 220, 120), 1))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 6, 6)
        painter.setFont(self._font)
        metrics = QFontMetrics(self._font)
        y = _PADDING + metrics.ascent()
        for line in self._lines:
            painter.setPen(QColor(140, 255, 170) if line == "NIKKI DEBUG" else QColor(210, 230, 210))
            painter.drawText(_PADDING, y, line)
            y += metrics.height() + _LINE_SPACING
