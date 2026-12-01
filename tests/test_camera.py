"""Tests for nikki/perception/camera.py's open_camera() -- covers the "no camera could
be opened" path (returns None, not a guaranteed-invalid VideoCapture(-1),
so callers can tell "no camera" apart from "camera opened" instead of
spinning cam.read() forever -- see gestures.py's early-return on None) and
that a successful open requests the configured resolution/FPS."""
from nikki.perception import camera


class _FakeCapture:
    def __init__(self, opened: bool):
        self._opened = opened
        self.set_calls = []
        self.released = False

    def isOpened(self):
        return self._opened

    def set(self, prop, value):
        self.set_calls.append((prop, value))

    def release(self):
        self.released = True


def test_open_camera_returns_none_when_every_index_fails(monkeypatch):
    monkeypatch.setattr(camera.cv2, "VideoCapture", lambda *a, **k: _FakeCapture(opened=False))
    assert camera.open_camera() is None


def test_open_camera_returns_the_capture_on_first_success(monkeypatch):
    def _factory(*args, **kwargs):
        return _FakeCapture(opened=True)

    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)
    cam = camera.open_camera()
    assert cam is not None
    assert cam.isOpened() is True


def test_open_camera_requests_configured_resolution_and_fps(monkeypatch):
    monkeypatch.setattr(camera, "CAMERA_WIDTH", 640)
    monkeypatch.setattr(camera, "CAMERA_HEIGHT", 480)
    monkeypatch.setattr(camera, "CAMERA_FPS", 30)
    monkeypatch.setattr(camera.cv2, "VideoCapture", lambda *a, **k: _FakeCapture(opened=True))
    cam = camera.open_camera()
    props = {prop for prop, _value in cam.set_calls}
    assert camera.cv2.CAP_PROP_FRAME_WIDTH in props
    assert camera.cv2.CAP_PROP_FRAME_HEIGHT in props
    assert camera.cv2.CAP_PROP_FPS in props


def test_open_camera_releases_failed_attempts_before_trying_the_next_index(monkeypatch):
    created = []

    def _factory(*args, **kwargs):
        cap = _FakeCapture(opened=False)
        created.append(cap)
        return cap

    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)
    camera.open_camera()
    assert created  # at least one index was tried
    assert all(cap.released for cap in created)


def test_open_camera_tries_the_configured_index_first(monkeypatch):
    # Regression: index 0 used to be tried first, so NIKKI_CAMERA_INDEX was
    # ignored whenever index 0 opened at all.
    tried = []

    def _factory(index, *args, **kwargs):
        tried.append(index)
        return _FakeCapture(opened=index == 2)

    monkeypatch.setattr(camera, "CAMERA_INDEX", 2)
    monkeypatch.setattr(camera.cv2, "VideoCapture", _factory)
    assert camera.open_camera() is not None
    assert tried == [2]
