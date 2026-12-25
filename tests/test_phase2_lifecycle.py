from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from nikki.core.lifecycle import Lifecycle, State, lifecycle
from nikki.ui.bubble import BrowserWorker


def test_stale_completion_cannot_override_restart():
    health = Lifecycle()
    with health.operation("worker", State.INITIALIZING, State.RUNNING):
        health.set("worker", State.STOPPED)
    assert health.get("worker").state == State.STOPPED
    for _ in range(3):
        with health.operation("worker", State.INITIALIZING, State.RUNNING):
            pass
        assert health.get("worker").last_success
        with health.operation("worker", State.STOPPING, State.STOPPED):
            pass
    assert health.get("worker").state == State.STOPPED


@pytest.mark.parametrize("error", [RuntimeError, SystemExit])
def test_failure_and_recovery(error):
    health = Lifecycle()
    health.set("application", State.RUNNING)
    with pytest.raises(error), health.operation("model", State.INITIALIZING):
        raise error("SECRET")
    assert health.snapshot()["overall"] == State.DEGRADED
    assert "SECRET" not in repr(health.snapshot())
    with health.operation("model", State.RECOVERING):
        assert "model" in health.snapshot()["running"]
    assert health.get("model").recovery == "recovered"
    assert not health.get("model").last_error


def test_concurrent_order():
    health = Lifecycle()
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: health.set(str(i % 8), State.BUSY), range(700)))
    status = health.snapshot()
    assert len(status["running"]) == 8
    assert [e.revision for e in status["events"]] == list(range(189, 701))


def test_real_startup_recovery_failure_is_visible(monkeypatch):
    worker = BrowserWorker.__new__(BrowserWorker)
    store = SimpleNamespace(recover_on_startup=lambda: 1 / 0)
    worker.state = SimpleNamespace(reminders=store)
    worker._recover_reminders_on_startup()
    assert lifecycle.get("startup_recovery").state == State.FAILED
    store.recover_on_startup = lambda: SimpleNamespace(missed=[], to_deliver=[])
    monkeypatch.setattr(BrowserWorker, "_restore_reminder_ack", lambda *a, **kw: None)
    worker._recover_reminders_on_startup()
    assert lifecycle.get("startup_recovery").recovery == "recovered"


def test_worker_termination_after_initialization(monkeypatch):
    worker = BrowserWorker.__new__(BrowserWorker)

    def crash():
        lifecycle.set("worker", State.RUNNING)
        raise RuntimeError("private")

    monkeypatch.setattr(worker, "_worker_loop", crash)
    with pytest.raises(RuntimeError):
        worker._run()
    assert lifecycle.get("worker").state == State.FAILED
    monkeypatch.setattr(worker, "_worker_loop", lambda: None)
    worker._run()
    assert lifecycle.get("worker").state == State.STOPPED
