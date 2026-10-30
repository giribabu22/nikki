"""Tests for nikki/perception/audio_level.py -- LevelMeter's RMS-to-level
callback math and its start()/stop()/level lifecycle, driven with a fake
sounddevice.InputStream so no real microphone is touched."""
import numpy as np
import pytest

from nikki.perception import audio_level


def _frames(rms: float, n: int = 160) -> np.ndarray:
    """A constant-amplitude block whose RMS equals `rms` -- same trick
    test_voice_interrupt.py uses for synthetic audio blocks."""
    return np.full((n, 1), rms, dtype=np.float32)


class _FakeStream:
    def __init__(self, **kwargs):
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


# -- _callback (pure RMS -> level math) --------------------------------------


def test_callback_scales_rms_by_15():
    meter = audio_level.LevelMeter()
    meter._callback(_frames(0.02), 160, None, None)
    # float32 round-trip through numpy loses a little precision vs plain
    # Python float64 arithmetic -- approx, not exact equality.
    assert meter.level == pytest.approx(0.02 * 15.0, abs=1e-6)


def test_callback_clamps_to_1_0_for_loud_input():
    meter = audio_level.LevelMeter()
    meter._callback(_frames(0.5), 160, None, None)  # 0.5 * 15 = 7.5, way over 1.0
    assert meter.level == 1.0


def test_callback_zero_input_is_zero_level():
    meter = audio_level.LevelMeter()
    meter._callback(_frames(0.0), 160, None, None)
    assert meter.level == 0.0


def test_level_defaults_to_zero_before_any_callback():
    meter = audio_level.LevelMeter()
    assert meter.level == 0.0


# -- start()/stop() lifecycle -------------------------------------------


def test_start_opens_and_starts_a_stream(monkeypatch):
    created = []
    monkeypatch.setattr(audio_level.sd, "InputStream", lambda **kw: created.append(_FakeStream()) or created[-1])
    meter = audio_level.LevelMeter()
    meter.start()
    assert len(created) == 1
    assert created[0].started is True


def test_start_is_idempotent(monkeypatch):
    created = []
    monkeypatch.setattr(audio_level.sd, "InputStream", lambda **kw: created.append(_FakeStream()) or created[-1])
    meter = audio_level.LevelMeter()
    meter.start()
    meter.start()
    assert len(created) == 1  # second start() while already running is a no-op


def test_start_failure_leaves_the_meter_usable(monkeypatch):
    def _boom(**kw):
        raise RuntimeError("no input device")

    monkeypatch.setattr(audio_level.sd, "InputStream", _boom)
    meter = audio_level.LevelMeter()
    meter.start()  # must not raise -- the waveform just stays flat
    assert meter._stream is None
    assert meter.level == 0.0


def test_stop_closes_the_stream_and_resets_level(monkeypatch):
    fake = _FakeStream()
    monkeypatch.setattr(audio_level.sd, "InputStream", lambda **kw: fake)
    meter = audio_level.LevelMeter()
    meter.start()
    meter._callback(_frames(0.05), 160, None, None)
    assert meter.level > 0.0
    meter.stop()
    assert fake.stopped is True
    assert fake.closed is True
    assert meter._stream is None
    assert meter.level == 0.0


def test_stop_before_start_is_a_safe_noop():
    meter = audio_level.LevelMeter()
    meter.stop()  # must not raise
    assert meter.level == 0.0


def test_stop_swallows_stream_errors(monkeypatch):
    class _BrokenStream(_FakeStream):
        def stop(self):
            raise RuntimeError("already stopped")

    monkeypatch.setattr(audio_level.sd, "InputStream", lambda **kw: _BrokenStream())
    meter = audio_level.LevelMeter()
    meter.start()
    meter.stop()  # must not raise despite the broken stream
    assert meter._stream is None
