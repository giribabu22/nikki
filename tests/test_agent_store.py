from __future__ import annotations

import sqlite3

import pytest

from nikki.agent.schemas import TERMINAL, TRANSITIONS, IllegalTransition, TaskStatus, check_transition
from nikki.agent.store import SCHEMA_VERSION, AgentStore


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def store(tmp_path):
    clock = Clock()
    s = AgentStore(tmp_path / "agent.db", key=b"k" * 32, clock=clock)
    s.clock = clock
    yield s
    s.close()


def test_schema_created_once(tmp_path):
    a = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    assert a.schema_version == SCHEMA_VERSION
    a.close()
    b = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    assert b.schema_version == SCHEMA_VERSION
    tables = {r[0] for r in b._db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"agent_tasks", "agent_action_events", "action_approvals"} <= tables
    b.close()


def test_transitions_table_is_closed():
    for status in TaskStatus:
        assert status in TRANSITIONS
    for t in TERMINAL:
        assert TRANSITIONS[t] == frozenset()
    check_transition(TaskStatus.CREATED, TaskStatus.PLANNING)
    with pytest.raises(IllegalTransition):
        check_transition(TaskStatus.COMPLETED, TaskStatus.RUNNING)
    with pytest.raises(IllegalTransition):
        check_transition(TaskStatus.CREATED, TaskStatus.COMPLETED)


def test_task_lifecycle_and_events(store):
    tid = store.create_task("compare three event platforms", "research", plan={"steps": 3})
    store.update_task(tid, status="running")
    e1 = store.add_event(tid, "browser", "browser_fill", {"ref": "e3", "text": "4111 1111"}, "input", origin="https://x.com")
    e2 = store.add_event(tid, "browser", "browser_click", {"ref": "e4"}, "consequential")
    store.finish_event(e1, "done", verdict="verified", result_summary="Filled 'Name'.")
    store.finish_event(e2, "failed", error="click_failed")
    store.update_task(tid, status="completed", verdict="verified", result_summary="Report ready")
    task = store.get_task(tid)
    assert task["status"] == "completed" and task["completed_at"] is not None
    events = store.events(tid)
    assert [e["seq"] for e in events] == [1, 2]
    assert events[0]["verdict"] == "verified" and events[1]["error_message"] == "click_failed"
    dump = "\n".join(str(r) for r in store._db.iterdump())
    assert "4111" not in dump


def test_hash_is_keyed_and_stable(store, tmp_path):
    other = AgentStore(tmp_path / "other.db", key=b"z" * 32)
    args = {"b": 1, "a": "x"}
    assert store.hash_args(args) == store.hash_args({"a": "x", "b": 1})
    assert store.hash_args(args) != other.hash_args(args)
    other.close()


def test_update_rejects_unknown_fields(store):
    tid = store.create_task("x", "generic")
    with pytest.raises(ValueError):
        store.update_task(tid, user_request="changed")


def test_approval_consumed_once_and_only_with_matching_hash(store):
    tid = store.create_task("x", "generic")
    aid = store.create_approval(tid, "act1", "hash-A", "Submit the form on x.com", ttl_s=120)
    assert store.consume_approval(aid, "hash-A") is False
    assert store.decide_approval(aid, True, "voice") is True
    assert store.decide_approval(aid, False, "dialog") is False
    assert store.consume_approval(aid, "hash-B") is False
    assert store.consume_approval(aid, "hash-A") is True
    assert store.consume_approval(aid, "hash-A") is False


def test_rejected_and_expired_approvals_never_consume(store):
    tid = store.create_task("x", "generic")
    rejected = store.create_approval(tid, "a", "h", "s", ttl_s=120)
    store.decide_approval(rejected, False, "dialog")
    assert store.consume_approval(rejected, "h") is False

    late = store.create_approval(tid, "b", "h", "s", ttl_s=120)
    store.clock.t += 121
    assert store.decide_approval(late, True, "voice") is False
    assert store.consume_approval(late, "h") is False

    approved_then_expired = store.create_approval(tid, "c", "h", "s", ttl_s=120)
    store.decide_approval(approved_then_expired, True, "voice")
    store.clock.t += 200
    assert store.consume_approval(approved_then_expired, "h") is False


def test_void_blocks_consumption(store):
    tid = store.create_task("x", "generic")
    aid = store.create_approval(tid, "a", "h", "s", ttl_s=120)
    store.decide_approval(aid, True, "voice")
    store.void_approval(aid)
    assert store.consume_approval(aid, "h") is False
    assert store.get_approval(aid)["decision"] == "void"


def test_prune_keeps_recent_and_newest(store):
    old_ids = []
    for i in range(5):
        old_ids.append(store.create_task(f"old {i}", "generic"))
    store.clock.t += 40 * 86400
    new_ids = [store.create_task(f"new {i}", "generic") for i in range(3)]
    removed = store.prune(keep=4, days=30)
    remaining = {t["id"] for t in store.list_tasks(100)}
    assert removed == 4
    assert set(new_ids) <= remaining and old_ids[-1] in remaining


def test_cascade_delete_removes_events(store):
    tid = store.create_task("x", "generic")
    store.add_event(tid, "browser", "browser_open", {"url": "https://a.com"}, "navigate")
    store._db.execute("DELETE FROM agent_tasks WHERE id = ?", (tid,))
    assert store.events(tid) == []


def test_database_file_is_plain_sqlite(store):
    con = sqlite3.connect(str(store.path))
    row = con.execute("SELECT version FROM schema_versions WHERE component = 'agent'").fetchone()
    assert row[0] == SCHEMA_VERSION
    con.close()


def _old_agent_db(path):
    from nikki.agent.store import _SCHEMA_V1

    con = sqlite3.connect(str(path))
    con.executescript("BEGIN;" + _SCHEMA_V1 + "PRAGMA user_version = 1;COMMIT;")
    con.execute(
        "INSERT INTO agent_tasks (id, user_request, task_type, status, created_at, updated_at)"
        " VALUES ('t-old', 'old task', 'research', 'completed', 1.0, 1.0)"
    )
    con.commit()
    con.close()


def test_an_old_agent_db_file_still_opens(tmp_path):
    _old_agent_db(tmp_path / "agent.db")
    s = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    assert s.schema_version == SCHEMA_VERSION
    assert s.get_task("t-old")["user_request"] == "old task"
    s.close()


def test_old_agent_history_moves_into_nikki_db(tmp_path, monkeypatch):
    from nikki.agent import store as store_mod
    from nikki.core.db import Database

    old = tmp_path / "agent.db"
    _old_agent_db(old)
    db = Database(tmp_path / "nikki.db")
    monkeypatch.setattr(store_mod, "shared_database", lambda: db)
    monkeypatch.setattr(store_mod, "legacy_path", lambda: old)
    s = AgentStore(key=b"k" * 32)
    assert s.path == tmp_path / "nikki.db"
    assert s.get_task("t-old")["status"] == "completed"
    assert not old.exists() and (tmp_path / "agent.db.migrated").exists()
    again = AgentStore(key=b"k" * 32)
    assert [t["id"] for t in again.list_tasks()] == ["t-old"]
    db.close()


def test_the_audit_log_sees_steps_and_approvals_without_typed_values(store, tmp_path):
    from nikki.core import audit
    from nikki.core.db import Database

    db = Database(tmp_path / "audit.db")
    log = audit.AuditLog(db, key=b"a" * 32)
    audit.reset_shared_for_tests(log)
    try:
        tid = store.create_task("log in to my bank", "interactive")
        ev = store.add_event(tid, "browser", "browser_type", {"ref": "e3", "text": "s3cret-value"}, "fill")
        store.finish_event(ev, "done", verdict="verified")
        ap = store.create_approval(tid, ev, "h", "Type into the password box", ttl_s=60)
        store.decide_approval(ap, True, "voice")
        store.update_task(tid, status="completed", result_summary="Logged in.")
        rows = list(reversed(log.recent(task_id=tid)))
        assert [(r["kind"], r["outcome"]) for r in rows] == [
            ("task", "started"), ("tool", "verified"), ("approval", "approved"), ("task", "completed")
        ]
        assert rows[1]["name"] == "browser_type" and rows[1]["risk"] == "fill"
        assert all("s3cret-value" not in (r["args"] or "") for r in rows)
        assert log.verify() == (True, None)
    finally:
        audit.reset_shared_for_tests(None)
        db.close()


def test_load_plan_and_get_resumable_task(store):
    done_id = store.create_task("finished job", "interactive", plan={"domain": "web", "last_url": "https://a.test"})
    store.update_task(done_id, status="completed")
    assert store.get_resumable_task(done_id) is None
    assert store.get_resumable_task() is None

    paused_id = store.create_task("paused job", "interactive", plan={"domain": "web", "last_url": "https://b.test", "step_count": 2})
    store.update_task(paused_id, status="paused")

    loaded = store.load_plan(paused_id)
    assert loaded == {"domain": "web", "last_url": "https://b.test", "step_count": 2}
    resumable = store.get_resumable_task()
    assert resumable is not None and resumable["id"] == paused_id
    assert resumable["plan"]["last_url"] == "https://b.test"

    failed_id = store.create_task("failed job", "interactive", plan={"domain": "apps", "step_count": 1})
    store.update_task(failed_id, status="failed")
    # Default latest resumable stays on paused/running interrupted tasks, while explicit id finds failed too
    assert store.get_resumable_task()["id"] == paused_id
    assert store.get_resumable_task(failed_id)["plan"]["domain"] == "apps"


def test_app_sessions_persist_multi_window_and_survive_tracker_restart(store):
    from nikki.agent.session_tracker import SessionTracker

    tracker = SessionTracker(store=store)
    tracker.record_window("Paint", hwnd=101, pid=0, title="House - Paint", process="mspaint.exe", step="drew house")
    tracker.record_artifact("paint", "active_colour", "red", hwnd=101)
    tracker.record_artifact("paint", "drawing_box", [10, 20, 300, 240], hwnd=101)

    tracker.record_window("Paint", hwnd=202, pid=0, title="Tree - Paint", process="mspaint.exe", step="drew tree")
    tracker.record_artifact("paint", "active_colour", "green", hwnd=202)

    tracker.record_window("Notepad", hwnd=303, pid=0, title="Notes - Notepad", process="notepad.exe", step="typed note")

    # Both Paint windows stay isolated while Notepad is active.
    assert tracker.get("paint", hwnd=101).artifacts["active_colour"] == "red"
    assert tracker.get("paint", hwnd=202).artifacts["active_colour"] == "green"
    assert tracker.active().app_key == "notepad"

    # A fresh tracker hydrated from SQLite restores Paint and Notepad sessions.
    rehydrated = SessionTracker(store=store)
    p101 = rehydrated.get("paint", hwnd=101)
    p202 = rehydrated.get("paint", hwnd=202)
    assert p101 is not None and p101.artifacts["drawing_box"] == [10, 20, 300, 240]
    assert p202 is not None and p202.artifacts["active_colour"] == "green"
    assert rehydrated.active().app_key == "notepad"
