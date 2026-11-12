"""Talking over her stops her (on by default), without her own voice doing
it: the listener knows how loud she is right now (tts.voice_level_now, from
the audio envelope), learns how much of that leaks into the mic, and fires
only on sound beyond it, sustained for MIN_SPIKE_S (~200 ms)."""
import time

import numpy as np
import pytest

from nikki.avatar import performance
from nikki.interaction import tts, voice_interrupt as vi

BLOCK = int(vi.BLOCK_S * vi._SAMPLE_RATE)
NOISE = 0.003  # a quiet room
COUPLING = 0.05  # how much of her voice reaches the mic (laptop speakers)


def _block(rms: float) -> np.ndarray:
    return np.full((BLOCK, 1), rms, dtype=np.float32)


def _her_voice(seconds: float) -> list[float]:
    """Her loudness per 20 ms block: words of 160 ms, gaps of 80 ms."""
    pattern = [1.0] * 8 + [0.0] * 4
    return [pattern[i % len(pattern)] for i in range(int(seconds / vi.BLOCK_S))]


class _Run:
    """Feeds blocks to a listener; the mic hears her a block late (the
    speaker and the room), plus the room, plus whatever `user` adds."""

    def __init__(self, coupling=COUPLING):
        self.ref = 0.0
        self.fired_at = None
        self.t = 0.0
        self.coupling = coupling
        self.listener = vi.VoiceInterruptListener(on_trigger=self._fire, reference=lambda: self.ref)
        self._previous_ref = 0.0

    def _fire(self):
        self.fired_at = self.t

    def play(self, levels, user=lambda t: 0.0):
        for level in levels:
            self.ref = level
            heard = NOISE + self.coupling * self._previous_ref + user(self.t)
            self._previous_ref = level
            self.listener._callback(_block(heard), BLOCK, None, None)
            self.t += vi.BLOCK_S
        time.sleep(0.05)  # on_trigger runs on its own thread
        return self.fired_at


def test_on_by_default_and_can_be_turned_off(monkeypatch):
    monkeypatch.delenv("NIKKI_VOICE_INTERRUPT", raising=False)
    assert vi.enabled()
    monkeypatch.setenv("NIKKI_VOICE_INTERRUPT", "false")
    assert not vi.enabled()


@pytest.mark.parametrize("coupling", [0.02, 0.05, 0.2])
def test_her_own_voice_never_stops_her(coupling):
    run = _Run(coupling)
    assert run.play(_her_voice(6.0)) is None


def test_talking_over_her_mid_word_stops_her_within_a_quarter_second():
    run = _Run()
    run.play(_her_voice(2.0))
    onset = run.t
    # About as loud in the mic as her own voice: still caught, in ~a quarter second.
    fired = run.play(_her_voice(2.0), user=lambda t: 0.06 if t >= onset else 0.0)
    assert fired is not None
    assert fired - onset <= 0.3


def test_talking_in_her_pause_stops_her_too():
    run = _Run()
    run.play(_her_voice(2.0))
    onset = run.t
    fired = run.play([0.0] * 30, user=lambda t: 0.03 if t >= onset else 0.0)
    # MIN_SPIKE_S, plus her voice's echo window right after her last word.
    assert fired is not None and fired - onset <= vi.MIN_SPIKE_S + vi._REVERB_BLOCKS * vi.BLOCK_S + 0.02


def test_a_cough_shorter_than_the_threshold_does_not():
    run = _Run()
    run.play(_her_voice(2.0))
    onset = run.t
    assert run.play(_her_voice(1.0), user=lambda t: 0.08 if onset <= t < onset + 0.1 else 0.0) is None


def test_nothing_fires_before_it_has_heard_her():
    """A cold start: loud from the first block (she starts mid-word with the
    mic already hot) is not taken for the user."""
    run = _Run()
    assert run.play([1.0] * 10, user=lambda t: 0.0) is None
    assert run.listener._calibrated_s < vi.CALIBRATION_S


def test_what_it_learned_carries_over_to_the_next_line(monkeypatch):
    class _Stream:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(vi.sd, "InputStream", _Stream)
    run = _Run()
    run.play(_her_voice(2.0))
    run.listener.start(generation=2)
    assert run.listener._calibrated_s >= vi.CALIBRATION_S
    assert run.listener._stream.kwargs["blocksize"] == BLOCK  # steady 20 ms blocks
    onset = run.t
    assert run.play(_her_voice(1.0), user=lambda t: 0.06 if t >= onset else 0.0) is not None


def test_tts_reports_her_live_voice_level(monkeypatch):
    perf = performance.build_performance("Hi there", 1.0, envelope=(0.0, 0.9) * 25)
    monkeypatch.setattr(tts, "current_performance", perf)
    monkeypatch.setattr(tts, "output_latency_s", 0.0)
    monkeypatch.setattr(tts, "playback_started_at", time.monotonic() - 0.03)  # second envelope frame
    assert tts.voice_level_now() == pytest.approx(0.9)
    monkeypatch.setattr(tts, "playback_started_at", None)
    assert tts.voice_level_now() == 0.0


def test_the_tts_worker_builds_an_echo_aware_listener(monkeypatch):
    made = {}

    class _Listener:
        def __init__(self, on_trigger, reference=None, **_k):
            made["reference"] = reference
            raise SystemExit  # stop the worker right here

    monkeypatch.setattr(tts, "_load_model", lambda: object())
    monkeypatch.setattr(tts, "_prompt_for", lambda *a, **k: None)
    monkeypatch.setattr(vi, "enabled", lambda: True)
    monkeypatch.setattr(vi, "VoiceInterruptListener", _Listener)
    with pytest.raises(SystemExit):
        tts._worker()
    assert made["reference"] is tts.voice_level_now
