import ast
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.ai import local_brain
from nikki.core.lifecycle import State, lifecycle

ROOT = Path(__file__).resolve().parent.parent
STARTER = "local-brain-start"


class _Proc:
    def __init__(self):
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.alive = False


class _FakeBrain:
    def __init__(self):
        self.release = threading.Event()
        self.entered = threading.Event()
        self.blocking = False
        self.healthy_answer = False
        self.error = None
        self.probes = []
        self.spawned = []
        self.watchers = 0

    def healthy(self):
        self.probes.append(threading.current_thread().name)
        self.entered.set()
        if self.blocking:
            self.release.wait(10)
        if self.error is not None:
            raise self.error
        return self.healthy_answer

    def popen(self, cmd, **kwargs):
        self.spawned.append(threading.current_thread().name)
        return _Proc()

    def ensure_watcher(self):
        self.watchers += 1


def _starters():
    return [t for t in threading.enumerate() if t.name == STARTER]


def _join_starters():
    for thread in _starters():
        thread.join(10)


@pytest.fixture
def brain(monkeypatch, tmp_path):
    fake = _FakeBrain()
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "local")
    monkeypatch.setattr(local_brain, "_ready", threading.Event())
    monkeypatch.setattr(local_brain, "_process", None)
    monkeypatch.setattr(local_brain, "_log_handle", None)
    monkeypatch.setattr(local_brain, "_starter", None)
    monkeypatch.setattr(local_brain, "_starter_generation", -1)
    monkeypatch.setattr(local_brain, "_generation", 0)
    monkeypatch.setattr(local_brain, "_ensure_watcher", fake.ensure_watcher)
    monkeypatch.setattr(local_brain, "_missing_requirement", lambda: None)
    monkeypatch.setattr(local_brain, "LOG_FILE", tmp_path / "local_brain.log")
    monkeypatch.setattr(local_brain, "_healthy", fake.healthy)
    monkeypatch.setattr(local_brain.subprocess, "Popen", fake.popen)
    yield fake
    fake.release.set()
    _join_starters()
    local_brain._stop_server()


def test_the_background_start_returns_at_once_while_the_probe_blocks(brain):
    brain.blocking = True
    began = time.perf_counter()
    assert local_brain.start_in_background() is True
    assert time.perf_counter() - began < 0.25
    assert brain.entered.wait(5)
    assert brain.spawned == []
    brain.release.set()
    _join_starters()
    assert brain.probes == [STARTER]
    assert brain.spawned == [STARTER]
    assert brain.watchers == 1
    assert threading.main_thread().name not in brain.probes + brain.spawned


def test_repeated_requests_while_starting_keep_one_worker(brain):
    brain.blocking = True
    assert local_brain.start_in_background() is True
    assert brain.entered.wait(5)
    callers = [threading.Thread(target=local_brain.start_in_background) for _ in range(4)]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(5)
    assert local_brain.start_in_background() is True
    assert len(_starters()) == 1
    brain.release.set()
    _join_starters()
    assert local_brain.start_in_background() is True
    assert _starters() == []
    assert len(brain.probes) == 1
    assert len(brain.spawned) == 1


def test_a_direct_start_waits_for_the_background_start_instead_of_spawning_twice(brain):
    brain.blocking = True
    local_brain.start_in_background()
    assert brain.entered.wait(5)
    results = []
    direct = threading.Thread(target=lambda: results.append(local_brain.start()), name="direct-start")
    direct.start()
    time.sleep(0.1)
    assert results == []
    brain.release.set()
    direct.join(10)
    _join_starters()
    assert results == [True]
    assert brain.spawned == [STARTER]
    assert brain.probes == [STARTER]


def test_stop_during_a_background_start_cancels_the_spawn(brain):
    brain.blocking = True
    local_brain.start_in_background()
    assert brain.entered.wait(5)
    local_brain.stop()
    brain.release.set()
    _join_starters()
    assert brain.spawned == []
    assert local_brain._process is None
    assert lifecycle.get("local_model").state == State.STOPPED
    assert not local_brain.ready()


def test_stop_cancels_a_reused_server_without_marking_it_running(brain):
    brain.blocking = True
    brain.healthy_answer = True
    local_brain.start_in_background()
    assert brain.entered.wait(5)
    local_brain.stop()
    brain.release.set()
    _join_starters()
    assert brain.watchers == 0
    assert lifecycle.get("local_model").state == State.STOPPED


def test_a_start_after_stop_is_not_swallowed_by_the_cancelled_worker(brain):
    brain.blocking = True
    local_brain.start_in_background()
    assert brain.entered.wait(5)
    stale = local_brain._starter
    local_brain.stop()
    assert local_brain.start_in_background() is True
    assert local_brain._starter is not stale
    brain.release.set()
    stale.join(10)
    _join_starters()
    assert brain.spawned == [STARTER]
    assert local_brain._process is not None and local_brain._process.poll() is None


def test_a_failing_background_start_is_reported_not_raised(brain, monkeypatch, capsys):
    unhandled = []
    monkeypatch.setattr(threading, "excepthook", lambda args: unhandled.append(args.exc_value))
    brain.error = RuntimeError("boom")
    assert local_brain.start_in_background() is True
    _join_starters()
    assert unhandled == []
    assert "local brain not started -- RuntimeError: boom" in capsys.readouterr().out
    assert lifecycle.get("local_model").state == State.FAILED
    assert brain.spawned == []


def test_reusing_a_running_server_happens_on_the_worker(brain):
    brain.healthy_answer = True
    assert local_brain.start_in_background() is True
    _join_starters()
    assert brain.probes == [STARTER]
    assert brain.spawned == []
    assert brain.watchers == 1
    assert lifecycle.get("local_model").state == State.RUNNING


def test_local_mode_off_starts_no_worker(brain, monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "cloud")
    assert local_brain.start_in_background() is False
    assert local_brain._starter is None
    assert brain.probes == []


def test_stop_clears_readiness_and_discards_an_inflight_health_result(brain):
    lifecycle.set("local_model", State.RUNNING)
    local_brain._ready.set()
    brain.blocking = True
    brain.healthy_answer = True
    watcher = threading.Thread(target=local_brain._check_health)
    watcher.start()
    try:
        assert brain.entered.wait(5)
        local_brain.stop()
        assert not local_brain.ready()
    finally:
        brain.release.set()
        watcher.join(5)
    assert not local_brain.ready()
    assert lifecycle.get("local_model").state == State.STOPPED
    probes = len(brain.probes)
    local_brain._check_health()
    assert len(brain.probes) == probes


def test_stop_between_cancellation_check_and_state_update_stays_stopped(brain, monkeypatch):
    brain.healthy_answer = True
    original = local_brain._cancelled

    def stop_after_check(generation):
        cancelled = original(generation)
        local_brain.stop()
        return cancelled

    monkeypatch.setattr(local_brain, "_cancelled", stop_after_check)
    assert local_brain.start() is False
    assert lifecycle.get("local_model").state == State.STOPPED
    assert brain.watchers == 0


def test_spawn_failure_closes_the_log_and_allows_retry(brain, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("spawn failed")

    monkeypatch.setattr(local_brain.subprocess, "Popen", fail)
    local_brain.start_in_background()
    _join_starters()
    assert local_brain._log_handle is None
    assert lifecycle.get("local_model").state == State.FAILED
    monkeypatch.setattr(local_brain.subprocess, "Popen", brain.popen)
    local_brain.start_in_background()
    _join_starters()
    assert brain.spawned == [STARTER]


@pytest.mark.parametrize("profile", ["low", "balanced", "high"])
@pytest.mark.parametrize("device", ["cpu", "gpu"])
def test_background_start_preserves_profile_and_device(brain, monkeypatch, profile, device):
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", profile)
    monkeypatch.setenv("NIKKI_LOCAL_LLM_DEVICE", device)
    commands = []

    def spawn(cmd, **kwargs):
        commands.append(cmd)
        return _Proc()

    monkeypatch.setattr(local_brain.subprocess, "Popen", spawn)
    local_brain.start_in_background()
    _join_starters()
    assert len(commands) == 1
    assert commands[0][commands[0].index("--backend") + 1] == device


def test_the_health_watcher_is_created_once_under_concurrent_calls(monkeypatch):
    stop = threading.Event()
    monkeypatch.setattr(local_brain, "_watcher", None)
    monkeypatch.setattr(local_brain, "_watch", lambda: stop.wait(10))
    callers = [threading.Thread(target=local_brain._ensure_watcher) for _ in range(8)]
    try:
        for caller in callers:
            caller.start()
        for caller in callers:
            caller.join(5)
        watchers = [t for t in threading.enumerate() if t.name == "local-brain-health" and t is local_brain._watcher]
        assert len(watchers) == 1
        assert watchers[0].daemon
    finally:
        stop.set()
        if local_brain._watcher is not None:
            local_brain._watcher.join(5)


def test_the_ui_event_loop_keeps_running_while_the_probe_blocks(brain):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    brain.blocking = True
    local_brain.start_in_background()
    assert brain.entered.wait(5)
    fired = []
    began = time.perf_counter()
    QTimer.singleShot(20, lambda: fired.append(time.perf_counter() - began))
    while not fired and time.perf_counter() - began < 3.0:
        app.processEvents()
        time.sleep(0.005)
    assert fired and fired[0] < 1.0
    assert brain.spawned == [] and not brain.release.is_set()


def _calls_in(function: ast.FunctionDef) -> set[str]:
    calls = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name):
                calls.add(f"{node.func.value.id}.{node.func.attr}")
    return calls


def test_main_starts_the_brain_without_blocking_the_main_thread():
    tree = ast.parse((ROOT / "nikki" / "main.py").read_text(encoding="utf-8"))
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    calls = _calls_in(main)
    assert "local_brain.start_in_background" in calls
    assert "local_brain.start" not in calls
    assert "local_brain.stop" in calls


def test_the_hub_toggle_starts_the_brain_in_the_background(monkeypatch):
    from nikki.ui import ui_app_window

    started, timers = [], []
    monkeypatch.setattr(local_brain, "ready", lambda: False)
    monkeypatch.setattr(local_brain, "start_in_background", lambda: started.append(True) or True)
    monkeypatch.setattr(local_brain, "start", lambda: pytest.fail("the Hub must not block on start()"))
    monkeypatch.setattr(ui_app_window, "QTimer", SimpleNamespace(singleShot=lambda ms, fn: timers.append(ms)))
    label = SimpleNamespace(text=None, setText=lambda value: setattr(label, "text", value))
    window = SimpleNamespace(_local_brain_status_lbl=label, _check_all_model_statuses=lambda: None)
    ui_app_window.NikkiAppWindow._on_toggle_local_brain(window)
    assert started == [True]
    assert timers == [3000]
    assert label.text == "Starting the built-in brain…"
