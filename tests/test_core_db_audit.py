import threading

import pytest

from nikki.core import audit
from nikki.core.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "nikki.db")
    yield d
    d.close()


def test_wal_and_foreign_keys_are_on(db):
    assert db.one("PRAGMA journal_mode")["journal_mode"] == "wal"
    assert db.one("PRAGMA foreign_keys")["foreign_keys"] == 1


def test_each_component_migrates_on_its_own(db):
    a = ["CREATE TABLE a1 (x INTEGER);", "ALTER TABLE a1 ADD COLUMN y TEXT;"]
    b = ["CREATE TABLE b1 (x INTEGER); CREATE INDEX b1x ON b1(x);"]
    assert db.ensure_schema("a", a[:1]) == 1
    assert db.ensure_schema("b", b) == 1
    assert db.ensure_schema("a", a) == 2
    assert db.ensure_schema("a", a) == 2
    cols = [r["name"] for r in db.query("PRAGMA table_info(a1)")]
    assert cols == ["x", "y"]
    assert db.version("b") == 1
    assert db.version("nobody") == 0


def test_a_failed_migration_leaves_the_version_alone(db):
    with pytest.raises(Exception):
        db.ensure_schema("c", ["CREATE TABLE c1 (x INTEGER);", "THIS IS NOT SQL;"])
    assert db.version("c") == 1
    assert db.ensure_schema("c", ["CREATE TABLE c1 (x INTEGER);"]) == 1


def test_transaction_rolls_back_on_error(db):
    db.ensure_schema("t", ["CREATE TABLE t1 (x INTEGER);"])
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO t1 VALUES (1)")
            raise RuntimeError("boom")
    assert db.query("SELECT * FROM t1") == []


def test_audit_rows_chain_and_verify(db):
    log = audit.AuditLog(db, key=b"k" * 32)
    first = log.record("intent", "OPEN_APP", actor="user", risk="low", args={"app": "notepad"}, outcome="ok")
    second = log.record("tool", "browser_click", task_id="t1", outcome="ok")
    rows = log.recent()
    assert [r["id"] for r in rows] == [second, first]
    assert rows[1]["prev_mac"] == "0" * 64
    assert rows[0]["prev_mac"] == rows[1]["mac"]
    assert log.verify() == (True, None)
    assert [r["id"] for r in log.recent(task_id="t1")] == [second]


def test_an_edited_row_breaks_the_chain_there(db):
    log = audit.AuditLog(db, key=b"k" * 32)
    ids = [log.record("tool", f"step{i}") for i in range(4)]
    db.execute("UPDATE audit_log SET outcome = 'ok' WHERE id = ?", (ids[2],))
    assert log.verify() == (False, ids[2])


def test_a_deleted_row_breaks_the_chain_after_it(db):
    log = audit.AuditLog(db, key=b"k" * 32)
    ids = [log.record("tool", f"step{i}") for i in range(4)]
    db.execute("DELETE FROM audit_log WHERE id = ?", (ids[1],))
    assert log.verify() == (False, ids[2])


def test_a_different_key_does_not_verify(db):
    audit.AuditLog(db, key=b"k" * 32).record("tool", "x")
    assert audit.AuditLog(db, key=b"z" * 32).verify() == (False, 1)


def test_secrets_never_reach_the_log(db):
    log = audit.AuditLog(db, key=b"k" * 32)
    log.record("tool", "fill", args={"field": "email", "password": "hunter2", "nested": [{"otp": "1234"}]})
    stored = log.recent()[0]["args"]
    assert "hunter2" not in stored and "1234" not in stored
    assert "email" in stored


def test_concurrent_writers_keep_one_chain(db):
    log = audit.AuditLog(db, key=b"k" * 32)

    def write(n):
        for i in range(25):
            log.record("tool", f"w{n}-{i}")

    threads = [threading.Thread(target=write, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(log.recent(limit=500)) == 100
    assert log.verify() == (True, None)


def test_module_record_never_raises(monkeypatch):
    class Broken:
        def record(self, *a, **k):
            raise RuntimeError("disk full")

    audit.reset_shared_for_tests(Broken())
    try:
        assert audit.record("tool", "x") is None
    finally:
        audit.reset_shared_for_tests(None)
