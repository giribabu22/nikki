"""Conversation history dialog for Nikki -- lets users review recent dialogue."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


class ConversationHistoryDialog(QDialog):
    """Clean modern transcript dialog displaying recent turns between user and Nikki."""

    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nikki -- Conversation History")
        self.resize(520, 560)
        self._state = state

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(18, 16, 18, 16)
        main_layout.setSpacing(12)

        # Header bar
        header = QHBoxLayout()
        title = QLabel("Recent Dialogue")
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #1e293b;")
        header.addWidget(title)

        header.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setStyleSheet(
            "QPushButton { background: #e2e8f0; border-radius: 6px; padding: 4px 10px; font-size: 12px; }"
            "QPushButton:hover { background: #cbd5e1; }"
        )
        refresh_btn.clicked.connect(self.reload_history)
        header.addWidget(refresh_btn)

        main_layout.addLayout(header)

        # Scrollable messages area
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setStyleSheet(
            "QScrollArea { border: 1px solid #e2e8f0; border-radius: 8px; background: #f8fafc; }"
        )

        self._messages_container = QWidget()
        self._messages_layout = QVBoxLayout(self._messages_container)
        self._messages_layout.setContentsMargins(12, 12, 12, 12)
        self._messages_layout.setSpacing(10)
        self._messages_layout.addStretch()

        self._scroll.setWidget(self._messages_container)
        main_layout.addWidget(self._scroll)

        self.reload_history()

    def reload_history(self) -> None:
        """Populate the message cards from state.conversation."""
        # Clear existing items except stretch
        while self._messages_layout.count() > 1:
            child = self._messages_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        conv = getattr(self._state, "conversation", None)
        turns = []
        if conv is not None:
            with getattr(conv, "_lock", None) or _DummyLock():
                turns = list(getattr(conv, "_turns", []))

        if not turns:
            empty_lbl = QLabel("No conversation recorded yet. Say hello to Nikki or click the bubble to start chatting!")
            empty_lbl.setAlignment(Qt.AlignCenter)
            empty_lbl.setStyleSheet("color: #94a3b8; font-style: italic; padding: 40px 10px;")
            self._messages_layout.insertWidget(0, empty_lbl)
            return

        for t in turns[-30:]:
            card = self._create_turn_card(t.role, t.text, getattr(t, "at", None))
            # Insert before the stretch at the bottom
            self._messages_layout.insertWidget(self._messages_layout.count() - 1, card)

        # Scroll to bottom
        self._scroll.verticalScrollBar().setValue(self._scroll.verticalScrollBar().maximum())

    def _create_turn_card(self, role: str, text: str, at: float | None) -> QWidget:
        card = QWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(3)

        time_str = datetime.fromtimestamp(at).strftime("%I:%M %p") if at else ""

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)

        is_user = role == "user"
        speaker_name = "You" if is_user else "Nikki"
        speaker_color = "#2563eb" if is_user else "#7c3aed"
        bg_color = "#eff6ff" if is_user else "#f5f3ff"
        border_color = "#bfdbfe" if is_user else "#ddd6fe"

        speaker_lbl = QLabel(speaker_name)
        speaker_lbl.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {speaker_color};")
        top_row.addWidget(speaker_lbl)

        top_row.addStretch()

        if time_str:
            time_lbl = QLabel(time_str)
            time_lbl.setStyleSheet("font-size: 10px; color: #94a3b8;")
            top_row.addWidget(time_lbl)

        layout.addLayout(top_row)

        body_lbl = QLabel(text)
        body_lbl.setWordWrap(True)
        body_lbl.setStyleSheet("font-size: 13px; color: #1e293b; line-height: 1.4;")
        layout.addWidget(body_lbl)

        card.setStyleSheet(
            f"QWidget {{ background-color: {bg_color}; border: 1px solid {border_color}; border-radius: 8px; }}"
        )
        return card


class _DummyLock:
    def __enter__(self):
        pass
    def __exit__(self, *args):
        pass
