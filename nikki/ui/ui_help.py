"""Help window: the right-click menu's "Help" action.

Provides an intuitive, searchable directory of everything Nikki can do:
spoken voice commands, floating chat bar shortcuts, screen vision, and menu features.
"""
from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nikki.automation.commands import HELP_SECTIONS, MENU_HELP_SECTIONS
from nikki.ui import theme


class HelpDialog(QDialog):
    """Constructed once and reused (Bubble-side lazy singleton) with a real-time
    search bar and formatted rich card details."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nikki -- What Can I Say and Do?")
        self.resize(740, 520)

        pal = theme.current()
        self.setStyleSheet(f"""
            QDialog {{ background-color: {pal.surface_alt}; }}
            QListWidget {{
                background-color: {pal.surface};
                border: 1px solid {pal.border};
                border-radius: 8px;
                padding: 4px;
                color: {pal.text};
            }}
            QListWidget::item {{
                padding: 6px 8px;
                border-radius: 4px;
            }}
            QListWidget::item:selected {{
                background-color: {pal.accent};
                color: {pal.on_accent};
            }}
            QListWidget::item:hover:!selected {{
                background-color: {pal.control};
            }}
            QLineEdit {{
                background-color: {pal.surface};
                border: 1px solid {pal.border};
                border-radius: 6px;
                padding: 6px 10px;
                color: {pal.text};
                font-size: 13px;
            }}
            QTextEdit {{
                background-color: {pal.surface};
                border: 1px solid {pal.border};
                border-radius: 8px;
                padding: 12px;
                color: {pal.text};
            }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        # Left column: Search and topics list
        left = QVBoxLayout()
        left.setSpacing(8)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("🔍 Search commands...")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.textChanged.connect(self._on_search_changed)
        left.addWidget(self._search_input)

        self._section_list = QListWidget()
        self._section_list.setFixedWidth(240)
        self._section_list.currentItemChanged.connect(self._on_section_changed)
        left.addWidget(self._section_list)

        left_widget = QWidget()
        left_widget.setLayout(left)
        layout.addWidget(left_widget)

        # Right column: Formatted detail view
        right = QVBoxLayout()
        right.setSpacing(8)

        self._title_label = QLabel("Welcome to Nikki Help")
        self._title_label.setStyleSheet(f"font-weight: bold; font-size: 16px; color: {pal.text};")
        right.addWidget(self._title_label)

        self._content_view = QTextEdit()
        self._content_view.setReadOnly(True)
        right.addWidget(self._content_view)

        right_widget = QWidget()
        right_widget.setLayout(right)
        layout.addWidget(right_widget, stretch=1)

        self._populate()

    def _add_group_header(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setFlags(Qt.NoItemFlags)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        self._section_list.addItem(item)

    def _add_section(self, title: str, phrases: list[str], category: str) -> None:
        item = QListWidgetItem("   " + title)
        item.setData(Qt.UserRole, (title, phrases, category))
        self._section_list.addItem(item)

    def _on_search_changed(self, text: str) -> None:
        self._populate(text)

    def _populate(self, filter_text: str = "") -> None:
        self._section_list.clear()
        query = filter_text.strip().lower()

        # Voice commands
        voice_items = []
        for section, phrases in HELP_SECTIONS:
            matching = [p for p in phrases if not query or query in section.lower() or query in p.lower()]
            if matching or (not query):
                voice_items.append((section, phrases if not query else matching, "Voice Command"))

        if voice_items:
            self._add_group_header("🎙️ Voice Commands (say or type)")
            for section, phrases, category in voice_items:
                self._add_section(section, phrases, category)

        # Menu features
        menu_items = []
        for section, phrases in MENU_HELP_SECTIONS:
            matching = [p for p in phrases if not query or query in section.lower() or query in p.lower()]
            if matching or (not query):
                menu_items.append((section, phrases if not query else matching, "Menu Feature"))

        if menu_items:
            self._add_group_header("⚙️ Menu & Features (right-click)")
            for section, phrases, category in menu_items:
                self._add_section(section, phrases, category)

        # Auto-select the first section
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
        title, phrases, category = data
        pal = theme.current()
        self._title_label.setText(f"{title}")

        cards_html = []
        for phrase in phrases:
            escaped = html.escape(phrase)
            if " -- " in escaped:
                cmd, desc = escaped.split(" -- ", 1)
                item_html = (
                    f"<div style='margin-bottom: 8px; padding: 6px 10px; background-color: {pal.surface_alt};"
                    f" border: 1px solid {pal.border}; border-radius: 6px;'><b>{cmd}</b><br>"
                    f"<span style='color: {pal.text_muted}; font-size: 12px;'>{desc}</span></div>"
                )
            else:
                item_html = (
                    f"<div style='margin-bottom: 8px; padding: 6px 10px; background-color: {pal.surface_alt};"
                    f" border: 1px solid {pal.border}; border-radius: 6px;'><b>• {escaped}</b></div>"
                )
            cards_html.append(item_html)

        html_body = f"""
        <div style='font-family: \"Segoe UI\", sans-serif; font-size: 13px; color: {pal.text};'>
            <div style='margin-bottom: 12px;'>
                <span style='background-color: {pal.control}; color: {pal.text_muted}; padding: 3px 8px;"
                f" border-radius: 10px; font-size: 11px; font-weight: bold;'>{category}</span>
            </div>
            {"".join(cards_html)}
            <div style='margin-top: 16px; padding-top: 12px; border-top: 1px solid {pal.border}; color: {pal.text_muted}; font-size: 12px;'>
                💡 <b>How to use:</b> Tap Nikki once to speak these commands aloud, or <b>double-click</b> Nikki to open the Quick Chat bar and type them.
            </div>
        </div>
        """
        self._content_view.setHtml(html_body)
