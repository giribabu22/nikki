import ast
import logging
import threading
from pathlib import Path

import pytest

from nikki.core import warmup_scheduler
from nikki.core.warmup_scheduler import WarmupScheduler, WarmupStage

ROOT = Path(__file__).resolve().parent.parent


def test_stages_run_sequentially_on_single_daemon_thread():
    order = []
    threads = []
    active = 0
    max_active = 0
    lock = threading.Lock()

    def make_stage(label: str):
        def _run():
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            try:
                order.append(label)
                threads.append(threading.current_thread())
            finally:
                with lock:
                    active -= 1

        return _run

    sched = WarmupScheduler()
    sched.add(WarmupStage("speech", make_stage("speech")))
    sched.add(WarmupStage("brain_setup", make_stage("brain_setup")))
    sched.add(WarmupStage("router", make_stage("router")))

    assert sched.start() is True
    assert sched.wait(5) is True

    assert order == ["speech", "brain_setup", "router"]
    assert max_active == 1
    assert len({t.ident for t in threads}) == 1
    assert threads[0].name == "nikki-warmup"
    assert threads[0].daemon is True

    snap = sched.snapshot()
    assert snap["state"] == "completed"
    assert snap["cancelled"] is False
    for name in ("speech", "brain_setup", "router"):
        assert snap["stages"][name]["status"] == "done"
        assert snap["stages"][name]["duration_ms"] is not None
        assert snap["stages"][name]["error"] is None


def test_start_is_idempotent_under_concurrent_calls():
    entered = threading.Event()
    release = threading.Event()
    runs = []

    def slow():
        runs.append(threading.current_thread().ident)
        entered.set()
        release.wait(5)

    sched = WarmupScheduler()
    sched.add(WarmupStage("slow", slow))

    results = []
    res_lock = threading.Lock()

    def caller():
        started = sched.start()
        with res_lock:
            results.append(started)

    threads = [threading.Thread(target=caller) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)

    assert entered.wait(5)
    assert results.count(True) == 1
    assert results.count(False) == 7
    assert sched.start() is False

    release.set()
    assert sched.wait(5) is True
    assert sched.start() is False
    assert len(runs) == 1


def test_cancel_before_start_prevents_execution():
    called = []
    sched = WarmupScheduler()
    sched.add(WarmupStage("speech", lambda: called.append("speech")))
    sched.add(WarmupStage("router", lambda: called.append("router")))

    sched.cancel()
    assert sched.start() is False
    assert sched.wait(1) is True
    assert called == []

    snap = sched.snapshot()
    assert snap["state"] == "cancelled"
    assert snap["cancelled"] is True
    assert snap["stages"]["speech"]["status"] == "cancelled"
    assert snap["stages"]["router"]["status"] == "cancelled"


def test_cancel_during_stage_stops_pending_stages():
    entered = threading.Event()
    release = threading.Event()
    ran = []

    def first():
        ran.append("first")
        entered.set()
        release.wait(5)

    sched = WarmupScheduler()
    sched.add(WarmupStage("first", first))
    sched.add(WarmupStage("second", lambda: ran.append("second")))
    sched.add(WarmupStage("third", lambda: ran.append("third")))

    assert sched.start() is True
    assert entered.wait(5)
    sched.cancel()
    release.set()
    assert sched.wait(5) is True

    assert ran == ["first"]
    snap = sched.snapshot()
    assert snap["state"] == "cancelled"
    assert snap["stages"]["first"]["status"] == "done"
    assert snap["stages"]["second"]["status"] == "cancelled"
    assert snap["stages"]["third"]["status"] == "cancelled"


def test_stage_exception_is_recorded_without_secrets_and_later_stages_run(caplog):
    ran = []

    def boom():
        ran.append("boom")
        raise RuntimeError("super-secret-token-123")

    sched = WarmupScheduler()
    sched.add(WarmupStage("first", boom))
    sched.add(WarmupStage("second", lambda: ran.append("second")))

    with caplog.at_level(logging.WARNING, logger="nikki.warmup"):
        assert sched.start() is True
        assert sched.wait(5) is True

    assert ran == ["boom", "second"]
    snap = sched.snapshot()
    assert snap["state"] == "completed"
    assert snap["stages"]["first"]["status"] == "failed"
    assert snap["stages"]["first"]["error"] == "RuntimeError"
    assert "super-secret-token-123" not in repr(snap)
    assert "super-secret-token-123" not in caplog.text
    assert snap["stages"]["second"]["status"] == "done"


def test_skip_if_profile_based_skipping():
    ran = []
    profile = {"name": "low"}

    sched = WarmupScheduler()
    sched.add(WarmupStage("speech", lambda: ran.append("speech")))
    sched.add(
        WarmupStage(
            "router",
            lambda: ran.append("router"),
            skip_if=lambda: profile["name"] == "low",
        )
    )

    assert sched.start() is True
    assert sched.wait(5) is True
    assert ran == ["speech"]
    snap = sched.snapshot()
    assert snap["stages"]["speech"]["status"] == "done"
    assert snap["stages"]["router"]["status"] == "skipped"


def test_duplicate_stage_and_add_after_start_rejected():
    sched = WarmupScheduler()
    sched.add(WarmupStage("speech", lambda: None))
    with pytest.raises(ValueError):
        sched.add(WarmupStage("speech", lambda: None))
    assert sched.start() is True
    assert sched.wait(5) is True
    with pytest.raises(RuntimeError):
        sched.add(WarmupStage("late", lambda: None))


def test_build_warmup_scheduler_orders_and_avoids_duplicate_router(monkeypatch):
    from nikki.ui import bubble

    order = []
    monkeypatch.setattr(bubble, "_warm_up_speech", lambda: order.append("speech"))
    monkeypatch.setattr(bubble, "_warm_up_router", lambda: order.append("router"))
    monkeypatch.setattr(bubble, "_router_enabled", lambda: True)

    warmup_scheduler.set_brain_prep_hook(lambda: order.append("brain_setup"))
    try:
        sched = bubble._build_warmup_scheduler()
    finally:
        warmup_scheduler.clear_brain_prep_hook()

    assert sched.start() is True
    assert sched.wait(5) is True
    assert order == ["speech", "brain_setup"]
    snap = sched.snapshot()
    assert snap["stages"]["router"]["status"] == "skipped"

    order.clear()
    sched2 = bubble._build_warmup_scheduler()
    assert sched2.start() is True
    assert sched2.wait(5) is True
    assert order == ["speech", "router"]


def test_bubble_run_application_orders_worker_and_hotkeys_before_hub_and_cancels_warmup():
    source = (ROOT / "nikki" / "ui" / "bubble.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_run_application")
    fn_src = ast.get_source_segment(source, fn)
    assert fn_src is not None

    assert "NikkiAppWindow.get_instance" not in fn_src
    assert "QTimer.singleShot(400, _warm_up_speech)" not in fn_src

    worker_pos = fn_src.index("worker.start()")
    talk_hotkey_pos = fn_src.index("bubble._talk_hotkey.start()")
    stop_hotkey_pos = fn_src.index("bubble._stop_hotkey.start()")
    live_pos = fn_src.index("bubble.start_live_controls()")
    hub_pos = fn_src.index("QTimer.singleShot(0, bubble.open_app_window)")
    cancel_pos = fn_src.index("app.aboutToQuit.connect(warmup.cancel)")
    warmup_start_pos = fn_src.index("QTimer.singleShot(400, warmup.start)")

    assert worker_pos < talk_hotkey_pos < stop_hotkey_pos < live_pos < hub_pos
    assert cancel_pos < warmup_start_pos

    finally_cancel = fn_src.rindex("warmup.cancel()")
    exec_pos = fn_src.index("app.exec()")
    assert finally_cancel > exec_pos


def test_main_registers_deferred_brain_prep_hook():
    source = (ROOT / "nikki" / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    fn_src = ast.get_source_segment(source, fn)
    assert fn_src is not None

    assert "nikki-brain-setup" not in fn_src
    assert "warmup_scheduler.set_brain_prep_hook(_prepare_brain)" in fn_src
    assert "warmup_scheduler.clear_brain_prep_hook()" in fn_src
    assert "local_brain.start_in_background()" in fn_src
