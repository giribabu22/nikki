"""Tests for nikki/presence.py -- face-detection-only presence scan."""
import sys

from nikki import presence


def test_enabled_default_off(monkeypatch):
    monkeypatch.delenv("NIKKI_PRESENCE_SCAN", raising=False)
    assert presence.enabled() is False


def test_enabled_when_set(monkeypatch):
    monkeypatch.setenv("NIKKI_PRESENCE_SCAN", "true")
    assert presence.enabled() is True


def test_detect_face_once_false_without_cv2(monkeypatch):
    monkeypatch.setitem(sys.modules, "cv2", None)  # forces ImportError
    assert presence._detect_face_once() is False


def test_detect_face_once_false_when_camera_closed(monkeypatch):
    class FakeCam:
        def isOpened(self):
            return False

        def read(self):
            return False, None

        def release(self):
            return None

    import types

    fake_cv2 = types.SimpleNamespace(
        VideoCapture=lambda _idx: FakeCam(),
        CascadeClassifier=lambda _path: types.SimpleNamespace(detectMultiScale=lambda *a, **k: []),
        data=types.SimpleNamespace(haarcascades=""),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    assert presence._detect_face_once() is False


def test_presence_monitor_flag_with_fake_detector():
    monitor = presence.PresenceMonitor(detector=lambda: True)
    assert monitor.present is False
    seen = monitor._detector()
    with monitor._lock:
        monitor._present = seen
    assert monitor.present is True
