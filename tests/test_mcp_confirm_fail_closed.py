from __future__ import annotations

import PySide6.QtWidgets as qtw

from nikki.core.mcp.security.confirmation_manager import ConfirmationManager
from nikki.core.mcp.security.risk_engine import RiskMode
from nikki.ui import ui_confirmation_dialog


class _NoApp:
    @staticmethod
    def instance():
        return None


def test_no_qt_application_means_not_approved(monkeypatch):
    monkeypatch.setattr(qtw, "QApplication", _NoApp)
    assert ui_confirmation_dialog.request_ui_confirmation("Confirm", "Delete it?", {"pid": 1}) is False


def test_destructive_mcp_approval_refused_without_qt(monkeypatch):
    monkeypatch.setattr(qtw, "QApplication", _NoApp)
    cm = ConfirmationManager()
    assert cm.request_ui_approval("kill_process", {"pid": 123}, RiskMode.DESTRUCTIVE) is False


def test_non_destructive_needs_no_dialog(monkeypatch):
    monkeypatch.setattr(qtw, "QApplication", _NoApp)
    cm = ConfirmationManager()
    assert cm.request_ui_approval("flush_dns_cache", {}, RiskMode.REVERSIBLE) is True
