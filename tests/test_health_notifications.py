"""Regression tests for P7-R3-05 background failure & recovery notifications."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from nikki.core import health_notifications as hn
from nikki.core.lifecycle import Lifecycle, State
from nikki.ui import bubble, ui_toast


class _Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _Recorder:
    def __init__(self, *, result: bool = True, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str, str, str, int]] = []
        self.result = result
        self.error = error

    def __call__(self, title: str, text: str, icon: str, tone: str, ms: int) -> bool:
        if self.error is not None:
            raise self.error
        self.calls.append((title, text, icon, tone, ms))
        return self.result


def _make_monitor(
    lc: Lifecycle | None = None,
    *,
    notifier: _Recorder | None = None,
    clock: _Clock | None = None,
    enabled: bool = True,
    busy: bool = False,
    cooldown_s: float = 300.0,
    failure_threshold: int = 3,
    retry_backoff_s: float = 15.0,
):
    lc = lc or Lifecycle()
    notifier = notifier or _Recorder()
    clock = clock or _Clock()
    monitor = hn.HealthNotificationMonitor(
        snapshot_getter=lc.snapshot,
        notifier=notifier,
        is_enabled=lambda: enabled,
        is_busy=lambda: busy,
        cooldown_s=cooldown_s,
        failure_threshold=failure_threshold,
        retry_backoff_s=retry_backoff_s,
        clock=clock,
        lifecycle_instance=lc,
    )
    return monitor, lc, notifier, clock


# 1. Background component failure detection
def test_background_component_failure_detection():
    monitor, lc, rec, _clock = _make_monitor()
    lc.set("application", State.RUNNING)
    lc.set("worker", State.RUNNING)
    assert monitor.check_now() == 0
    assert rec.calls == []

    lc.set("worker", State.FAILED, error=RuntimeError("internal crash"))
    assert monitor.check_now() == 1
    assert len(rec.calls) == 1
    title, text, icon, tone, ms = rec.calls[0]
    assert title == "Background worker failed"
    assert "Nikki Hub" in text
    assert icon == "warning"
    assert tone == "red"
    assert ms > 0
    assert "internal crash" not in text


# 2. Degraded-state notifications
def test_degraded_state_notification_and_escalation():
    monitor, lc, rec, _clock = _make_monitor()
    lc.set("local_model", State.DEGRADED, error=TimeoutError("slow"))
    assert monitor.check_now() == 1
    title, text, icon, tone, _ms = rec.calls[0]
    assert title == "Local AI model degraded"
    assert "having trouble" in text
    assert icon == "warning"
    assert tone == "orange"

    # Escalation degraded -> failed notifies right away as a worse state.
    lc.set("local_model", State.FAILED, error=RuntimeError("stopped"))
    assert monitor.check_now() == 1
    assert rec.calls[1][0] == "Local AI model failed"
    assert rec.calls[1][3] == "red"

    # Dropping back from failed -> degraded does NOT send a premature recovery toast.
    lc.set("local_model", State.DEGRADED)
    assert monitor.check_now() == 0
    assert len(rec.calls) == 2


# 3. Successful recovery notifications
def test_successful_recovery_notification():
    monitor, lc, rec, _clock = _make_monitor()
    lc.set("scheduler", State.FAILED, error=RuntimeError("db lock"))
    assert monitor.check_now() == 1
    assert rec.calls[0][0] == "Reminder scheduler failed"

    lc.set("scheduler", State.RUNNING)
    assert monitor.check_now() == 1
    title, text, icon, tone, _ms = rec.calls[1]
    assert title == "Reminder scheduler recovered"
    assert "working normally" in text
    assert icon == "check"
    assert tone == "green"


# 4. Duplicate notification prevention
def test_duplicate_notification_prevention():
    monitor, lc, rec, clock = _make_monitor(cooldown_s=300.0)
    lc.set("worker", State.FAILED, error=RuntimeError("first"))
    assert monitor.check_now() == 1

    # Repeated checks and repeated failure reports of the same state must not spam.
    assert monitor.check_now() == 0
    lc.set("worker", State.FAILED, error=RuntimeError("second"))
    assert monitor.check_now() == 0
    clock.advance(600.0)
    assert monitor.check_now() == 0
    assert len(rec.calls) == 1

    # After recovery, a fresh failure after cooldown notifies again.
    lc.set("worker", State.RUNNING)
    assert monitor.check_now() == 1
    assert rec.calls[1][0] == "Background worker recovered"
    clock.advance(301.0)
    lc.set("worker", State.FAILED, error=RuntimeError("new outage"))
    assert monitor.check_now() == 1
    assert rec.calls[2][0] == "Background worker failed"


# 5. Rapid failure/recovery transitions (flapping suppression)
def test_rapid_failure_recovery_transitions_suppressed_by_cooldown():
    monitor, lc, rec, clock = _make_monitor(cooldown_s=300.0)

    lc.set("worker", State.FAILED)
    assert monitor.check_now() == 1
    assert rec.calls[0][0] == "Background worker failed"

    clock.advance(1.0)
    lc.set("worker", State.RUNNING)
    assert monitor.check_now() == 1
    assert rec.calls[1][0] == "Background worker recovered"

    # Rapid flapping within cooldown must not spam additional failure/recovery toasts.
    for _ in range(5):
        clock.advance(2.0)
        lc.set("worker", State.FAILED)
        assert monitor.check_now() == 0
        clock.advance(2.0)
        lc.set("worker", State.RUNNING)
        assert monitor.check_now() == 0

    assert len(rec.calls) == 2

    # If it fails and stays down past cooldown, one alert is delivered.
    lc.set("worker", State.FAILED)
    assert monitor.check_now() == 0
    clock.advance(305.0)
    assert monitor.check_now() == 1
    assert rec.calls[2][0] == "Background worker failed"


# 6. Missing lifecycle information
@pytest.mark.parametrize(
    "bad_getter",
    [
        lambda: None,
        lambda: {},
        lambda: "invalid",
        lambda: {"unrelated": 123},
        lambda: (_ for _ in ()).throw(RuntimeError("SECRET_GETTER_ERROR")),
    ],
)
def test_missing_or_failing_lifecycle_information(bad_getter):
    rec = _Recorder()
    monitor = hn.HealthNotificationMonitor(snapshot_getter=bad_getter, notifier=rec)
    assert monitor.check_now() == 0
    assert rec.calls == []


# 7. Notification preference disabled
def test_notification_preference_disabled(monkeypatch):
    lc = Lifecycle()
    rec = _Recorder()
    clock = _Clock()
    monitor = hn.HealthNotificationMonitor(snapshot_getter=lc.snapshot, notifier=rec, clock=clock)

    monkeypatch.setenv("NIKKI_HEALTH_NOTIFICATIONS", "false")
    lc.set("worker", State.FAILED)
    assert monitor.check_now() == 0
    assert rec.calls == []

    # Re-enabling does not replay stale suppressed alerts that happened while disabled,
    # unless a fresh check observes the component still failing.
    monkeypatch.setenv("NIKKI_HEALTH_NOTIFICATIONS", "true")
    lc.set("worker", State.RUNNING)
    assert monitor.check_now() == 0
    assert rec.calls == []

    lc.set("scheduler", State.FAILED)
    assert monitor.check_now() == 1
    assert rec.calls[0][0] == "Reminder scheduler failed"


# 8. Active conversation handling (deferral & cancellation if recovered before idle)
def test_active_conversation_defers_notifications():
    lc = Lifecycle()
    rec = _Recorder()
    clock = _Clock()
    busy_flag = {"busy": True}
    monitor = hn.HealthNotificationMonitor(
        snapshot_getter=lc.snapshot,
        notifier=rec,
        is_busy=lambda: busy_flag["busy"],
        clock=clock,
    )

    lc.set("worker", State.FAILED)
    assert monitor.check_now() == 0
    assert rec.calls == []

    # Once conversation finishes, the queued failure toast is delivered.
    busy_flag["busy"] = False
    assert monitor.check_now() == 1
    assert rec.calls[0][0] == "Background worker failed"

    # If a component fails AND recovers during an active conversation, neither fires.
    busy_flag["busy"] = True
    lc.set("local_model", State.DEGRADED)
    assert monitor.check_now() == 0
    lc.set("local_model", State.RUNNING)
    assert monitor.check_now() == 0
    busy_flag["busy"] = False
    assert monitor.check_now() == 0
    assert len(rec.calls) == 1


def test_should_defer_for_worker_respects_conversation_and_quiet_states():
    base_state = SimpleNamespace(
        muted=False,
        muted_by_meeting=False,
        meeting=None,
        focus_until=None,
        focus_mode=None,
        context=None,
        situation=None,
        availability=None,
    )
    quiet_tts = SimpleNamespace(is_speaking=lambda: False, is_busy=lambda: False)
    worker = SimpleNamespace(_in_conversation=False, _listening=False, _typed_pending=lambda: False, state=base_state)
    assert hn.should_defer_for_worker(worker, tts_mod=quiet_tts) is False

    assert hn.should_defer_for_worker(
        SimpleNamespace(_in_conversation=True, _listening=False, state=base_state), tts_mod=quiet_tts
    ) is True
    assert hn.should_defer_for_worker(
        SimpleNamespace(_in_conversation=False, _listening=True, state=base_state), tts_mod=quiet_tts
    ) is True
    assert hn.should_defer_for_worker(
        SimpleNamespace(_in_conversation=False, _listening=False, _typed_pending=lambda: True, state=base_state),
        tts_mod=quiet_tts,
    ) is True
    assert hn.should_defer_for_worker(
        worker, tts_mod=SimpleNamespace(is_speaking=lambda: True, is_busy=lambda: False)
    ) is True
    assert hn.should_defer_for_worker(
        SimpleNamespace(_in_conversation=False, _listening=False, state=SimpleNamespace(muted=True)),
        tts_mod=quiet_tts,
    ) is True
    assert hn.should_defer_for_worker(
        SimpleNamespace(_in_conversation=False, _listening=False, state=SimpleNamespace(meeting="standup")),
        tts_mod=quiet_tts,
    ) is True
    future = datetime.now() + timedelta(minutes=10)
    assert hn.should_defer_for_worker(
        SimpleNamespace(_in_conversation=False, _listening=False, state=SimpleNamespace(focus_until=future)),
        tts_mod=quiet_tts,
    ) is True
    assert hn.should_defer_for_worker(
        SimpleNamespace(_in_conversation=False, _listening=False, state=SimpleNamespace(focus_mode="fullscreen")),
        tts_mod=quiet_tts,
    ) is True
    assert hn.should_defer_for_worker(
        SimpleNamespace(
            _in_conversation=False,
            _listening=False,
            state=SimpleNamespace(situation=SimpleNamespace(focus_state="deep")),
        ),
        tts_mod=quiet_tts,
    ) is True
    assert hn.should_defer_for_worker(
        SimpleNamespace(
            _in_conversation=False,
            _listening=False,
            state=SimpleNamespace(availability=SimpleNamespace(away=True)),
        ),
        tts_mod=quiet_tts,
    ) is True


# 9. Notification delivery failures
def test_notification_delivery_failure_retries_cleanly():
    lc = Lifecycle()
    clock = _Clock()
    rec = _Recorder(error=RuntimeError("toast backend crashed"))
    monitor = hn.HealthNotificationMonitor(
        snapshot_getter=lc.snapshot,
        notifier=rec,
        clock=clock,
        retry_backoff_s=15.0,
    )

    lc.set("worker", State.FAILED)
    # Must never raise on delivery exception.
    assert monitor.check_now() == 0
    # Backoff prevents immediate tight retry.
    assert monitor.check_now() == 0

    # After backoff and delivery recovery, the pending alert is delivered once.
    rec.error = None
    clock.advance(16.0)
    assert monitor.check_now() == 1
    assert rec.calls[0][0] == "Background worker failed"

    # Returning False (e.g. ui_toast not installed yet) keeps alert pending without backoff.
    rec.result = False
    lc.set("scheduler", State.FAILED)
    assert monitor.check_now() == 0
    rec.result = True
    assert monitor.check_now() == 1
    assert rec.calls[1][0] == "Reminder scheduler failed"


# 10. Sensitive information redaction
def test_sensitive_information_redaction():
    secret_key = "sk-proj-TestSecretKeyValue1234567890"
    secret_pw = "password=SuperSecretPass123"
    monitor, lc, rec, _clock = _make_monitor()
    raw_snap = {
        "overall": State.DEGRADED,
        "components": {
            f"bad id {secret_key}\nTraceback (most recent call last)": {"state": "failed"},
            "worker": {"state": "failed"},
        },
        "failed": (f"token={secret_pw}", "worker"),
        "degraded": (),
    }
    monitor._snapshot_getter = lambda: raw_snap
    assert monitor.check_now() == 2
    combined = " ".join(f"{t} {b}" for t, b, *_ in rec.calls)
    assert secret_key not in combined
    assert "SuperSecretPass123" not in combined
    assert "Traceback" not in combined
    assert "\n" not in combined

    cleaned = hn.sanitize_text(f"err {secret_key} {secret_pw}\nline2", max_len=200)
    assert secret_key not in cleaned
    assert "SuperSecretPass123" not in cleaned
    assert "\n" not in cleaned


# 11. Background thread lifecycle
def test_background_thread_lifecycle_prevents_duplicates():
    started = threading.Event()
    checks = 0

    def snapshot():
        nonlocal checks
        checks += 1
        started.set()
        return {"overall": State.RUNNING, "components": {}}

    monitor = hn.HealthNotificationMonitor(snapshot_getter=snapshot, interval_s=10.0)
    try:
        assert monitor.start() is True
        assert started.wait(timeout=2.0)
        first_thread = monitor._thread
        assert monitor.is_running() is True
        assert monitor.start() is False
        assert monitor._thread is first_thread
        assert checks >= 1
    finally:
        monitor.stop(timeout=2.0)
    assert monitor.is_running() is False


# 12. Shutdown behaviour
def test_shutdown_behaviour_is_idempotent(monkeypatch):
    monkeypatch.setattr(hn, "_SINGLETON", None)
    ready = threading.Event()
    mon = hn.HealthNotificationMonitor(
        snapshot_getter=lambda: (ready.set(), {"overall": State.RUNNING, "components": {}})[1],
        interval_s=30.0,
    )
    monkeypatch.setattr(hn, "_SINGLETON", mon)

    hn.start_monitor()
    assert ready.wait(timeout=2.0)
    assert mon.is_running() is True

    hn.stop_monitor(timeout=2.0)
    assert mon.is_running() is False
    # Repeated shutdown calls are safe no-ops.
    hn.stop_monitor(timeout=1.0)
    mon.stop(timeout=1.0)
    assert mon.is_running() is False


# 13. Existing notification compatibility (ui_toast integration)
def test_existing_ui_toast_compatibility():
    app = QApplication.instance() or QApplication([])
    for t in list(ui_toast._shown):
        t.close()
    old_poster = ui_toast._poster
    ui_toast._poster = None
    try:
        lc = Lifecycle()
        monitor = hn.HealthNotificationMonitor(snapshot_getter=lc.snapshot)
        lc.set("worker", State.FAILED, error=RuntimeError("boom"))

        # Before ui_toast.install(), delivery returns False cleanly and stays pending.
        assert monitor.check_now() == 0
        ui_toast.install()
        assert monitor.check_now() == 1
        app.processEvents()
        assert [t.title.text() for t in ui_toast._shown] == ["Background worker failed"]
    finally:
        for t in list(ui_toast._shown):
            t.close()
        ui_toast._poster = old_poster


# 14. Multiple component failures (grouped burst protection)
def test_multiple_component_failures_are_grouped():
    monitor, lc, rec, _clock = _make_monitor()
    for cid in ("worker", "scheduler", "local_model", "browser"):
        lc.set(cid, State.FAILED)

    # 4 simultaneous failures collapse into ONE grouped toast.
    assert monitor.check_now() == 1
    assert len(rec.calls) == 1
    title, text, icon, tone, _ms = rec.calls[0]
    assert title == "4 background components failed"
    assert "(+1 more)" in text
    assert icon == "warning"
    assert tone == "red"

    # Next cycle does not re-notify any of the 4.
    assert monitor.check_now() == 0

    # All 4 recovering simultaneously also collapse into ONE recovery toast.
    for cid in ("worker", "scheduler", "local_model", "browser"):
        lc.set(cid, State.RUNNING)
    assert monitor.check_now() == 1
    assert rec.calls[1][0] == "4 background components recovered"
    assert rec.calls[1][3] == "green"


# 15. Repeated monitoring cycles & _background_step threshold (R3-05)
def test_repeated_monitoring_cycles_and_background_step_threshold(monkeypatch):
    monitor, lc, rec, _clock = _make_monitor(failure_threshold=3)
    monkeypatch.setattr(hn, "_SINGLETON", monitor)

    # Wire bubble._background_step to use the test lifecycle instance via monkeypatch.
    monkeypatch.setattr(bubble, "lifecycle", lc)

    def fail():
        raise RuntimeError("SECRET_STEP_ERR")

    # First two transient failures log without alerting the user.
    assert bubble._background_step("due", fail) is None
    assert monitor.check_now() == 0
    assert bubble._background_step("due", fail) is None
    assert monitor.check_now() == 0
    assert rec.calls == []

    # Third consecutive failure marks lifecycle DEGRADED and emits one rate-limited toast.
    assert bubble._background_step("due", fail) is None
    assert lc.get("reminder_due").state == State.DEGRADED
    assert len(rec.calls) == 1
    assert rec.calls[0][0] == "Reminder check degraded"
    assert "SECRET_STEP_ERR" not in rec.calls[0][1]

    # Repeated cycles and failures do not emit duplicates.
    for _ in range(10):
        assert bubble._background_step("due", fail) is None
        assert monitor.check_now() == 0
    assert len(rec.calls) == 1

    # Next successful step resets counter and emits one recovery toast.
    assert bubble._background_step("due", lambda: ["item"]) == ["item"]
    assert len(rec.calls) == 2
    assert rec.calls[1][0] == "Reminder check recovered"

    # A single later failure does not trigger an alert again (counter reset).
    assert bubble._background_step("due", fail) is None
    assert monitor.check_now() == 0
    assert len(rec.calls) == 2
