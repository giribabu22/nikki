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

from nikki.ui import theme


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
        self._input.setPlaceholderText("Message Nikki... (Press Enter to send, Esc to close)")
        self._input.setAccessibleName("Message to Nikki")
        self._input.returnPressed.connect(self._submit)
        layout.addWidget(self._input)

        self._send_btn = QPushButton("➤")
        self._send_btn.setFixedSize(28, 28)
        self._send_btn.setCursor(Qt.PointingHandCursor)
        self._send_btn.setToolTip("Send message (Enter)")
        self._send_btn.setAccessibleName("Send message")
        self._send_btn.clicked.connect(self._submit)
        layout.addWidget(self._send_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setFixedSize(24, 24)
        self._close_btn.setCursor(Qt.PointingHandCursor)
        self._close_btn.setToolTip("Close (Esc)")
        self._close_btn.setAccessibleName("Close chat bar")
        self._close_btn.clicked.connect(self.hide)
        layout.addWidget(self._close_btn)

        self._pal = theme.current()
        self._apply_theme()
        self.resize(360, 46)
        self.hide()

    def _apply_theme(self) -> None:
        """(Re)style from the current light/dark palette."""
        self._pal = pal = theme.current()
        self._input.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {pal.text}; font-size: 13px;"
            " font-family: 'Segoe UI', sans-serif; border: none; padding: 4px; }"
            f"QLineEdit:focus {{ outline: none; }}"
        )
        self._send_btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.accent}; color: {pal.on_accent}; font-weight: bold;"
            " font-size: 13px; border-radius: 14px; border: none; }"
            f"QPushButton:hover {{ background-color: {pal.accent_hover}; }}"
            f"QPushButton:pressed {{ background-color: {pal.accent_pressed}; }}"
            f"QPushButton:focus {{ border: 2px solid {pal.text}; }}"
        )
        self._close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {pal.text_muted}; font-size: 11px;"
            " border-radius: 12px; border: none; }"
            f"QPushButton:hover {{ background-color: {pal.control}; color: {pal.text}; }}"
            f"QPushButton:focus {{ border: 2px solid {pal.text}; }}"
        )
        self.update()

    def show_at(self, anchor_x: int, anchor_y: int) -> None:
        """Position and show the chat bar right above or beside Nikki."""
        self._apply_theme()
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
            self._input.clear()
            self.hide()
            self._on_submit(text)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        # Soft modern frosted glass card
        painter.setBrush(QColor(self._pal.surface))
        painter.setPen(QPen(QColor(self._pal.border), 1.5))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 20, 20)
