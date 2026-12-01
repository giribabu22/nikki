"""Tests for nikki/perception/presence.py -- face-detection-only presence scan."""
import sys

from nikki.perception import presence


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


def test_detect_face_once_reuses_gestures_latest_frame_when_running(monkeypatch):
    import types

    fake_cv2 = types.SimpleNamespace(
        cvtColor=lambda frame, _flag: frame,
        COLOR_BGR2GRAY=0,
        CascadeClassifier=lambda _path: types.SimpleNamespace(detectMultiScale=lambda *a, **k: [(0, 0, 10, 10)]),
        data=types.SimpleNamespace(haarcascades=""),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)

    class FakeGestures:
        running = True

        def latest_frame(self):
            return "a-frame"

    assert presence._detect_face_once(gestures=FakeGestures()) is True


def test_detect_face_once_no_face_when_gestures_running_with_no_cached_frame(monkeypatch):
    import types

    fake_cv2 = types.SimpleNamespace(
        CascadeClassifier=lambda _path: types.SimpleNamespace(detectMultiScale=lambda *a, **k: []),
        data=types.SimpleNamespace(haarcascades=""),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)

    class FakeGestures:
        running = True

        def latest_frame(self):
            return None

    assert presence._detect_face_once(gestures=FakeGestures()) is False


def test_detect_face_once_falls_back_to_own_camera_when_gestures_not_running(monkeypatch):
    import types

    class FakeCam:
        def isOpened(self):
            return True

        def read(self):
            return False, None  # no frames -- just proves the own-camera path was taken, not the reuse path

        def release(self):
            return None

    fake_cv2 = types.SimpleNamespace(
        VideoCapture=lambda _idx: FakeCam(),
        CascadeClassifier=lambda _path: types.SimpleNamespace(detectMultiScale=lambda *a, **k: []),
        data=types.SimpleNamespace(haarcascades=""),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)

    class FakeGestures:
        running = False

        def latest_frame(self):
            raise AssertionError("must not be called when gestures isn't running")

    assert presence._detect_face_once(gestures=FakeGestures()) is False


def test_presence_monitor_flag_with_fake_detector():
    monitor = presence.PresenceMonitor(detector=lambda: True)
    assert monitor.present is False
    seen = monitor._detector()
    with monitor._lock:
        monitor._present = seen
    assert monitor.present is True
