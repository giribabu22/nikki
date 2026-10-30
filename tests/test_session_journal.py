"""Tests for nikki/ai/session_journal.py: the session timeline -- recording,
per-day JSONL persistence, retention, forgetting, and the declarative
bus-event table that feeds it."""
from datetime import datetime, timedelta

import pytest

from nikki.ai.session_journal import RETENTION_DAYS, SessionJournal


class _Bus:
    """Synchronous stand-in for EventBus: same subscribe/publish contract."""

    def __init__(self):
        self._subs = {}

    def subscribe(self, name, callback):
        self._subs.setdefault(name, []).append(callback)

    def publish(self, name, **payload):
        for callback in self._subs.get(name, []):
            callback(**payload)


def _ts(days_ago=0, hour=12):
    day = datetime.now().replace(hour=hour, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    return day.timestamp()


@pytest.fixture
def journal(tmp_path):
    return SessionJournal(tmp_path)


def test_record_and_recent_in_order(journal):
    journal.record("user_said", "what's the weather")
    journal.record("nikki_said", "Weather where?")
    assert [e.summary for e in journal.recent()] == ["what's the weather", "Weather where?"]
    assert [e.summary for e in journal.recent(kinds=("nikki_said",))] == ["Weather where?"]


def test_since_and_last(journal):
    journal.record("user_said", "old", now=_ts() - 600)
    journal.record("user_said", "new", now=_ts())
    assert [e.summary for e in journal.since(60, now=_ts())] == ["new"]
    assert journal.last("user_said").summary == "new"
    assert journal.last("action") is None


def test_entries_persist_per_day_and_reload(tmp_path):
    first = SessionJournal(tmp_path)
    first.record("user_said", "yesterday's line", now=_ts(days_ago=1))
    first.record("user_said", "today's line", now=_ts())
    first.record("user_said", "last week's line", now=_ts(days_ago=7))
    assert sorted(p.name for p in tmp_path.glob("*.jsonl")) == sorted(
        f"{(datetime.now() - timedelta(days=d)).date().isoformat()}.jsonl" for d in (0, 1, 7)
    )
    reloaded = SessionJournal(tmp_path)
    # Only today + yesterday come back into memory; older days stay on disk.
    assert [e.summary for e in reloaded.recent()] == ["yesterday's line", "today's line"]


def test_record_keeps_structured_data(tmp_path):
    SessionJournal(tmp_path).record("action", "open_app: chrome", {"intent": "open_app", "ok": True})
    entry = SessionJournal(tmp_path).recent()[-1]
    assert entry.data == {"intent": "open_app", "ok": True}


def test_forget_today_keeps_earlier_days(tmp_path):
    journal = SessionJournal(tmp_path)
    journal.record("user_said", "yesterday", now=_ts(days_ago=1))
    journal.record("user_said", "today", now=_ts())
    assert journal.forget_today() == 1
    assert [e.summary for e in journal.recent()] == ["yesterday"]
    assert [e.summary for e in SessionJournal(tmp_path).recent()] == ["yesterday"]


def test_forget_all_clears_memory_and_disk(tmp_path):
    journal = SessionJournal(tmp_path)
    journal.record("user_said", "a", now=_ts(days_ago=1))
    journal.record("user_said", "b")
    assert journal.forget_all() == 2
    assert journal.recent() == []
    assert list(tmp_path.glob("*.jsonl")) == []


def test_prune_old_drops_days_past_retention(tmp_path):
    journal = SessionJournal(tmp_path)
    journal.record("user_said", "ancient", now=_ts(days_ago=RETENTION_DAYS + 2))
    journal.record("user_said", "recent", now=_ts(days_ago=1))
    assert journal.prune_old() == 1
    assert len(list(tmp_path.glob("*.jsonl"))) == 1
    assert [e.summary for e in journal.recent()] == ["recent"]


# -- the bus-event table -------------------------------------------------------


@pytest.fixture
def wired(journal):
    bus = _Bus()
    journal.subscribe_to(bus)
    return journal, bus


@pytest.mark.parametrize(
    "event, payload, kind, summary",
    [
        ("user_said", {"text": "open chrome"}, "user_said", "open chrome"),
        ("nikki_said", {"text": "Opening chrome.", "mood": "happy", "priority": None}, "nikki_said", "Opening chrome."),
        ("action_done", {"intent": "open_app", "detail": "chrome", "ok": True}, "action", "open_app: chrome"),
        ("action_done", {"intent": "open_app", "detail": "zzz", "ok": False}, "action", "open_app: zzz (failed)"),
        ("app_focused", {"app": "VS Code"}, "context", "focused VS Code"),
        ("session_locked", {"locked": True}, "segment", "screen locked"),
        ("idle_state", {"idle": False}, "segment", "back from idle"),
        ("meeting_started", {"text": "Standup"}, "event", "meeting started: Standup"),
        ("game_win", {"game": "trivia"}, "episode", "won trivia"),
        ("game_loss", {}, "episode", "played a game"),
        ("goal_changed", {"old": "WANDER", "new": "NAP"}, "goal", "goal: NAP"),
        ("gold_alert", {"analysis": {"big": "object"}, "alerts": ["Price below target"]}, "event", "gold alert: Price below target"),
        ("reminder_fired", {"what": "stretch"}, "reminder", "reminder due: stretch"),
        ("meeting_ended", {"text": "Standup"}, "event", "meeting ended: Standup"),
        ("thread_opened", {"thread": "break_offer", "question": "Want a break?"}, "thread", "asked: Want a break?"),
        ("thread_closed", {"thread": "break_offer", "outcome": "yes"}, "thread", "break_offer: yes"),
    ],
)
def test_bus_events_become_entries(wired, event, payload, kind, summary):
    journal, bus = wired
    bus.publish(event, **payload)
    entry = journal.recent()[-1]
    assert (entry.kind, entry.summary) == (kind, summary)
    assert entry.data["event"] == event


def test_interview_summary_and_data(wired):
    journal, bus = wired
    bus.publish("interview_ended", record={"topic": "dsa", "level": "intermediate", "score": 62, "answers": ["..."]})
    entry = journal.recent()[-1]
    assert entry.summary == "dsa interview, scored 62/100"
    assert entry.data == {"event": "interview_ended", "topic": "dsa", "level": "intermediate", "score": 62}


def test_events_without_content_are_skipped(wired):
    journal, bus = wired
    bus.publish("app_focused", app=None)  # desktop/shell focus
    bus.publish("user_said", text="")
    assert journal.recent() == []


def test_non_scalar_payload_fields_are_not_stored(wired):
    journal, bus = wired
    bus.publish("nikki_said", text="Hi.", mood="happy", priority=None, extra={"nested": True})
    assert journal.recent()[-1].data == {"event": "nikki_said", "mood": "happy", "priority": None}


def test_today_summary_seeded_day(tmp_path):
    journal = SessionJournal(tmp_path)
    base_ts = _ts(0, 9)  # 9:00 AM today

    # Morning plan
    journal.record("action", "plan_today: auth bug", {"intent": "plan_today", "detail": "auth bug"}, now=base_ts)

    # 40 min in VS Code, but capped at 30 min per stretch
    journal.record("context", "focused VS Code", {"event": "app_focused", "app": "VS Code"}, now=base_ts + 60)
    journal.record("context", "focused Chrome", {"event": "app_focused", "app": "Chrome"}, now=base_ts + 2460)  # 40 min later

    # 15 min in Chrome, then locked screen
    journal.record("segment", "screen locked", {"event": "session_locked", "locked": True}, now=base_ts + 3360)

    # Meeting
    journal.record("event", "meeting started: Standup", {"event": "meeting_started"}, now=base_ts + 4000)

    # Interview
    journal.record(
        "episode", "python interview, scored 85/100",
        {"event": "interview_ended", "topic": "python", "score": 85},
        now=base_ts + 5000,
    )

    # Reminders
    journal.record("reminder", "reminder due: stretch", {"event": "reminder_fired", "what": "stretch"}, now=base_ts + 5500)
    journal.record("action", "reminder_done: stretch", {"intent": "reminder_done", "detail": "stretch"}, now=base_ts + 5600)
    journal.record("action", "snooze_reminder: water", {"intent": "snooze_reminder", "detail": "water"}, now=base_ts + 5700)

    # Breaks, games, conversations
    journal.record("action", "took_break", {"intent": "took_break"}, now=base_ts + 6000)
    journal.record("episode", "won trivia", {"event": "game_win"}, now=base_ts + 6500)
    journal.record("user_said", "hello nikki", {"event": "user_said"}, now=base_ts + 7000)

    summary = journal.today_summary(now=base_ts + 7200)

    assert summary["plan"] == "auth bug"
    assert summary["apps"]["VS Code"] == 30.0  # capped from 40 to 30 min
    assert summary["apps"]["Chrome"] == 15.0
    assert summary["coding_minutes"] == 30.0
    assert summary["meetings"] == ["Standup"]
    assert summary["interviews"] == [{"topic": "python", "score": 85}]
    assert summary["reminders"]["done"] == ["stretch"]
    assert summary["reminders"]["snoozed"] == ["water"]
    assert summary["reminders_done"] == ["stretch"]
    assert summary["reminders_snoozed"] == ["water"]
    assert summary["reminders_due"] == ["stretch"]
    assert summary["breaks"] == 1
    assert summary["games"]["won"] == 1
    assert summary["games"]["played"] == 1
    assert summary["conversations"] == 1
    assert summary["exchanges"] == 1
