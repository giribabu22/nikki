"""R2.5. All scheduling decisions use injected instants or virtual waits."""
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from nikki.companion import reminders
from nikki.core.db import Database
from nikki.core.orchestrator import ReminderScheduler
from nikki.ui.bubble import BrowserWorker

UTC = timezone.utc
NOW = datetime(2026, 3, 7, 9, tzinfo=UTC)
NY = ZoneInfo("America/New_York")


@pytest.fixture
def store(tmp_path):
    with closing(Database(tmp_path / "test.db")) as db:
        yield reminders.ReminderStore(path=tmp_path / "legacy.json", db=db)


def test_scheduler_serial_restart_and_delayed_tick(monkeypatch):
    clock = [0]
    calls = []
    waits = []

    def tick(*, maintenance):
        calls.append(maintenance)
        if len(calls) == 1:
            clock[0] += 45
            raise RuntimeError("delayed")

    scheduler = ReminderScheduler(tick)
    monkeypatch.setattr("nikki.core.orchestrator.time", SimpleNamespace(monotonic=lambda: clock[0]))

    def wait(seconds):
        waits.append(seconds)
        clock[0] += seconds
        if len(waits) == 3:
            scheduler._stop.set()

    monkeypatch.setattr(scheduler._stop, "wait", wait)
    scheduler._run()
    assert waits == [0.1, 1, 1]
    assert calls == [True, True, False]


def test_single_worker_and_shutdown():
    import threading

    ready = threading.Event()

    def tick(**kwargs):
        ready.set()
        scheduler._stop.wait()

    scheduler = ReminderScheduler(tick)
    for _ in range(2):
        ready.clear()
        assert scheduler.start()
        try:
            assert ready.wait(timeout=2)
            assert not scheduler.start()
        finally:
            scheduler.stop()
        assert not scheduler._thread.is_alive()


def test_new_deadline_and_coalesced_delay(store):
    assert store.poll_due(now=NOW) == []
    rid = store.add("tea", timedelta(seconds=2), now=NOW)
    assert not store.poll_due(now=NOW + timedelta(seconds=1))
    assert store.poll_due(now=NOW + timedelta(seconds=2))[0]["id"] == rid
    parent = store.add_recurring("rest", timedelta(seconds=5), now=NOW)
    late = NOW + timedelta(seconds=121)
    item, = store.due_items(now=late)
    assert item["original_due_at"] == NOW.timestamp() + 120
    assert store.get(parent)["due_at"] == NOW.timestamp() + 125
    assert not store.due_items(now=late)


@pytest.mark.parametrize("jump", [7200, -7200])
def test_clock_jump_across_connections(store, jump, monkeypatch):
    origin = [100]
    monkeypatch.setattr(reminders, "_clock_origin", lambda: origin[0])
    lease, retry = [store.add(name, timedelta(), now=NOW) for name in ("lease", "retry")]
    timer = store.add("timer", timedelta(minutes=1), now=NOW)
    store.due_items(now=NOW)
    claim = store.claim_delivery([lease], now=NOW)
    store.record_delivery_failure(retry, "failure", now=NOW)
    origin[0] += jump
    shifted = NOW + timedelta(seconds=jump)
    with closing(Database(store._db.path)) as db:
        other = reminders.ReminderStore(db=db, path=store._path)
        other.recovery_tick(now=shifted)
        assert not store.due_items(now=shifted)
        assert not other.due_for_retry(now=shifted)
        assert store.due_items(now=shifted + timedelta(seconds=60))[0]["id"] == timer
        assert [r["id"] for r in other.due_for_retry(now=shifted + timedelta(seconds=61))] == [retry]
        assert store.start_playback(claim, now=shifted + timedelta(seconds=299))
        assert other.recovery_tick(now=shifted + timedelta(seconds=301)).uncertain
    assert store.get(retry)["last_attempt_at"] == NOW.timestamp()


@pytest.mark.parametrize("restart", [False, True])
def test_travel_preserves_wall_and_fixed_instants(tmp_path, restart):
    path = tmp_path / "travel.db"
    with ExitStack() as stack:
        db = stack.enter_context(closing(Database(path)))
        store = reminders.ReminderStore(db=db, path=tmp_path / "old.json")
        wall = datetime(2026, 3, 8, 9)
        local = store.add_at("local", wall, now=NOW, request_id="one")
        fixed = store.add_at("utc", wall.replace(tzinfo=UTC), now=NOW)
        assert reminders.parse_when("tomorrow at 9 am UTC", now=NOW).fixed_instant
        assert not store.poll_due(now=NOW)
        if restart:
            db.close()
            db = stack.enter_context(closing(Database(path)))
            store = reminders.ReminderStore(db=db, path=tmp_path / "old.json")
        travel = NOW.astimezone(NY)
        if restart:
            store.recover_on_startup(now=travel)
        else:
            store.poll_due(now=travel)
        assert store.get(local)["due_at"] == wall.replace(tzinfo=NY).timestamp()
        assert store.get(fixed)["due_at"] == wall.replace(tzinfo=UTC).timestamp()
        assert store.add_at("local", wall, now=travel, request_id="one") == local
        assert [r["id"] for r in store.due_items(now=wall.replace(tzinfo=UTC).astimezone(NY))] == [fixed]


@pytest.mark.parametrize("month,day,hour", [(3, 8, 2), (11, 1, 1)])
def test_gap_or_fold_never_silently_normalized(store, caplog, month, day, hour):
    wall = datetime(2026, month, day, hour, 30)
    start = (wall - timedelta(days=1)).replace(tzinfo=NY)
    with pytest.raises(ValueError):
        store.add_at("unsafe", wall, now=start)
    rid = store.add_at("travel", wall, now=NOW)
    parent = store.add_recurring("daily", timedelta(days=1), now=start)
    assert not store.due_items(now=start + timedelta(days=1, hours=2))
    assert store.get(rid)["last_error"] == "invalid_calendar_time"
    assert store.get(parent)["due_at"] == (start + timedelta(days=2)).timestamp()
    assert "reminder_invalid_wall_time" in caplog.text


@pytest.mark.parametrize("days", [1, 7])
@pytest.mark.parametrize("boundary", [datetime(2026, 3, 8, 9, tzinfo=NY), datetime(2026, 11, 1, 9, tzinfo=NY)])
def test_calendar_series_across_dst(store, days, boundary):
    step = timedelta(days=days)
    parent = store.add_recurring("stretch", step, now=boundary - 2 * step)
    store.due_items(now=boundary - step)
    assert store.get(parent)["due_at"] == boundary.timestamp()
    report = store.recover_on_startup(now=boundary)
    assert any(row["parent_id"] == parent and row["due_at"] == boundary.timestamp() for row in report.to_deliver)
    assert store.get(parent)["due_at"] == (boundary + step).timestamp()
    assert not store.due_items(now=boundary)


@pytest.mark.parametrize("start", [datetime(2026, 3, 8, 1, 55, tzinfo=NY), datetime(2026, 11, 1, 1, 55, tzinfo=NY)])
def test_snooze_elapsed_across_dst(store, start):
    rid = store.add("rest", timedelta(), now=start)
    store.due_items(now=start)
    store.snooze(rid, 10, now=start)
    assert store.get(rid)["due_at"] == start.timestamp() + 600
    assert store.due_items(now=datetime.fromtimestamp(start.timestamp() + 600, NY))[0]["id"] == rid


def test_explicit_utc_survives_both_folds():
    start = datetime(2026, 10, 31, 9, tzinfo=NY)
    early = reminders.parse_when("tomorrow at 05:30 UTC", now=start)
    late = reminders.parse_when("tomorrow at 06:30 UTC", now=start)
    assert early.due_at.hour == late.due_at.hour == 1
    assert late.fixed_instant.timestamp() - early.fixed_instant.timestamp() == 3600


def test_weekly_and_elapsed_day(store):
    assert reminders.parse_recurring_reminder("remind me every week to rest") == ("rest", timedelta(days=7))
    assert reminders.is_calendar_repeat("every day")
    assert not reminders.is_calendar_repeat("every 24 hours")
    start = NOW.astimezone(NY)
    rid = store.add_recurring("elapsed", timedelta(hours=24), now=start, calendar=False)
    assert store.get(rid)["due_at"] == start.timestamp() + 86400


def test_app_activation_after_delay_and_restart(store):
    rid = store.add_app_trigger("review", "editor", now=NOW)
    later = NOW + timedelta(days=90)
    item, = store.check_app_trigger_items("EDITOR", now=later)
    assert item["triggered_at"] == item["due_at"] == later.timestamp()
    reopened = reminders.ReminderStore(db=store._db, path=store._path)
    assert not reopened.check_app_trigger_items("editor", now=later + timedelta(seconds=1))
    assert reopened.recover_on_startup(now=later).to_deliver[0]["id"] == rid
    assert reopened.get(rid)["triggered_at"] == later.timestamp()


def test_unavailable_calendar_rules_hold_only_local_deadlines(store, monkeypatch):
    wall = datetime(2026, 3, 7, 10)
    local = store.add_at("local", wall, now=NOW)
    fixed = store.add_at("fixed", wall.replace(tzinfo=UTC), now=NOW)
    later = NOW + timedelta(hours=1)
    with monkeypatch.context() as patch:
        patch.setattr(reminders, "_resolve_wall", lambda *args: None)
        assert [row["id"] for row in store.due_items(now=later)] == [fixed]
        assert store.get(local)["last_error"] == "invalid_calendar_time"
    assert [row["id"] for row in store.due_items(now=later)] == [local]


def test_background_failure_isolation(monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise RuntimeError("broken")

    proposed = []

    def propose(state, what, **kwargs):
        if what == "bad":
            fail()
        proposed.append(what)

    monkeypatch.setattr(reminders, "propose", propose)
    worker = BrowserWorker.__new__(BrowserWorker)
    worker.state = SimpleNamespace(reminders=SimpleNamespace(
        recovery_tick=fail, due_items=lambda: [{"what": "bad"}, {"what": "good"}], sweep_due=fail))
    worker.bus = SimpleNamespace(publish=fail)
    with pytest.raises(RuntimeError):
        worker._lightweight_tick()
    assert proposed == ["good"]
    assert {"recovery", "retry", "reminder_agenda"} <= {getattr(r, "stage", "") for r in caplog.records}
