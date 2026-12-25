"""Tests for Phase 4C: SQLite memory consolidation (B2), vector recall, and WorkflowStore."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.agent.schemas import PlanStep
from nikki.agent.workflow_store import WorkflowStore
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.memory import MemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.core import db as db_mod
from nikki.core.db import Database
from nikki.mind import embed, recall


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "nikki.db")
    yield d
    d.close()


def _ts(days_ago: int, hour: int) -> float:
    dt = datetime.now() - timedelta(days=days_ago)
    return dt.replace(hour=hour, minute=0, second=0, microsecond=0).timestamp()


# --- SemanticMemoryStore SQLite + Migration ---


def test_semantic_memory_persists_in_sqlite_across_instances(tmp_path, db):
    legacy_path = tmp_path / "semantic.json"
    a = SemanticMemoryStore(path=legacy_path, db=db)
    assert a.remember("likes", "espresso", now=100.0) is True
    assert a.remember("likes", "Espresso", now=200.0) is False
    assert a.remember("works_with", "sqlite", now=150.0) is True
    assert not legacy_path.exists()

    b = SemanticMemoryStore(path=legacy_path, db=db)
    assert b.facts_for("likes") == ["espresso"]
    assert b.facts_for("works_with") == ["sqlite"]
    assert len(db.query("SELECT * FROM memory_vectors")) == 2

    pred, old = b.correct_last("postgresql")
    assert (pred, old) == ("works_with", "sqlite")
    assert b.facts_for("works_with") == ["postgresql"]

    assert b.forget_last() == "works_with postgresql"
    assert len(db.query("SELECT * FROM memory_vectors")) == 1
    assert b.forget_all() == 1
    assert db.query("SELECT * FROM memory_vectors") == []


def test_semantic_memory_imports_legacy_json_on_first_read_and_avoids_resurrection(tmp_path, db):
    legacy = tmp_path / "semantic.json"
    legacy.write_text(
        json.dumps([
            {"subject": "user", "predicate": "likes", "value": "matcha", "created_at": 100.0, "importance": 0.7},
            {"subject": "user", "predicate": "lives_in", "value": "Austin", "created_at": 110.0},
        ]),
        encoding="utf-8",
    )

    store = SemanticMemoryStore(path=legacy, db=db)
    assert db.query("SELECT * FROM memories") == []

    assert store.facts_for("likes") == ["matcha"]
    assert store.facts_for("lives_in") == ["Austin"]
    assert not legacy.exists()
    assert legacy.with_name("semantic.json.migrated").exists()
    assert len(db.query("SELECT * FROM memory_vectors")) == 2

    assert store.forget("likes", "matcha") == 1
    reopened = SemanticMemoryStore(path=legacy, db=db)
    assert reopened.facts_for("likes") == []
    assert reopened.facts_for("lives_in") == ["Austin"]


def test_semantic_memory_all_facts_and_delete_by_id(tmp_path, db):
    store = SemanticMemoryStore(path=tmp_path / "sem.json", db=db)
    store.remember("likes", "tea", subject="user")
    store.remember("likes", "quiet", subject="nikki")
    all_rows = store.all_facts()
    assert len(all_rows) == 2
    tea_id = next(r["id"] for r in all_rows if r["value"] == "tea")
    assert store.forget_matching(tea_id) == 1
    assert store.facts_for("likes", subject="user") == []


def test_default_path_uses_shared_db_and_respects_disable_flag(tmp_path, monkeypatch):
    import nikki.ai.semantic_memory as sm

    shared_db = Database(tmp_path / "shared.db")
    monkeypatch.setattr(sm, "SEMANTIC_MEMORY_FILE", tmp_path / "semantic_memory.json")
    db_mod.reset_shared_for_tests(shared_db)
    try:
        store = SemanticMemoryStore()
        assert store._db is shared_db
        store.remember("likes", "hiking")
        assert len(shared_db.query("SELECT * FROM memories")) == 1

        monkeypatch.setenv("NIKKI_MEMORY_SQLITE", "false")
        fallback = SemanticMemoryStore(path=tmp_path / "fallback.json")
        assert fallback._db is None
    finally:
        db_mod.reset_shared_for_tests(None)
        shared_db.close()


# --- EpisodicMemoryStore SQLite + Migration ---


def test_episodic_memory_persists_and_imports_legacy_jsonl_on_first_read(tmp_path, db):
    legacy = tmp_path / "episodic.json"
    rows = [
        {"kind": "game_win", "content": "played chess and won", "importance": 0.4, "created_at": 100.0},
        {"kind": "milestone", "content": "reached a milestone: best_friends", "importance": 0.9, "created_at": 100.0},
    ]
    legacy.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    store = EpisodicMemoryStore(path=legacy, db=db)
    assert db.query("SELECT * FROM episodic_memories") == []

    entries = store.entries_since(10_000, now=500.0)
    assert len(entries) == 2
    assert not legacy.exists()
    assert legacy.with_name("episodic.json.migrated").exists()

    assert store.prune_old(max_age_s=100.0, now=1_000_000.0) == 1
    reopened = EpisodicMemoryStore(path=legacy, db=db)
    assert [e["kind"] for e in reopened.entries_since(10_000_000, now=1_000_000.0)] == ["milestone"]

    reopened.record("conversation", "discussed sqlite migration", now=999_990.0)
    assert reopened.forget_matching("sqlite") == 1
    assert reopened.forget_all() == 1
    assert reopened.entries_since(10_000_000, now=1_000_000.0) == []


# --- MemoryStore (Habits) SQLite + Migration ---


def test_memory_store_habits_persist_and_import_legacy_on_first_read(tmp_path, db):
    events_path = tmp_path / "events.jsonl"
    habits_path = tmp_path / "habits.json"
    legacy_events = [
        {"event": "app_focused", "value": "vs code", "ts": _ts(d, 10)}
        for d in range(4)
    ]
    events_path.write_text("\n".join(json.dumps(e) for e in legacy_events) + "\n", encoding="utf-8")
    habits_path.write_text(
        json.dumps([
            {
                "event": "tap",
                "value": "",
                "hour": 9,
                "occurrences": 3,
                "distinct_days": 3,
                "last_seen": "2026-12-10",
                "days": "any",
            }
        ]),
        encoding="utf-8",
    )

    fired = []
    bus = SimpleNamespace(publish=lambda name, **kw: fired.append((name, kw)))
    store = MemoryStore(bus=bus, path=events_path, habits_path=habits_path, window_days=14, db=db)
    assert db.query("SELECT * FROM habit_events") == []

    imported_habits = store.habits()
    assert len(imported_habits) == 1
    assert imported_habits[0]["event"] == "tap"
    assert not events_path.exists()
    assert not habits_path.exists()
    assert events_path.with_name("events.jsonl.migrated").exists()
    assert habits_path.with_name("habits.json.migrated").exists()

    store.analyze(now=_ts(0, 10))
    assert any(h["event"] == "app_focused" and h["value"] == "vs code" for h in store.habits())
    assert any(name == "habit_detected" and kw["value"] == "vs code" for name, kw in fired)

    reopened = MemoryStore(path=events_path, habits_path=habits_path, window_days=14, db=db)
    assert any(h["value"] == "vs code" for h in reopened.habits())

    reopened.forget_all()
    assert reopened.habits() == []
    assert reopened.events_since(0.0) == []


# --- Recall over SQLite memory_vectors ---


def test_recall_uses_sqlite_vectors_and_falls_back_cleanly(tmp_path, db, monkeypatch):
    calls: list[str] = []

    def fake_embed(text: str) -> np.ndarray:
        calls.append(text)
        t = text.lower()
        if "automobile" in t or "vehicle" in t or "car" in t:
            return np.array([1.0, 0.0], dtype=float)
        return np.array([0.0, 1.0], dtype=float)

    monkeypatch.setattr(embed, "_custom", fake_embed)
    monkeypatch.setattr(embed, "_custom_floor", 0.5)
    monkeypatch.setenv("NIKKI_EMBED_RECALL", "true")

    mem = SemanticMemoryStore(path=tmp_path / "sem.json", db=db)
    mem.remember("likes", "vintage automobile", now=1000.0)
    mem.remember("likes", "pepperoni pizza", now=1000.0)

    calls.clear()
    ep = EpisodicMemoryStore(path=tmp_path / "ep.json", db=db)
    ep.record("conversation", "drove a fast vehicle", now=1000.0)
    state = SimpleNamespace(semantic_memory=mem, episodic_memory=ep, db=db)

    found = recall.recall(state, "car", now=1000.0, limit=5)
    texts = [r.text for r in found]
    assert "likes: vintage automobile" in texts
    assert "drove a fast vehicle" in texts
    assert "likes: pepperoni pizza" not in texts
    # Only the query and unindexed episodic text should be embedded; stored facts came from memory_vectors.
    assert "likes: vintage automobile" not in calls
    assert "likes: pepperoni pizza" not in calls

    direct_vec = recall.search_vectors(db, "car", limit=3, now=1000.0)
    assert [r.text for r in direct_vec] == ["likes: vintage automobile"]

    db_only_state = SimpleNamespace(db=db)
    db_only_found = recall.recall(db_only_state, "car", now=1000.0, limit=5)
    assert any(r.text == "likes: vintage automobile" for r in db_only_found)


# --- WorkflowStore ---


def test_workflow_store_crud_matching_replay_and_runs(db):
    t = [1000.0]
    wf_store = WorkflowStore(db=db, clock=lambda: t[0])
    steps = [
        PlanStep(id="s1", brief="Open GitHub PR list", adapter="browser", status="done", attempts=1),
        PlanStep(id="s2", brief="Check failing test log", adapter="shell", status="done", attempts=1),
    ]
    saved = wf_store.save_workflow(
        name="triage_pr",
        goal_template="Triage failing CI on {repo}",
        steps=steps,
        trigger="triage pr",
        tags=("ci", "github"),
    )
    assert saved["name"] == "triage_pr"
    assert [s.status for s in saved["plan_steps"]] == ["pending", "pending"]
    assert [s.adapter for s in saved["plan_steps"]] == ["browser", "shell"]

    assert wf_store.get_workflow(saved["id"])["name"] == "triage_pr"
    assert wf_store.get_workflow("triage_pr")["id"] == saved["id"]
    assert len(wf_store.list_workflows()) == 1

    match = wf_store.find_matching_workflow("please triage failing ci on nikki")
    assert match is not None and match["name"] == "triage_pr"
    assert wf_store.find_matching_workflow("triage pr") is not None
    assert wf_store.find_matching_workflow("play jazz music on spotify") is None

    replayed = wf_store.replay_steps("triage_pr")
    assert len(replayed) == 2
    assert all(isinstance(s, PlanStep) and s.status == "pending" and s.attempts == 0 for s in replayed)

    t[0] = 1010.0
    run1 = wf_store.record_run("triage_pr", "completed", task_id="task-1", verdict="verified", detail="all green")
    assert run1["status"] == "completed"
    t[0] = 1020.0
    wf_store.record_run(saved["id"], "failed", task_id="task-2", verdict="failed", detail="timeout")

    updated = wf_store.get_workflow("triage_pr")
    assert updated["success_count"] == 1
    assert updated["failure_count"] == 1
    assert updated["last_run_at"] == 1020.0
    runs = wf_store.list_runs("triage_pr")
    assert [r["task_id"] for r in runs] == ["task-2", "task-1"]

    wf_store.save_workflow(
        name="triage_pr",
        goal_template="Triage failing CI on {repo}",
        steps=steps,
        enabled=False,
    )
    assert wf_store.list_workflows(enabled_only=True) == []
    assert wf_store.find_matching_workflow("triage pr") is None

    assert wf_store.delete_workflow("triage_pr") is True
    assert wf_store.delete_workflow("triage_pr") is False
    assert db.query("SELECT * FROM workflow_runs WHERE workflow_id = ?", (saved["id"],)) == []
