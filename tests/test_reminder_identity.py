"""Persistent creation identity and lifecycle invariants (R2.2)."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from threading import Barrier

import pytest

from nikki.companion.reminders import ReminderStore
from nikki.core import db as storage

NOW = datetime(2026, 12, 16, 12)
STEP = timedelta(minutes=5)


@pytest.fixture
def store(tmp_path):
    with closing(storage.Database(tmp_path / "nikki.db")) as db:
        yield ReminderStore(db=db, path=tmp_path / "old.json")


def test_upgrade_v2_and_retry_after_reopen(tmp_path, monkeypatch):
    path = tmp_path / "nikki.db"
    legacy = tmp_path / "old.json"
    with monkeypatch.context() as patch:
        patch.setattr(storage, "REMINDER_MIGRATIONS", storage.REMINDER_MIGRATIONS[:2])
        with closing(storage.Database(path)) as db:
            rid = ReminderStore(db=db, path=legacy).add("stretch", STEP, now=NOW)
    with closing(storage.Database(path)) as db:
        store = ReminderStore(db=db, path=legacy)
        assert store.add("stretch", STEP, now=NOW, request_id="retry") == rid
        store.due_items(now=NOW + STEP)
        store.acknowledge(rid, now=NOW + STEP)
    with closing(storage.Database(path)) as db:
        store = ReminderStore(db=db, path=legacy)
        assert store.add("stretch", STEP, now=NOW + STEP, request_id="retry") == rid
        assert store.get(rid)["status"] == "acknowledged"
        assert store.list_active() == []
        assert store.add("stretch", STEP, now=NOW + STEP, request_id="new") != rid


def test_concurrent_relative_retries(tmp_path):
    path = tmp_path / "nikki.db"
    barrier = Barrier(2)
    with closing(storage.Database(path)) as first, closing(storage.Database(path)) as second:
        def create(db, delay):
            store = ReminderStore(db=db, path=tmp_path / "old.json")
            barrier.wait(timeout=5)
            return store.add("tea", STEP, now=NOW + timedelta(seconds=delay), request_id="same")

        with ThreadPoolExecutor(2) as pool:
            a, b = pool.submit(create, first, 0), pool.submit(create, second, 4)
            assert a.result() == b.result()
        assert len(first.query("SELECT id FROM reminders")) == 1


@pytest.mark.parametrize("method,arg", [
    ("add", STEP), ("add_at", NOW + STEP), ("add_recurring", STEP), ("add_app_trigger", "chrome"),
])
def test_retries_never_revive_cancelled_records(store, method, arg):
    create = getattr(store, method)
    rid = create("tea", arg, now=NOW, request_id="original")
    assert create("tea", arg, now=NOW, request_id="alias") == rid
    store.cancel_by_id(rid, now=NOW)
    for key in ("original", "alias"):
        assert create("tea", arg, now=NOW + STEP, request_id=key) == rid
    assert store.list_active() == []


def test_request_conflicts_are_rejected(store):
    store.add("tea", STEP, now=NOW, request_id="r")
    with pytest.raises(ValueError):
        store.add("tea", 2 * STEP, now=NOW, request_id="r")
    with pytest.raises(ValueError):
        store.add("water", STEP, now=NOW, request_id="r")
    with pytest.raises(ValueError):
        store.add("tea", STEP, now=NOW, request_id=" ")
    assert len(store.list_active()) == 1


def test_snooze_resets_attempts_and_preserves_original_identity(store):
    rid = store.add("tea", STEP, now=NOW, request_id="r")
    due = NOW + STEP
    store.due_items(now=due)
    store.record_delivery_failure(rid, "offline", now=due)
    with pytest.raises(ValueError):
        store.snooze(rid, 0, now=due)
    assert store.get(rid)["attempts"] == 1
    row = store.snooze(rid, 5, now=due)
    assert row["snooze_count"] == 1 and row["attempts"] == 0
    assert row["original_due_at"] == due.timestamp()
    assert all(row[k] is None for k in ("last_error", "last_attempt_at", "due_marked_at", "missed_at"))
    assert store.add("tea", STEP, now=due + STEP, request_id="r") == rid
    store.due_items(now=due + STEP)
    assert store.snooze(rid, 5, now=due + STEP)["snooze_count"] == 2


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("action", ["acknowledge", "cancel_by_id", "snooze"])
def test_replayed_recurring_slot_is_not_recreated(store, restart, action):
    parent = store.add_recurring("tea", STEP, now=NOW)
    due = NOW + STEP
    child, = store.due_items(now=due)
    if action == "snooze":
        store.snooze(child["id"], 10, now=due)
    else:
        getattr(store, action)(child["id"], now=due)
    # Simulate a stale schedule cursor pointing at an already processed slot.
    store._db.execute("UPDATE reminders SET due_at = original_due_at WHERE id = ?", (parent,))
    if restart:
        report = store.recover_on_startup(now=due)
        assert not report.to_deliver and not report.missed
    else:
        assert store.due_items(now=due) == []
    assert store.get(parent)["due_at"] == (due + STEP).timestamp()
    assert len(store._db.query("SELECT id FROM reminders WHERE parent_id = ?", (parent,))) == 1
