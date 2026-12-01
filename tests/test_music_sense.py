"""Tests for nikki/companion/music_sense.py -- pycaw music detection (logic only)."""
import sys

from nikki.companion import music_sense


def test_available_false_when_not_windows(monkeypatch):
    monkeypatch.setattr(music_sense.os, "name", "posix")
    assert music_sense.available() is False


def test_sessions_empty_when_pycaw_missing(monkeypatch):
    """Simulate a box without pycaw by making its submodule import fail."""
    monkeypatch.setattr(music_sense.os, "name", "nt")
    monkeypatch.setitem(sys.modules, "pycaw.pycaw", None)  # forces ImportError
    assert list(music_sense._sessions()) == []


def test_poll_once_true_when_audio_playing(monkeypatch):
    monkeypatch.setattr(music_sense, "_sessions", lambda: [("spotify", 0.5)])
    monitor = music_sense.MusicMonitor()
    assert monitor._poll_once() is True


def test_poll_once_false_when_silent(monkeypatch):
    monkeypatch.setattr(music_sense, "_sessions", lambda: [("spotify", 0.001)])
    monitor = music_sense.MusicMonitor()
    assert monitor._poll_once() is False


def test_poll_once_false_when_no_sessions(monkeypatch):
    monkeypatch.setattr(music_sense, "_sessions", lambda: [])
    monitor = music_sense.MusicMonitor()
    assert monitor._poll_once() is False


def test_system_sessions_ignored():
    """The 'system' mixer session (which always has a peak) must never count
    as music -- that's the whole point of the filter."""
    from nikki.companion.music_sense import _SYSTEM_SESSION_NAMES

    for name in ("system", "microsoft sound mapper", "audio", ""):
        assert name in _SYSTEM_SESSION_NAMES


def test_threshold_isolates_small_peaks(monkeypatch):
    monkeypatch.setattr(music_sense, "_PEAK_THRESHOLD", 0.05)
    monkeypatch.setattr(music_sense, "_sessions", lambda: [("spotify", 0.03)])
    assert music_sense.MusicMonitor()._poll_once() is False
    monkeypatch.setattr(music_sense, "_sessions", lambda: [("spotify", 0.07)])
    assert music_sense.MusicMonitor()._poll_once() is True
