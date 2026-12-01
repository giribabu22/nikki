"""Tests for nikki/companion/notifications.py -- only the parts that don't need a real
Windows notification listener: opt-in gating and the pending-queue logic."""
from nikki.companion import notifications


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("NIKKI_NOTIFICATIONS", raising=False)
    assert notifications.enabled() is False


def test_enabled_when_env_set(monkeypatch):
    monkeypatch.setenv("NIKKI_NOTIFICATIONS", "true")
    assert notifications.enabled() is True


def test_start_is_a_noop_when_disabled(monkeypatch):
    monkeypatch.setenv("NIKKI_NOTIFICATIONS", "false")
    monitor = notifications.NotificationMonitor()
    monitor.start()
    assert monitor._thread is None  # never spun up a thread


def test_pop_one_drains_in_order():
    monitor = notifications.NotificationMonitor()
    monitor._pending = ["first", "second"]
    assert monitor.pop_one() == "first"
    assert monitor.pop_one() == "second"
    assert monitor.pop_one() is None


def test_pop_one_empty_queue():
    monitor = notifications.NotificationMonitor()
    assert monitor.pop_one() is None
