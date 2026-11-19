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
    QVBoxLayout,
    QWidget,
)

from nikki.ui import theme


class _HistoryLineEdit(QLineEdit):
    """Line edit with Up/Down arrow history recall."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.history: list[str] = []
        self._history_idx = -1
        self._temp_text = ""

    def remember(self, text: str) -> None:
        if text and (not self.history or self.history[-1] != text):
            self.history.append(text)
        self._history_idx = -1

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Up:
            if not self.history:
                return
            if self._history_idx == -1:
                self._temp_text = self.text()
                self._history_idx = len(self.history) - 1
            elif self._history_idx > 0:
                self._history_idx -= 1
            self.setText(self.history[self._history_idx])
            event.accept()
            return
        elif event.key() == Qt.Key_Down:
            if self._history_idx == -1:
                return
            if self._history_idx < len(self.history) - 1:
                self._history_idx += 1
                self.setText(self.history[self._history_idx])
            else:
                self._history_idx = -1
                self.setText(self._temp_text)
            event.accept()
            return
        super().keyPressEvent(event)


class QuickChatBar(QWidget):
    """Floating pill-shaped text input bar for communicating with Nikki."""

    _SUGGESTIONS = [
        ("🖥️ Look at Screen", "look at my screen and tell me what you see"),
        ("☀️ Weather", "what's the weather?"),
        ("📰 Briefing", "give me my daily briefing"),
        ("😂 Joke", "tell me a joke"),
    ]

    def __init__(self, on_submit: Callable[[str], None], parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._on_submit = on_submit

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 8, 14, 8)
        root_layout.setSpacing(6)

        # Top row: text input + send + close
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self._input = _HistoryLineEdit()
        self._input.setPlaceholderText("Message Nikki... (Press Enter to send, Esc to close)")
        self._input.setAccessibleName("Message to Nikki")
        self._input.returnPressed.connect(self._submit)
        top_row.addWidget(self._input)

        self._send_btn = QPushButton("➤")
        self._send_btn.setFixedSize(28, 28)
        self._send_btn.setCursor(Qt.PointingHandCursor)
        self._send_btn.setToolTip("Send message (Enter)")
        self._send_btn.setAccessibleName("Send message")
        self._send_btn.clicked.connect(self._submit)
        top_row.addWidget(self._send_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setFixedSize(24, 24)
        self._close_btn.setCursor(Qt.PointingHandCursor)
        self._close_btn.setToolTip("Close (Esc)")
        self._close_btn.setAccessibleName("Close chat bar")
        self._close_btn.clicked.connect(self.hide)
        top_row.addWidget(self._close_btn)
        root_layout.addLayout(top_row)

        # Bottom row: Quick action chips
        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        self._chip_buttons: list[QPushButton] = []
        for label, prompt in self._SUGGESTIONS:
            chip = QPushButton(label)
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _=False, p=prompt: self._submit_text(p))
            chips_row.addWidget(chip)
            self._chip_buttons.append(chip)
        chips_row.addStretch()
        root_layout.addLayout(chips_row)

        self._pal = theme.current()
        self._apply_theme()
        self.resize(400, 78)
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
        chip_style = (
            f"QPushButton {{ background: {pal.control}; color: {pal.text_muted}; font-size: 11px;"
            f" font-family: 'Segoe UI', sans-serif; border: 1px solid {pal.border};"
            " border-radius: 10px; padding: 2px 8px; }"
            f"QPushButton:hover {{ background: {pal.control_hover}; color: {pal.text}; border-color: {pal.accent}; }}"
            f"QPushButton:pressed {{ background: {pal.control_hover}; }}"
        )
        for chip in self._chip_buttons:
            chip.setStyleSheet(chip_style)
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

    def _submit_text(self, text: str) -> None:
        text = text.strip()
        if text:
            self._input.remember(text)
            self._input.clear()
            self.hide()
            self._on_submit(text)

    def _submit(self) -> None:
        self._submit_text(self._input.text())

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        # Soft modern frosted glass card
        painter.setBrush(QColor(self._pal.surface))
        painter.setPen(QPen(QColor(self._pal.border), 1.5))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 16, 16)
