"""M3 (docs/NIKKI_MASTER_PLAN.md) -- days connect: the journal's day summary,
the recap and briefing built from it, journal-based welcome-back, the
remembered name, Interview Buddy's stop phrase / per-answer saves /
recency-weighted weak topic, and weekday-aware habits."""
import random
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai import session_journal
from nikki.ai.agenda import Agenda, Availability
from nikki.ai.memory import MemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import SessionJournal
from nikki.automation import commands
from nikki.companion import daily, interview
from nikki.ui import ui_agenda

NOW = datetime(2026, 10, 30, 21, 0)
T = NOW.timestamp()


def _at(hour, minute=0, days_ago=0):
    return (NOW.replace(hour=hour, minute=minute) - timedelta(days=days_ago)).timestamp()


def _seed(journal, days_ago=0):
    r = lambda kind, summary, data, h, m=0: journal.record(kind, summary, data, now=_at(h, m, days_ago))  # noqa: E731
    r("action", "plan_today: the auth bug", {"intent": "plan_today", "detail": "the auth bug"}, 9, 5)
    r("context", "focused VS Code", {"app": "VS Code"}, 9, 10)
    r("context", "focused Chrome", {"app": "Chrome"}, 10, 0)  # VS Code: 50 min, capped at 30
    r("segment", "screen locked", {"locked": True}, 10, 20)  # Chrome: 20 min
    r("event", "meeting started: Standup", {"event": "meeting_started"}, 11)
    r("episode", "dsa interview, scored 62/100", {"event": "interview_ended", "topic": "dsa", "score": 62}, 15)
    r("episode", "won trivia", {"event": "game_win", "game": "trivia"}, 16)
    r("reminder", "reminder due: stretch", {"what": "stretch"}, 17)
    r("action", "reminder_done: stretch", {"intent": "reminder_done", "detail": "stretch"}, 17, 1)
    r("action", "snooze_reminder: call mom", {"intent": "snooze_reminder", "detail": "call mom"}, 18)
    r("action", "took_break", {"intent": "took_break"}, 19)
    r("user_said", "hi", {}, 19, 5)


# -- day summary -------------------------------------------------------------------


def test_summarize_day(tmp_path):
    journal = SessionJournal(tmp_path, now=T)
    _seed(journal)
    s = session_journal.day_summary(journal, NOW.date(), now=T)
    assert s["plan"] == "the auth bug"
    assert s["app_minutes"] == {"VS Code": 30.0, "Chrome": 20.0}
    assert s["meetings"] == ["Standup"]
    assert s["interviews"] == [{"topic": "dsa", "score": 62}]
    assert (s["games_played"], s["games_won"]) == (1, 1)
    assert s["reminders_due"] == ["stretch"]
    assert s["reminders_done"] == ["stretch"]
    assert s["reminders_snoozed"] == ["call mom"]
    assert (s["breaks"], s["exchanges"]) == (1, 1)


def test_yesterday_is_read_from_its_file(tmp_path):
    _seed(SessionJournal(tmp_path, now=T), days_ago=1)
    fresh = SessionJournal(tmp_path, now=T + 2 * 86400)  # yesterday's file no longer in memory
    s = session_journal.day_summary(fresh, (NOW - timedelta(days=1)).date(), now=T)
    assert s["plan"] == "the auth bug"


@pytest.mark.parametrize("minutes, text", [(7, "about 5 minutes"), (40, "about 40 minutes"), (95, "about 1.5 hours"), (60, "about 1 hour")])
def test_describe_minutes(minutes, text):
    assert session_journal.describe_minutes(minutes) == text


# -- recap & briefing -----------------------------------------------------------------


def _state(tmp_path, **extra):
    from nikki.companion.reminders import ReminderStore

    needs = SimpleNamespace(snapshot=lambda: {"stress": 95.0, "energy": 10.0})
    reminders = ReminderStore(tmp_path / "r.json", fired_path=tmp_path / "rf.json") if "fired_path" in ReminderStore.__init__.__code__.co_varnames else ReminderStore(tmp_path / "r.json")
    return SimpleNamespace(reminders=reminders, needs=needs, journal=SessionJournal(tmp_path / "j", now=T), **extra)


def test_evening_recap_connects_to_the_morning(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "describe_needs", lambda _n: "I'm winding down too.")
    monkeypatch.setattr(daily.meetings, "joined_today", lambda _d: [])
    state = _state(tmp_path)
    _seed(state.journal)
    text = daily.evening_recap(state, now=NOW)
    assert "This morning you said you'd start with the auth bug. You spent the most time in VS Code, about 30 minutes." in text
    assert "You practiced a dsa interview and scored 62 out of 100." in text
    assert "You finished 1 reminder and snoozed 1." in text


def test_morning_briefing_remembers_yesterday_and_drops_the_stress_line(tmp_path, monkeypatch):
    monkeypatch.setattr(daily.meetings, "today_agenda", lambda _n: [])
    monkeypatch.setattr(daily, "_weather_line", lambda: None)
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)
    morning = NOW.replace(hour=8)
    store = interview.InterviewStore(tmp_path / "i.json")
    store.add_session({"id": "1", "date": (morning - timedelta(days=1)).isoformat(), "topic": "dsa",
                       "score": 62, "weak_areas": ["arrays"], "scored_by": "llm"})
    state = _state(tmp_path, interviews=store)
    _seed(state.journal, days_ago=1)
    text = daily.morning_briefing(state, now=morning)
    assert "Yesterday you started with the auth bug." in text
    assert "You snoozed call mom yesterday and never got back to it." in text
    assert "Yesterday's dsa interview scored 62 out of 100. Say 'practice my weak topic' to warm up on arrays." in text
    assert "stress" not in text.lower()


# -- welcome back ----------------------------------------------------------------------


def test_welcome_back_line_from_the_journal(tmp_path):
    journal = SessionJournal(tmp_path, now=T)
    _seed(journal)
    assert ui_agenda.welcome_back_line(journal, _at(10, 20)) == \
        "You were in Chrome before you stepped away, working on the auth bug."


def test_availability_measures_the_absence():
    av = Availability()
    av._update("locked", True, now=1000.0)
    av._update("locked", False, now=1900.0)
    assert (av.left_at, av.last_absence_s) == (1000.0, 900.0)


def _bubble(tmp_path, absence_s):
    import time
    from nikki.ui import bubble as ui

    b = ui.Bubble.__new__(ui.Bubble)
    journal = SessionJournal(tmp_path, now=time.time())
    journal.record("context", "focused VS Code", {"app": "VS Code"}, now=time.time() - absence_s - 60)
    av = Availability()
    av._update("locked", True, now=time.time() - absence_s)
    av._update("locked", False, now=time.time())
    b.worker = SimpleNamespace(state=SimpleNamespace(availability=av, journal=journal, agenda=Agenda()))
    return b


def test_a_real_absence_earns_a_where_you_were_line(tmp_path):
    b = _bubble(tmp_path, absence_s=1200)
    b._maybe_welcome_back()
    assert [p.text for p in b.worker.state.agenda.pending()] == ["You were in VS Code before you stepped away."]


def test_a_short_absence_does_not(tmp_path):
    b = _bubble(tmp_path, absence_s=120)
    b._maybe_welcome_back()
    assert b.worker.state.agenda.pending() == []


# -- remembered name ------------------------------------------------------------------


def test_goodbye_uses_the_name_she_was_told(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))
    memory = SemanticMemoryStore(path=tmp_path / "f.json")
    memory.remember("name", "Giri")
    state = SimpleNamespace(muted=False, bus=None, semantic_memory=memory)
    commands.handle("bye", None, state)
    assert said == ["Bye Giri, talk soon."]


# -- Interview Buddy --------------------------------------------------------------------


class _Scripted:
    def __init__(self, answers, on_listen=None):
        self.answers, self.on_listen = list(answers), on_listen

    def __call__(self, *_a, **_k):
        if self.on_listen:
            self.on_listen()
        return self.answers.pop(0) if self.answers else ""


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(interview.llm, "available", lambda: False)


def test_stop_phrase_ends_the_interview_and_keeps_what_was_answered(tmp_path, offline):
    store = interview.InterviewStore(tmp_path / "i.json")
    said = []
    config = interview.InterviewConfig(topic="python", duration_min=15)
    record = interview.run_interview(config, _Scripted(["generators", "stop the interview"]), said.append, store,
                                     rng=random.Random(0))
    assert record["answers"] == ["generators"] and record["stopped_early"] is True
    assert "Okay, let's stop here." in said
    assert [s["id"] for s in store.sessions()] == [record["id"]]
    assert "in_progress" not in store.sessions()[0]


def test_stopping_before_any_answer_saves_nothing(tmp_path, offline):
    store = interview.InterviewStore(tmp_path / "i.json")
    events = []
    bus = SimpleNamespace(publish=lambda name, **p: events.append(name))
    record = interview.run_interview(interview.InterviewConfig(topic="python", duration_min=5),
                                     _Scripted(["cancel interview"]), lambda *_a: None, store, bus=bus)
    assert record == {} and store.sessions() == []
    assert "interview_cancelled" in events and "interview_ended" not in events


def test_every_answer_is_saved_as_it_happens(tmp_path, offline):
    store = interview.InterviewStore(tmp_path / "i.json")
    seen = []
    listen = _Scripted(["one", "two", "three", "four"], on_listen=lambda: seen.append(
        [len(s["answers"]) for s in interview.InterviewStore(tmp_path / "i.json").sessions()]))
    interview.run_interview(interview.InterviewConfig(topic="python", duration_min=15), listen, lambda *_a: None, store)
    assert seen[:3] == [[], [1], [2]]  # reloaded from disk before each next answer


def test_weakest_topic_weights_recent_sessions():
    store = interview.InterviewStore.__new__(interview.InterviewStore)
    store._sessions = [
        {"topic": "dsa", "score": 30, "scored_by": "llm"},
        {"topic": "dsa", "score": 90, "scored_by": "llm"},  # recent: improved a lot
        {"topic": "sql", "score": 60, "scored_by": "llm"},
    ]
    # Plain average would say dsa (60) ties sql; weighted (90 recent, 30 old) -> 70 > 60.
    assert store.weakest_topic() == "sql"


# -- weekday-aware habits ----------------------------------------------------------------


def _weekday_ts(target_weekday, hour, weeks_ago=0):
    d = datetime(2026, 10, 26) - timedelta(weeks=weeks_ago)  # a Monday
    return (d + timedelta(days=target_weekday)).replace(hour=hour).timestamp()


def test_a_weekday_routine_is_not_announced_on_a_weekend(tmp_path):
    events = []
    store = MemoryStore(bus=SimpleNamespace(publish=lambda n, **p: events.append(n)),
                        path=tmp_path / "e.jsonl", habits_path=tmp_path / "h.json", window_days=30)
    for weeks_ago in (0, 1):
        for day in range(5):  # Mon-Fri at 9
            store._append("app_focused", "zoom", _weekday_ts(day, 9, weeks_ago))
    store.analyze(now=_weekday_ts(4, 20))
    (habit,) = store.habits()
    assert habit["days"] == "weekdays"
    store._maybe_fire("app_focused", "zoom", _weekday_ts(5, 9, -1))  # a Saturday
    assert events.count("habit_detected") == 0
    store._maybe_fire("app_focused", "zoom", _weekday_ts(0, 9, -1))  # next Monday
    assert events.count("habit_detected") == 1
