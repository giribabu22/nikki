"""Tests for P5-R9 camera discovery caching, concurrency coalescing, and clean release."""
from __future__ import annotations

import threading
import time
import types

import pytest

from nikki.core import permissions
from nikki.perception import camera, presence


@pytest.fixture(autouse=True)
def _reset_camera_cache_and_grant(monkeypatch):
    camera.clear_camera_cache()
    monkeypatch.setattr(permissions, "is_granted", lambda name: True)
    yield
    camera.clear_camera_cache()


class _FakeFrame:
    size = 640 * 480 * 3
    shape = (480, 640, 3)


class _FakeCapture:
    def __init__(self, opened: bool, ok: bool = True, fail_release: bool = False):
        self._opened = opened
        self._ok = ok
        self._fail_release = fail_release
        self.released = False

    def isOpened(self):
        return self._opened

    def read(self):
        if self._ok:
            return True, _FakeFrame()
        return False, None

    def set(self, _prop, _value):
        return True

    def release(self):
        self.released = True
        if self._fail_release:
            raise RuntimeError("driver release failure")


def test_second_call_within_ttl_uses_cache_without_reprobing(monkeypatch):
    probes = []

    def _factory(index, *args, **kwargs):
        probes.append(index)
        return _FakeCapture(opened=(index == 0))

    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)

    first = camera.list_available_cameras()
    count_after_first = len(probes)
    assert len(first) == 1
    assert first[0]["index"] == 0
    assert count_after_first > 0

    # Mutating returned copy must not pollute the cache.
    first[0]["name"] = "MUTATED"

    second = camera.list_available_cameras()
    assert len(probes) == count_after_first
    assert len(second) == 1
    assert second[0]["name"] != "MUTATED"

    # Smaller max_index reuses the wider cached scan without reprobing.
    narrow = camera.list_available_cameras(max_index=1)
    assert len(probes) == count_after_first
    assert narrow == second


def test_refresh_and_clear_cache_force_fresh_probe(monkeypatch):
    probes = []

    def _factory(index, *args, **kwargs):
        probes.append(index)
        return _FakeCapture(opened=(index == 0))

    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)

    camera.list_available_cameras()
    after_first = len(probes)
    assert after_first > 0

    camera.list_available_cameras(refresh=True)
    after_refresh = len(probes)
    assert after_refresh > after_first

    camera.clear_camera_cache()
    camera.list_available_cameras()
    assert len(probes) > after_refresh


def test_expired_ttl_triggers_fresh_probe(monkeypatch):
    now = [100.0]
    probes = []

    monkeypatch.setattr(camera.time, "monotonic", lambda: now[0])

    def _factory(index, *args, **kwargs):
        probes.append(index)
        return _FakeCapture(opened=(index == 0))

    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)

    camera.list_available_cameras()
    after_first = len(probes)

    now[0] += camera.DEFAULT_CAMERA_CACHE_TTL_S - 1.0
    camera.list_available_cameras()
    assert len(probes) == after_first

    now[0] += 2.0
    camera.list_available_cameras()
    assert len(probes) > after_first


def test_empty_result_is_cached_to_avoid_thrashing(monkeypatch):
    probes = []

    def _factory(index, *args, **kwargs):
        probes.append(index)
        return _FakeCapture(opened=False)

    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)

    assert camera.list_available_cameras() == []
    after_first = len(probes)
    assert after_first > 0

    assert camera.list_available_cameras() == []
    assert camera.list_available_cameras(max_index=1) == []
    assert len(probes) == after_first


def test_permission_revoked_bypasses_cached_cameras(monkeypatch):
    monkeypatch.setattr(camera.cv2, "VideoCapture", lambda index, *a, **k: _FakeCapture(opened=(index == 0)))
    assert len(camera.list_available_cameras()) == 1

    monkeypatch.setattr(permissions, "is_granted", lambda name: False)
    assert camera.list_available_cameras() == []


def test_concurrent_calls_coalesce_to_single_probe(monkeypatch):
    probe_calls = 0
    probe_lock = threading.Lock()
    entered = threading.Event()
    release_probe = threading.Event()

    def _slow_probe(max_index):
        nonlocal probe_calls
        with probe_lock:
            probe_calls += 1
        entered.set()
        release_probe.wait(timeout=2.0)
        return [{"index": 0, "name": "Camera 0 (640x480)", "backend": "dshow", "width": 640, "height": 480}]

    monkeypatch.setattr(camera, "_probe_available_cameras", _slow_probe)

    results = []

    def _worker():
        results.append(camera.list_available_cameras())

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    assert entered.wait(timeout=2.0)
    t2.start()
    time.sleep(0.05)
    release_probe.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    assert probe_calls == 1
    assert len(results) == 2
    assert results[0] == results[1]


def test_clear_during_inflight_probe_does_not_repopulate_stale_cache(monkeypatch):
    entered = threading.Event()
    finish = threading.Event()

    def _slow_probe(max_index):
        entered.set()
        finish.wait(timeout=2.0)
        return [{"index": 0, "name": "Stale", "backend": "dshow", "width": 640, "height": 480}]

    monkeypatch.setattr(camera, "_probe_available_cameras", _slow_probe)

    t = threading.Thread(target=camera.list_available_cameras)
    t.start()
    assert entered.wait(timeout=2.0)
    camera.clear_camera_cache()
    finish.set()
    t.join(timeout=2.0)

    assert camera._CAMERA_CACHE["cameras"] is None


def test_release_error_recovery_in_open_and_list(monkeypatch):
    caps = []

    def _factory(index, *args, **kwargs):
        opened = index == 1
        cap = _FakeCapture(opened=opened, ok=True, fail_release=not opened)
        caps.append(cap)
        return cap

    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)

    found = camera.list_available_cameras()
    assert len(found) == 1
    assert found[0]["index"] == 1
    assert all(c.released for c in caps)

    caps.clear()
    monkeypatch.setattr(camera, "CAMERA_INDEX", 0)
    opened = camera.open_camera()
    assert opened is not None
    assert any(c.released for c in caps if c is not opened)


def test_presence_uses_cached_discovery_and_skips_open_when_empty(monkeypatch):
    fake_cv2 = types.SimpleNamespace(
        CascadeClassifier=lambda _p: (_ for _ in ()).throw(AssertionError("must not load cascade without camera")),
        data=types.SimpleNamespace(haarcascades=""),
    )
    monkeypatch.setitem(__import__("sys").modules, "cv2", fake_cv2)

    open_calls = []
    monkeypatch.setattr(presence, "open_camera", lambda *a, **k: open_calls.append((a, k)))
    monkeypatch.setattr(presence, "list_available_cameras", lambda *a, **k: [])

    assert presence._detect_face_once() is False
    assert open_calls == []


def test_presence_releases_camera_on_read_error_and_resets_state_on_stop(monkeypatch):
    class _BrokenCam:
        def __init__(self):
            self.released = False

        def isOpened(self):
            return True

        def read(self):
            raise RuntimeError("camera disconnected")

        def release(self):
            self.released = True

    cam = _BrokenCam()
    fake_cv2 = types.SimpleNamespace(
        CascadeClassifier=lambda _p: types.SimpleNamespace(detectMultiScale=lambda *a, **k: []),
        data=types.SimpleNamespace(haarcascades=""),
    )
    monkeypatch.setitem(__import__("sys").modules, "cv2", fake_cv2)
    monkeypatch.setattr(
        presence,
        "list_available_cameras",
        lambda *a, **k: [{"index": 1, "name": "Camera 1", "backend": "msmf", "width": 640, "height": 480}],
    )
    opened_with = []

    def _fake_open(**kwargs):
        opened_with.append(kwargs)
        return cam

    monkeypatch.setattr(presence, "open_camera", _fake_open)

    assert presence._detect_face_once() is False
    assert opened_with == [{"target_index": 1, "backend": "msmf"}]
    assert cam.released is True

    monitor = presence.PresenceMonitor(detector=lambda: True)
    with monitor._lock:
        monitor._present = True
    monitor.stop()
    assert monitor.present is False
