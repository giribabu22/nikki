from __future__ import annotations

import json
import queue
import threading
import time
from types import SimpleNamespace

import pytest
import speech_recognition as sr
from fastapi.testclient import TestClient

from nikki.agent.store import AgentStore
from nikki.ai import history
from nikki.ai.conversation import ConversationContext
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.memory import MemoryStore
from nikki.ai.relationship_memory import RelationshipMemory
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import SessionJournal
from nikki.api.app import create_app
from nikki.automation import commands
from nikki.core import audit, config, db_recovery
from nikki.core.db import Database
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
    monkeypatch.setattr(forgetting, "_feedback_file", lambda: tmp_path / "ai_routing_feedback.jsonl")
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
        agent_store=AgentStore(database=db, key=b"k" * 32),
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
    worker.start_loop()
    app, client = _app()
    bubble._wire_bus_to_local_api(worker, SimpleNamespace(app=app))
    reply = client.post("/v1/chat", json={"text": "hello"}, headers=HDR)
    assert reply.status_code == 200 and reply.json() == {"reply": "Hello there. a private line"}
    assert seen == [("hello", True, "typed")] and worker.state.muted is True


def test_def07_speech_from_other_threads_is_not_part_of_the_reply(worker, monkeypatch):
    def handle(text, browser, state, source="voice"):
        other = threading.Thread(target=lambda: tts.say("Time for a break."))
        other.start()
        other.join()
        tts.say("Mine.")

    monkeypatch.setattr(bubble, "handle", handle)
    worker.start_loop()
    assert worker.chat_turn("x", timeout=5) == "Mine."


def test_def07_a_timed_out_chat_never_runs_later(worker, monkeypatch):
    ran = []
    monkeypatch.setattr(bubble, "handle", lambda *a, **k: ran.append(a[0]))
    with pytest.raises(TimeoutError):
        worker.chat_turn("delete the file", timeout=0.1)
    worker.start_loop()
    assert worker.chat_turn("hi", timeout=5) == ""
    assert ran == ["hi"] and not worker._typed_pending()


def test_def07_a_crash_or_a_stopped_worker_is_reported(worker, monkeypatch):
    monkeypatch.setattr(bubble, "handle", lambda *a, **k: 1 / 0)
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
