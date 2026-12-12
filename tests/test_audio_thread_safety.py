import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.interaction import tts


class _Stop(Exception):
    pass


class _Abort(Exception):
    pass


class FakeStream:
    instances: list = []
    call_back = True

    def __init__(self, samplerate, channels, dtype, callback, finished_callback):
        self.callback = callback
        self.finished = finished_callback
        self.channels = channels
        self.dtype = dtype
        self.calls: list[tuple[str, int]] = []
        self.written: list = []
        self.latency = 0.05
        FakeStream.instances.append(self)

    def start(self):
        self.calls.append(("start", threading.get_ident()))
        if not FakeStream.call_back:
            return

        def run():
            while True:
                out = np.zeros((256, self.channels), dtype=self.dtype)
                try:
                    self.callback(out, 256, None, None)
                    self.written.append(out.copy())
                except _Stop:
                    self.written.append(out.copy())
                    break
                except _Abort:
                    break
                time.sleep(0.0005)
            self.finished()

        threading.Thread(target=run, daemon=True).start()

    def close(self, ignore_errors=False):
        self.calls.append(("close", threading.get_ident()))


@pytest.fixture
def player(monkeypatch):
    FakeStream.instances = []
    FakeStream.call_back = True
    monkeypatch.setattr(tts, "sd", SimpleNamespace(OutputStream=FakeStream, CallbackStop=_Stop, CallbackAbort=_Abort))
    return tts._Player()


def test_a_line_plays_to_the_end_and_closes_on_the_playing_thread(player):
    samples = np.linspace(-0.5, 0.5, 1000, dtype=np.float32)
    player.play(samples, 24_000)
    player.wait()
    stream = FakeStream.instances[0]
    me = threading.get_ident()
    assert stream.calls == [("start", me), ("close", me)]
    played = np.concatenate(stream.written)[:, 0]
    assert np.allclose(played[:1000], samples)
    assert not played[1000:].any()


def test_stop_from_another_thread_never_touches_the_stream(player):
    player.play(np.zeros(24_000 * 30, dtype=np.float32), 24_000)
    stopper = threading.Thread(target=player.stop)
    stopper.start()
    stopper.join()
    stream = FakeStream.instances[0]
    assert [name for name, _ in stream.calls] == ["start"]
    started = time.monotonic()
    player.wait()
    assert time.monotonic() - started < 1.0
    me = threading.get_ident()
    assert stream.calls == [("start", me), ("close", me)]


def test_stop_releases_wait_even_when_the_device_stopped_calling_back(player):
    FakeStream.call_back = False
    player.play(np.zeros(24_000 * 30, dtype=np.float32), 24_000)
    threading.Timer(0.05, player.stop).start()
    started = time.monotonic()
    player.wait()
    assert time.monotonic() - started < 1.0
    assert [name for name, _ in FakeStream.instances[0].calls] == ["start", "close"]


def test_wait_gives_up_after_the_line_and_a_grace_period(player, monkeypatch):
    FakeStream.call_back = False
    monkeypatch.setattr(tts._Player, "_GRACE_S", 0.1)
    player.play(np.zeros(240, dtype=np.float32), 24_000)
    started = time.monotonic()
    player.wait()
    assert time.monotonic() - started < 1.0
    assert [name for name, _ in FakeStream.instances[0].calls] == ["start", "close"]


def test_interruptions_racing_playback_close_every_stream_once_on_the_playing_thread(player):
    deadline = time.monotonic() + 1.5

    def keep_interrupting():
        while time.monotonic() < deadline:
            player.stop()
            time.sleep(0.001)

    stoppers = [threading.Thread(target=keep_interrupting) for _ in range(3)]
    for t in stoppers:
        t.start()
    while time.monotonic() < deadline:
        player.play(np.zeros(int(24_000 * 0.02), dtype=np.float32), 24_000)
        player.wait()
    for t in stoppers:
        t.join()
    me = threading.get_ident()
    assert len(FakeStream.instances) > 10
    for stream in FakeStream.instances:
        assert stream.calls == [("start", me), ("close", me)]


def test_float64_and_stereo_audio_are_accepted(player):
    player.play(np.zeros((500, 2), dtype=np.float64), 24_000)
    player.wait()
    stream = FakeStream.instances[0]
    assert stream.channels == 2
    assert stream.dtype == np.float32


def test_latency_comes_from_the_playing_stream(player, monkeypatch):
    monkeypatch.setattr(tts, "_player", player)
    assert tts._stream_latency() == 0.0
    FakeStream.call_back = False
    player.play(np.zeros(24_000, dtype=np.float32), 24_000)
    assert tts._stream_latency() == pytest.approx(0.05)
    player.stop()
    player.wait()


def test_play_resamples_to_device_default_samplerate_when_24khz_rejected(monkeypatch):
    seen_rates = []
    seen_lengths = []

    class _RateStrictStream(FakeStream):
        def __init__(self, samplerate, channels, dtype, callback, finished_callback):
            seen_rates.append(samplerate)
            if samplerate == 24_000:
                raise OSError("Invalid sample rate")
            super().__init__(samplerate, channels, dtype, callback, finished_callback)

        def close(self, ignore_errors=False):
            super().close(ignore_errors=ignore_errors)
            seen_lengths.append(sum(len(w) for w in self.written))

    FakeStream.call_back = True
    monkeypatch.setattr(
        tts,
        "sd",
        SimpleNamespace(
            OutputStream=_RateStrictStream,
            CallbackStop=_Stop,
            CallbackAbort=_Abort,
            query_devices=lambda kind=None: {"default_samplerate": 48_000.0},
        ),
    )
    p = tts._Player()
    p.play(np.ones(240, dtype=np.float32), 24_000)
    p.wait()
    assert seen_rates == [24_000, 48_000]
    assert seen_lengths[0] >= 480


def test_play_refreshes_portaudio_when_output_device_stale(monkeypatch):
    events = []
    FakeStream.instances = []
    FakeStream.call_back = True

    class _StaleThenOkStream(FakeStream):
        def __init__(self, samplerate, channels, dtype, callback, finished_callback):
            if "reinit" not in events:
                events.append("fail_before_reinit")
                raise OSError("Device unavailable")
            events.append("open_after_reinit")
            super().__init__(samplerate, channels, dtype, callback, finished_callback)

    monkeypatch.setattr(
        tts,
        "sd",
        SimpleNamespace(
            OutputStream=_StaleThenOkStream,
            CallbackStop=_Stop,
            CallbackAbort=_Abort,
            _terminate=lambda: events.append("terminate"),
            _initialize=lambda: events.append("reinit"),
        ),
    )
    monkeypatch.setattr(tts, "_apply_speaker_from_env", lambda: events.append("apply_speaker"))
    p = tts._Player()
    p.play(np.zeros(240, dtype=np.float32), 24_000)
    p.wait()
    assert events == ["fail_before_reinit", "terminate", "reinit", "apply_speaker", "open_after_reinit"]
