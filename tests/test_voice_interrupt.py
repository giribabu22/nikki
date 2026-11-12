"""Tests for nikki/voice_interrupt.py -- the opt-in voice-triggered
interrupt (NIKKI_VOICE_INTERRUPT). Drives VoiceInterruptListener._callback
directly with synthetic numpy frames (constant-amplitude "silence"/"tone"
arrays), never touching a real sounddevice.InputStream -- same
"never touch real hardware" convention as test_presence.py. start()/stop()
are tested for their own logic (guard against double-start, exception
safety) with sounddevice.InputStream monkeypatched to a fake."""
import threading
import time

import numpy as np
import pytest

from nikki.interaction import voice_interrupt


def _frames(rms: float, n: int = 160) -> np.ndarray:
    """A constant-amplitude block whose RMS is exactly `rms` (a DC-offset
    array has RMS == the offset itself, avoiding the need for real audio)."""
    return np.full((n, 1), rms, dtype=np.float32)


# -- enabled() ----------------------------------------------------------


def test_enabled_by_default_since_it_became_echo_aware(monkeypatch):
    monkeypatch.delenv("NIKKI_VOICE_INTERRUPT", raising=False)
    assert voice_interrupt.enabled() is True
    monkeypatch.setenv("NIKKI_VOICE_INTERRUPT", "false")
    assert voice_interrupt.enabled() is False


def test_enabled_true_when_flag_set(monkeypatch):
    monkeypatch.setenv("NIKKI_VOICE_INTERRUPT", "true")
    assert voice_interrupt.enabled() is True


# -- VoiceInterruptListener._callback (pure trigger logic) ----------------


def _listener(**kwargs):
    triggered = []
    listener = voice_interrupt.VoiceInterruptListener(on_trigger=lambda: triggered.append(True), **kwargs)
    return listener, triggered


def _wait_for_trigger(triggered, timeout=1.0):
    """_callback fires on_trigger from a fresh daemon thread, not inline --
    give it a moment to actually run. A bounded iteration count, not a
    time.monotonic()-based deadline: several tests monkeypatch
    voice_interrupt.time.monotonic, which -- since voice_interrupt.py's
    `import time` is the same module object as this file's -- freezes
    time.monotonic() globally for the whole process, not just inside
    voice_interrupt.py."""
    for _ in range(int(timeout / 0.01)):
        if triggered:
            return
        time.sleep(0.01)


def test_steady_low_level_never_triggers():
    listener, triggered = _listener()
    for _ in range(20):
        listener._callback(_frames(0.02), 160, None, None)
    _wait_for_trigger(triggered, timeout=0.2)
    assert triggered == []


def test_sudden_sustained_spike_triggers(monkeypatch):
    listener, triggered = _listener(min_spike_s=0.05)
    # Establish a quiet baseline first (Nikki's own steady bleed level).
    for _ in range(10):
        listener._callback(_frames(0.02), 160, None, None)
    # A loud, sustained spike well above that baseline -- simulate elapsed
    # time by monkeypatching time.monotonic so the test doesn't need a real
    # 50ms sleep between callback calls.
    clock = [1000.0]
    monkeypatch.setattr(voice_interrupt.time, "monotonic", lambda: clock[0])
    for _ in range(5):
        listener._callback(_frames(0.2), 160, None, None)
        clock[0] += 0.02
    _wait_for_trigger(triggered)
    assert triggered == [True]


def test_brief_spike_below_min_duration_does_not_trigger(monkeypatch):
    listener, triggered = _listener(min_spike_s=1.0)  # needs a full second sustained
    for _ in range(10):
        listener._callback(_frames(0.02), 160, None, None)
    clock = [1000.0]
    monkeypatch.setattr(voice_interrupt.time, "monotonic", lambda: clock[0])
    listener._callback(_frames(0.2), 160, None, None)
    clock[0] += 0.1  # well short of the 1.0s requirement
    listener._callback(_frames(0.2), 160, None, None)
    _wait_for_trigger(triggered, timeout=0.2)
    assert triggered == []


def test_intermittent_spikes_reset_the_sustain_timer(monkeypatch):
    """A spike that drops back below baseline before min_spike_s elapses
    doesn't accumulate toward a later spike -- each sustained run starts
    the clock over, so scattered noise blips can't add up to a trigger."""
    listener, triggered = _listener(min_spike_s=0.5)
    for _ in range(10):
        listener._callback(_frames(0.02), 160, None, None)
    clock = [1000.0]
    monkeypatch.setattr(voice_interrupt.time, "monotonic", lambda: clock[0])
    listener._callback(_frames(0.2), 160, None, None)  # spike starts
    clock[0] += 0.4  # short of 0.5s
    listener._callback(_frames(0.02), 160, None, None)  # drops back down -- resets
    clock[0] += 0.4
    listener._callback(_frames(0.2), 160, None, None)  # a fresh spike, only 0.4s in
    _wait_for_trigger(triggered, timeout=0.2)
    assert triggered == []


def test_a_gradually_rising_steady_bleed_does_not_trigger(monkeypatch):
    """The adaptive baseline is the whole point: Nikki's own voice settles
    to a roughly steady level while she's talking, and the baseline should
    track it rather than reading every block as a fresh spike above
    "silence."""
    listener, triggered = _listener(min_spike_s=0.05)
    clock = [1000.0]
    monkeypatch.setattr(voice_interrupt.time, "monotonic", lambda: clock[0])
    # A steady bleed level, sustained for a while -- the baseline should
    # converge to roughly this level and stop counting it as a spike.
    for _ in range(200):
        listener._callback(_frames(0.05), 160, None, None)
        clock[0] += 0.02
    _wait_for_trigger(triggered, timeout=0.2)
    assert triggered == []


def test_triggers_at_most_once_per_window(monkeypatch):
    listener, triggered = _listener(min_spike_s=0.05)
    for _ in range(10):
        listener._callback(_frames(0.02), 160, None, None)
    clock = [1000.0]
    monkeypatch.setattr(voice_interrupt.time, "monotonic", lambda: clock[0])
    for _ in range(20):
        listener._callback(_frames(0.3), 160, None, None)
        clock[0] += 0.02
    _wait_for_trigger(triggered)
    assert triggered == [True]  # not called again on every subsequent loud block


# -- generation (stale-interrupt guard support) --------------------------


def test_generation_is_none_before_any_start():
    listener, _triggered = _listener()
    assert listener.generation is None


def test_generation_reflects_the_value_passed_to_start(monkeypatch):
    monkeypatch.setattr(
        voice_interrupt.sd, "InputStream", lambda **kw: _FakeStreamForGeneration()
    )
    listener, _triggered = _listener()
    listener.start(generation=7)
    assert listener.generation == 7


def test_generation_updates_on_a_later_start(monkeypatch):
    monkeypatch.setattr(
        voice_interrupt.sd, "InputStream", lambda **kw: _FakeStreamForGeneration()
    )
    listener, _triggered = _listener()
    listener.start(generation=1)
    listener.stop()
    listener.start(generation=2)
    assert listener.generation == 2


def test_on_trigger_stays_a_zero_arg_callable(monkeypatch):
    # Regression: on_trigger must NOT be called with the generation as a
    # positional argument -- that broke every existing zero-arg on_trigger
    # callback (including this module's own tests) the first time this was
    # tried. Callers that need the generation read it from
    # listener.generation inside their own on_trigger, not from an argument.
    monkeypatch.setattr(
        voice_interrupt.sd, "InputStream", lambda **kw: _FakeStreamForGeneration()
    )
    listener, triggered = _listener(min_spike_s=0.05)
    listener.start(generation=3)
    for _ in range(10):
        listener._callback(_frames(0.02), 160, None, None)
    clock = [1000.0]
    monkeypatch.setattr(voice_interrupt.time, "monotonic", lambda: clock[0])
    for _ in range(5):
        listener._callback(_frames(0.3), 160, None, None)
        clock[0] += 0.02
    _wait_for_trigger(triggered)
    assert triggered == [True]  # the zero-arg lambda fired without a TypeError


class _FakeStreamForGeneration:
    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass


# -- start()/stop() lifecycle (sounddevice mocked, no real hardware) ------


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


def test_start_opens_a_stream(monkeypatch):
    created = []
    monkeypatch.setattr(voice_interrupt.sd, "InputStream", lambda **kw: created.append(_FakeStream(**kw)) or created[-1])
    listener, _triggered = _listener()
    listener.start()
    assert len(created) == 1
    assert created[0].started is True


def test_start_is_idempotent(monkeypatch):
    created = []
    monkeypatch.setattr(voice_interrupt.sd, "InputStream", lambda **kw: created.append(_FakeStream(**kw)) or created[-1])
    listener, _triggered = _listener()
    listener.start()
    listener.start()
    assert len(created) == 1  # second call is a no-op, not a second stream


def test_stop_closes_the_stream(monkeypatch):
    created = []
    monkeypatch.setattr(voice_interrupt.sd, "InputStream", lambda **kw: created.append(_FakeStream(**kw)) or created[-1])
    listener, _triggered = _listener()
    listener.start()
    listener.stop()
    assert created[0].stopped is True
    assert created[0].closed is True


def test_stop_before_start_is_a_safe_noop():
    listener, _triggered = _listener()
    listener.stop()  # must not raise


def test_start_survives_a_device_error(monkeypatch):
    def _raise(**kw):
        raise OSError("no input device")

    monkeypatch.setattr(voice_interrupt.sd, "InputStream", _raise)
    listener, _triggered = _listener()
    listener.start()  # must not raise
