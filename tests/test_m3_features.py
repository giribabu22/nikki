"""Comprehensive test suite for M3 -- Days connect:
- Daily summary and coding time
- Evening recap with morning plan and Nikki's own needs
- Morning briefing with yesterday recall and practice_offer thread
- Practice offer acceptance starting interview
- Welcome-back with app and morning plan
- Semantic memory for user name, home city, time-at-home, and projects
- Interview Buddy offline concept scoring and cancel mid-session
- Habit memory weekday targeting (Monday standup)
"""
import random
from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest

from nikki.ai import session_journal, threads
from nikki.ai.memory import MemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import SessionJournal
from nikki.automation import commands
from nikki.companion import daily, interview, meetings


def test_today_summary_coding_minutes_and_structure(tmp_path):
    journal = SessionJournal(tmp_path)
    now = datetime(2026, 10, 30, 18, 0).timestamp()

    # Plan
    journal.record("action", "plan_today: fix auth bug", {"intent": "plan_today", "detail": "fix auth bug"}, now=now - 7200)

    # 25 min in VS Code (coding)
    journal.record("context", "focused VS Code", {"event": "app_focused", "app": "VS Code"}, now=now - 7000)
    # 20 min in PyCharm (coding)
    journal.record("context", "focused PyCharm", {"event": "app_focused", "app": "PyCharm"}, now=now - 5500)
    # 10 min in Chrome (not coding)
    journal.record("context", "focused Google Chrome", {"event": "app_focused", "app": "Google Chrome"}, now=now - 4300)
    # Lock screen ends stretch
    journal.record("segment", "screen locked", {"event": "session_locked", "locked": True}, now=now - 3700)

    # Reminders
    journal.record("reminder", "reminder due: standup", {"what": "standup"}, now=now - 3000)
    journal.record("action", "reminder_done: standup", {"intent": "reminder_done", "detail": "standup"}, now=now - 2900)
    journal.record("action", "snooze_reminder: check logs", {"intent": "snooze_reminder", "detail": "check logs"}, now=now - 2500)

    # Interview
    journal.record("episode", "python interview, scored 80/100", {"event": "interview_ended", "topic": "python", "score": 80}, now=now - 2000)

    s = journal.today_summary(now=now)

    assert s["plan"] == "fix auth bug"
    assert "VS Code" in s["apps"]
    assert "PyCharm" in s["apps"]
    assert "Google Chrome" in s["apps"]
    # 25 min in VS Code + 20 min in PyCharm = 45 min coding time
    assert s["coding_minutes"] == pytest.approx(45.0, abs=1.0)
    assert s["reminders"]["done"] == ["standup"]
    assert s["reminders"]["snoozed"] == ["check logs"]
    assert len(s["interviews"]) == 1
    assert s["interviews"][0]["score"] == 80


def test_evening_recap_expresses_nikkis_own_needs_honestly(tmp_path, monkeypatch):
    from nikki.companion.reminders import ReminderStore

    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")

    needs = SimpleNamespace(snapshot=lambda: {
        "energy": 25.0, "curiosity": 50.0, "confidence": 50.0,
        "stress": 30.0, "playfulness": 50.0, "sleepiness": 85.0, "excitement": 45.0,
    })
    reminders = ReminderStore(tmp_path / "r.json")
    journal = SessionJournal(tmp_path / "j")
    state = SimpleNamespace(reminders=reminders, needs=needs, journal=journal)

    text = daily.evening_recap(state, now=datetime(2026, 10, 30, 22, 0))
    assert "too" in text
    assert "wind down" in text or "sleepy" in text


def test_morning_briefing_opens_practice_offer_thread(tmp_path, monkeypatch):
    monkeypatch.setattr(daily.meetings, "today_agenda", lambda _n: [])
    monkeypatch.setattr(daily, "_weather_line", lambda: None)
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)

    morning = datetime(2026, 10, 30, 8, 30)
    store = interview.InterviewStore(tmp_path / "i.json")
    yesterday_date = (morning - timedelta(days=1)).isoformat()
    store.add_session({
        "id": "test-1",
        "date": yesterday_date,
        "topic": "react",
        "score": 55,
        "weak_areas": ["hooks"],
        "scored_by": "llm",
    })

    threads_store = threads.ThreadStore()
    memory = SemanticMemoryStore(tmp_path / "mem.json")
    memory.remember("name", "Alice")
    state = SimpleNamespace(
        reminders=SimpleNamespace(pending=lambda _n: []),
        interviews=store,
        threads=threads_store,
        semantic_memory=memory,
        journal=SessionJournal(tmp_path / "j"),
    )

    text = daily.morning_briefing(state, now=morning)
    assert "Good morning, Alice!" in text
    assert "hooks" in text

    # Verify practice_offer thread was opened
    active_thread = threads_store.active(morning.timestamp())
    assert active_thread is not None
    assert active_thread.kind == threads.PRACTICE_OFFER
    assert active_thread.context.get("weak_area") == "hooks"


def test_answer_practice_offer_starts_interview(tmp_path, monkeypatch):
    said = []
    interview_started = []

    def fake_run_interview(config, *args, **kwargs):
        interview_started.append(config.topic)
        return {"id": "1", "score": 90}

    monkeypatch.setattr(interview, "run_interview", fake_run_interview)
    monkeypatch.setattr(commands.tts, "say", said.append)
    monkeypatch.setattr(commands.tts, "perform", lambda t, *a, **k: said.append(t))

    state = SimpleNamespace(
        interviews=interview.InterviewStore(tmp_path / "i.json"),
        threads=threads.ThreadStore(),
        bus=None,
    )
    thread = state.threads.open(threads.PRACTICE_OFFER, "Want to practice react today?", {"topic": "react"})

    outcome = commands._answer_practice_offer("yes please", "yes please", thread, state)
    assert outcome == "yes"
    assert interview_started == ["react"]
    assert any("let's practice react" in s.lower() for s in said)


def test_answer_practice_offer_declined(tmp_path, monkeypatch):
    said = []
    interview_started = []

    def fake_run_interview(config, *args, **kwargs):
        interview_started.append(config.topic)

    monkeypatch.setattr(interview, "run_interview", fake_run_interview)
    monkeypatch.setattr(commands.tts, "say", said.append)

    state = SimpleNamespace(
        interviews=interview.InterviewStore(tmp_path / "i.json"),
        threads=threads.ThreadStore(),
        bus=None,
    )
    thread = state.threads.open(threads.PRACTICE_OFFER, "Want to practice react today?", {"topic": "react"})

    outcome = commands._answer_practice_offer("no, not right now", "no, not right now", thread, state)
    assert outcome == "no"
    assert interview_started == []
    assert any("another time" in s for s in said)


def test_commands_uses_remembered_name_city_and_projects(tmp_path, monkeypatch):
    said = []
    performed = []
    monkeypatch.setattr(commands.tts, "say", said.append)
    monkeypatch.setattr(commands.tts, "perform", lambda t, *a, **k: performed.append(t))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)

    memory = SemanticMemoryStore(tmp_path / "mem.json")
    memory.remember("name", "Durga")
    memory.remember("lives_in", "Hyderabad")
    memory.remember("works_with", "Nikki AI")

    state = SimpleNamespace(muted=False, bus=None, semantic_memory=memory)

    # Greeting: model-driven now (the name reaches the model through its
    # memory context), so offline she just has to answer, not use a template.
    commands.handle("hello", None, state)
    assert performed or said
    del said[:]

    # Who am I
    commands.handle("who am i", None, state)
    assert "You're Durga." in said

    # Where do I live
    commands.handle("where do i live", None, state)
    assert "You live in Hyderabad." in said

    # Projects
    commands.handle("what are my projects", None, state)
    assert "Nikki AI" in said[-1]


def test_interview_offline_concept_scoring(tmp_path, monkeypatch):
    monkeypatch.setattr(interview.llm, "available", lambda: False)
    config = interview.InterviewConfig(topic="python", duration_min=5, score_offline=True)
    store = interview.InterviewStore(tmp_path / "i.json")
    said = []

    class ScriptedAnswers:
        def __init__(self):
            self.calls = 0
        def __call__(self):
            self.calls += 1
            if self.calls == 1:
                return "I would use a generator and yield values to save memory instead of a list"
            return "The GIL is a global interpreter lock in CPython that restricts CPU bound threads"

    record = interview.run_interview(config, ScriptedAnswers(), said.append, store, rng=random.Random(42))
    assert record["score"] is not None
    assert record["score"] > 60
    assert record["scored_by"] == "heuristic"
    assert "generator" in record["strengths"] or "gil" in record["strengths"] or len(record["strengths"]) > 0

    # Offline scored sessions feed weakest_topic
    assert store.weakest_topic() == "python"


def test_single_weekday_habit_fires_only_on_target_weekday(tmp_path):
    events = []
    bus = SimpleNamespace(publish=lambda name, **p: events.append(name))
    store = MemoryStore(bus=bus, path=tmp_path / "e.jsonl", habits_path=tmp_path / "h.json", window_days=30)

    # Habit only recorded on Mondays (weekday 0) at 10 AM across 3 weeks
    for w in range(3):
        # 2026-10-12, 2026-10-19, 2026-10-26 are Mondays
        mon_ts = datetime(2026, 10, 26 - w * 7, 10, 0).timestamp()
        store._append("app_focused", "standup_notes", mon_ts)

    store.analyze(now=datetime(2026, 10, 26, 12, 0).timestamp())
    habits = store.habits()
    assert len(habits) == 1
    assert habits[0]["days"] == "Monday"

    # Test firing on Saturday (2026-10-31)
    events.clear()
    sat_ts = datetime(2026, 10, 31, 10, 0).timestamp()
    store._maybe_fire("app_focused", "standup_notes", sat_ts)
    assert len(events) == 0  # does NOT fire on Saturday!

    # Test firing on next Monday (2026-11-02)
    next_mon_ts = datetime(2026, 11, 2, 10, 0).timestamp()
    store._maybe_fire("app_focused", "standup_notes", next_mon_ts)
    assert events == ["habit_detected"]
