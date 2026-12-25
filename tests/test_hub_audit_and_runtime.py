from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import audit
from nikki.core.db import Database
from nikki.ui import ui_hub_runtime as rt
from nikki.ui.ui_agent_tasks import AgentTasksPage, audit_line


def _app():
    return QApplication.instance() or QApplication([])


class _NoStore:
    def list_tasks(self, n):
        return []


@pytest.fixture
def log(tmp_path):
    db = Database(tmp_path / "nikki.db")
    yield audit.AuditLog(db, key=b"k" * 32)
    db.close()


@pytest.fixture
def page(log, tmp_path):
    _app()
    p = AgentTasksPage(runner_getter=lambda: None, store_getter=_NoStore, audit_getter=lambda: log,
                       policy_path=tmp_path / "policy.json", control=object())
    yield p
    p._timer.stop()
    p.deleteLater()


def test_the_activity_log_lists_the_newest_first(page, log):
    log.record("intent", "OPEN_APP", actor="user", outcome="ok")
    log.record("mcp", "kill_process", actor="nikki", outcome="asked to confirm")
    page.refresh()
    items = [page.audit_list.item(i).text() for i in range(page.audit_list.count())]
    assert len(items) == 2
    assert "tool: kill process" in items[0] and "❔" in items[0]
    assert "command: OPEN APP" in items[1] and "(you, ok)" in items[1]


def test_checking_the_log_reports_intact_or_the_broken_entry(page, log):
    ids = [log.record("tool", f"step{i}", outcome="ok") for i in range(3)]
    page.verify_log()
    assert "intact: 3 entries" in page.verify_label.text()
    log.db.execute("UPDATE audit_log SET outcome = 'failed' WHERE id = ?", (ids[1],))
    page.verify_log()
    assert f"Entry {ids[1]}" in page.verify_label.text()


def test_audit_line_reads_plainly():
    line = audit_line({"ts": 0, "kind": "approval", "name": "Place order", "actor": "user", "outcome": "rejected"})
    assert "✋ your answer: Place order" in line and "(you, rejected)" in line


INFO = {
    "chat": "nikki-smollm2-360m-instruct-q8_0",
    "tools": "qwen2.5:3b",
    "preferred": "qwen2.5:3b",
    "choices": [("qwen2.5:1.5b-instruct", 0.9), ("qwen2.5:3b", 1.8)],
    "low_memory": True,
    "low_memory_setting": "",
    "ram_gb": 8,
    "ceiling_gb": 2.4,
}


@pytest.fixture
def section():
    _app()
    saved, picks = [], []
    s = rt.RuntimeSection(summary=lambda: dict(INFO), servers=lambda: {"windows_automation": "idle", "dev_tools": "disabled"},
                          save_env=lambda k, v: saved.append((k, v)), repick=lambda: picks.append(1), background=False)
    yield s, saved, picks
    s._timer.stop()
    s.deleteLater()


def test_the_runtime_section_shows_what_runs_where(section):
    s, _saved, _picks = section
    assert "nikki-smollm2-360m-instruct-q8_0 answers first" in s.chat_row.sub.text()
    assert "qwen2.5:3b plans tool calls" in s.tools_row.sub.text()
    assert s.tools_combo.currentText() == "qwen2.5:3b · 1.8 GB"
    assert "8 GB RAM: one model loaded at a time, tool models up to 2.4 GB" in s.memory_row.sub.text()
    assert s.memory_combo.currentIndex() == 0
    assert s.servers_row.sub.text().startswith("Windows idle.")


def test_picking_a_tools_model_saves_it_and_repicks(section):
    s, saved, picks = section
    s.tools_combo.setCurrentIndex(1)
    assert saved[-1] == ("NIKKI_TOOLS_MODEL", "qwen2.5:1.5b-instruct") and picks
    s.tools_combo.setCurrentIndex(0)
    assert saved[-1] == ("NIKKI_TOOLS_MODEL", "")


def test_the_memory_mode_is_saved(section):
    s, saved, _picks = section
    s.memory_combo.setCurrentIndex(2)
    assert saved[-1] == ("NIKKI_LOW_MEMORY", "false")


def test_no_tools_model_says_what_to_add():
    assert "Add Qwen 2.5" in rt.tools_line({"tools": "", "choices": []})
    assert rt.chat_line({}) .startswith("Not ready yet")
