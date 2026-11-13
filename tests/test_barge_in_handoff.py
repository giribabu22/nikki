"""What you said while talking over her isn't lost: the barge-in listener's
open mic stream, with the audio from just before you started, becomes the
next listen's source -- no gap between "she stopped" and "she's listening"."""
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import speech_recognition as sr

from nikki.interaction import stt, tts, voice_interrupt as vi

BLOCK = int(vi.BLOCK_S * vi._SAMPLE_RATE)


class _Stream:
    def __init__(self, callback=None, **kwargs):
        self.callback = callback
        self.kwargs = kwargs
        self.stopped = self.closed = False

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


@pytest.fixture
def streams(monkeypatch):
    made = []

    def factory(**kwargs):
        stream = _Stream(**kwargs)
        made.append(stream)
        return stream

    monkeypatch.setattr(vi.sd, "InputStream", factory)
    yield made
    vi.offer_handoff(None)
    leftover = vi.claim_handoff()
    if leftover is not None:
        leftover.close()


def _block(level: float) -> np.ndarray:
    return np.full((BLOCK, 1), level, dtype=np.float32)


def _fire(streams, user_level=0.3):
    """A listener that has heard her, then hears you over her. Returns
    (listener, stream, the block index you started at)."""
    ref = {"v": 0.0}
    fired = threading.Event()
    listener = vi.VoiceInterruptListener(on_trigger=fired.set, reference=lambda: ref["v"])
    listener.start(generation=1)
    stream = streams[-1]
    # 1.5 s of her voice (8 blocks on, 4 off), bleeding in at 0.05.
    previous = 0.0
    for i in range(75):
        ref["v"] = 1.0 if i % 12 < 8 else 0.0
        stream.callback(_block(0.003 + 0.05 * previous), BLOCK, None, None)
        previous = ref["v"]
    onset = listener._blocks_seen  # your first block's number
    while not fired.is_set():
        ref["v"] = 1.0
        stream.callback(_block(0.003 + 0.05 + user_level), BLOCK, None, None)
        fired.wait(0.01)
    return listener, stream, onset


def test_the_preroll_starts_just_before_you_did(streams):
    listener, _stream, onset = _fire(streams)
    assert len(listener._ring) == listener._ring.maxlen  # the ring has rolled
    pre = listener.preroll()
    blocks = len(pre) // (BLOCK * 2)
    spoken_blocks = listener._blocks_seen - onset
    assert blocks == spoken_blocks + int(vi.PREROLL_S / vi.BLOCK_S)
    first = np.frombuffer(pre[: BLOCK * 2], "<i2")
    assert abs(int(first[0])) < 0.1 * 32767  # before you: just her bleed


def test_after_firing_the_stream_feeds_the_handoff_not_the_listener(streams):
    listener, stream, _ = _fire(streams)
    handoff = listener.detach()
    assert handoff is not None and listener._stream is None
    preroll_len = len(handoff._buffer)
    stream.callback(_block(0.5), BLOCK, None, None)  # you, still talking
    assert len(handoff._buffer) == preroll_len + BLOCK * 2
    # The preroll comes out first, then the live audio.
    out = handoff.read(preroll_len // 2)
    assert out == listener.preroll()
    live = np.frombuffer(handoff.read(BLOCK), "<i2")
    assert live[0] == int(0.5 * 32767)
    handoff.close()
    assert stream.stopped and stream.closed


def test_a_listener_that_did_not_fire_hands_nothing_over(streams):
    listener = vi.VoiceInterruptListener(on_trigger=lambda: None, reference=lambda: 0.0)
    listener.start()
    assert listener.detach() is None


def test_an_unclaimed_handoff_closes_itself(streams, monkeypatch):
    monkeypatch.setattr(vi, "HANDOFF_CLAIM_S", 0.05)
    listener, stream, _ = _fire(streams)
    vi.offer_handoff(listener.detach())
    time.sleep(0.2)
    assert stream.closed
    assert vi.claim_handoff() is None


def test_claiming_takes_it_once_and_keeps_it_open(streams, monkeypatch):
    monkeypatch.setattr(vi, "HANDOFF_CLAIM_S", 0.1)
    listener, stream, _ = _fire(streams)
    vi.offer_handoff(listener.detach())
    handoff = vi.claim_handoff()
    assert handoff is not None and vi.claim_handoff() is None
    time.sleep(0.25)
    assert not stream.closed  # claimed: the listen owns it now
    handoff.close()


def test_a_newer_interruption_replaces_an_older_one(streams):
    first, first_stream, _ = _fire(streams)
    vi.offer_handoff(first.detach())
    second, _s, _ = _fire(streams)
    newer = second.detach()
    vi.offer_handoff(newer)
    assert first_stream.closed
    assert vi.claim_handoff() is newer
    newer.close()


def test_a_read_with_nothing_new_returns_silence_not_a_hang(monkeypatch):
    monkeypatch.setattr(vi, "_READ_WAIT_S", 0.05)
    handoff = vi.HandoffSource(_Stream(), b"")
    started = time.monotonic()
    assert handoff.read(100) == b"\0" * 200
    assert time.monotonic() - started < 0.5
    handoff.close()
    assert handoff.read(100) == b""


# -- the next listen reads it ----------------------------------------------------


def test_listen_hears_what_was_said_over_her(monkeypatch):
    rate = vi._SAMPLE_RATE
    t = np.arange(int(0.6 * rate)) / rate
    phrase = (np.sin(2 * np.pi * 220 * t) * 0.3).astype(np.float32)
    silence = np.zeros(int(1.2 * rate), dtype=np.float32)
    preroll = vi._pcm16(np.concatenate([phrase, silence]).reshape(-1, 1))
    stream = _Stream()
    handoff = vi.HandoffSource(stream, preroll)
    captured = []
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt, "_baseline_threshold", None)
    monkeypatch.setattr(stt._recognizer, "energy_threshold", 300)
    monkeypatch.setattr(stt, "_microphone", lambda: (_ for _ in ()).throw(AssertionError("opened the mic")))
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio: captured.append(audio) or "make it friday")

    class _Quiet:
        def __enter__(self):
            return self

        def __exit__(self, *_e):
            return False

    monkeypatch.setattr(stt.audio_duck, "ducked", lambda: _Quiet())
    assert stt.listen(phrase_time_limit=6, timeout=3, source=handoff) == "make it friday"
    samples = np.frombuffer(captured[0].frame_data, "<i2").astype(float)
    assert np.sqrt(np.mean(samples[: len(samples) // 2] ** 2)) > 1000  # the phrase itself, from the first syllable
    assert stream.closed  # done with it: the stream is released


def test_tts_hands_over_when_talked_over_with_the_default_mic(monkeypatch):
    offered = []
    monkeypatch.setattr(vi, "offer_handoff", offered.append)
    monkeypatch.setattr(vi, "handoff_allowed", lambda: True)
    marker = object()
    listener = SimpleNamespace(triggered=True, detach=lambda: marker, start=lambda g: None, stop=lambda: None)
    _play_one(monkeypatch, listener)
    assert offered == [marker]


@pytest.mark.parametrize("triggered, allowed", [(False, True), (True, False)])
def test_no_handoff_without_a_barge_in_or_with_a_named_mic(monkeypatch, triggered, allowed):
    offered = []
    monkeypatch.setattr(vi, "offer_handoff", offered.append)
    monkeypatch.setattr(vi, "handoff_allowed", lambda: allowed)
    listener = SimpleNamespace(triggered=triggered, detach=lambda: object(), start=lambda g: None, stop=lambda: None)
    _play_one(monkeypatch, listener)
    assert offered == []


def _play_one(monkeypatch, listener):
    monkeypatch.setattr(tts.sd, "play", lambda *_a: None)
    monkeypatch.setattr(tts.sd, "wait", lambda: None)
    monkeypatch.setattr(tts.sd, "get_stream", lambda: SimpleNamespace(latency=0.0))
    done = threading.Event()
    playback = queue.Queue()
    playback.put(("Hello there.", np.zeros(2400, dtype=np.float32), 0.1, None, None, None, None, done))
    threading.Thread(target=tts._play_loop, args=(playback, listener), daemon=True).start()
    assert done.wait(5)


def test_only_the_default_microphone_hands_over(monkeypatch):
    from nikki.core import config

    monkeypatch.setattr(config, "MIC_DEVICE", "")
    assert vi.handoff_allowed()
    monkeypatch.setattr(config, "MIC_DEVICE", "USB Headset")
    assert not vi.handoff_allowed()


def test_the_next_listen_uses_the_waiting_audio(monkeypatch):
    from nikki.core.orchestrator import Trace
    from nikki.ui import bubble

    marker = object()
    monkeypatch.setattr(vi, "claim_handoff", lambda: marker)
    calls = []
    monkeypatch.setattr(bubble.stt, "listen", lambda **kw: calls.append(kw) or "make it friday")
    worker = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    worker.bus = SimpleNamespace(publish=lambda *a, **k: None)
    worker.level_meter = SimpleNamespace(start=lambda: None, stop=lambda: None)
    worker.orchestrator = SimpleNamespace(trace=Trace())
    assert worker._listen_once(timeout=6.0) == "make it friday"
    assert calls[0]["source"] is marker
