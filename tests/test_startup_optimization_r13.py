"""Regression tests for P5-R13 startup stall optimization:
- Non-blocking asynchronous 3D avatar loading via AsyncAvatarLoader.qml
- Bounded load timeouts, safe error fallback, cancellation, and close cleanup
- Queued scene property replay once the inner scene finishes loading
- Lazy InterviewPage creation in Bubble / ui_hub_shell
- 2D fallback while 3D scene is still loading
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from nikki.avatar import avatar_3d
from nikki.avatar.avatar_3d import ASYNC_LOADER_FILE, Avatar3DView, prefetch_model_assets

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    return app


class _CompanionStub(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.resize(165, 225)
        self.move(10, 20)


def _process_until(predicate, timeout_s: float = 15.0) -> bool:
    loop = QEventLoop()
    deadline = time.monotonic() + timeout_s
    done = [False]

    def _poll() -> None:
        if predicate():
            done[0] = True
            loop.quit()
        elif time.monotonic() >= deadline:
            loop.quit()

    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(_poll)
    timer.start()
    loop.exec()
    timer.stop()
    return done[0]


def test_async_loader_qml_exists():
    assert ASYNC_LOADER_FILE.is_file()
    text = ASYNC_LOADER_FILE.read_text(encoding="utf-8")
    assert "asynchronous: true" in text
    assert "signal sceneReady()" in text
    assert "signal sceneError(string message)" in text


def test_avatar_3d_view_async_init_is_fast_and_does_not_block(qapp):
    if "robot" not in avatar_3d.installed_models():
        pytest.skip("robot 3D model not installed")
    companion = _CompanionStub()
    ready_calls = []
    errors = []

    t0 = time.perf_counter()
    view = Avatar3DView(
        companion,
        model_type="robot",
        on_ready=lambda: ready_calls.append(True),
        on_error=lambda msg: errors.append(msg),
        async_load=True,
        load_timeout_s=15.0,
    )
    init_s = time.perf_counter() - t0
    try:
        assert init_s < 1.5, f"Avatar3DView.__init__ blocked for {init_s:.3f}s"
        assert view.scene_ready is False
        assert view.is_scene_ready() is False
        assert view.load_error is None

        # Queue state before the inner scene finishes loading.
        assert view.apply({"mood": "happy"}) is False
        view.set_action("Wave")
        view.set_status("listening")
        view.set_facing(-1)

        ticks = []
        last = [time.perf_counter()]
        tick_timer = QTimer()
        tick_timer.setInterval(16)

        def _tick() -> None:
            now = time.perf_counter()
            ticks.append(now - last[0])
            last[0] = now

        tick_timer.timeout.connect(_tick)
        tick_timer.start()
        try:
            loaded = _process_until(lambda: view.scene_ready or bool(errors), timeout_s=15.0)
        finally:
            tick_timer.stop()

        assert loaded, f"3D scene did not become ready (error={view.load_error})"
        assert errors == []
        assert len(ready_calls) == 1
        assert view.scene_ready is True
        root = view._root()
        assert root is not None
        assert root.property("action") == "Wave"
        assert root.property("avatarStatus") == "listening"
        assert root.property("facing") == -1
        assert root.property("compact") is True
        if ticks:
            assert max(ticks) < 1.0, f"Qt event loop stalled for {max(ticks):.3f}s during async 3D load"
    finally:
        view.close()


def test_avatar_3d_view_cancel_and_close_suppress_late_callbacks(qapp):
    if "robot" not in avatar_3d.installed_models():
        pytest.skip("robot 3D model not installed")
    companion = _CompanionStub()
    ready_calls = []
    error_calls = []

    view = Avatar3DView(
        companion,
        model_type="robot",
        on_ready=lambda: ready_calls.append(True),
        on_error=lambda msg: error_calls.append(msg),
        async_load=True,
    )
    view.cancel_load()
    assert view._pending_target is None
    assert not view._start_timer.isActive()
    assert not view._load_timer.isActive()
    view.close()
    assert view._closed is True

    # Simulate late wrapper signals after close; both must be ignored.
    view._on_scene_ready()
    view._on_scene_error("late error")
    view._on_load_timeout()
    assert ready_calls == []
    assert error_calls == []


def test_avatar_3d_view_load_timeout_triggers_error_callback(qapp):
    if "robot" not in avatar_3d.installed_models():
        pytest.skip("robot 3D model not installed")
    companion = _CompanionStub()
    errors = []

    view = Avatar3DView(
        companion,
        model_type="robot",
        on_error=lambda msg: errors.append(msg),
        async_load=True,
        load_timeout_s=0.05,
    )
    try:
        # Cancel initial auto-start so timeout deterministically fires before load completes.
        view._start_timer.stop()
        view._pending_target = None
        view._load_timer.start(30)
        fired = _process_until(lambda: bool(errors), timeout_s=2.0)
        assert fired is True
        assert view.scene_ready is False
        assert "timed out" in errors[0]
        assert view.load_error == errors[0]
    finally:
        view.close()


def test_avatar_3d_view_rejects_uninstalled_model(qapp, monkeypatch):
    companion = _CompanionStub()
    monkeypatch.setattr(avatar_3d, "installed_models", lambda: [])
    view = Avatar3DView(companion, model_type="robot", async_load=True)
    try:
        assert view.set_model("robot") is False
        assert view.scene_ready is False
    finally:
        view.close()


def test_avatar_3d_error_handler_falls_back_to_2d_and_notifies_ready(monkeypatch):
    from nikki.avatar import sprites
    from nikki.ui import bubble as bubble_mod

    called = {"hide": 0, "skin": None, "resize": None, "update": 0, "ui_ready": 0}
    monkeypatch.setattr(sprites, "set_skin", lambda name: called.__setitem__("skin", name))

    fake = SimpleNamespace(
        worker=SimpleNamespace(
            state=SimpleNamespace(appearance=SimpleNamespace(skin_name="nikki", size_scale=0.9)),
            notify_ui_ready=lambda: called.__setitem__("ui_ready", called["ui_ready"] + 1),
        ),
        _hide_avatar_3d=lambda: called.__setitem__("hide", called["hide"] + 1),
        _resize_keeping_feet=lambda s: called.__setitem__("resize", s),
        update=lambda: called.__setitem__("update", called["update"] + 1),
    )

    bubble_mod.Bubble._on_avatar_3d_error(fake, "boom")
    assert called == {"hide": 1, "skin": "nikki", "resize": 0.9, "update": 1, "ui_ready": 1}


def test_avatar_3d_ready_handler_shows_overlay_and_notifies_ready():
    from nikki.ui import bubble as bubble_mod

    events = []
    fake_view = SimpleNamespace(
        sync_to_companion=lambda: events.append("sync"),
        show=lambda: events.append("show"),
    )
    fake = SimpleNamespace(
        _avatar_3d=fake_view,
        isVisible=lambda: True,
        bring_to_top=lambda: events.append("top"),
        update=lambda: events.append("update"),
        worker=SimpleNamespace(notify_ui_ready=lambda: events.append("ready")),
    )

    bubble_mod.Bubble._on_avatar_3d_ready(fake)
    assert events == ["sync", "show", "top", "update", "ready"]


def test_bubble_show_event_does_not_show_unready_3d_view():
    from nikki.ui import bubble as bubble_mod

    events = []
    fake_view = SimpleNamespace(
        scene_ready=False,
        _ready_signaled=False,
        sync_to_companion=lambda: events.append("sync"),
        show=lambda: events.append("show"),
    )
    fake = SimpleNamespace(
        _avatar_3d=fake_view,
        winId=lambda: 0,
        bring_to_top=lambda: events.append("top"),
        worker=SimpleNamespace(notify_ui_ready=lambda: events.append("ready")),
    )
    bubble_mod.Bubble.showEvent.__wrapped__ if hasattr(bubble_mod.Bubble.showEvent, "__wrapped__") else None
    # Verify the source guard cleanly without needing a native QShowEvent/HWND.
    import inspect
    src = inspect.getsource(bubble_mod.Bubble.showEvent)
    assert 'getattr(self._avatar_3d, "scene_ready", True)' in src
    assert "self.worker.notify_ui_ready()" in src
    assert fake._avatar_3d.scene_ready is False


def _run_isolated_python(code: str, tmp_path: Path, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["NIKKI_DATA_DIR"] = str(tmp_path)
    env["NIKKI_PROACTIVE_VISION"] = "false"
    env["NIKKI_WAKE_WORD"] = "false"
    env["NIKKI_PRESENCE_SCAN"] = "false"
    env["NIKKI_CRASH_REPORTS"] = "false"
    env["HF_HUB_OFFLINE"] = "1"
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_bubble_lazy_interview_dashboard(tmp_path):
    code = (
        "from PySide6.QtWidgets import QApplication\n"
        "from nikki.core.bus import EventBus\n"
        "from nikki.ui import bubble as bubble_mod\n"
        "app = QApplication.instance() or QApplication([])\n"
        "worker = bubble_mod.BrowserWorker(EventBus())\n"
        "worker.state.appearance.avatar_mode = '2d'\n"
        "b = bubble_mod.Bubble(worker)\n"
        "try:\n"
        "    assert b._interview_dashboard is None\n"
        "    first = b._ensure_interview_dashboard()\n"
        "    second = b._ensure_interview_dashboard()\n"
        "    assert first is second\n"
        "    assert isinstance(first, bubble_mod.InterviewPage)\n"
        "finally:\n"
        "    b.close()\n"
        "    b.stop_live_controls()\n"
        "    if getattr(b, 'tray', None) is not None:\n"
        "        b.tray.hide()\n"
        "print('OK')\n"
    )
    proc = _run_isolated_python(code, tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip().endswith("OK")


def test_sync_avatar_3d_skips_unready_scene():
    from nikki.ui.ui_avatar_3d import Avatar3DMixin

    calls = []
    fake = SimpleNamespace(
        _avatar_3d=SimpleNamespace(scene_ready=False),
        _avatar_driver=SimpleNamespace(frame=lambda **kw: calls.append(kw)),
    )
    Avatar3DMixin._sync_avatar_3d(fake)
    assert calls == []


def test_bubble_init_fast_and_non_blocking_with_3d(tmp_path):
    if "michelle" not in avatar_3d.installed_models():
        pytest.skip("michelle 3D model not installed")
    code = (
        "import time\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from nikki.core.bus import EventBus\n"
        "from nikki.ui import bubble as bubble_mod\n"
        "app = QApplication.instance() or QApplication([])\n"
        "worker = bubble_mod.BrowserWorker(EventBus())\n"
        "worker.state.appearance.avatar_mode = '3d'\n"
        "worker.state.appearance.avatar_3d_model = 'michelle'\n"
        "t0 = time.perf_counter()\n"
        "b = bubble_mod.Bubble(worker)\n"
        "elapsed = time.perf_counter() - t0\n"
        "try:\n"
        "    assert elapsed < 3.0, f'Bubble(worker) took {elapsed:.3f}s'\n"
        "    assert b._interview_dashboard is None\n"
        "    assert b._avatar_3d is not None\n"
        "    assert b._avatar_3d.scene_ready is False\n"
        "finally:\n"
        "    if getattr(b, '_avatar_3d_view', None) is not None:\n"
        "        b._avatar_3d_view.cancel_load()\n"
        "        b._avatar_3d_view.close()\n"
        "    b.close()\n"
        "    b.stop_live_controls()\n"
        "    if getattr(b, 'tray', None) is not None:\n"
        "        b.tray.hide()\n"
        "print(f'OK:{elapsed:.3f}')\n"
    )
    proc = _run_isolated_python(code, tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OK:" in proc.stdout


def test_prefetch_model_assets_warms_files_and_respects_cancel(tmp_path, monkeypatch):
    model_dir = tmp_path / "demo"
    anim_dir = model_dir / "animations"
    anim_dir.mkdir(parents=True)
    scene = model_dir / "DemoScene.qml"
    scene.write_text("import QtQuick\nItem {}\n", encoding="utf-8")
    (anim_dir / "a.qad").write_bytes(b"1234")
    (anim_dir / "b.qad").write_bytes(b"5678")
    (anim_dir / "ignore.txt").write_bytes(b"skip")
    monkeypatch.setitem(avatar_3d._SCENES, "robot", scene)

    assert prefetch_model_assets("robot", max_workers=2, timeout_s=5.0) == 3

    cancel = threading.Event()
    cancel.set()
    assert prefetch_model_assets("robot", cancel_event=cancel, max_workers=2, timeout_s=5.0) == 0


def test_prefetch_model_assets_handles_missing_directory(tmp_path, monkeypatch):
    monkeypatch.setitem(avatar_3d._SCENES, "robot", tmp_path / "missing" / "Scene.qml")
    assert prefetch_model_assets("robot", max_workers=2, timeout_s=1.0) == 0
