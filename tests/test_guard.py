"""Tests for nikki/core/guard.py -- the EMO-style guard/watch-mode alert log.
Builds on the existing opt-in presence scan (never starts a camera itself),
so this module is just a small persisted log: log_alert()/recent_alerts()/
clear_log()."""
from datetime import datetime

from nikki.core import guard


def test_recent_alerts_empty_by_default(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "GUARD_LOG_FILE", tmp_path / "guard_log.json")
    assert guard.recent_alerts() == []


def test_log_alert_appends_timestamp(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "GUARD_LOG_FILE", tmp_path / "guard_log.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    guard.log_alert(now)
    assert guard.recent_alerts() == [now.isoformat()]


def test_log_alert_appends_multiple_in_order(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "GUARD_LOG_FILE", tmp_path / "guard_log.json")
    first = datetime(2026, 8, 1, 9, 0, 0)
    second = datetime(2026, 8, 1, 10, 0, 0)
    guard.log_alert(first)
    guard.log_alert(second)
    assert guard.recent_alerts() == [first.isoformat(), second.isoformat()]


def test_log_caps_at_max_entries(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "GUARD_LOG_FILE", tmp_path / "guard_log.json")
    for hour in range(25):
        guard.log_alert(datetime(2026, 8, 1, hour % 24, 0, 0))
    alerts = guard.recent_alerts()
    assert len(alerts) == guard._MAX_LOG_ENTRIES


def test_clear_log_empties_it(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "GUARD_LOG_FILE", tmp_path / "guard_log.json")
    guard.log_alert(datetime(2026, 8, 1, 9, 0, 0))
    guard.clear_log()
    assert guard.recent_alerts() == []


def test_recent_alerts_survives_malformed_file(tmp_path, monkeypatch):
    path = tmp_path / "guard_log.json"
    path.write_text("not json", encoding="utf-8")
    monkeypatch.setattr(guard, "GUARD_LOG_FILE", path)
    assert guard.recent_alerts() == []
