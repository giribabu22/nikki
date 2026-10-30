"""Help window: the right-click menu's "Help" action.

Replaces the old single-QMessageBox wall of text with a section picker
(sidebar of topics on the left, the picked section's detail on the right)
built over commands.py's HELP_SECTIONS (spoken commands) and
MENU_HELP_SECTIONS (menu-only features) -- one source of truth each, so
this window can never list something the app doesn't actually do, and
never drifts from the spoken "did you mean...?" dictionary HELP_SECTIONS
also backs."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nikki.automation.commands import HELP_SECTIONS, MENU_HELP_SECTIONS


class HelpDialog(QDialog):
    """Constructed once and reused (Bubble-side lazy singleton, same shape
    as InterviewDashboard/DebugHUD) so the section picked last time is
    still selected the next time Help is opened."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nikki -- What can I say and do?")
        self.resize(680, 480)

        layout = QHBoxLayout(self)

        self._section_list = QListWidget()
        self._section_list.setFixedWidth(230)
        self._section_list.currentItemChanged.connect(self._on_section_changed)
        layout.addWidget(self._section_list)

        right = QVBoxLayout()
        self._title_label = QLabel()
        self._title_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        right.addWidget(self._title_label)
        self._content_view = QTextEdit()
        self._content_view.setReadOnly(True)
        right.addWidget(self._content_view)
        right_widget = QWidget()
        right_widget.setLayout(right)
        layout.addWidget(right_widget, stretch=1)

        self._populate()

    def _add_group_header(self, text: str) -> None:
        """A bold, unselectable divider row ("Voice Commands" / "Menu &
        Features") -- Qt.NoItemFlags keeps it out of keyboard/click
        selection entirely, so arrow-key/click navigation only ever lands
        on a real section."""
        item = QListWidgetItem(text)
        item.setFlags(Qt.NoItemFlags)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        self._section_list.addItem(item)

    def _add_section(self, title: str, phrases: list[str]) -> None:
        item = QListWidgetItem("   " + title)
        item.setData(Qt.UserRole, (title, phrases))
        self._section_list.addItem(item)

    def _populate(self) -> None:
        self._section_list.clear()
        self._add_group_header("Voice Commands (say these)")
        for section, phrases in HELP_SECTIONS:
            self._add_section(section, phrases)
        self._add_group_header("Menu & Features (right-click)")
        for section, phrases in MENU_HELP_SECTIONS:
            self._add_section(section, phrases)
        for row in range(self._section_list.count()):
            item = self._section_list.item(row)
            if item.data(Qt.UserRole) is not None:
                self._section_list.setCurrentItem(item)
                break

    def _on_section_changed(self, current: QListWidgetItem | None, _previous) -> None:
        if current is None:
            return
        data = current.data(Qt.UserRole)
        if data is None:
            return
        title, phrases = data
        self._title_label.setText(title)
        self._content_view.setPlainText("\n".join(f"• {phrase}" for phrase in phrases))
