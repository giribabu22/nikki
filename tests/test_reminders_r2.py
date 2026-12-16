"""R2 tests: SQLite reminder lifecycle, durable pending questions, JSON migration,
restart recovery, delivery failure/retry, and user interactions."""
from __future__ import annotations

import hashlib
import json
import queue
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.ai import agenda as agenda_mod, threads
from nikki.ai.agenda import Agenda
from nikki.ai.threads import ThreadStore
from nikki.automation import command_intents, commands
from nikki.companion import reminders
from nikki.companion.reminders import (
    InvalidTransitionError,
    ReminderStore,
    STATUS_ACKNOWLEDGED,
    STATUS_CANCELLED,
    STATUS_DELIVERED,
    STATUS_DUE,
    STATUS_MISSED,
    STATUS_PENDING,
    STATUS_SNOOZED,
)
from nikki.core.db import Database
from nikki.interaction import tts
from nikki.ui.bubble import BrowserWorker
from nikki.ui.ui_agenda import AgendaMixin
from nikki.ui.ui_speech import SpeechMixin


class _Frozen(datetime):
    current = datetime(2026, 12, 16, 16, 0, 0)

    @classmethod
    def now(cls, tz=None):
        return cls.current


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))

    def named(self, name):
        return [payload for event, payload in self.events if event == name]


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "nikki.db")
    yield database
    database.close()


@pytest.fixture
def store(db, tmp_path):
    return ReminderStore(path=tmp_path / "reminders.json", fired_path=tmp_path / "fired.json", db=db)


@pytest.fixture
def env(monkeypatch, db, tmp_path):
    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    monkeypatch.setattr(reminders, "datetime", _Frozen)
    monkeypatch.setattr(commands, "datetime", _Frozen)
    monkeypatch.setattr(command_intents, "datetime", _Frozen)
    said = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))
    bus = _Bus()
    t_store = ThreadStore(db=db)
    t_store.attach_bus(bus)
    r_store = ReminderStore(path=tmp_path / "reminders.json", fired_path=tmp_path / "fired.json", db=db)
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        threads=t_store,
        reminders=r_store,
        affection=SimpleNamespace(record=lambda *_a, **_k: None, unlocked_for=lambda _tier: True),
    )
    return SimpleNamespace(state=state, said=said, bus=bus, db=db, tmp_path=tmp_path)


# ---------------------------------------------------------------------------
# 1. SQLite schema, constraints, creation, and retrieval
# ---------------------------------------------------------------------------

def test_sqlite_schema_and_indexes_created(db):
    tables = {
        r["name"]
        for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"reminders", "reminder_questions", "reminder_migrations", "reminder_import_issues"} <= tables
    indexes = {
        r["name"]
        for r in db.query("SELECT name FROM sqlite_master WHERE type='index'")
    }
    assert {"ix_reminders_status_due", "ix_reminders_parent", "ux_reminders_active_dedupe", "ix_reminder_questions_open"} <= indexes


def test_sqlite_constraints_reject_invalid_rows(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO reminders (id, what, kind, status, due_at, dedupe_key, created_at, updated_at) "
            "VALUES ('bad1', '   ', 'once', 'pending', 100.0, 'k1', 100.0, 100.0)"
        )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO reminders (id, what, kind, status, due_at, dedupe_key, created_at, updated_at) "
            "VALUES ('bad2', 'stretch', 'once', 'bogus', 100.0, 'k2', 100.0, 100.0)"
        )


def test_create_and_retrieve_reminders_in_sqlite(store, db):
    now = datetime(2026, 12, 16, 16, 0, 0)
    rid1 = store.add("stretch", timedelta(minutes=10), now=now)
    rid2 = store.add_at("call Rahul", datetime(2026, 12, 17, 9, 0, 0), now=now)
    rid3 = store.add_recurring("drink water", timedelta(minutes=30), now=now)
    rid4 = store.add_app_trigger("commit changes", "vs code", now=now)

    assert store.get(rid1)["status"] == STATUS_PENDING
    assert store.get(rid2)["local_due"] == "2026-12-17T09:00:00"
    assert store.get(rid3)["repeat_seconds"] == 1800.0
    assert store.get(rid4)["app_trigger"] == "vs code"
    assert [p["what"] for p in store.pending(now=now)] == ["stretch", "drink water", "call Rahul"]

    reopened = ReminderStore(path=store._path, fired_path=store._fired_path, db=db)
    assert len(reopened.list_active(now=now)) == 4


# ---------------------------------------------------------------------------
# 2. Every valid lifecycle transition & invalid transitions
# ---------------------------------------------------------------------------

def test_valid_lifecycle_transitions_pending_due_delivered_ack(store):
    now = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=5), now=now)

    due_rows = store.due_items(now=now + timedelta(minutes=5))
    assert [r["id"] for r in due_rows] == [rid]
    assert store.get(rid)["status"] == STATUS_DUE
    assert store.get(rid)["due_marked_at"] is not None

    delivered = store.mark_delivered(rid, now=now + timedelta(minutes=5, seconds=2))
    assert delivered["status"] == STATUS_DELIVERED
    assert delivered["delivered_at"] is not None
    assert delivered["attempts"] == 1

    acked = store.acknowledge(rid, now=now + timedelta(minutes=6))
    assert acked["status"] == STATUS_ACKNOWLEDGED
    assert acked["acknowledged_at"] is not None


def test_valid_snooze_and_reschedule_lifecycle(store):
    now = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=5), now=now)
    store.due_items(now=now + timedelta(minutes=5))
    store.mark_delivered(rid, now=now + timedelta(minutes=5))

    snoozed = store.snooze(rid, 10, now=now + timedelta(minutes=5))
    assert snoozed["status"] == STATUS_SNOOZED
    assert snoozed["snooze_count"] == 1
    assert snoozed["snoozed_at"] is not None

    assert store.due_items(now=now + timedelta(minutes=14)) == []
    due_again = store.due_items(now=now + timedelta(minutes=15))
    assert [r["id"] for r in due_again] == [rid]
    assert store.get(rid)["status"] == STATUS_DUE


def test_valid_missed_and_cancel_transitions(store):
    now = datetime(2026, 12, 16, 16, 0, 0)
    r_p_miss = store.add("p miss", timedelta(minutes=5), now=now)
    r_p_can = store.add("p cancel", timedelta(minutes=6), now=now)
    r_d_miss = store.add("d miss", timedelta(minutes=7), now=now)
    r_d_can = store.add("d cancel", timedelta(minutes=8), now=now)
    r_del_can = store.add("del cancel", timedelta(minutes=9), now=now)
    r_sn_miss = store.add("sn miss", timedelta(minutes=10), now=now)
    r_sn_can = store.add("sn cancel", timedelta(minutes=11), now=now)

    assert store.transition(r_p_miss, STATUS_MISSED, now=now)["status"] == STATUS_MISSED
    assert store.cancel_by_id(r_p_can, now=now)["status"] == STATUS_CANCELLED

    store.due_items(now=now + timedelta(minutes=12))
    assert store.transition(r_d_miss, STATUS_MISSED, now=now)["status"] == STATUS_MISSED
    assert store.cancel_by_id(r_d_can, now=now)["status"] == STATUS_CANCELLED

    store.mark_delivered(r_del_can, now=now + timedelta(minutes=12))
    assert store.cancel_by_id(r_del_can, now=now)["status"] == STATUS_CANCELLED

    store.mark_delivered(r_sn_miss, now=now + timedelta(minutes=12))
    store.snooze(r_sn_miss, 5, now=now + timedelta(minutes=12))
    assert store.transition(r_sn_miss, STATUS_MISSED, now=now + timedelta(minutes=90))["status"] == STATUS_MISSED

    store.mark_delivered(r_sn_can, now=now + timedelta(minutes=12))
    store.snooze(r_sn_can, 5, now=now + timedelta(minutes=12))
    assert store.cancel_by_id(r_sn_can, now=now)["status"] == STATUS_CANCELLED

    # missed -> due, missed -> acknowledged, missed -> snoozed, missed -> cancelled
    assert store.transition(r_p_miss, STATUS_DUE, now=now)["status"] == STATUS_DUE
    assert store.acknowledge(r_d_miss, now=now)["status"] == STATUS_ACKNOWLEDGED
    assert store.snooze(r_sn_miss, 10, now=now)["status"] == STATUS_SNOOZED
    r_m_can = store.add("m cancel", timedelta(minutes=20), now=now)
    store.transition(r_m_can, STATUS_MISSED, now=now)
    assert store.cancel_by_id(r_m_can, now=now)["status"] == STATUS_CANCELLED


def test_invalid_transitions_are_rejected(store):
    now = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=5), now=now)

    # Cannot deliver or acknowledge or snooze directly from pending
    with pytest.raises(InvalidTransitionError):
        store.mark_delivered(rid, now=now)
    with pytest.raises(InvalidTransitionError):
        store.acknowledge(rid, now=now)
    with pytest.raises(InvalidTransitionError):
        store.snooze(rid, 5, now=now)
    with pytest.raises(InvalidTransitionError):
        store.transition(rid, STATUS_PENDING, now=now)

    # Terminal states cannot transition anywhere
    store.cancel_by_id(rid, now=now)
    with pytest.raises(InvalidTransitionError):
        store.cancel_by_id(rid, now=now)
    with pytest.raises(InvalidTransitionError):
        store.transition(rid, STATUS_DUE, now=now)

    rid2 = store.add("water", timedelta(minutes=5), now=now)
    store.due_items(now=now + timedelta(minutes=5))
    store.mark_delivered(rid2, now=now + timedelta(minutes=5))
    # Duplicate delivery rejected
    with pytest.raises(InvalidTransitionError):
        store.mark_delivered(rid2, now=now + timedelta(minutes=5))
    store.acknowledge(rid2, now=now + timedelta(minutes=6))
    with pytest.raises(InvalidTransitionError):
        store.snooze(rid2, 10, now=now + timedelta(minutes=6))


# ---------------------------------------------------------------------------
# 3. Delivery failure, retry, and duplicate prevention
# ---------------------------------------------------------------------------

def test_failed_delivery_keeps_reminder_due_and_allows_retry(store):
    now = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=5), now=now)
    store.due_items(now=now + timedelta(minutes=5))

    failed = store.record_delivery_failure(rid, "RuntimeError: audio device busy", now=now + timedelta(minutes=5))
    assert failed["status"] == STATUS_DUE
    assert failed["attempts"] == 1
    assert "audio device busy" in failed["last_error"]
    assert failed["delivered_at"] is None

    # Subsequent due_items() does not re-claim it; recovery/retry delivers it
    assert store.due_items(now=now + timedelta(minutes=6)) == []
    delivered = store.mark_delivered(rid, now=now + timedelta(minutes=6))
    assert delivered["status"] == STATUS_DELIVERED
    assert delivered["attempts"] == 2
    assert delivered["last_error"] is None


def test_duplicate_prevention_for_active_reminders(store):
    now = datetime(2026, 12, 16, 16, 0, 0)
    due_at = datetime(2026, 12, 17, 9, 0, 0)
    id1 = store.add_at("Call Rahul", due_at, now=now)
    id2 = store.add_at("  call   rahul ", due_at, now=now)
    assert id1 == id2
    assert len(store.pending(now=now)) == 1


# ---------------------------------------------------------------------------
# 4. Pending question persistence, 5-min expiry, and restart recovery
# ---------------------------------------------------------------------------

def test_pending_question_persists_across_restart_and_answers_yes(monkeypatch, db, tmp_path):
    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    monkeypatch.setattr(reminders, "datetime", _Frozen)
    monkeypatch.setattr(commands, "datetime", _Frozen)
    monkeypatch.setattr(command_intents, "datetime", _Frozen)
    said = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))

    state1 = SimpleNamespace(
        muted=False,
        bus=_Bus(),
        level_meter=None,
        threads=ThreadStore(db=db),
        reminders=ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json", db=db),
        affection=SimpleNamespace(record=lambda *_a, **_k: None, unlocked_for=lambda _tier: True),
    )
    commands.handle("remind me tomorrow morning to water the plants", None, state1)
    assert said == ["Should I remind you tomorrow at 9 AM?"]
    assert state1.reminders.pending(now=_Frozen.current) == []

    # Simulate restart: brand-new ThreadStore and ReminderStore on the same db
    state2 = SimpleNamespace(
        muted=False,
        bus=_Bus(),
        level_meter=None,
        threads=ThreadStore(db=db),
        reminders=ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json", db=db),
        affection=SimpleNamespace(record=lambda *_a, **_k: None, unlocked_for=lambda _tier: True),
    )
    restored = state2.threads.active()
    assert restored is not None
    assert restored.kind == threads.REMINDER_TIME
    assert restored.context["what"] == "water the plants"

    commands.handle("yes", None, state2)
    pending = state2.reminders.pending(now=_Frozen.current)
    assert pending == [{"what": "water the plants", "due": datetime(2026, 12, 17, 9, 0, 0)}]
    row = db.one("SELECT status, outcome FROM reminder_questions WHERE kind = 'reminder_time'")
    assert row["status"] == "answered"


def test_five_minute_expiry_prevents_reminder_creation(db, tmp_path):
    t1 = ThreadStore(db=db)
    opened = t1.open(
        threads.REMINDER_TIME,
        "What time should I remind you?",
        {"what": "call Rahul", "day": "2026-12-17"},
        now=1000.0,
    )
    assert opened.expires_at == 1300.0  # 5 minutes

    # Restart after 5 minutes (at 1301.0)
    t2 = ThreadStore(db=db)
    restored = t2.restore(now=1301.0)
    assert restored == []
    assert t2.active(now=1301.0) is None
    row = db.one("SELECT status, outcome FROM reminder_questions WHERE id = ?", (opened.id,))
    assert row["status"] == "expired"


def test_pending_question_alternative_time_never_mind_and_new_request(env):
    # Alternative time answer
    commands.handle("remind me tonight to take my pills", None, env.state)
    commands.handle("at 10 PM", None, env.state)
    assert env.state.reminders.pending(now=_Frozen.current) == [
        {"what": "take my pills", "due": datetime(2026, 12, 16, 22, 0, 0)}
    ]

    # Cancellation with "never mind"
    commands.handle("remind me to call Rahul tomorrow", None, env.state)
    commands.handle("never mind", None, env.state)
    assert env.state.threads.active() is None
    row = env.db.one("SELECT status FROM reminder_questions WHERE what = 'call Rahul'")
    assert row["status"] == "cancelled"

    # New reminder request is not mistaken for an answer to an old question
    commands.handle("remind me to email Sam tomorrow", None, env.state)
    commands.handle("remind me to buy milk at 5 pm", None, env.state)
    whats = [p["what"] for p in env.state.reminders.pending(now=_Frozen.current)]
    assert "buy milk" in whats
    assert "email Sam" not in whats


# ---------------------------------------------------------------------------
# 5. Restart recovery
# ---------------------------------------------------------------------------

def test_restart_recovery_handles_due_overdue_missed_and_delivered(store, db):
    t0 = datetime(2026, 12, 16, 10, 0, 0)
    # 1. Interrupted `due` within grace -> recovered to_deliver
    r_due = store.add("interrupted due", timedelta(minutes=50), now=t0)  # due 10:50
    store.due_items(now=t0 + timedelta(minutes=50))
    # 2. Overdue `pending` within grace -> transitioned to `due` & to_deliver
    r_overdue = store.add("recent overdue", timedelta(minutes=45), now=t0)  # due 10:45
    # 3. Overdue `pending` beyond grace (1h) -> marked `missed`
    r_missed = store.add("old missed", timedelta(minutes=-90), now=t0)  # due 08:30
    # 4. Already `delivered` -> preserved awaiting ack, NOT re-delivered
    r_del = store.add("already delivered", timedelta(minutes=10), now=t0)
    store.due_items(now=t0 + timedelta(minutes=10))
    store.mark_delivered(r_del, now=t0 + timedelta(minutes=10))
    # 5. Future `pending` -> untouched
    r_future = store.add("future task", timedelta(hours=3), now=t0)

    restart_now = datetime(2026, 12, 16, 11, 0, 0)
    reopened = ReminderStore(path=store._path, fired_path=store._fired_path, db=db)
    report = reopened.recover_on_startup(now=restart_now, missed_grace_s=3600.0)

    assert {r["id"] for r in report.to_deliver} == {r_due, r_overdue}
    assert {r["id"] for r in report.missed} == {r_missed}
    assert {r["id"] for r in report.awaiting_ack} == {r_del}

    assert reopened.get(r_due)["status"] == STATUS_DUE
    assert reopened.get(r_overdue)["status"] == STATUS_DUE
    assert reopened.get(r_missed)["status"] == STATUS_MISSED
    assert reopened.get(r_del)["status"] == STATUS_DELIVERED
    assert reopened.get(r_future)["status"] == STATUS_PENDING


# ---------------------------------------------------------------------------
# 6. User interactions: Done, Later, Cancel, List
# ---------------------------------------------------------------------------

def test_user_interactions_done_later_cancel_and_list(env):
    # Set two reminders
    commands.handle("remind me tomorrow at 9 AM to call Rahul", None, env.state)
    commands.handle("remind me in 30 minutes to stretch", None, env.state)

    # List reminders includes dates and times
    commands.handle("what are my reminders", None, env.state)
    listed_line = env.said[-1]
    assert "stretch" in listed_line
    assert "call Rahul" in listed_line
    assert "today at 4:30 PM" in listed_line
    assert "tomorrow at 9 AM" in listed_line

    # Cancel by substring
    commands.handle("cancel my reminder about Rahul", None, env.state)
    assert "call Rahul" in env.said[-1]
    assert [p["what"] for p in env.state.reminders.pending(now=_Frozen.current)] == ["stretch"]

    # Fire "stretch", then snooze with "Later"
    _Frozen.current = datetime(2026, 12, 16, 16, 30, 0)
    due_rows = env.state.reminders.due_items(now=_Frozen.current)
    rid = due_rows[0]["id"]
    env.state.reminders.mark_delivered(rid, now=_Frozen.current)
    env.state.threads.open(
        threads.REMINDER_ACK,
        "Reminder: stretch.",
        {"what": "stretch", "reminder_id": rid},
    )
    commands.handle("later", None, env.state)
    assert env.state.reminders.get(rid)["status"] == STATUS_SNOOZED
    assert env.state.reminders.get(rid)["snooze_count"] == 1

    # Fire again, then acknowledge with "Done"
    _Frozen.current = datetime(2026, 12, 16, 16, 40, 0)
    env.state.reminders.due_items(now=_Frozen.current)
    env.state.reminders.mark_delivered(rid, now=_Frozen.current)
    env.state.threads.open(
        threads.REMINDER_ACK,
        "Reminder: stretch.",
        {"what": "stretch", "reminder_id": rid},
    )
    commands.handle("done", None, env.state)
    assert env.state.reminders.get(rid)["status"] == STATUS_ACKNOWLEDGED


# ---------------------------------------------------------------------------
# 7. JSON migration and repeated migration
# ---------------------------------------------------------------------------

def test_json_migration_is_idempotent_preserves_data_and_keeps_backup(db, tmp_path):
    json_path = tmp_path / "reminders.json"
    entries = [
        {"id": "r1", "what": "call Rahul", "due": "2026-12-17T09:00:00"},
        {"id": "r2", "what": "drink water", "due": "2026-12-16T17:00:00", "repeat_seconds": 1800.0},
        {"id": "r3", "what": "commit code", "app": "VS Code"},
    ]
    json_path.write_text(json.dumps(entries), encoding="utf-8")

    store = ReminderStore(path=json_path, fired_path=tmp_path / "fired.json", db=db)
    migs = store.migration_status()
    assert len(migs) == 1
    assert migs[0]["status"] == "verified"
    assert migs[0]["imported"] == 3
    assert migs[0]["rejected"] == 0
    backup_file = Path(migs[0]["backup_path"])
    assert backup_file.exists()
    assert backup_file.name.endswith(".bak")
    assert (tmp_path / "reminders.json.migrated").exists()

    # Repeated migration from backup or same path does not duplicate
    res2 = store.migrate_json(tmp_path / "reminders.json.migrated")
    assert res2.imported + res2.already_present == 3
    assert len(store.list_active()) == 3

    # Exact content preserved
    assert store.get("r1")["what"] == "call Rahul"
    assert store.get("r1")["local_due"] == "2026-12-17T09:00:00"
    assert store.get("r2")["repeat_seconds"] == 1800.0
    assert store.get("r3")["app_trigger"] == "vs code"


def test_json_migration_records_malformed_records_without_discarding(db, tmp_path):
    json_path = tmp_path / "reminders.json"
    entries = [
        {"id": "ok1", "what": "valid reminder", "due": "2026-12-17T09:00:00"},
        {"id": "bad_due", "what": "broken date", "due": "not-a-date"},
        {"id": "bad_what", "what": "   ", "due": "2026-12-17T09:00:00"},
        "not-a-dict",
    ]
    json_path.write_text(json.dumps(entries), encoding="utf-8")

    store = ReminderStore(path=json_path, fired_path=tmp_path / "fired.json", db=db)
    migs = store.migration_status()
    assert migs[0]["status"] == "unverified"
    assert migs[0]["imported"] == 1
    assert migs[0]["rejected"] == 3
    assert json_path.exists()  # original kept until verified
    assert Path(migs[0]["backup_path"]).exists()

    issues = store.import_issues()
    assert [i["reason"] for i in issues] == ["invalid_due", "missing_what", "record_not_dict"]

    # Repeated run with same digest does not duplicate issues or reminders
    res2 = store.migrate_json(json_path)
    assert res2.already_migrated is True
    assert len(store.import_issues()) == 3
    assert len(store.list_active()) == 1


# ---------------------------------------------------------------------------
# 8. Corrective regression tests: retry, TTS outcomes, mid-speech ack, backups,
#    snooze dedupe, atomic snooze_last, startup missed ack, timezone
# ---------------------------------------------------------------------------

def test_failed_tts_delivery_is_retried_without_restarting(store):
    t0 = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=5), now=t0)
    due_at = t0 + timedelta(minutes=5)
    assert [r["id"] for r in store.due_items(now=due_at)] == [rid]

    # Simulated TTS failure leaves status='due' with attempts=1
    store.record_delivery_failure(rid, "tts_failed", now=due_at)
    # Within backoff (30s < 60s), not yet eligible
    assert store.due_for_retry(now=due_at + timedelta(seconds=30)) == []
    # After 60s backoff, eligible for retry without restart
    retry = store.due_for_retry(now=due_at + timedelta(seconds=61))
    assert [r["id"] for r in retry] == [rid]

    # Second failure increases backoff (120s for attempt 2)
    store.record_delivery_failure(rid, "tts_failed_again", now=due_at + timedelta(seconds=61))
    assert store.due_for_retry(now=due_at + timedelta(seconds=150)) == []
    assert [r["id"] for r in store.due_for_retry(now=due_at + timedelta(seconds=182))] == [rid]

    # Once delivered, never retried again
    store.mark_delivered(rid, now=due_at + timedelta(seconds=185))
    assert store.due_for_retry(now=due_at + timedelta(minutes=10)) == []


def test_expired_agenda_proposals_are_retried_and_deduplicated(store):
    t0 = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=1), now=t0)
    due_at = t0 + timedelta(minutes=1)
    store.due_items(now=due_at)

    agenda = Agenda()
    state = SimpleNamespace(agenda=agenda, bus=None)
    # Propose twice with same reminder_id: deduplicated in Agenda
    reminders.propose(state, "stretch", reminder_id=rid)
    reminders.propose(state, "stretch", reminder_id=rid)
    pending = agenda.pending()
    assert len(pending) == 1

    # Simulate proposal expiry
    assert agenda.pending(now=pending[0].expires_at + 1.0) == []

    # If within missed_grace_s, sweep_due returns it for re-proposal
    retry, missed = store.sweep_due(now=due_at + timedelta(seconds=65), missed_grace_s=3600.0, retry_backoff_s=60.0)
    assert [r["id"] for r in retry] == [rid]
    assert missed == []
    reminders.propose(state, "stretch", reminder_id=rid)
    assert len(agenda.pending(now=(due_at + timedelta(seconds=65)).timestamp())) == 1

    # Past missed_grace_s, sweep_due transitions it to missed
    retry2, missed2 = store.sweep_due(now=due_at + timedelta(seconds=3700), missed_grace_s=3600.0)
    assert retry2 == []
    assert [r["id"] for r in missed2] == [rid]
    assert store.get(rid)["status"] == STATUS_MISSED


def _make_speech_host(store, bus):
    class _Host(SpeechMixin):
        def __init__(self):
            self.mood = "content"
            self.status = "idle"
            self._last_ambient_speech_at = 0.0
            self._personality = SimpleNamespace(traits=lambda: {})
            self.worker = SimpleNamespace(
                _in_conversation=False,
                bus=bus,
                state=SimpleNamespace(agenda=Agenda(), threads=ThreadStore(), reminders=store),
            )
    return _Host()


def test_interrupted_tts_never_marks_reminder_delivered(monkeypatch, store):
    t0 = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=1), now=t0)
    store.due_items(now=t0 + timedelta(minutes=1))

    bus = _Bus()
    host = _make_speech_host(store, bus)
    tts.clear_interrupt()
    monkeypatch.setattr(tts, "silent", lambda: False)
    tts._interrupted.set()

    done_ev = threading.Event()

    def _on_spoken():
        store.mark_delivered(rid)
        done_ev.set()

    def _on_error(exc):
        store.record_delivery_failure(rid, str(exc))
        done_ev.set()

    try:
        host._speak_unprompted("Reminder: stretch.", on_spoken=_on_spoken, on_error=_on_error)
        assert done_ev.wait(timeout=3.0)
    finally:
        tts.clear_interrupt()

    row = store.get(rid)
    assert row["status"] == STATUS_DUE
    assert row["delivered_at"] is None
    assert row["attempts"] == 1
    assert "interrupted" in (row["last_error"] or "")


def test_synthesis_error_never_marks_reminder_delivered(monkeypatch, store):
    t0 = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=1), now=t0)
    store.due_items(now=t0 + timedelta(minutes=1))

    class _BoomModel:
        def generate(self, **_kw):
            raise RuntimeError("synthesis boom")

    q = queue.Queue()
    tts.clear_interrupt()
    monkeypatch.setattr(tts, "_queue", q)
    monkeypatch.setattr(tts, "silent", lambda: False)
    monkeypatch.setattr(tts, "voice_available", lambda: True)
    monkeypatch.setattr(tts, "_load_model", lambda: _BoomModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda model: object())
    monkeypatch.setattr(tts, "_worker_thread", None)

    bus = _Bus()
    host = _make_speech_host(store, bus)
    done_ev = threading.Event()

    def _on_spoken():
        store.mark_delivered(rid)
        done_ev.set()

    def _on_error(exc):
        store.record_delivery_failure(rid, str(exc))
        done_ev.set()

    try:
        host._speak_unprompted("Reminder: stretch.", on_spoken=_on_spoken, on_error=_on_error)
        assert done_ev.wait(timeout=5.0)
    finally:
        worker = tts._worker_thread
        q.put(None)
        if worker is not None:
            worker.join(timeout=2.0)
        tts._worker_thread = None

    row = store.get(rid)
    assert row["status"] == STATUS_DUE
    assert row["delivered_at"] is None
    assert row["attempts"] == 1
    assert "synthesis boom" in (row["last_error"] or "")


def test_successful_playback_marks_reminder_delivered_once(monkeypatch, store):
    import numpy as np

    t0 = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=1), now=t0)
    store.due_items(now=t0 + timedelta(minutes=1))

    class _OkModel:
        def generate(self, **_kw):
            return (np.zeros(2400, dtype=np.float32),)

    q = queue.Queue()
    tts.clear_interrupt()
    monkeypatch.setattr(tts, "_queue", q)
    monkeypatch.setattr(tts, "silent", lambda: False)
    monkeypatch.setattr(tts, "voice_available", lambda: True)
    monkeypatch.setattr(tts, "_load_model", lambda: _OkModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda model: object())
    monkeypatch.setattr(tts._player, "play", lambda *a, **k: None)
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    monkeypatch.setattr(tts, "_worker_thread", None)

    bus = _Bus()
    host = _make_speech_host(store, bus)
    done_ev = threading.Event()

    def _on_spoken():
        store.mark_delivered(rid)
        done_ev.set()

    def _on_error(exc):
        store.record_delivery_failure(rid, str(exc))
        done_ev.set()

    try:
        host._speak_unprompted("Reminder: stretch.", on_spoken=_on_spoken, on_error=_on_error)
        assert done_ev.wait(timeout=5.0)
    finally:
        worker = tts._worker_thread
        q.put(None)
        if worker is not None:
            worker.join(timeout=2.0)
        tts._worker_thread = None

    row = store.get(rid)
    assert row["status"] == STATUS_DELIVERED
    assert row["attempts"] == 1
    assert row["delivered_at"] is not None
    # Duplicate mark_delivered rejected
    with pytest.raises(InvalidTransitionError):
        store.mark_delivered(rid)


def test_done_and_later_during_speech_and_late_tts_callback_guard(env):
    # 1. Done while reminder is still in `due` (speech in progress)
    r1 = env.state.reminders.add("stretch", timedelta(minutes=1), now=_Frozen.current)
    _Frozen.current += timedelta(minutes=1)
    env.state.reminders.due_items(now=_Frozen.current)
    env.state.threads.open(threads.REMINDER_ACK, "Reminder: stretch.", {"what": "stretch", "reminder_id": r1})

    commands.handle("done", None, env.state)
    assert env.state.reminders.get(r1)["status"] == STATUS_ACKNOWLEDGED

    # Late TTS callback cannot overwrite acknowledged state
    with pytest.raises(InvalidTransitionError):
        env.state.reminders.mark_delivered(r1, now=_Frozen.current)
    with pytest.raises(InvalidTransitionError):
        env.state.reminders.record_delivery_failure(r1, "late_error", now=_Frozen.current)
    assert env.state.reminders.get(r1)["status"] == STATUS_ACKNOWLEDGED

    # 2. Later while reminder is still in `due` snoozes without creating a duplicate
    r2 = env.state.reminders.add("drink water", timedelta(minutes=1), now=_Frozen.current)
    _Frozen.current += timedelta(minutes=1)
    env.state.reminders.due_items(now=_Frozen.current)
    env.state.threads.open(threads.REMINDER_ACK, "Reminder: drink water.", {"what": "drink water", "reminder_id": r2})

    commands.handle("later", None, env.state)
    row2 = env.state.reminders.get(r2)
    assert row2["status"] == STATUS_SNOOZED
    assert row2["snooze_count"] == 1
    assert len(env.state.reminders.list_active()) == 1

    # Late TTS callback cannot overwrite snoozed state
    with pytest.raises(InvalidTransitionError):
        env.state.reminders.mark_delivered(r2, now=_Frozen.current)
    assert env.state.reminders.get(r2)["status"] == STATUS_SNOOZED


def test_different_json_digests_receive_separate_backups(db, tmp_path):
    json_path = tmp_path / "reminders.json"
    data1 = [{"id": "a1", "what": "first batch", "due": "2026-12-17T09:00:00"}]
    raw1 = json.dumps(data1).encode("utf-8")
    d1 = hashlib.sha256(raw1).hexdigest()[:12]
    json_path.write_bytes(raw1)

    store = ReminderStore(path=json_path, fired_path=tmp_path / "fired.json", db=db)
    res1 = store.migration_status()[0]
    bak1 = tmp_path / f"reminders.json.{d1}.bak"
    assert Path(res1["backup_path"]) == bak1
    assert bak1.read_bytes() == raw1

    # Second distinct JSON file at same path gets its own backup without overwriting bak1
    data2 = [{"id": "b1", "what": "second batch", "due": "2026-12-18T10:00:00"}]
    raw2 = json.dumps(data2).encode("utf-8")
    d2 = hashlib.sha256(raw2).hexdigest()[:12]
    json_path.write_bytes(raw2)

    res2 = store.migrate_json(json_path)
    bak2 = tmp_path / f"reminders.json.{d2}.bak"
    assert res2.imported == 1
    assert Path(res2.backup_path) == bak2
    assert bak1.read_bytes() == raw1
    assert bak2.read_bytes() == raw2


def test_snooze_updates_dedupe_key_and_handles_active_duplicates(store):
    t0 = datetime(2026, 12, 16, 16, 0, 0)
    r1 = store.add_at("stretch", datetime(2026, 12, 16, 16, 5, 0), now=t0)
    # Pre-existing active reminder at 16:15
    r2 = store.add_at("stretch", datetime(2026, 12, 16, 16, 15, 0), now=t0)

    store.due_items(now=datetime(2026, 12, 16, 16, 5, 0))
    store.mark_delivered(r1, now=datetime(2026, 12, 16, 16, 5, 0))

    # Snoozing r1 to 16:15 updates dedupe_key and merges r2 cleanly without IntegrityError
    snoozed = store.snooze(r1, 10, now=datetime(2026, 12, 16, 16, 5, 0))
    assert snoozed["status"] == STATUS_SNOOZED
    assert store.get(r2)["status"] == STATUS_CANCELLED

    # Adding another "stretch" at 16:15 deduplicates onto r1
    r3 = store.add_at("stretch", datetime(2026, 12, 16, 16, 15, 0), now=datetime(2026, 12, 16, 16, 6, 0))
    assert r3 == r1


def test_concurrent_snooze_last_preserves_valid_state(store):
    t0 = datetime(2026, 12, 16, 16, 0, 0)
    rid = store.add("stretch", timedelta(minutes=1), now=t0)
    store.due_items(now=t0 + timedelta(minutes=1))
    store.mark_delivered(rid, now=t0 + timedelta(minutes=1))

    results = []
    errors = []
    barrier = threading.Barrier(4)

    def _worker():
        barrier.wait()
        try:
            results.append(store.snooze_last(10, now=t0 + timedelta(minutes=2)))
        except Exception as exc:
            errors.append(exc)

    threads_list = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads_list:
        t.start()
    for t in threads_list:
        t.join(timeout=5.0)

    assert not errors
    assert results.count("stretch") == 1
    assert results.count(None) == 3
    row = store.get(rid)
    assert row["status"] == STATUS_SNOOZED
    assert row["snooze_count"] == 1


def test_startup_missed_reminders_support_done_and_later(env):
    t0 = datetime(2026, 12, 16, 10, 0, 0)
    r_miss1 = env.state.reminders.add("call Rahul", timedelta(minutes=-90), now=t0)
    r_miss2 = env.state.reminders.add("send invoice", timedelta(minutes=-120), now=t0)
    _Frozen.current = datetime(2026, 12, 16, 12, 0, 0)

    agenda = Agenda()
    env.state.agenda = agenda
    worker = SimpleNamespace(
        state=env.state,
        _propose_missed_reminders=lambda items: BrowserWorker._propose_missed_reminders(
            SimpleNamespace(state=env.state), items
        ),
    )
    BrowserWorker._recover_reminders_on_startup(worker)

    # Missed reminders are NOT proposed as ordinary due reminders
    proposals = agenda.pending(now=_Frozen.current.timestamp())
    assert len(proposals) == 1
    p = proposals[0]
    assert p.source == "missed_reminders"
    assert p.thread[0] == threads.REMINDER_ACK
    assert set(p.thread[1]["reminder_ids"]) == {r_miss1, r_miss2}

    # Open the thread (as ui_agenda does) and answer "done"
    env.state.threads.open(p.thread[0], p.text, p.thread[1])
    commands.handle("done", None, env.state)
    assert env.state.reminders.get(r_miss1)["status"] == STATUS_ACKNOWLEDGED
    assert env.state.reminders.get(r_miss2)["status"] == STATUS_ACKNOWLEDGED

    # Also verify "later" snoozes missed reminders
    r_miss3 = env.state.reminders.add("water plants", timedelta(minutes=-120), now=t0)
    report = env.state.reminders.recover_on_startup(now=_Frozen.current, missed_grace_s=3600.0)
    assert [r["id"] for r in report.missed] == [r_miss3]
    env.state.threads.open(
        threads.REMINDER_ACK,
        "While I was away, you missed: water plants.",
        {"what": "water plants", "reminder_id": r_miss3, "reminder_ids": [r_miss3]},
    )
    commands.handle("later", None, env.state)
    assert env.state.reminders.get(r_miss3)["status"] == STATUS_SNOOZED


def test_recurring_preserves_aware_timezone_when_set_aware(store):
    tz = timezone(timedelta(hours=5, minutes=30))
    t0 = datetime(2026, 12, 16, 9, 0, 0, tzinfo=tz)
    rid = store.add_recurring("standup", timedelta(hours=1), now=t0)

    due_rows = store.due_items(now=t0 + timedelta(hours=1))
    assert len(due_rows) == 1
    occ_dt = datetime.fromisoformat(due_rows[0]["local_due"])
    parent_dt = datetime.fromisoformat(store.get(rid)["local_due"])
    assert occ_dt.utcoffset() == timedelta(hours=5, minutes=30)
    assert parent_dt.utcoffset() == timedelta(hours=5, minutes=30)


# ---------------------------------------------------------------------------
# 9. R2.3 production-path integration regression tests
# ---------------------------------------------------------------------------

def _noop(*_a, **_k):
    return None


def _make_runtime_rig(monkeypatch, db, tmp_path):
    """Real BrowserWorker + AgendaMixin/SpeechMixin host + ReminderStore + ThreadStore."""
    from nikki.ai.agenda import Availability
    from nikki.companion import special_days
    from nikki.core.orchestrator import Trace
    from nikki.mind import day_plan as day_plan_module, insights as insights_module
    from nikki.ui import bubble as bubble_mod

    monkeypatch.setattr(reminders, "datetime", _Frozen)
    monkeypatch.setattr(commands, "datetime", _Frozen)
    monkeypatch.setattr(command_intents, "datetime", _Frozen)
    monkeypatch.setattr(commands.history, "record", _noop)
    monkeypatch.setattr(special_days, "greet_if_special", lambda say=None: False)
    monkeypatch.setattr(bubble_mod.situation_module, "refresh", _noop)
    monkeypatch.setattr(day_plan_module, "rollover", lambda _st: [])
    monkeypatch.setattr(insights_module, "weekly_due", lambda _now: False)
    monkeypatch.setattr(bubble_mod.suggestions_module, "run_tick", _noop)

    bus = _Bus()
    r_store = ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json", db=db)
    t_store = ThreadStore(db=db)
    t_store.attach_bus(bus)
    agenda_obj = Agenda()
    agenda_obj.attach_bus(bus)

    state = SimpleNamespace(
        muted=False,
        muted_by_meeting=False,
        meeting=None,
        focus_until=None,
        bus=bus,
        level_meter=None,
        threads=t_store,
        reminders=r_store,
        agenda=agenda_obj,
        availability=Availability(),
        user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0),
        daily_life=SimpleNamespace(current_goal=None),
        affection=SimpleNamespace(last_seen=0, decay_if_ignored=_noop, record=_noop, unlocked_for=lambda _t: True),
        memory=SimpleNamespace(analyze=_noop),
        semantic_memory=SimpleNamespace(prune_stale=_noop),
        episodic_memory=SimpleNamespace(prune_old=_noop),
        journal=SimpleNamespace(prune_old=_noop),
        digests=None,
        routine=SimpleNamespace(check=_noop),
        daily_announcer=SimpleNamespace(check=_noop),
        uptime_watcher=SimpleNamespace(check=_noop),
        situation=None,
        suppress_question_for=_noop,
    )

    worker = BrowserWorker.__new__(BrowserWorker)
    worker._jobs = queue.Queue()
    worker._light_tick_lock = threading.Lock()
    worker._in_conversation = False
    worker.state = state
    worker.bus = bus
    worker.context = SimpleNamespace(focus_mode="normal", music_playing=False, poll_battery=_noop)
    worker.orchestrator = SimpleNamespace(trace=Trace(), say=_noop, perform=_noop)
    worker._suppress_question_for = _noop

    class _Host(AgendaMixin, SpeechMixin):
        def __init__(self):
            self.worker = worker
            self.mood = "content"
            self.status = "idle"
            self._is_wandering = False
            self._falling = False
            self._drag_offset = None
            self._last_ambient_speech_at = -10_000.0
            self._personality = SimpleNamespace(traits=lambda: {})
            self._agenda_retry = SimpleNamespace(isActive=lambda: False, start=lambda _ms: None)
            self._try_start_follow = _noop

        def _ambient_gate_open(self):
            return True

    host = _Host()
    return SimpleNamespace(host=host, worker=worker, state=state, store=r_store, agenda=agenda_obj, bus=bus)


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_r23_missing_tts_outcome_none_never_marks_reminder_delivered(monkeypatch, db, tmp_path):
    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    rid = rig.store.add("stretch", timedelta(minutes=1), now=_Frozen.current)

    _Frozen.current += timedelta(minutes=1)
    rig.worker._lightweight_tick()

    called = threading.Event()

    def _perform_without_outcome(*_a, **_k):
        # Deliberately leaves tts.last_outcome() == None
        called.set()

    monkeypatch.setattr(tts, "perform", _perform_without_outcome)
    rig.host._run_agenda()

    assert called.wait(timeout=3.0)
    assert _wait_for(lambda: rig.store.get(rid)["attempts"] == 1)

    row = rig.store.get(rid)
    assert row["status"] == STATUS_DUE
    assert row["delivered_at"] is None
    assert "tts_outcome_missing" in (row["last_error"] or "")
    assert rid not in rig.agenda._in_flight_reminders


def test_r23_interrupted_active_playback_followed_by_clear_interrupt_never_delivers(monkeypatch, db, tmp_path):
    import numpy as np

    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    rid = rig.store.add("stretch", timedelta(minutes=1), now=_Frozen.current)

    _Frozen.current += timedelta(minutes=1)
    rig.worker._lightweight_tick()

    class _OkModel:
        def generate(self, **_kw):
            return (np.zeros(2400, dtype=np.float32),)

    q = queue.Queue()
    playback_started = threading.Event()
    playback_release = threading.Event()

    def _fake_play(*_a, **_k):
        playback_started.set()

    def _fake_wait():
        playback_release.wait(timeout=5.0)

    def _fake_stop():
        tts._player._halt.set()
        playback_release.set()

    tts.clear_interrupt()
    monkeypatch.setattr(tts, "_queue", q)
    monkeypatch.setattr(tts, "silent", lambda: False)
    monkeypatch.setattr(tts, "voice_available", lambda: True)
    monkeypatch.setattr(tts, "_load_model", lambda: _OkModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda model: object())
    monkeypatch.setattr(tts._player, "play", _fake_play)
    monkeypatch.setattr(tts._player, "wait", _fake_wait)
    monkeypatch.setattr(tts._player, "stop", _fake_stop)
    monkeypatch.setattr(tts, "_worker_thread", None)

    try:
        rig.host._run_agenda()
        assert playback_started.wait(timeout=5.0)

        # Simulate BrowserWorker.submit_typed -> stop_speaking() + _run_job() -> clear_interrupt()
        tts.stop_speaking(source="typed")
        tts.clear_interrupt()

        assert _wait_for(lambda: rig.store.get(rid)["attempts"] == 1)
    finally:
        playback_release.set()
        tts.clear_interrupt()
        tts._player._halt.clear()
        worker_thr = tts._worker_thread
        q.put(None)
        if worker_thr is not None:
            worker_thr.join(timeout=2.0)
        tts._worker_thread = None

    row = rig.store.get(rid)
    assert row["status"] == STATUS_DUE
    assert row["delivered_at"] is None
    assert "interrupted" in (row["last_error"] or "")
    assert rid not in rig.agenda._in_flight_reminders


def test_r23_tts_playback_failure_is_retried_and_delivered_on_recovery(monkeypatch, db, tmp_path):
    import numpy as np

    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    rid = rig.store.add("stretch", timedelta(minutes=1), now=_Frozen.current)

    _Frozen.current += timedelta(minutes=1)
    rig.worker._lightweight_tick()

    class _OkModel:
        def generate(self, **_kw):
            return (np.zeros(2400, dtype=np.float32),)

    fail_playback = {"flag": True}

    def _maybe_fail_play(*_a, **_k):
        if fail_playback["flag"]:
            raise OSError("no output device")

    q = queue.Queue()
    tts.clear_interrupt()
    monkeypatch.setattr(tts, "_queue", q)
    monkeypatch.setattr(tts, "silent", lambda: False)
    monkeypatch.setattr(tts, "voice_available", lambda: True)
    monkeypatch.setattr(tts, "_load_model", lambda: _OkModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda model: object())
    monkeypatch.setattr(tts._player, "play", _maybe_fail_play)
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    monkeypatch.setattr(tts, "_worker_thread", None)

    try:
        rig.host._run_agenda()
        assert _wait_for(lambda: rig.store.get(rid)["attempts"] == 1)

        row = rig.store.get(rid)
        assert row["status"] == STATUS_DUE
        assert row["delivered_at"] is None
        assert "no output device" in (row["last_error"] or "")

        # Advance past 60s backoff and fix playback device
        fail_playback["flag"] = False
        _Frozen.current += timedelta(seconds=65)
        rig.state.threads.clear()
        rig.host._last_ambient_speech_at = -10_000.0
        rig.worker._lightweight_tick()
        assert len(rig.agenda.pending(now=_Frozen.current.timestamp())) == 1

        rig.host._run_agenda()
        assert _wait_for(lambda: rig.store.get(rid)["status"] == STATUS_DELIVERED)
        assert rig.store.get(rid)["attempts"] == 2
        assert rig.store.get(rid)["last_error"] is None
    finally:
        worker_thr = tts._worker_thread
        q.put(None)
        if worker_thr is not None:
            worker_thr.join(timeout=2.0)
        tts._worker_thread = None


def test_r23_reminder_transitioning_to_missed_while_queued_purges_stale_proposal(monkeypatch, db, tmp_path):
    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    rid = rig.store.add("stretch", timedelta(minutes=1), now=_Frozen.current)

    # User is away when reminder becomes due
    rig.state.availability._update("locked", True, now=_Frozen.current.timestamp())
    _Frozen.current += timedelta(minutes=1)
    rig.worker._lightweight_tick()
    assert [p.source for p in rig.agenda.pending(now=_Frozen.current.timestamp())] == ["reminder"]

    # Grace period elapses while still away -> sweep_due marks it missed & purges stale normal proposal
    _Frozen.current += timedelta(seconds=reminders.DEFAULT_MISSED_GRACE_S + 10)
    rig.worker._lightweight_tick()

    assert rig.store.get(rid)["status"] == STATUS_MISSED
    pending = rig.agenda.pending(now=_Frozen.current.timestamp())
    assert [p.source for p in pending] == ["missed_reminders"]

    # User returns -> only missed_reminders is spoken, never the stale normal reminder
    spoken = []
    monkeypatch.setattr(
        tts,
        "perform",
        lambda text, *_a, **_k: (spoken.append(text), setattr(tts._thread_outcome, "value", tts.SpeechOutcome(tts.OUTCOME_PLAYED))),
    )
    rig.state.availability._update("locked", False, now=_Frozen.current.timestamp())
    rig.host._run_agenda()
    assert _wait_for(lambda: len(spoken) == 1)
    assert spoken == ["While I was away, you missed: stretch."]


def test_r23_concurrent_worker_ticks_while_tts_in_flight_never_duplicate(monkeypatch, db, tmp_path):
    import numpy as np

    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    rid = rig.store.add("stretch", timedelta(minutes=1), now=_Frozen.current)

    _Frozen.current += timedelta(minutes=1)
    rig.worker._lightweight_tick()
    assert len(rig.bus.named("reminder_fired")) == 1

    class _OkModel:
        def generate(self, **_kw):
            return (np.zeros(2400, dtype=np.float32),)

    q = queue.Queue()
    playback_started = threading.Event()
    playback_release = threading.Event()

    tts.clear_interrupt()
    monkeypatch.setattr(tts, "_queue", q)
    monkeypatch.setattr(tts, "silent", lambda: False)
    monkeypatch.setattr(tts, "voice_available", lambda: True)
    monkeypatch.setattr(tts, "_load_model", lambda: _OkModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda model: object())
    monkeypatch.setattr(tts._player, "play", lambda *a, **k: playback_started.set())
    monkeypatch.setattr(tts._player, "wait", lambda: playback_release.wait(timeout=5.0))
    monkeypatch.setattr(tts, "_worker_thread", None)

    try:
        rig.host._run_agenda()
        assert playback_started.wait(timeout=5.0)
        assert rid in rig.agenda._in_flight_reminders

        # Advance time past retry backoff while TTS is STILL in flight and fire concurrent ticks
        _Frozen.current += timedelta(seconds=120)
        barrier = threading.Barrier(4)
        errors = []

        def _tick():
            barrier.wait()
            try:
                rig.worker._lightweight_tick()
            except Exception as exc:
                errors.append(exc)

        threads_list = [threading.Thread(target=_tick) for _ in range(4)]
        for t in threads_list:
            t.start()
        for t in threads_list:
            t.join(timeout=5.0)

        assert not errors
        # Must NOT have re-queued or re-emitted reminder_fired while in-flight
        assert rig.agenda.pending(now=_Frozen.current.timestamp()) == []
        assert len(rig.bus.named("reminder_fired")) == 1

        playback_release.set()
        assert _wait_for(lambda: rig.store.get(rid)["status"] == STATUS_DELIVERED)
        assert rig.store.get(rid)["attempts"] == 1
        assert rid not in rig.agenda._in_flight_reminders
    finally:
        playback_release.set()
        worker_thr = tts._worker_thread
        q.put(None)
        if worker_thr is not None:
            worker_thr.join(timeout=2.0)
        tts._worker_thread = None


def test_r23_cancellation_while_queued_in_agenda_prevents_speech(monkeypatch, db, tmp_path):
    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    r1 = rig.store.add("stretch", timedelta(minutes=1), now=_Frozen.current)
    r2 = rig.store.add("drink water", timedelta(minutes=1), now=_Frozen.current)

    rig.state.availability._update("locked", True, now=_Frozen.current.timestamp())
    _Frozen.current += timedelta(minutes=1)
    rig.worker._lightweight_tick()
    assert len(rig.agenda.pending(now=_Frozen.current.timestamp())) == 2

    # Voice cancel removes r1 from SQLite AND Agenda
    said_cmd = []
    monkeypatch.setattr(command_intents.tts, "say", lambda text, **_k: said_cmd.append(text))
    commands.handle("cancel my reminder about stretch", None, rig.state)
    assert rig.store.get(r1)["status"] == STATUS_CANCELLED
    assert [p.data["reminder_id"] for p in rig.agenda.pending(now=_Frozen.current.timestamp())] == [r2]

    # Direct store.cancel_by_id on r2 while still in Agenda is also caught before speech
    rig.store.cancel_by_id(r2, now=_Frozen.current)
    spoken = []
    monkeypatch.setattr(
        tts,
        "perform",
        lambda text, *_a, **_k: (spoken.append(text), setattr(tts._thread_outcome, "value", tts.SpeechOutcome(tts.OUTCOME_PLAYED))),
    )
    rig.state.availability._update("locked", False, now=_Frozen.current.timestamp())
    rig.host._run_agenda()
    time.sleep(0.05)

    assert spoken == []
    assert rig.state.threads.active() is None


def test_r23_snoozed_app_trigger_reminder_fires_again_after_snooze_time(monkeypatch, db, tmp_path):
    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    rid = rig.store.add_app_trigger("commit changes", "vs code", now=_Frozen.current)

    # Trigger via focused app
    for item in rig.store.check_app_trigger_items("VS Code", now=_Frozen.current):
        reminders.propose(rig.state, item["what"], reminder_id=item["id"])

    spoken = []
    done_speaking = threading.Event()

    def _ok_perform(text, *_a, **_k):
        spoken.append(text)
        tts._thread_outcome.value = tts.SpeechOutcome(tts.OUTCOME_PLAYED)
        done_speaking.set()

    monkeypatch.setattr(tts, "perform", _ok_perform)
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: None)

    rig.host._run_agenda()
    assert done_speaking.wait(timeout=3.0)
    assert _wait_for(lambda: rig.store.get(rid)["status"] == STATUS_DELIVERED)

    # Snooze for 10 minutes
    commands.handle("later", None, rig.state)
    assert rig.store.get(rid)["status"] == STATUS_SNOOZED

    # Before 10 minutes: worker tick does NOT fire it
    _Frozen.current += timedelta(minutes=5)
    rig.worker._lightweight_tick()
    assert rig.agenda.pending(now=_Frozen.current.timestamp()) == []

    # At 10 minutes: worker tick transitions snoozed app reminder -> due and delivers it
    _Frozen.current += timedelta(minutes=5)
    rig.worker._lightweight_tick()
    assert [p.data["reminder_id"] for p in rig.agenda.pending(now=_Frozen.current.timestamp())] == [rid]

    done_speaking.clear()
    rig.host._last_ambient_speech_at = -10_000.0
    rig.host._run_agenda()
    assert done_speaking.wait(timeout=3.0)
    assert _wait_for(lambda: rig.store.get(rid)["status"] == STATUS_DELIVERED)
    assert len(spoken) == 2


def test_r23_expired_agenda_proposal_pruned_before_dedupe_and_retried(monkeypatch, db, tmp_path):
    _Frozen.current = datetime(2026, 12, 16, 16, 0, 0)
    rig = _make_runtime_rig(monkeypatch, db, tmp_path)
    rid = rig.store.add_app_trigger("commit changes", "vs code", now=_Frozen.current)

    # Propose with a wall-clock timestamp that has ALREADY expired relative to later time.time()
    fake_now = [1000.0]
    monkeypatch.setattr(agenda_mod.time, "time", lambda: fake_now[0])
    for item in rig.store.check_app_trigger_items("vs code", now=_Frozen.current):
        reminders.propose(rig.state, item["what"], reminder_id=item["id"])
    assert len(rig.agenda._pending) == 1

    # Advance past TTL (12h) WITHOUT calling agenda.pending() first, and past retry backoff
    fake_now[0] = 1000.0 + reminders._REMINDER_TTL_S + 10.0
    _Frozen.current += timedelta(seconds=120)

    # _lightweight_tick() -> sweep_due() -> reminders.propose() -> Agenda.propose() must prune expired & accept retry
    rig.worker._lightweight_tick()
    pending = rig.agenda.pending(now=fake_now[0])
    assert len(pending) == 1
    assert pending[0].data["reminder_id"] == rid
    assert rig.agenda.stats["expired"] >= 1

    spoken = []
    done_speaking = threading.Event()
    monkeypatch.setattr(
        tts,
        "perform",
        lambda text, *_a, **_k: (
            spoken.append(text),
            setattr(tts._thread_outcome, "value", tts.SpeechOutcome(tts.OUTCOME_PLAYED)),
            done_speaking.set(),
        ),
    )
    rig.host._run_agenda()
    assert done_speaking.wait(timeout=3.0)
    assert _wait_for(lambda: rig.store.get(rid)["status"] == STATUS_DELIVERED)
    assert spoken == ["Reminder: commit changes."]
