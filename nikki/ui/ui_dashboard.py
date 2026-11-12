"""Reflection dashboard (P9.2 of docs/NIKKI_INTELLIGENCE_PLAN.md): today, this
week and this month on one read-only window. Every line comes from
nikki/mind/insights.py -- the same summaries Nikki speaks -- so the window and
her voice cannot disagree. Outcomes come first; time is context.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton, QTabWidget, QVBoxLayout

from nikki.mind import insights, suggestions as suggestions_mod


@dataclass
class DashboardSnapshot:
    header: str
    tabs: dict[str, list[str]] = field(default_factory=dict)
    suggestions: str = ""


class DashboardModel:
    """Pure state builder, like DayViewModel."""

    @staticmethod
    def build(state, now: datetime | None = None) -> DashboardSnapshot:
        now = now or datetime.now()
        args = (getattr(state, "digests", None), getattr(state, "notes", None), getattr(state, "goals", None), now,
                getattr(state, "learning", None))
        tabs = {
            "Today": insights.report_lines(insights.daily(*args)),
            "This week": insights.report_lines(insights.weekly(*args)),
            "This month": insights.report_lines(insights.monthly(*args)),
        }
        log = getattr(state, "suggestions", None)
        return DashboardSnapshot(
            header=now.strftime("%A, %B %d"),
            tabs=tabs,
            suggestions=suggestions_mod.describe_report(log.report(30)) if log is not None else "",
        )


class DashboardDialog(QDialog):
    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self._state = state
        self.setWindowTitle("Nikki -- Reflection")
        self.resize(560, 520)
        layout = QVBoxLayout(self)
        self._header = QLabel()
        self._header.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(self._header)
        self._tabs = QTabWidget()
        self._lists: dict[str, QListWidget] = {}
        for name in ("Today", "This week", "This month"):
            widget = QListWidget()
            widget.setWordWrap(True)
            self._lists[name] = widget
            self._tabs.addTab(widget, name)
        layout.addWidget(self._tabs, 1)
        self._suggestions = QLabel()
        self._suggestions.setWordWrap(True)
        layout.addWidget(self._suggestions)
        footer = QHBoxLayout()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        footer.addStretch(1)
        footer.addWidget(refresh)
        footer.addWidget(close)
        layout.addLayout(footer)
        self.refresh()

    def refresh(self) -> None:
        snap = DashboardModel.build(self._state)
        self._header.setText(f"Reflection -- {snap.header}")
        for name, lines in snap.tabs.items():
            self._lists[name].clear()
            for line in lines:
                self._lists[name].addItem(line)
        self._suggestions.setText(("How my suggestions went: " + snap.suggestions) if snap.suggestions else "")
