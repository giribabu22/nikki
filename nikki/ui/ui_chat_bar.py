"""Quick floating chat input bar for Nikki -- lets users communicate by typing
seamlessly alongside or instead of voice."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QWidget,
)


class QuickChatBar(QWidget):
    """Floating pill-shaped text input bar for communicating with Nikki."""

    def __init__(self, on_submit: Callable[[str], None], parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._on_submit = on_submit

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 8, 6)
        layout.setSpacing(6)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Talk or type to Nikki... (Press Enter)")
        self._input.setStyleSheet(
            "QLineEdit {"
            "  background: transparent;"
            "  color: #1e293b;"
            "  font-size: 13px;"
            "  font-family: 'Segoe UI', sans-serif;"
            "  border: none;"
            "  padding: 4px;"
            "}"
            "QLineEdit:focus {"
            "  outline: none;"
            "}"
        )
        self._input.returnPressed.connect(self._submit)
        layout.addWidget(self._input)

        self._send_btn = QPushButton("➤")
        self._send_btn.setFixedSize(28, 28)
        self._send_btn.setCursor(Qt.PointingHandCursor)
        self._send_btn.setToolTip("Send message")
        self._send_btn.setStyleSheet(
            "QPushButton {"
            "  background-color: #6366f1;"
            "  color: white;"
            "  font-weight: bold;"
            "  font-size: 13px;"
            "  border-radius: 14px;"
            "  border: none;"
            "}"
            "QPushButton:hover {"
            "  background-color: #4f46e5;"
            "}"
            "QPushButton:pressed {"
            "  background-color: #4338ca;"
            "}"
        )
        self._send_btn.clicked.connect(self._submit)
        layout.addWidget(self._send_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setFixedSize(24, 24)
        self._close_btn.setCursor(Qt.PointingHandCursor)
        self._close_btn.setToolTip("Close (Esc)")
        self._close_btn.setStyleSheet(
            "QPushButton {"
            "  background: transparent;"
            "  color: #94a3b8;"
            "  font-size: 11px;"
            "  border-radius: 12px;"
            "  border: none;"
            "}"
            "QPushButton:hover {"
            "  background-color: #e2e8f0;"
            "  color: #475569;"
            "}"
        )
        self._close_btn.clicked.connect(self.hide)
        layout.addWidget(self._close_btn)

        self.resize(340, 44)
        self.hide()

    def show_at(self, anchor_x: int, anchor_y: int) -> None:
        """Position and show the chat bar right above or beside Nikki."""
        target_x = max(20, anchor_x - self.width() // 2)
        target_y = anchor_y - self.height() - 10
        if target_y < 40:
            target_y = anchor_y + 110  # flip below pet if near screen top
        self.move(target_x, target_y)
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()
        self._input.selectAll()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.hide()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _submit(self) -> None:
        text = self._input.text().strip()
        if text:
            try:
                from nikki.interaction import tts
                if tts.is_speaking() or tts.is_busy():
                    tts.stop_speaking()
            except Exception:
                pass
            self._input.clear()
            self.hide()
            self._on_submit(text)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        # Soft modern frosted glass card
        painter.setBrush(QColor(255, 255, 255, 248))
        painter.setPen(QPen(QColor(199, 210, 254, 220), 1.5))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 20, 20)
