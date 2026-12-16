"""R2.1: use real SQLite files and independent connections, without starting the scheduler."""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from nikki.ai.threads import REMINDER_TIME, ThreadStore
from nikki.companion.reminders import ReminderStore
from nikki.core import db as storage


def _attempt(db, rid, attempt, status="claimed", generation=0, kind="normal"):
    db.execute(
        "INSERT INTO reminder_delivery_attempts "
        "(id, reminder_id, generation, delivery_type, status, owner_id, claimed_at, lease_expires_at) "
        "VALUES (?, ?, ?, ?, ?, 'session', 100, 160)",
        (attempt, rid, generation, kind, status),
    )


def test_upgrade_and_reopen_preserve_reminders_questions_and_attempts(tmp_path, monkeypatch):
    path = tmp_path / "nikki.db"
    legacy = tmp_path / "legacy.json"
    now = datetime(2026, 12, 16, 10)
    with monkeypatch.context() as patch:
        patch.setattr(storage, "REMINDER_MIGRATIONS", storage.REMINDER_MIGRATIONS[:1])
        with closing(storage.Database(path)) as old:
            store = ReminderStore(path=legacy, db=old)
            rid = store.add_at("call", now + timedelta(days=1), now=now)
            store.add("stretch", timedelta(minutes=15), now=now)
            ThreadStore(db=old).open(REMINDER_TIME, "When?", {"what": "read"})
            rows = old.query("SELECT * FROM reminders ORDER BY id")
            questions = old.query("SELECT * FROM reminder_questions")
            assert len(rows) == 2 and len(questions) == 1
            assert old.version("reminders") == 1

    with closing(storage.Database(path)) as upgraded:
        assert upgraded.version("reminders") == 4
        assert upgraded.query("SELECT * FROM reminders ORDER BY id") == [
            dict(row, calendar_wall=None, calendar_days=None, elapsed=0, triggered_at=None, grace_shift=0,
                 retry_anchor=None)
            for row in rows
        ]
        assert upgraded.query("SELECT * FROM reminder_questions") == questions
        _attempt(upgraded, rid, "attempt")

    with closing(storage.Database(path)) as reopened:
        assert storage.ensure_reminder_schema(reopened) == 4
        assert reopened.one("SELECT reminder_id FROM reminder_delivery_attempts") == {"reminder_id": rid}
        assert ThreadStore(db=reopened).active().context["what"] == "read"


def test_failed_upgrade_rolls_back_ddl_and_version(tmp_path, monkeypatch):
    path = tmp_path / "nikki.db"
    migrations = storage.REMINDER_MIGRATIONS
    with monkeypatch.context() as patch:
        patch.setattr(storage, "REMINDER_MIGRATIONS", (migrations[0], migrations[1] + "INVALID SQL;"))
        with pytest.raises(sqlite3.OperationalError):
            storage.Database(path)
    with closing(sqlite3.connect(path)) as raw:
        assert raw.execute("SELECT version FROM schema_versions WHERE component='reminders'").fetchone() == (1,)
        assert not raw.execute("SELECT 1 FROM sqlite_master WHERE name='reminder_delivery_attempts'").fetchone()
    with closing(storage.Database(path)) as db:
        assert db.version("reminders") == 4


def test_schema_rechecked_after_another_writer_migrates(tmp_path, monkeypatch):
    path = tmp_path / "nikki.db"
    migration = ("CREATE TABLE only_once (id INTEGER);",)
    with closing(storage.Database(path)) as first, closing(storage.Database(path)) as second:
        version = first.version

        def interleave(component):
            observed = version(component)
            if not observed:
                second.ensure_schema(component, migration)
            return observed

        monkeypatch.setattr(first, "version", interleave)
        assert first.ensure_schema("test", migration) == 1


def test_rollback_failure_closes_connection_and_preserves_original_error(tmp_path):
    def deny_rollback(action, operation, *_args):
        if action == sqlite3.SQLITE_TRANSACTION and operation == "ROLLBACK":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    path = tmp_path / "nikki.db"
    with closing(storage.Database(path)) as db:
        db.conn.set_authorizer(deny_rollback)
        with pytest.raises(RuntimeError, match="original"):
            with db.transaction():
                db.set_version("unfinished", 1)
                raise RuntimeError("original")
        with pytest.raises(sqlite3.ProgrammingError):
            db.query("SELECT 1")
    with closing(storage.Database(path)) as reopened:
        assert reopened.version("unfinished") == 0


@pytest.mark.parametrize("status", ["claimed", "playing", "succeeded", "uncertain"])
def test_guard_across_connections(tmp_path, status):
    path = tmp_path / "nikki.db"
    with closing(storage.Database(path)) as db, closing(storage.Database(path)) as other:
        rid = ReminderStore(path=tmp_path / "legacy.json", db=db).add("stretch", timedelta(minutes=1))
        _attempt(db, rid, "previous", status)
        with pytest.raises(sqlite3.IntegrityError):
            _attempt(other, rid, "duplicate")
        _attempt(other, rid, "next", generation=1)
        _attempt(other, rid, "summary", kind="missed")


def test_retryable_attempts_and_constraints(tmp_path):
    with closing(storage.Database(tmp_path / "nikki.db")) as db:
        rid = ReminderStore(path=tmp_path / "legacy.json", db=db).add("stretch", timedelta(minutes=1))
        for status in ("failed", "cancelled", "claimed"):
            _attempt(db, rid, status, status)
        with pytest.raises(sqlite3.IntegrityError):
            _attempt(db, "missing", "orphan")
        with pytest.raises(sqlite3.IntegrityError):
            _attempt(db, rid, "bad", status="unknown")
        with pytest.raises(sqlite3.IntegrityError):
            _attempt(db, rid, "negative", generation=-1)


def test_deferred_commit_error_leaves_connection_reusable(tmp_path):
    with closing(storage.Database(tmp_path / "nikki.db")) as db:
        with pytest.raises(sqlite3.IntegrityError):
            with db.transaction() as conn:
                conn.execute("PRAGMA defer_foreign_keys = ON")
                _attempt(db, "missing", "orphan")
                assert conn.in_transaction
        assert not db.conn.in_transaction
        with db.transaction() as conn:
            assert conn.execute("SELECT count(*) FROM reminder_delivery_attempts").fetchone()[0] == 0


def test_sqlite_failure_does_not_change_reminder_storage(tmp_path, monkeypatch, caplog):
    def unavailable():
        raise sqlite3.OperationalError("private path")

    monkeypatch.setenv("NIKKI_MEMORY_SQLITE", "true")
    monkeypatch.setattr(storage, "shared", unavailable)
    path = tmp_path / "reminders.json"
    with pytest.raises(sqlite3.OperationalError):
        ReminderStore(path=path, use_default_db=True)
    with pytest.raises(sqlite3.OperationalError):
        ThreadStore(use_default_db=True)
    assert "fallback disabled" in caplog.text and "private path" not in caplog.text
    assert not path.exists()
    assert storage.resolve_store_db(None, True) is None  # Unrelated memory stores keep their policy.
    assert ReminderStore(path=path)._db is None
    monkeypatch.setenv("NIKKI_MEMORY_SQLITE", "false")
    ReminderStore(path=path, use_default_db=True).add("stretch", timedelta(hours=1))
    assert ReminderStore(path=path, use_default_db=True).pending()[0]["what"] == "stretch"
    assert ThreadStore(use_default_db=True)._db is None
