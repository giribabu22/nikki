"""Tests for nikki/tts.py's Nikki-performance-sync additions (is_speaking/
stop_speaking, and the current_performance/playback_started_at module
state) -- driven directly against the module-level state, monkeypatching
sd.stop so nothing touches real audio or loads the model."""
from nikki import performance, tts


def _reset():
    tts.current_performance = None
    tts.playback_started_at = None


def test_is_speaking_false_with_no_performance():
    _reset()
    assert tts.is_speaking() is False


def test_is_speaking_false_when_playback_not_started():
    _reset()
    tts.current_performance = performance.build_performance("Hi", 2.0)
    assert tts.is_speaking() is False


def test_is_speaking_true_while_within_duration():
    _reset()
    tts.current_performance = performance.build_performance("Hi there", 5.0)
    tts.playback_started_at = tts.time.monotonic()
    assert tts.is_speaking() is True


def test_is_speaking_false_once_duration_elapses():
    _reset()
    tts.current_performance = performance.build_performance("Hi", 0.5)
    tts.playback_started_at = tts.time.monotonic() - 10.0  # started 10s ago, 0.5s line
    assert tts.is_speaking() is False


def test_stop_speaking_calls_sd_stop_and_clears_playback_started_at(monkeypatch):
    _reset()
    calls = []
    monkeypatch.setattr(tts.sd, "stop", lambda: calls.append(True))
    tts.current_performance = performance.build_performance("Hi", 3.0)
    tts.playback_started_at = tts.time.monotonic()
    tts.stop_speaking()
    assert calls == [True]
    assert tts.playback_started_at is None
    assert tts.is_speaking() is False


def test_stop_speaking_is_a_safe_noop_when_nothing_playing(monkeypatch):
    _reset()
    calls = []
    monkeypatch.setattr(tts.sd, "stop", lambda: calls.append(True))
    tts.stop_speaking()  # must not raise
    assert calls == [True]  # sd.stop() is still called -- harmless when idle
    assert tts.playback_started_at is None
