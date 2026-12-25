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


@pytest.fixture
def audited(db):
    log = audit.AuditLog(db, key=b"k" * 32)
    audit.reset_shared_for_tests(log)
    yield log
    audit.reset_shared_for_tests(None)


@pytest.fixture
def reviewed_registry(reviewed_intents):
    reviewed_intents("DO_THING")
    return _registry


def _registry(risk, handler):
    from nikki.core.intents import Intent, IntentRegistry

    reg = IntentRegistry()
    reg.register(Intent(name="DO_THING", risk=risk, matcher=["do the thing"], handler=handler))
    return reg


def test_every_dispatched_intent_is_audited(audited, reviewed_registry):
    from types import SimpleNamespace

    from nikki.core.intents import ActionResult, Risk

    reg = reviewed_registry(Risk.LOW, lambda *a, **k: ActionResult(intent="DO_THING", ok=True))
    reg.dispatch(SimpleNamespace(), "do the thing", source="voice")
    row = audited.recent()[0]
    assert (row["kind"], row["name"], row["actor"], row["risk"], row["outcome"]) == (
        "intent", "DO_THING", "user", "low", "ok"
    )
    assert "do the thing" in row["args"]


def test_a_crashing_handler_is_audited_as_an_error(audited, reviewed_registry):
    from types import SimpleNamespace

    from nikki.core.intents import Risk

    def boom(*a, **k):
        raise ValueError("no window")

    reviewed_registry(Risk.LOW, boom).dispatch(SimpleNamespace(), "do the thing", source="voice")
    row = audited.recent()[0]
    assert row["outcome"] == "error" and "no window" in row["detail"]


def test_a_confirmation_request_is_audited(audited, reviewed_registry):
    from types import SimpleNamespace

    from nikki.core.intents import ActionResult, Risk

    reg = reviewed_registry(Risk.MEDIUM, lambda *a, **k: ActionResult(intent="DO_THING", ok=True))
    reg.dispatch(SimpleNamespace(), "do the thing", source="planner")
    row = audited.recent()[0]
    assert (row["actor"], row["risk"], row["outcome"]) == ("planner", "medium", "asked to confirm")


def test_mcp_tool_calls_are_audited(audited):
    import asyncio

    from nikki.core.mcp.tool_executor import ToolExecutor

    class Conn:
        async def call_tool(self, name, args):
            return "CPU Load 3%"

    ex = ToolExecutor(Conn())
    asyncio.run(ex.execute("detailed_system_summary", {}))
    asyncio.run(ex.execute("kill_process", {"pid": 999999}))
    rows = list(reversed(audited.recent()))
    assert [(r["kind"], r["name"], r["outcome"]) for r in rows] == [
        ("mcp", "detailed_system_summary", "ok"), ("mcp", "kill_process", "asked to confirm")
    ]
    assert rows[1]["risk"] == "destructive"


def test_planner_refusals_and_confirm_requests_are_audited(audited):
    from unittest.mock import patch

    from nikki.ai import threads
    from nikki.ai.planner import AIPlanner
    from nikki.automation import commands
    from nikki.automation.command_intents import register_all_intents
    from nikki.core.state import NikkiState

    register_all_intents(commands)
    state = NikkiState()
    state.threads = threads.ThreadStore()
    planner = AIPlanner(state)
    planner.execute_tool("open_app", {"app_name": "notepad"})
    with patch.object(planner, "_map_tool_to_command", return_value="clear all memory"):
        planner.execute_tool("forget_all", {})
    rows = list(reversed(audited.recent()))
    assert [(r["actor"], r["risk"], r["outcome"]) for r in rows] == [
        ("ai_planner", "medium", "asked to confirm"), ("ai_planner", "high", "refused")
    ]


def test_memory_and_workflow_schemas_migrate_cleanly(db):
    from nikki.core.db import MEMORY_COMPONENT, WORKFLOWS_COMPONENT, ensure_memory_schema, ensure_workflow_schema

    tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    expected = {"memories", "memory_vectors", "episodic_memories", "habits", "habit_events", "workflows", "workflow_runs"}
    assert expected <= tables
    assert db.version(MEMORY_COMPONENT) >= 1
    assert db.version(WORKFLOWS_COMPONENT) >= 1
    assert ensure_memory_schema(db) == db.version(MEMORY_COMPONENT)
    assert ensure_workflow_schema(db) == db.version(WORKFLOWS_COMPONENT)


def test_memory_vectors_and_workflow_runs_cascade_on_delete(db):
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO memories (id, kind, subject, predicate, value, value_norm, content, created_at, updated_at) "
            "VALUES ('m1', 'fact', 'user', 'likes', 'tea', 'tea', 'user likes tea', 1.0, 1.0)"
        )
        conn.execute(
            "INSERT INTO memory_vectors (memory_id, model, dim, vec, updated_at) "
            "VALUES ('m1', 'hashed', 2, ?, 1.0)",
            (b"\x00" * 8,),
        )
        conn.execute(
            "INSERT INTO workflows (id, name, goal_template, steps_json, created_at, updated_at) "
            "VALUES ('w1', 'wf1', 'do thing', '[]', 1.0, 1.0)"
        )
        conn.execute(
            "INSERT INTO workflow_runs (id, workflow_id, status, started_at) VALUES ('r1', 'w1', 'completed', 1.0)"
        )

    with db.transaction() as conn:
        conn.execute("DELETE FROM memories WHERE id = 'm1'")
        conn.execute("DELETE FROM workflows WHERE id = 'w1'")

    assert db.query("SELECT * FROM memory_vectors WHERE memory_id = 'm1'") == []
    assert db.query("SELECT * FROM workflow_runs WHERE workflow_id = 'w1'") == []

