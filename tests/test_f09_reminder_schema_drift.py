"""F-09: a reminders database that recorded schema v4 before v4 gained retry_anchor."""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from nikki.companion.reminders import ReminderStore
from nikki.core import db as storage
from nikki.core import install_check

_DRAFT_V4 = storage.REMINDER_MIGRATIONS[3].replace("ALTER TABLE reminders ADD COLUMN retry_anchor REAL;", "")


def _drifted(tmp_path, monkeypatch, now):
    path = tmp_path / "nikki.db"
    assert _DRAFT_V4 != storage.REMINDER_MIGRATIONS[3]
    with monkeypatch.context() as patch:
        patch.setattr(storage, "REMINDER_MIGRATIONS", storage.REMINDER_MIGRATIONS[:3] + (_DRAFT_V4,))
        with closing(storage.Database(path)) as db:
            store = ReminderStore(path=tmp_path / "legacy.json", db=db)
            ids = {
                "pending": store.add("water plants", timedelta(hours=3), now=now),
                "due": store.add("stretch", timedelta(minutes=1), now=now),
                "done": store.add("call mom", timedelta(minutes=2), now=now),
                "recurring": store.add_recurring("drink water", timedelta(hours=1), now=now),
            }
            assert db.version("reminders") == 4
            cols = {r["name"] for r in db.query("PRAGMA table_info(reminders)")}
            assert "retry_anchor" not in cols and "grace_shift" in cols
    return path, ids


def _columns(path):
    with closing(sqlite3.connect(path)) as conn:
        return {r[1] for r in conn.execute("PRAGMA table_info(reminders)")}


def _rows(path):
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM reminders")}


def test_drifted_database_reproduces_the_keyerror(tmp_path, monkeypatch):
    now = datetime(2026, 12, 26, 0, 30)
    path, ids = _drifted(tmp_path, monkeypatch, now)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("UPDATE reminders SET status = 'due', due_marked_at = due_at WHERE id = ?", (ids["due"],))
        conn.commit()
    with monkeypatch.context() as patch:
        patch.setattr(storage, "repair_missing_columns", lambda *a, **k: [])
        with closing(storage.Database(path)) as db:
            store = ReminderStore(path=tmp_path / "legacy.json", db=db)
            with pytest.raises(KeyError, match="retry_anchor"):
                store.sweep_due(now + timedelta(minutes=2))


def test_self_check_reports_drift_instead_of_current(tmp_path, monkeypatch):
    path, _ids = _drifted(tmp_path, monkeypatch, datetime(2026, 12, 26, 0, 30))
    report = install_check._database_report(path)["schema"]["reminders"]
    assert report["state"] == "drift"
    assert report["missing_columns"] == ["reminders.retry_anchor"]


def test_reopen_repairs_column_and_keeps_every_row(tmp_path, monkeypatch):
    now = datetime(2026, 12, 26, 0, 30)
    path, _ids = _drifted(tmp_path, monkeypatch, now)
    before = _rows(path)
    with closing(storage.Database(path)) as db:
        assert db.version("reminders") == 4
        assert db.integrity_check() == (True, "ok")
    assert "retry_anchor" in _columns(path)
    after = _rows(path)
    assert after == {rid: dict(row, retry_anchor=None) for rid, row in before.items()}
    snaps = list((tmp_path / "backups" / "db").glob("nikki-pre-migrate-repair-reminders4-*.db"))
    assert len(snaps) == 1
    assert "retry_anchor" not in _columns(snaps[0])
    assert install_check._database_report(path)["schema"]["reminders"]["state"] == "current"


def test_repair_is_idempotent_and_skips_healthy_databases(tmp_path):
    path = tmp_path / "nikki.db"
    with closing(storage.Database(path)) as db:
        assert storage.repair_missing_columns(db, storage.REMINDERS_COMPONENT, storage.REMINDER_MIGRATIONS) == []
    with closing(storage.Database(path)) as db:
        assert storage.repair_missing_columns(db, storage.REMINDERS_COMPONENT, storage.REMINDER_MIGRATIONS) == []
    assert not (tmp_path / "backups" / "db").exists()


def test_missing_columns_ignores_unapplied_migrations_and_missing_tables(tmp_path):
    with closing(sqlite3.connect(tmp_path / "x.db")) as conn:
        conn.execute("CREATE TABLE reminders (id TEXT)")
        migrations = ("CREATE TABLE t (a);", "-- note\nALTER TABLE reminders ADD COLUMN b REAL;\n"
                      "ALTER TABLE absent ADD COLUMN c REAL;", "ALTER TABLE reminders ADD COLUMN d REAL;")
        assert [(t, c) for t, c, _s in storage.missing_columns(conn, migrations, 2)] == [("reminders", "b")]
        assert storage.missing_columns(conn, migrations, 0) == []


def test_pending_due_completed_and_recurring_work_after_repair(tmp_path, monkeypatch):
    now = datetime(2026, 12, 26, 0, 30)
    path, ids = _drifted(tmp_path, monkeypatch, now)
    with closing(storage.Database(path)) as db:
        store = ReminderStore(path=tmp_path / "legacy.json", db=db)
        fired = {r["id"] for r in store.due_items(now + timedelta(minutes=3))}
        assert {ids["due"], ids["done"]} <= fired
        assert ids["pending"] not in fired
        store.acknowledge(ids["done"], now=now + timedelta(minutes=3))
        retry, missed = store.sweep_due(now + timedelta(minutes=4))
        assert missed == [] and ids["due"] in {r["id"] for r in retry}
        assert db.one("SELECT retry_anchor FROM reminders WHERE id = ?", (ids["due"],))["retry_anchor"] is not None
        store.due_items(now + timedelta(hours=1, minutes=1))
        rows = _rows(path)
        assert rows[ids["pending"]]["status"] == "pending"
        assert rows[ids["done"]]["status"] == "acknowledged"
        assert rows[ids["recurring"]]["status"] == "pending"
        assert rows[ids["recurring"]]["due_at"] > (now + timedelta(hours=1)).timestamp()
        assert any(r["parent_id"] == ids["recurring"] for r in rows.values())
