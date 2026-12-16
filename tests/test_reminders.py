"""Tests for nikki/companion/reminders.py -- duration parsing and reminder storage."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai.planner import tool_result_content
from nikki.automation import commands
from nikki.companion import reminders
from nikki.core import audit
from nikki.core.intents import REGISTRY


def test_parse_duration_digits():
    assert reminders.parse_duration("10 minutes") == timedelta(minutes=10)
    assert reminders.parse_duration("5 seconds") == timedelta(seconds=5)


def test_parse_duration_words():
    assert reminders.parse_duration("an hour") == timedelta(hours=1)
    assert reminders.parse_duration("three minutes") == timedelta(minutes=3)


def test_parse_duration_combined():
    assert reminders.parse_duration("2 hours and 30 minutes") == timedelta(hours=2, minutes=30)


def test_parse_duration_none_when_nothing_parseable():
    assert reminders.parse_duration("do the thing") is None
    assert reminders.parse_duration(None) is None
    assert reminders.parse_duration("") is None


def test_parse_reminder_in_then_to():
    what, due_in = reminders.parse_reminder("remind me in 10 minutes to stretch")
    assert what == "stretch"
    assert due_in == timedelta(minutes=10)


def test_parse_reminder_to_then_in():
    what, due_in = reminders.parse_reminder("remind me to check the oven in an hour")
    assert what == "check the oven"
    assert due_in == timedelta(hours=1)


def test_parse_reminder_missing_duration_is_none():
    assert reminders.parse_reminder("remind me to water the plants") is None


def test_parse_reminder_missing_trigger_phrase_is_none():
    assert reminders.parse_reminder("set a timer for 10 minutes") is None


def test_reminder_store_round_trip(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "reminders.json")
    now = datetime(2026, 8, 1, 12, 0, 0)
    store.add("stretch", timedelta(minutes=10), now=now)

    assert store.due(now=now + timedelta(minutes=5)) == []
    assert store.due(now=now + timedelta(minutes=10)) == ["stretch"]
    assert store.due(now=now + timedelta(minutes=20)) == []


def test_reminder_store_multiple_independent_entries(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "reminders.json")
    now = datetime(2026, 8, 1, 12, 0, 0)
    store.add("early one", timedelta(minutes=5), now=now)
    store.add("late one", timedelta(minutes=15), now=now)

    fired = store.due(now=now + timedelta(minutes=10))
    assert fired == ["early one"]
    fired = store.due(now=now + timedelta(minutes=20))
    assert fired == ["late one"]


def test_reminder_store_survives_malformed_file(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text("not json", encoding="utf-8")
    store = reminders.ReminderStore(path=path)
    assert store.due() == []


def test_parse_recurring_reminder_every_day():
    what, interval = reminders.parse_recurring_reminder("remind me every day to check standup")
    assert what == "check standup"
    assert interval == timedelta(days=1)


def test_parse_recurring_reminder_every_n_minutes():
    what, interval = reminders.parse_recurring_reminder("remind me every 30 minutes to drink water")
    assert what == "drink water"
    assert interval == timedelta(minutes=30)


def test_parse_recurring_reminder_none_without_every():
    assert reminders.parse_recurring_reminder("remind me in 10 minutes to stretch") is None


def test_parse_app_reminder_when_i_open_to():
    what, app = reminders.parse_app_reminder("remind me when I open vs code to commit my changes")
    assert app == "vs code"
    assert what == "commit my changes"


def test_parse_app_reminder_none_without_marker():
    assert reminders.parse_app_reminder("remind me in 10 minutes to stretch") is None


def test_recurring_reminder_reschedules_instead_of_dropping(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    store.add_recurring("drink water", timedelta(minutes=30), now=now)

    fired = store.due(now=now + timedelta(minutes=30))
    assert fired == ["drink water"]
    assert store.due(now=now + timedelta(minutes=45)) == []
    assert store.due(now=now + timedelta(minutes=60)) == ["drink water"]


def test_recurring_reminder_skips_stale_slots_after_a_gap(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    store.add_recurring("drink water", timedelta(minutes=30), now=now)

    fired = store.due(now=now + timedelta(hours=3))
    assert fired == ["drink water"]
    assert store.due(now=now + timedelta(hours=3, minutes=29)) == []
    assert store.due(now=now + timedelta(hours=3, minutes=30)) == ["drink water"]


def test_app_triggered_reminder_fires_on_matching_focused_app(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    store.add_app_trigger("commit my changes", "vs code")

    assert store.check_app_trigger("chrome") == []
    assert store.check_app_trigger("vs code") == ["commit my changes"]
    assert store.check_app_trigger("vs code") == []


def test_pending_excludes_due_and_app_triggered_entries(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    store.add("future one", timedelta(minutes=30), now=now)
    store.add("past one", timedelta(minutes=-5), now=now)
    store.add_app_trigger("app one", "vs code")

    pending = store.pending(now=now)
    assert [p["what"] for p in pending] == ["future one"]


def test_snooze_last_reschedules_most_recently_fired(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    store.add("stretch", timedelta(minutes=5), now=now)
    store.due(now=now + timedelta(minutes=5))

    what = store.snooze_last(10, now=now + timedelta(minutes=5))
    assert what == "stretch"
    assert store.due(now=now + timedelta(minutes=14)) == []
    assert store.due(now=now + timedelta(minutes=15)) == ["stretch"]


def test_snooze_last_none_when_nothing_fired(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    assert store.snooze_last(10) is None


def test_fired_today_tracks_same_day_firings(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    store.add("stretch", timedelta(minutes=5), now=now)
    store.add("drink water", timedelta(minutes=10), now=now)
    store.due(now=now + timedelta(minutes=5))
    store.due(now=now + timedelta(minutes=10))

    assert store.fired_today(now + timedelta(minutes=10)) == ["stretch", "drink water"]
    assert store.fired_today(now + timedelta(days=1)) == []


def test_cancel_removes_matching_pending_reminders(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    store.add("stretch and drink water", timedelta(minutes=30), now=now)
    store.add("check email", timedelta(minutes=45), now=now)

    removed = store.cancel("stretch")
    assert removed == ["stretch and drink water"]
    assert [p["what"] for p in store.pending(now=now)] == ["check email"]


def test_cancel_is_case_insensitive_and_matches_substring(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    store.add("Call Mom", timedelta(minutes=10))
    assert store.cancel("call mom") == ["Call Mom"]


def test_cancel_removes_recurring_and_app_triggered_too(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    store.add_recurring("drink water", timedelta(minutes=30))
    store.add_app_trigger("commit my changes", "vs code")

    assert set(store.cancel("water")) == {"drink water"}
    assert set(store.cancel("commit")) == {"commit my changes"}
    assert store.check_app_trigger("vs code") == []


def test_cancel_no_match_returns_empty_and_changes_nothing(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    store.add("stretch", timedelta(minutes=10))
    assert store.cancel("nonexistent") == []
    assert len(store.pending()) == 1


def test_fired_log_prunes_old_entries(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    old = datetime(2026, 7, 1, 9, 0, 0)
    store.add("ancient", timedelta(minutes=5), now=old)
    store.due(now=old + timedelta(minutes=5))

    recent = datetime(2026, 8, 1, 9, 0, 0)
    store.add("fresh", timedelta(minutes=5), now=recent)
    store.due(now=recent + timedelta(minutes=5))

    log = store._load_fired()
    assert [e["what"] for e in log] == ["fresh"]


def test_parse_reminder_stays_relative_only_for_older_callers():
    assert reminders.parse_reminder("remind me at 5 pm to call mom") is None
    assert reminders.parse_reminder("remind me tomorrow to call mom") is None


def test_parse_request_keeps_relative_reminders_unchanged():
    now = datetime(2026, 8, 1, 12, 0, 0)
    what, when = reminders.parse_request("remind me in 10 minutes to stretch", now)
    assert what == "stretch"
    assert when.delta == timedelta(minutes=10)
    assert when.due_at == now + timedelta(minutes=10)


def test_absolute_reminder_survives_a_restart(tmp_path):
    path = tmp_path / "r.json"
    due_at = datetime(2026, 8, 2, 9, 0, 0)
    reminders.ReminderStore(path=path, fired_path=tmp_path / "f.json").add_at("call Rahul", due_at)

    reopened = reminders.ReminderStore(path=path, fired_path=tmp_path / "f.json")
    assert reopened.pending(now=datetime(2026, 8, 1, 18, 0, 0)) == [{"what": "call Rahul", "due": due_at}]
    assert reopened.due(now=due_at) == ["call Rahul"]


def test_absolute_and_relative_reminders_share_one_list(tmp_path):
    store = reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    now = datetime(2026, 8, 1, 12, 0, 0)
    store.add("stretch", timedelta(minutes=10), now=now)
    store.add_at("call Rahul", datetime(2026, 8, 2, 9, 0, 0))

    assert [p["what"] for p in store.pending(now=now)] == ["stretch", "call Rahul"]
    assert store.cancel("rahul") == ["call Rahul"]
    assert [p["what"] for p in store.pending(now=now)] == ["stretch"]


@pytest.fixture
def unparsed(monkeypatch, tmp_path):
    said = []
    rows = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(audit, "record", lambda kind, name, **fields: rows.append((kind, name, fields.get("outcome"))))
    events = []
    state = SimpleNamespace(
        bus=SimpleNamespace(publish=lambda name, **payload: events.append((name, payload))),
        reminders=reminders.ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json"),
    )
    return SimpleNamespace(state=state, said=said, rows=rows, events=events, file=tmp_path / "r.json")


@pytest.mark.parametrize(
    "intent, text, reason",
    [
        ("REMIND_ONESHOT", "remind me", "No reminder was set"),
        ("REMIND_RECURRING", "remind me every", "No reminder was set"),
        ("REMIND_APP", "remind me when i open", "No reminder was set"),
        ("TIMER_SET", "set a timer for ages", "No timer was set"),
    ],
)
def test_a_request_nikki_cannot_parse_reports_failure_and_saves_nothing(unparsed, intent, text, reason):
    res = REGISTRY.get(intent).handler(unparsed.state, text)

    assert res.ok is False
    assert res.detail == ""
    assert res.data["for_model"].startswith(reason)
    assert unparsed.said and unparsed.said[0].startswith(("Say it like", "For how long?"))
    assert unparsed.state.reminders.pending(datetime.now()) == []
    assert not unparsed.file.exists()
    assert [name for name, _ in unparsed.events if name == "action_done"] == []


@pytest.mark.parametrize(
    "text, intent",
    [("remind me", "REMIND_ONESHOT"), ("remind me every", "REMIND_RECURRING"), ("remind me when i open", "REMIND_APP")],
)
def test_the_audit_row_reads_failed_when_nothing_was_set(unparsed, text, intent):
    res = REGISTRY.dispatch(unparsed.state, text, source="voice")

    assert res.ok is False
    assert ("intent", intent, "failed") in unparsed.rows


def test_the_planner_tells_the_model_that_nothing_was_set(unparsed):
    res = REGISTRY.get("REMIND_ONESHOT").handler(unparsed.state, "remind me")

    content = tool_result_content(res)

    assert content["ok"] is False
    assert content["result"] == "No reminder was set: I couldn't tell what to remind about."


def test_a_parsed_relative_reminder_still_reports_success(unparsed):
    res = REGISTRY.get("REMIND_ONESHOT").handler(unparsed.state, "remind me in 10 minutes to stretch")

    assert res.ok is True
    assert [p["what"] for p in unparsed.state.reminders.pending(datetime.now())] == ["stretch"]


def test_a_parsed_timer_reports_success_and_missing_duration_fails(unparsed):
    ok_res = REGISTRY.get("TIMER_SET").handler(unparsed.state, "set a timer for 5 minutes")
    assert ok_res.ok is True
    assert len(unparsed.state.reminders.pending(datetime.now())) == 1

    bad_res = REGISTRY.get("TIMER_SET").handler(unparsed.state, "set a timer")
    assert bad_res.ok is False
    assert bad_res.data["for_model"].startswith("No timer was set")


@pytest.mark.parametrize(
    "intent, text, reason",
    [
        ("SNOOZE_REMINDER", "snooze", "No reminder was snoozed"),
        ("CANCEL_REMINDER", "cancel my reminder", "No reminder was cancelled"),
        ("CANCEL_REMINDER", "cancel my reminder about nonexistent", "No reminder was cancelled"),
    ],
)
def test_snooze_and_cancel_report_failure_when_nothing_changed(unparsed, intent, text, reason):
    res = REGISTRY.dispatch(unparsed.state, text, source="voice")

    assert res is not None
    assert res.ok is False
    assert res.data["for_model"].startswith(reason)
    assert ("intent", intent, "failed") in unparsed.rows
    assert [name for name, _ in unparsed.events if name == "action_done"] == []


def test_dispatch_exception_reports_failure_and_audits_error(unparsed, monkeypatch):
    def _boom(*_a, **_k):
        raise RuntimeError("store exploded")

    monkeypatch.setattr(unparsed.state.reminders, "add", _boom)
    res = REGISTRY.dispatch(unparsed.state, "set a timer for 5 minutes", source="voice")

    assert res is not None
    assert res.ok is False
    assert ("intent", "TIMER_SET", "error") in unparsed.rows
    assert unparsed.state.reminders.pending(datetime.now()) == []


def test_unsupported_command_returns_none_not_success(unparsed):
    assert REGISTRY.dispatch(unparsed.state, "xyzzy unsupported action", source="voice") is None
    assert unparsed.rows == []
