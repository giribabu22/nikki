"""Tests for webcam photo and screen recording in nikki/interaction/system_control.py
and their intent registration in nikki/automation/command_intents.py."""
from __future__ import annotations

import builtins
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.automation import command_intents
from nikki.interaction import system_control


@pytest.fixture(autouse=True)
def _reset_recording_state():
    """Ensure no active recorder leaks between tests."""
    with system_control._RECORDING_LOCK:
        system_control._ACTIVE_RECORDER = None
    yield
    with system_control._RECORDING_LOCK:
        rec = system_control._ACTIVE_RECORDER
        system_control._ACTIVE_RECORDER = None
    if rec is not None:
        rec.stop_event.set()
        if rec.thread is not None:
            rec.thread.join(timeout=2.0)


def test_take_photo_success(monkeypatch, tmp_path):
    said: list[str] = []
    released = []
    written = []

    class FakeCap:
        def isOpened(self):
            return True

        def read(self):
            return True, np.zeros((4, 4, 3), dtype=np.uint8)

        def release(self):
            released.append(True)

    fake_cv2 = SimpleNamespace(
        CAP_DSHOW=700,
        VideoCapture=lambda *a, **k: FakeCap(),
        imwrite=lambda path, frame: (written.append((path, frame.shape)), Path(path).write_bytes(b"png"), True)[2],
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setattr(system_control.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(system_control.tts, "say", said.append)

    out = system_control.take_photo()

    assert out is not None
    assert out.parent == tmp_path / "Pictures" / "Nikki"
    assert out.suffix == ".png"
    assert out.exists()
    assert released == [True]
    assert len(written) == 1
    assert any("Photo saved" in s for s in said)


def test_take_photo_missing_cv2_speaks_gracefully(monkeypatch):
    said: list[str] = []
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "cv2":
            raise ImportError("no cv2")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "cv2", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(system_control.tts, "say", said.append)

    out = system_control.take_photo()

    assert out is None
    assert any("OpenCV" in s or "can't take a photo" in s for s in said)


def test_take_photo_no_webcam_speaks_gracefully(monkeypatch, tmp_path):
    said: list[str] = []

    class ClosedCap:
        def isOpened(self):
            return False

        def release(self):
            pass

    fake_cv2 = SimpleNamespace(
        CAP_DSHOW=700,
        VideoCapture=lambda *a, **k: ClosedCap(),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setattr(system_control.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(system_control.tts, "say", said.append)

    out = system_control.take_photo()

    assert out is None
    assert any("couldn't find a webcam" in s for s in said)


def test_take_photo_read_failure_releases_and_speaks(monkeypatch, tmp_path):
    said: list[str] = []
    released = []

    class BadReadCap:
        def isOpened(self):
            return True

        def read(self):
            return False, None

        def release(self):
            released.append(True)

    fake_cv2 = SimpleNamespace(
        CAP_DSHOW=700,
        VideoCapture=lambda *a, **k: BadReadCap(),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setattr(system_control.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(system_control.tts, "say", said.append)

    out = system_control.take_photo()

    assert out is None
    assert released == [True]
    assert any("couldn't capture a photo" in s for s in said)


def test_screen_recording_start_and_stop_pil_backend(monkeypatch, tmp_path):
    said: list[str] = []
    frames_written: list[tuple[int, int]] = []
    writer_released = []

    class FakeWriter:
        def isOpened(self):
            return True

        def write(self, frame):
            frames_written.append(frame.shape[:2])

        def release(self):
            writer_released.append(True)

    monkeypatch.setattr(system_control, "_probe_screen_backend", lambda: "pil")
    monkeypatch.setattr(system_control.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(system_control.tts, "say", said.append)

    from PIL import Image, ImageGrab
    monkeypatch.setattr(ImageGrab, "grab", lambda: Image.new("RGB", (64, 48), color=(10, 20, 30)))

    import cv2
    monkeypatch.setattr(cv2, "VideoWriter", lambda path, fourcc, fps, size: (Path(path).write_bytes(b"mp4"), FakeWriter())[1])

    start_path = system_control.start_screen_recording()
    assert start_path is not None
    assert start_path.parent == tmp_path / "Videos" / "Nikki"
    assert system_control.is_screen_recording() is True
    assert any("Screen recording started" in s for s in said)

    # Starting again while already recording should notify and not clobber.
    assert system_control.start_screen_recording() is None
    assert any("already recording" in s for s in said)

    # Wait briefly so at least one frame is written.
    import time
    for _ in range(30):
        if frames_written:
            break
        time.sleep(0.02)

    stop_path = system_control.stop_screen_recording()
    assert stop_path is not None
    assert stop_path.exists()
    assert system_control.is_screen_recording() is False
    assert writer_released == [True]
    assert len(frames_written) >= 1
    assert any("Screen recording saved" in s for s in said)


def test_stop_screen_recording_when_idle(monkeypatch):
    said: list[str] = []
    monkeypatch.setattr(system_control.tts, "say", said.append)
    assert system_control.stop_screen_recording() is None
    assert any("No screen recording" in s for s in said)


def test_start_screen_recording_unavailable_backend(monkeypatch):
    said: list[str] = []
    monkeypatch.setattr(system_control, "_probe_screen_backend", lambda: None)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    assert system_control.start_screen_recording() is None
    assert system_control.is_screen_recording() is False
    assert any("isn't available" in s for s in said)


def test_screen_recording_ffmpeg_fallback(monkeypatch, tmp_path):
    said: list[str] = []
    stdin_writes = []
    waited = []

    class FakeProc:
        def __init__(self, path):
            self.stdin = SimpleNamespace(
                write=lambda data: stdin_writes.append(data),
                flush=lambda: None,
            )
            Path(path).write_bytes(b"mp4")

        def wait(self, timeout=None):
            waited.append(timeout)
            return 0

    def fake_popen(cmd, **kwargs):
        return FakeProc(cmd[-1])

    monkeypatch.setattr(system_control, "_probe_screen_backend", lambda: "ffmpeg")
    monkeypatch.setattr(system_control.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(system_control.tts, "say", said.append)
    monkeypatch.setattr(system_control.subprocess, "Popen", fake_popen)

    start_path = system_control.start_screen_recording()
    assert start_path is not None
    assert system_control.is_screen_recording() is True

    stop_path = system_control.stop_screen_recording()
    assert stop_path == start_path
    assert stdin_writes == [b"q\n"]
    assert len(waited) == 1
    assert system_control.is_screen_recording() is False


@pytest.mark.parametrize(
    ("phrase", "expected_intent"),
    [
        ("take a photo", "SYSTEM_PHOTO"),
        ("take a selfie", "SYSTEM_PHOTO"),
        ("record my screen", "SYSTEM_RECORD_START"),
        ("start screen recording", "SYSTEM_RECORD_START"),
        ("stop recording", "SYSTEM_RECORD_STOP"),
        ("stop screen recording", "SYSTEM_RECORD_STOP"),
    ],
)
def test_media_intents_match_expected_phrases(phrase, expected_intent):
    matched = command_intents.REGISTRY.match(phrase)
    assert matched is not None
    intent, _info = matched
    assert intent.name == expected_intent


def test_open_screen_recorder_does_not_match_record_start():
    matched = command_intents.REGISTRY.match("open the screen recorder")
    assert matched is None or matched[0].name != "SYSTEM_RECORD_START"
