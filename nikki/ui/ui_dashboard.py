"""Reflection (P9.2 of docs/NIKKI_INTELLIGENCE_PLAN.md): today, this week and
this month, shown in the Looking back section of the Hub's Today page. Every
line comes from nikki/mind/insights.py -- the same summaries Nikki speaks -- so
the page and her voice cannot disagree. Outcomes come first; time is context.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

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
            suggestions=suggestions_mod.describe_report(log.report(30, now=now.timestamp())) if log is not None else "",
        )
