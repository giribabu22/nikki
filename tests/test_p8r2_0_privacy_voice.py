from __future__ import annotations

import base64
import json
import os
import queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
import speech_recognition as sr
from fastapi.testclient import TestClient

from nikki.agent import approvals, files, task_runner
from nikki.agent.schemas import PlanStep
from nikki.agent.skills import job_search
from nikki.agent.store import AgentStore
from nikki.agent.workflow_store import WorkflowStore
from nikki.ai import history, llm, local_brain, threads
from nikki.ai.conversation import ConversationContext
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.memory import MemoryStore
from nikki.ai.reflection import ConversationReflector
from nikki.ai.relationship_memory import RelationshipMemory
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import SessionJournal
from nikki.api.app import create_app
from nikki.automation import commands
from nikki.core import audit, config, db_recovery, debug_log, updater
from nikki.core.db import Database
from nikki.core.intents import REGISTRY
from nikki.interaction import stt, tts
from nikki.mind import forgetting, learning, recall, work_prefs
from nikki.mind.beliefs import BeliefStore
from nikki.mind.day_plan import PlanStore
from nikki.mind.digests import DigestStore
from nikki.mind.projects import ProjectRegistry
from nikki.mind.suggestions import Suggestion, SuggestionLog
from nikki.mind.tasks import ProposedTasks
from nikki.mind.user_goals import GoalStore
from nikki.ui import bubble

TERM = "quokkaworks"
TEXT_FILES = (".txt", ".json", ".jsonl", ".migrated")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history.txt")
    monkeypatch.setattr(history, "WORD_FREQ_FILE", tmp_path / "words.json")
    monkeypatch.setattr(learning, "ROADMAPS_FILE", tmp_path / "roadmaps.json")
    monkeypatch.setattr(work_prefs, "PREFS_FILE", tmp_path / "work_prefs.json")
    monkeypatch.setattr(forgetting, "_data_dir", lambda: tmp_path)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")
    monkeypatch.setattr(local_brain, "LOG_FILE", tmp_path / "local_brain.log")
    monkeypatch.setattr(debug_log, "DEBUG_LOG_FILE", tmp_path / "debug.log")
    db = Database(tmp_path / "nikki.db")
    log = audit.AuditLog(db, key=b"k" * 32)
    audit.reset_shared_for_tests(log)
    state = SimpleNamespace(
        semantic_memory=SemanticMemoryStore(tmp_path / "f.json", db=db),
        episodic_memory=EpisodicMemoryStore(tmp_path / "e.json", db=db),
        relationship_memory=RelationshipMemory(tmp_path / "r.json"),
        memory=MemoryStore(path=tmp_path / "ev.jsonl", habits_path=tmp_path / "h.json", db=db),
        beliefs=BeliefStore(tmp_path / "b.jsonl"), conversation=ConversationContext(tmp_path / "conv.jsonl"),
        journal=SessionJournal(tmp_path / "journal"), digests=DigestStore(tmp_path / "digests"),
        goals=GoalStore(tmp_path / "goals.json"), plan_store=PlanStore(tmp_path / "plan.json"),
        proposed_tasks=ProposedTasks(tmp_path / "proposed.json"), projects=ProjectRegistry(tmp_path / "projects.json"),
        suggestions=SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json"),
        learning=learning.LearningStore(tmp_path / "learning.json"),
        agent_store=AgentStore(database=db, key=b"k" * 32), workflow_store=WorkflowStore(db), last_user_cue=None,
    )
    yield SimpleNamespace(state=state, db=db, log=log, path=tmp_path)
    audit.reset_shared_for_tests(None)
    db.close()


def _fill(home, word):
    s = home.state
    s.semantic_memory.remember("likes", f"the {word} cafe")
    s.semantic_memory.remember("likes", f"{word} tea", subject="mother")
    s.episodic_memory.record("conversation", f"talked about {word}")
    s.memory._append("app_focused", word, time.time())
    s.conversation.add_user(f"I love {word}")
    s.journal.record("user_said", "x", {"text": f"about {word}"})
    s.goals.set("week", f"finish {word}")
    s.proposed_tasks.add(f"call {word}")
    s.suggestions.record_proposed(Suggestion("meeting_prep", "x", 0.5, evidence=(f"{word} at 5",), key=word))
    s.learning.start(word)
    learning.add_subtopic("python", f"{word} basics")
    (home.path / "projects.json").write_text(json.dumps([word, {"name": word, "root": f"C:/{word}"}]), "utf-8")
    today = time.strftime("%Y-%m-%d")
    (home.path / "plan.json").write_text(json.dumps({"day": today, "task_ids": [], "lines": [f"9-10 {word}"]}), "utf-8")
    (home.path / "ai_routing_feedback.jsonl").write_text(json.dumps({"text": f"open {word}"}) + "\n", "utf-8")
    (home.path / "f.json.migrated").write_text(json.dumps([word]), "utf-8")
    history.record(f"tell me about {word}")
    task = s.agent_store.create_task(f"work on {word}", "work", status="paused")
    home.log.record("intent", "X", args={"text": f"about {word}"}, detail=word, outcome="ok")
    home.log.record("approval", f"Open {word}?", outcome="approved")
    flow = s.workflow_store.save_workflow(f"{word} flow", f"do {word}", [PlanStep("1", f"open {word}", "browser")])
    s.workflow_store.record_run(flow["id"], "completed", detail=f"ran {word}")
    drafts = home.path / "comms_drafts.json"
    rows = json.loads(drafts.read_text("utf-8")) if drafts.exists() else []
    drafts.write_text(json.dumps([*rows, {"subject": f"about {word}", "body": word, "created_at": time.time()}]), "utf-8")
    files._record_undo("edit", path=f"C:/{word}.txt", prior_b64=base64.b64encode(f"old {word}".encode()).decode())
    (home.path / "local_brain.log").write_text(f"full response: {word}", "utf-8")
    (home.path / "debug.log").write_text(f"text={word}", "utf-8")
    return task


def _everything_on_disk(home) -> bytes:
    home.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return b"".join(p.read_bytes() for p in home.path.rglob("*") if p.is_file() and not p.name.endswith("-shm")).lower()


def test_def06_forget_everything_leaves_nothing_in_any_store_or_snapshot(home):
    _fill(home, TERM)
    work_prefs.save(work_prefs.WorkPrefs(work_start=11.0))
    db_recovery.save_last_good(home.db)
    assert TERM.encode() in _everything_on_disk(home)
    result = {}
    forgetting.forget_all(home.state, result)
    assert TERM.encode() not in _everything_on_disk(home)
    assert home.state.semantic_memory.all_facts() == [] and home.state.agent_store.list_tasks() == []
    assert not (home.path / "work_prefs.json").exists()
    assert home.log.verify() == (True, None)
    assert result["old_backups"] == 0 and len(db_recovery._good_snapshots(home.db.path)) == 1
    assert int(home.db.conn.execute("PRAGMA secure_delete").fetchone()[0]) == 0


def test_val5_a_yes_over_the_api_cannot_wipe_her_memory(home, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    home.state.threads = threads.ThreadStore()
    _fill(home, TERM)
    with approvals.answers_from("api"):
        REGISTRY.dispatch(home.state, "forget everything", source="typed")
        for text in ("yes", "go ahead"):
            assert commands._resolve_open_thread(text, home.state) is True
            assert said[-1] == approvals.NEEDS_LOCAL
    assert len(home.state.semantic_memory.all_facts()) == 2 and TERM.encode() in _everything_on_disk(home)
    assert commands._resolve_open_thread("yes", home.state) is True
    assert said[-1].startswith("Done") and TERM.encode() not in _everything_on_disk(home)


@pytest.mark.parametrize("action", ["ask", "run"])
def test_val5_a_yes_to_one_step_does_not_cover_a_risky_later_step(home, monkeypatch, action):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    store = home.state.threads = threads.ThreadStore()
    _fill(home, TERM)
    first, later = "remember that i like chess", "forget everything"
    with approvals.answers_from("api"):
        store.open(threads.CONFIRM, "Should I remember that?", context={
            "pending_intent": "REMEMBER_FACT", "text": first, "source": "typed", "match_info": REGISTRY.match(first)[1],
            "remaining_steps": [{"action": action, "intent": "FORGET_ALL_MEMORY", "command": later, "tool": "", "args": {}}]})
        assert commands._resolve_open_thread("yes", home.state) is True
        assert any("chess" in str(f) for f in home.state.semantic_memory.all_facts())
        assert store.active().context["pending_intent"] == "FORGET_ALL_MEMORY"
        assert commands._resolve_open_thread("yes", home.state) is True
    assert said[-1] == approvals.NEEDS_LOCAL and TERM.encode() in _everything_on_disk(home)
    assert store.active().context["pending_intent"] == "FORGET_ALL_MEMORY"


def test_def06_forgetting_a_topic_clears_every_store_and_keeps_the_rest(home):
    _fill(home, "keepsake")
    kept = json.loads((home.path / "projects.json").read_text("utf-8"))
    _fill(home, TERM)
    (home.path / "projects.json").write_text(json.dumps([*kept, TERM]), "utf-8")
    db_recovery.save_last_good(home.db)
    counts, residue = recall.forget_everywhere(home.state, TERM)
    assert counts["facts"] == 2 and counts["memories"] == 1
    for name in ("habits", "learning", "goals", "projects", "suggestions", "plan", "proposed_tasks", "roadmaps",
                 "work", "routing_feedback", "old_copies", "audit", "journal", "transcript", "conversation"):
        assert residue[name] >= 1, name
    assert TERM.encode() not in _everything_on_disk(home)
    s = home.state
    assert [f["value"] for f in s.semantic_memory.all_facts()] == ["the keepsake cafe", "keepsake tea"]
    assert [g.text for g in s.goals.active()] == ["finish keepsake"]
    assert [t["user_request"] for t in s.agent_store.list_tasks()] == ["work on keepsake"]
    assert s.proposed_tasks.list() == ["call keepsake"] and s.projects.get("keepsake") is not None
    assert [v for _e, v, _t in s.memory.events_since(0)] == ["keepsake"]
    assert home.log.verify() == (True, None)


def test_def06_forget_today_keeps_earlier_days(home):
    s = home.state
    old = time.time() - 3 * 86400
    s.memory._append("app_focused", "older", old)
    s.goals.set("week", "older goal", now=old)
    s.learning.start("sql", now=old)
    _fill(home, TERM)
    s.agent_store._clock = lambda: old
    s.agent_store.create_task("older work", "work", status="paused")
    forgetting.forget_today(s)
    assert s.semantic_memory.all_facts() == []
    assert [v for _e, v, _t in s.memory.events_since(0)] == ["older"]
    assert [g.text for g in s.goals.active()] == ["older goal"] and [t.name for t in s.learning.topics()] == ["sql"]
    assert [t["user_request"] for t in s.agent_store.list_tasks()] == ["older work"]
    assert s.plan_store.lines(__import__("datetime").date.today()) == []


def test_def06_a_running_task_is_not_deleted_under_itself(home):
    store = home.state.agent_store
    live = store.create_task("work", "browser", status="running")
    store.create_task("done", "browser", status="completed")
    assert store.forget_tasks() == 1 and store.get_task(live) is not None


def test_val3_forget_everything_also_clears_drafts_workflows_logs_and_old_copies(home):
    _fill(home, TERM)
    s = home.state
    draft = job_search.save_drafts([job_search.Job(TERM, note=TERM)], job_search.Request("dev", "", "", None, "dev"),
                                   home.path / "job_applications")
    mine = home.path / "job_applications" / "my notes.md"
    mine.write_text("mine", "utf-8")
    old = time.time() - 3600
    for name in ("nikki.db.corrupt.1", "conversation.jsonl.corrupt.1", "nikki.db.pre_rollback.1", "habits.json.migrated",
                 "local_brain.log.1", "debug.log.1", "journal/2026-01-01.jsonl.corrupt.1", "goals.json.x1.tmp",
                 "user_goals.json.x1.tmp"):
        (home.path / name).parent.mkdir(exist_ok=True)
        (home.path / name).write_text(TERM, "utf-8")
        os.utime(home.path / name, (old, old))
    (home.path / "user_goals.json.x2.tmp").write_text("being written now", "utf-8")
    for name in ("notes.json.corrupt.1", "goals.json.x1.tmp"):
        (home.path / name).write_text("kept", "utf-8")
    result = {}
    forgetting.forget_all(s, result)
    assert TERM.encode() not in _everything_on_disk(home)
    assert s.workflow_store.list_workflows() == [] and files.undo_history() == []
    assert not draft.exists() and mine.read_text("utf-8") == "mine"
    for name in ("comms_drafts.json", "file_undo.json", "local_brain.log.1", "debug.log.1", "user_goals.json.x1.tmp"):
        assert not (home.path / name).exists(), name
    assert (home.path / "notes.json.corrupt.1").exists() and (home.path / "user_goals.json.x2.tmp").exists()
    assert result == {"failed": [], "old_backups": 0}


def test_val3_drafts_workflows_and_history_about_other_things_survive_a_topic(home):
    _fill(home, "keepsake")
    _fill(home, TERM)
    s = home.state
    folder = home.path / "job_applications"
    job_search.save_drafts([job_search.Job(TERM, note="x")], job_search.Request("dev", "", "", None, "dev"), folder)
    _counts, residue = forgetting.forget_topic(s, TERM)
    assert residue["workflows"] == residue["email_drafts"] == residue["file_history"] == 1
    assert [w["name"] for w in s.workflow_store.list_workflows()] == ["keepsake flow"]
    assert [d["body"] for d in json.loads((home.path / "comms_drafts.json").read_text("utf-8"))] == ["keepsake"]
    assert [e["path"] for e in files.undo_history()] == ["C:/keepsake.txt"]
    assert "job application drafts" in forgetting.kept_mentions(TERM) and len(list(folder.iterdir())) == 1


def test_val3_forgetting_today_covers_drafts_logs_and_the_action_log_only_for_today(home):
    s, old = home.state, time.time() - 3 * 86400
    _fill(home, TERM)
    home.db.execute("UPDATE audit_log SET ts = ? WHERE kind = 'approval'", (old,))
    drafts = home.path / "comms_drafts.json"
    drafts.write_text(json.dumps([*json.loads(drafts.read_text("utf-8")), {"body": "older", "created_at": old}]), "utf-8")
    (home.path / "ai_routing_feedback.jsonl").write_text(
        json.dumps({"at": time.time(), "text": TERM}) + "\n" + json.dumps({"at": old, "text": "older"}) + "\n", "utf-8")
    result = {}
    forgetting.forget_today(s, result)
    assert [d["body"] for d in json.loads(drafts.read_text("utf-8"))] == ["older"]
    assert s.workflow_store.list_workflows() == [] and files.undo_history() == []
    assert "older" in (home.path / "ai_routing_feedback.jsonl").read_text("utf-8")
    assert TERM not in (home.path / "ai_routing_feedback.jsonl").read_text("utf-8")
    kept = [r["name"] for r in home.log.recent(50) if TERM in json.dumps(r, default=str)]
    assert kept == [f"Open {TERM}?"]
    assert result["undated"] == ["projects", "suggested tasks"]


def test_val3_a_pre_update_backup_is_replaced_by_a_clean_one(home, monkeypatch):
    _fill(home, TERM)
    monkeypatch.setattr(updater, "_app_version", lambda: "1.0", raising=False)
    (home.path / "notes.json").write_text('["buy milk"]', "utf-8")
    first = updater.backup_user_data(home.path, home.path / "backups")
    updater._update_state({"previous_backup": str(first)}, home.path)
    result = {}
    forgetting.forget_all(home.state, result)
    fresh = [p for p in (home.path / "backups").glob("pre-update-*")]
    assert len(fresh) == 1 and fresh[0] != first and not first.exists() and result["old_backups"] == 0
    assert TERM.encode() not in _everything_on_disk(home)
    assert (fresh[0] / "notes.json").read_text("utf-8") == '["buy milk"]'
    assert updater.load_state(home.path)["previous_backup"] == str(fresh[0])


@pytest.mark.parametrize("why", ["update waiting to be confirmed", "disk full"])
def test_val3_an_old_backup_that_must_stay_is_reported(home, monkeypatch, why):
    _fill(home, TERM)
    first = updater.backup_user_data(home.path, home.path / "backups")
    if why == "disk full":
        monkeypatch.setattr(updater, "backup_user_data", lambda *a, **k: (_ for _ in ()).throw(OSError(why)))
    else:
        updater._pending_path(home.path).write_text("{}", "utf-8")
    result = {}
    forgetting.forget_all(home.state, result)
    assert first.exists() and result["old_backups"] == 1


def test_val3_one_store_failing_is_named_and_the_rest_is_still_cleared(home, monkeypatch):
    _fill(home, TERM)
    monkeypatch.setattr(home.state.goals, "forget_all", lambda: (_ for _ in ()).throw(PermissionError("open elsewhere")))
    monkeypatch.setattr(home.log, "redact_all_text", lambda since=None: (_ for _ in ()).throw(ValueError("odd row")))
    result = {}
    forgetting.forget_all(home.state, result)
    assert result["failed"] == ["goals", "action log"]
    assert home.state.semantic_memory.all_facts() == [] and home.state.workflow_store.list_workflows() == []


@pytest.mark.parametrize("status", ["running", "paused", "waiting_approval"])
def test_val3_the_task_in_progress_is_kept_and_reported(home, monkeypatch, status):
    store = home.state.agent_store
    live = store.create_task(f"look up {TERM}", "browser", status=status)
    store.create_task("done", "browser", status="completed")
    leftover = store.create_task("paused last week", "browser", status="paused")
    monkeypatch.setattr(task_runner, "_shared", SimpleNamespace(active=True, task_id=live, goal=f"look up {TERM}"))
    result = {}
    forgetting.forget_all(home.state, result)
    assert [t["id"] for t in store.list_tasks()] == [live] and store.get_task(leftover) is None
    assert result["kept_task"] is True and result["failed"] == []
    store.add_event(live, "browser", "browser_open", {}, "navigate")
    result = {}
    forgetting.forget_topic(home.state, "something else", result)
    assert "kept_task" not in result


def test_val3_what_she_was_learning_during_a_forget_is_thrown_away(home, monkeypatch):
    s = home.state
    s.conversation.add_user(f"I love {TERM}")

    def slow_model(*_a, **_k):
        forgetting.forget_all(s)
        return f"FACT likes: {TERM}\nTOPIC: {TERM}"

    monkeypatch.setattr(llm, "chat", slow_model)
    monkeypatch.setattr("nikki.ai.reflection.parse_reflection", lambda _t: ([("likes", TERM)], TERM))
    assert ConversationReflector(s).reflect() == ([], "")
    assert s.semantic_memory.all_facts() == [] and TERM.encode() not in _everything_on_disk(home)


def test_val3_reflection_still_saves_when_nothing_was_forgotten(home, monkeypatch):
    s = home.state
    s.conversation.add_user("I love tea")
    monkeypatch.setattr(llm, "chat", lambda *_a, **_k: "x")
    monkeypatch.setattr("nikki.ai.reflection.parse_reflection", lambda _t: ([("likes", "tea")], "tea"))
    assert ConversationReflector(s).reflect() == ([("likes", "tea")], "tea")
    assert [f["value"] for f in s.semantic_memory.all_facts()] == ["tea"]


def test_val3_habits_and_summaries_being_worked_out_during_a_forget_are_dropped(home, monkeypatch):
    from nikki.mind import digests as digest_mod

    s, day = home.state, time.time() - 86400
    for offset in range(12):
        s.memory._append("app_focused", TERM, day - offset * 86400)
    s.memory.analyze()
    assert [h["value"] for h in s.memory._habits] == [TERM]
    read = s.memory.events_since

    def read_then_forget(*a, **k):
        rows = read(*a, **k)
        forgetting.forget_all(s)
        return rows

    monkeypatch.setattr(s.memory, "events_since", read_then_forget)
    s.memory.analyze()
    assert s.memory._habits == [] and home.db.query("SELECT * FROM habits") == []

    def build_then_forget(_journal, when, _now, include_activity=False):
        forgetting.forget_all(s)
        return {"day": when.isoformat(), "text": TERM}

    monkeypatch.setattr(digest_mod, "build_digest", build_then_forget)
    s.digests.refresh(s.journal)
    assert s.digests.days() == []


def test_val3_forgetting_never_deadlocks_with_the_background_writers(home, monkeypatch):
    s = home.state
    monkeypatch.setattr(llm, "chat", lambda *_a, **_k: "x")
    monkeypatch.setattr("nikki.ai.reflection.parse_reflection", lambda _t: ([("likes", TERM)], TERM))
    reflector, until, errors = ConversationReflector(s), time.monotonic() + 1.5, []

    def loop(step):
        try:
            while time.monotonic() < until:
                step()
        except Exception as exc:
            errors.append(repr(exc))

    def learn():
        s.conversation.add_user(f"I love {TERM}")
        reflector.reflect()

    steps = (learn, s.memory.analyze, lambda: s.digests.refresh(s.journal), lambda: forgetting.forget_all(s))
    threads = [threading.Thread(target=loop, args=(step,), daemon=True) for step in steps]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert not any(thread.is_alive() for thread in threads) and errors == []


def test_val3_clearing_the_brain_log_while_its_server_is_writing(tmp_path, monkeypatch):
    log = tmp_path / "local_brain.log"
    monkeypatch.setattr(local_brain, "LOG_FILE", log)
    handle = open(log, "a", encoding="utf-8", buffering=1)
    monkeypatch.setattr(local_brain, "_log_handle", handle)
    child = subprocess.Popen(
        [sys.executable, "-c", f"import sys; print('{TERM}', flush=True); sys.stdin.readline(); print('after', flush=True)"],
        stdin=subprocess.PIPE, stdout=handle, text=True)
    deadline = time.monotonic() + 20
    while TERM not in log.read_text("utf-8") and time.monotonic() < deadline:
        time.sleep(0.05)
    assert TERM in log.read_text("utf-8")
    local_brain.clear_log()
    assert log.read_bytes() == b""
    child.communicate("go\n", timeout=20)
    handle.close()
    assert log.read_text("utf-8").split() == ["after"]


@pytest.mark.parametrize("text,intent", [
    ("forget everything", "FORGET_ALL_MEMORY"), ("nikki, please forget everything now", "FORGET_ALL_MEMORY"),
    ("forget everything about me", "FORGET_ALL_MEMORY"), ("forget everything about my job", "FORGET_ABOUT"),
    ("forget everything except my name", None), ("i always forget everything", None),
    ("did you forget everything", None), ("should i forget everything", None),
])
def test_val3_only_a_plain_request_offers_to_forget_everything(text, intent):
    found = commands.REGISTRY.match(text)
    assert (found[0].name if found else None) == intent


def test_def06_a_blank_topic_deletes_nothing(home):
    _fill(home, TERM)
    recall.forget_everywhere(home.state, "  ")
    assert len(home.state.semantic_memory.all_facts()) == 2 and len(home.state.goals.active()) == 1
    assert home.state.agent_store.forget_tasks("  ") == 0


def test_def06_a_failed_new_snapshot_keeps_the_old_one_and_says_so(home, monkeypatch):
    _fill(home, TERM)
    kept = db_recovery.save_last_good(home.db)
    monkeypatch.setattr(home.db, "backup_to", lambda dest: (_ for _ in ()).throw(OSError("disk full")))
    result = {}
    forgetting.forget_all(home.state, result)
    assert kept.exists() and result["old_backups"] == 1


def test_def06_the_profile_and_notes_are_kept_and_named(home, monkeypatch):
    from nikki.core import profile

    path = home.path / "profile.json"
    path.write_text(json.dumps({"skills": [TERM]}), "utf-8")
    monkeypatch.setattr(profile, "PROFILE_FILE", path)
    monkeypatch.setattr(config, "NOTES_FILE", home.path / "missing.json")
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    from nikki.ai.threads import ThreadStore

    state = home.state
    state.muted, state.bus, state.notes, state.threads = False, None, None, ThreadStore()
    commands.handle(f"forget everything about {TERM}", None, state)
    commands.handle("yes", None, state)
    assert path.exists() and "Your profile still mention" in said[-1] and TERM not in said[-1]


def test_def06_journal_data_is_redacted_before_it_is_written(tmp_path):
    journal = SessionJournal(tmp_path)
    entry = journal.record("action", "x", {"text": "my password is hunter2swordfish", "count": 3,
                                           "nested": [{"note": "card 4111 1111 1111 1111"}], "api_key": "abcdefgh1234"})
    blob = "".join(p.read_text("utf-8") for p in tmp_path.glob("*.jsonl")) + repr(entry.data)
    for secret in ("hunter2swordfish", "4111 1111", "abcdefgh1234"):
        assert secret not in blob
    assert entry.data["count"] == 3


HDR = {"Authorization": "Bearer t"}


def _app(**kwargs):
    app = create_app(token="t", store_getter=lambda: None, runner_getter=lambda: None, broker_getter=lambda: None, **kwargs)
    return app, TestClient(app)


def test_def07_without_the_worker_chat_is_unavailable_and_never_calls_the_model(monkeypatch):
    from nikki.ai import llm

    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("raw model call"))
    _a, client = _app()
    assert client.post("/v1/chat", json={"text": "hi"}, headers=HDR).status_code == 503
    assert client.post("/v1/chat", json={"text": "hi"}).status_code == 401
    assert client.post("/v1/chat", json={"text": "  "}, headers=HDR).status_code == 400


@pytest.mark.parametrize("error,status", [(TimeoutError(), 504), (ConnectionError(), 503)])
def test_def07_worker_errors_become_clear_statuses(error, status):
    def fail(_text):
        raise error

    _a, client = _app(chat_handler=fail)
    assert client.post("/v1/chat", json={"text": "hi"}, headers=HDR).status_code == status


@pytest.fixture
def worker(monkeypatch):
    w = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    w._jobs = queue.Queue()
    w._typed_waiting = 0
    w._accepting_chat = threading.Event()
    w._accepting_chat.set()
    w._wake_idle = threading.Event()
    w._wake_idle.set()
    w._listening = w._in_conversation = False
    w._last_exchange_at = 0.0
    w.bus = SimpleNamespace(publish=lambda *a, **k: None, subscribe=lambda *a, **k: None)
    w.state = SimpleNamespace(
        muted=True, bus=None, affection=SimpleNamespace(record=lambda _k: None),
        relationship_memory=SimpleNamespace(note_conversation=lambda: None),
    )
    w.orchestrator = SimpleNamespace(
        trace=SimpleNamespace(begin=lambda _k: None, end=lambda: None, failed=lambda _e: None), say=lambda _t: None)
    w._needs_reauth = lambda: False
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    monkeypatch.setattr(tts, "silent", lambda: True)
    monkeypatch.setattr(stt, "cancel_listen", lambda: None)
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                kind, *rest = w._jobs.get(timeout=0.05)
            except queue.Empty:
                continue
            w._run_job(None, kind, rest)

    thread = threading.Thread(target=loop, daemon=True)
    w.start_loop = thread.start
    yield w
    stop.set()
    if thread.is_alive():
        thread.join(2)


def test_def07_a_chat_runs_through_the_normal_command_pipeline(worker, monkeypatch):
    seen = []

    def handle(text, browser, state, source="voice"):
        seen.append((text, state is worker.state, source))
        tts.say("Hello there.")
        tts.say("secret field", record_as="a private line")
        tts.say("Hmm", record_as="")

    monkeypatch.setattr(bubble, "handle", handle)
    worker.state.muted = False
    worker.start_loop()
    app, client = _app()
    bubble._wire_bus_to_local_api(worker, SimpleNamespace(app=app))
    reply = client.post("/v1/chat", json={"text": "hello"}, headers=HDR)
    assert reply.status_code == 200 and reply.json() == {"reply": "Hello there. a private line", "muted": False}
    assert seen == [("hello", True, "typed")] and worker.state.muted is False


def test_val1_a_chat_while_muted_says_so_every_time_and_does_nothing_else(worker, monkeypatch):
    ran, spoken = [], []
    monkeypatch.setattr(bubble, "handle", lambda *a, **k: ran.append(a[0]))
    monkeypatch.setattr(tts, "say", lambda *a, **k: spoken.append(a[0]))
    due_before = commands._last_muted_reminder
    worker.start_loop()
    app, client = _app()
    bubble._wire_bus_to_local_api(worker, SimpleNamespace(app=app))
    for _ in range(2):
        reply = client.post("/v1/chat", json={"text": "open notepad"}, headers=HDR)
        assert reply.json() == {"reply": commands._MUTED_REMINDER, "muted": True}
    assert ran == [] and spoken == [] and worker.state.muted is True
    assert commands._last_muted_reminder == due_before


@pytest.mark.parametrize("text", ["unmute", "Hey Nikki", "nikki what time is it"])
def test_val1_her_name_or_unmute_in_a_chat_still_wakes_her(worker, monkeypatch, text):
    def handle(_text, _browser, state, source="voice"):
        state.muted = False
        tts.say("I'm back.")

    monkeypatch.setattr(bubble, "handle", handle)
    worker.start_loop()
    assert worker.chat_turn(text, timeout=5) == {"reply": "I'm back.", "muted": False}


def test_val1_asking_her_to_be_quiet_reports_the_new_state(worker, monkeypatch):
    def handle(_text, _browser, state, source="voice"):
        state.muted = True
        tts.say("Okay, I'll be quiet.")

    monkeypatch.setattr(bubble, "handle", handle)
    worker.state.muted = False
    worker.start_loop()
    assert worker.chat_turn("be quiet", timeout=5) == {"reply": "Okay, I'll be quiet.", "muted": True}


def test_val1_a_line_said_twice_in_a_row_is_reported_once(worker, monkeypatch):
    def handle(_text, _browser, state, source="voice"):
        for line in ("I need your OK first.", "I need your OK first.", "Ready.", "I need your OK first."):
            tts.say(line)

    monkeypatch.setattr(bubble, "handle", handle)
    worker.state.muted = False
    worker.start_loop()
    assert worker.chat_turn("undo that", timeout=5)["reply"] == "I need your OK first. Ready. I need your OK first."


def test_val5_only_chats_from_the_api_are_marked_as_api_answers(worker, monkeypatch):
    seen = []
    monkeypatch.setattr(bubble, "handle", lambda text, *a, **k: seen.append((text, approvals.answer_channel())))
    worker.state.muted = False
    worker.start_loop()
    worker.chat_turn("yes", timeout=5)
    worker._jobs.put(("command", "yes at the pc", "typed"))
    worker.chat_turn("yes again", timeout=5)
    assert seen == [("yes", "api"), ("yes at the pc", "voice"), ("yes again", "api")]


def test_def07_speech_from_other_threads_is_not_part_of_the_reply(worker, monkeypatch):
    def handle(text, browser, state, source="voice"):
        other = threading.Thread(target=lambda: tts.say("Time for a break."))
        other.start()
        other.join()
        tts.say("Mine.")

    monkeypatch.setattr(bubble, "handle", handle)
    worker.state.muted = False
    worker.start_loop()
    assert worker.chat_turn("x", timeout=5)["reply"] == "Mine."


def test_def07_a_timed_out_chat_never_runs_later(worker, monkeypatch):
    ran = []
    monkeypatch.setattr(bubble, "handle", lambda *a, **k: ran.append(a[0]))
    worker.state.muted = False
    with pytest.raises(TimeoutError):
        worker.chat_turn("delete the file", timeout=0.1)
    worker.start_loop()
    assert worker.chat_turn("hi", timeout=5) == {"reply": "", "muted": False}
    assert ran == ["hi"] and not worker._typed_pending()


def test_def07_a_crash_or_a_stopped_worker_is_reported(worker, monkeypatch):
    monkeypatch.setattr(bubble, "handle", lambda *a, **k: 1 / 0)
    worker.state.muted = False
    worker.start_loop()
    with pytest.raises(ConnectionError):
        worker.chat_turn("x", timeout=5)
    worker._accepting_chat.clear()
    with pytest.raises(ConnectionError):
        worker.chat_turn("x", timeout=5)


class _Mic:
    stream = None

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


@pytest.fixture
def hear(monkeypatch):
    monkeypatch.setenv("NIKKI_WAKE_WORD", "true")
    monkeypatch.setattr(stt, "_microphone", lambda: _Mic())
    monkeypatch.setattr(stt._recognizer, "listen", lambda *a, **k: sr.AudioData(b"\x01\x00" * 100, 16000, 2))
    cancelled = []
    monkeypatch.setattr(stt, "_cancel_active_chains", lambda: cancelled.append(1))
    stt.clear_stop_interrupt()

    def go(text, active, wake=True):
        monkeypatch.setattr(stt, "_transcribe", lambda _a: text)
        monkeypatch.setattr(stt, "something_to_stop", lambda: active)
        cancelled.clear()
        return stt.listen(require_wake_word=wake), len(cancelled), stt.consume_stop_interrupt()

    yield go
    stt.clear_stop_interrupt()


def test_def08_an_ambient_stop_with_nothing_running_is_ignored(hear):
    assert hear("stop", active=False) == (None, 0, None) and stt.last_status == "wake_word_missed"


@pytest.mark.parametrize("text,active,wake", [("stop", True, True), ("hey nikki stop", False, True), ("stop", False, False)])
def test_def08_a_real_stop_still_works(hear, text, active, wake):
    assert hear(text, active, wake) == (text, 1, text)


def test_def08_ordinary_room_talk_is_still_dropped(hear):
    assert hear("open notepad", active=True) == (None, 0, None)
    assert hear("hey nikki open notepad", active=False)[0] == "hey nikki open notepad"


def test_def08_something_to_stop_follows_tasks_and_speech(monkeypatch):
    from nikki.agent import everyday, task_runner

    monkeypatch.setattr(everyday, "status_line", lambda: None)
    monkeypatch.setattr(task_runner, "peek", lambda: None)
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    assert stt.something_to_stop() is False
    monkeypatch.setattr(tts, "is_speaking", lambda: True)
    assert stt.something_to_stop() is True
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(task_runner, "peek", lambda: SimpleNamespace(active=True))
    assert stt.something_to_stop() is True


def _bubble(worker, monkeypatch, active=None):
    from nikki.agent import control

    monkeypatch.setenv("NIKKI_WAKE_WORD", "true")
    monkeypatch.setenv("NIKKI_STREAM_CLAUSES", "true")
    monkeypatch.setattr(control, "active_runner", lambda: active, raising=False)
    worker.state.muted = False
    b = SimpleNamespace(worker=worker, _task_stream_active=False, _live_controls_started=True)
    for name in ("_should_stream_clauses", "sync_clause_listener", "_on_streaming_interrupt"):
        setattr(b, name, getattr(bubble.Bubble, name).__get__(b))
    return b


def test_def08_only_one_listener_owns_the_idle_microphone(worker, monkeypatch):
    b = _bubble(worker, monkeypatch)
    listener = SimpleNamespace(running=False)
    listener.start = lambda: setattr(listener, "running", True) or True
    listener.stop = lambda: setattr(listener, "running", False)
    b._clause_listener = listener
    released = []
    worker.wake_monitor = SimpleNamespace(interrupt=lambda: released.append(1))
    worker.clause_stream_running = lambda: listener.running
    b.sync_clause_listener()
    assert listener.running is False and worker._can_listen_for_wake_word() is True
    b._task_stream_active = True
    b.sync_clause_listener()
    assert listener.running is True and released == [1] and worker._can_listen_for_wake_word() is False
    b._task_stream_active = False
    b.sync_clause_listener()
    assert listener.running is False and worker._can_listen_for_wake_word() is True


def test_def08_the_wake_monitor_keeps_the_mic_when_streaming_cannot_start(worker, monkeypatch):
    b = _bubble(worker, monkeypatch, active=object())
    b._clause_listener = SimpleNamespace(running=False, start=lambda: False, stop=lambda: None)
    worker.clause_stream_running = lambda: b._clause_listener.running
    b.sync_clause_listener()
    assert worker._can_listen_for_wake_word() is True


def test_def08_streamed_stop_needs_the_wake_word_or_something_running(worker, monkeypatch):
    b = _bubble(worker, monkeypatch)
    stopped = []
    monkeypatch.setattr(bubble, "_stop_everything_compat", lambda *a: stopped.append(1))
    monkeypatch.setattr(stt, "something_to_stop", lambda: False)
    b._on_streaming_interrupt("stop")
    assert stopped == []
    b._on_streaming_interrupt("hey nikki stop")
    monkeypatch.setattr(stt, "something_to_stop", lambda: True)
    b._on_streaming_interrupt("stop")
    assert stopped == [1, 1]


def test_def08_a_wake_stop_does_not_leave_nikki_deaf(worker):
    worker._on_wake_phrase("hey nikki stop")
    assert worker._can_listen_for_wake_word() is True and worker._jobs.empty()
    worker._on_wake_phrase("hey nikki open notepad")
    assert worker._can_listen_for_wake_word() is False
