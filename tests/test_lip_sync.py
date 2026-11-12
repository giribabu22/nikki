"""Lip sync from the real voice: the mouth (2D face) and the head lift and
glow (3D avatars) follow the loudness of the synthesized audio, offset by
the speaker's output latency, on every avatar."""
import queue
import threading
import types

import numpy as np
import pytest

from nikki.avatar import performance
from nikki.avatar.avatar_3d import AvatarDriver, TALK_BOB
from nikki.interaction import tts

RATE = 24_000


def _tone(seconds: float, amplitude: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (amplitude * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def _silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE), dtype=np.float32)


def test_envelope_is_shut_in_pauses_and_open_while_she_speaks():
    audio = np.concatenate([_silence(0.2), _tone(0.4), _silence(0.4), _tone(0.2, 0.1)])
    env = performance.speech_envelope(audio, RATE)
    hz = performance.ENVELOPE_HZ
    assert len(env) == int(len(audio) / RATE * hz)
    assert env[int(0.1 * hz)] == 0.0  # before the first word
    assert env[int(0.4 * hz)] > 0.9  # mid word
    assert env[int(0.9 * hz)] == 0.0  # the pause, once the lips have closed
    # The quiet word still moves her mouth, just less than the loud one.
    assert 0.1 < env[int(1.1 * hz)] < env[int(0.4 * hz)]


def test_lips_close_a_little_slower_than_they_open():
    audio = np.concatenate([_tone(0.3), _silence(0.3)])
    env = performance.speech_envelope(audio, RATE)
    first_quiet = int(0.3 * performance.ENVELOPE_HZ)
    assert 0.0 < env[first_quiet] < env[first_quiet - 1]
    assert env[-1] == 0.0


def test_silent_or_empty_audio_never_opens_the_mouth():
    assert performance.speech_envelope(np.zeros(0, dtype=np.float32), RATE) == ()
    assert set(performance.speech_envelope(_silence(0.5), RATE)) == {0.0}


def test_mouth_follows_the_envelope_when_there_is_one():
    audio = np.concatenate([_tone(0.3), _silence(0.5)])
    env = performance.speech_envelope(audio, RATE)
    perf = performance.build_performance("Hi there", 0.8, envelope=env)
    assert performance.mouth_open(perf, 0.15)
    assert not performance.mouth_open(perf, 0.7)
    assert performance.mouth_level(perf, 0.15) == pytest.approx(env[int(0.15 * performance.ENVELOPE_HZ)])
    assert performance.mouth_level(perf, -0.1) == 0.0
    assert performance.mouth_level(perf, 5.0) == 0.0


def test_without_audio_the_word_clock_still_moves_the_mouth():
    perf = performance.build_performance("Hello beautiful world", 3.0)
    assert perf.envelope == ()
    levels = [performance.mouth_level(perf, t / 100) for t in range(300)]
    assert max(levels) > 0.5 and min(levels) == 0.0


def test_playback_attaches_the_real_envelope(monkeypatch):
    """tts builds each line's performance from the samples it plays."""
    seen = {}
    done = threading.Event()

    def wait():
        seen["perf"] = tts.current_performance
        seen["latency"] = tts.output_latency_s

    monkeypatch.setattr(tts.sd, "play", lambda *_a: None)
    monkeypatch.setattr(tts.sd, "wait", wait)
    monkeypatch.setattr(tts.sd, "get_stream", lambda: types.SimpleNamespace(latency=0.08))
    playback = queue.Queue()
    audio = np.concatenate([_tone(0.3), _silence(0.2)])
    playback.put(("Hi there.", audio, len(audio) / RATE, "happy", None, None, None, done))
    threading.Thread(target=tts._play_loop, args=(playback, None), daemon=True).start()
    assert done.wait(5)
    perf = seen["perf"]
    assert perf.envelope == performance.speech_envelope(audio, RATE)
    assert seen["latency"] == pytest.approx(0.08)


def test_unknown_stream_latency_is_zero(monkeypatch):
    def boom():
        raise RuntimeError("no stream")

    monkeypatch.setattr(tts.sd, "get_stream", boom)
    assert tts._stream_latency() == 0.0


def _frame(driver, **kwargs):
    base = dict(action="idle", status="idle", facing=1, tilt=0.0, hop=0.0,
                voice_live=False, mouth_open=False, playing=None)
    base.update(kwargs)
    return driver.frame(**base)


@pytest.mark.parametrize("model", ["michelle", "human", "girl", "robot"])
def test_every_3d_avatar_moves_with_the_voice_level(model):
    driver = AvatarDriver(model)
    _frame(driver)
    loud = _frame(driver, voice_live=True, mouth_open=True, mouth_level=1.0)
    assert loud["voiceLevel"] == 1.0
    assert loud["talkBob"] == pytest.approx(TALK_BOB)
    pause = _frame(driver, voice_live=True, mouth_open=False, mouth_level=0.0)
    assert pause["talkBob"] == 0.0
    assert 0.0 < pause["voiceLevel"] < 1.0  # still talking: the glow dims, it doesn't go out
    after = _frame(driver, voice_live=False, mouth_open=False, mouth_level=0.0)
    assert after["voiceLevel"] == 0.0


def test_a_steady_voice_does_not_resend_the_scene_every_tick():
    driver = AvatarDriver("michelle")
    _frame(driver, voice_live=True, mouth_open=True, mouth_level=0.81)
    again = _frame(driver, voice_live=True, mouth_open=True, mouth_level=0.83)
    assert "voiceLevel" not in again and "talkBob" not in again
