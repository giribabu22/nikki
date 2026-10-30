"""Voice-triggered interrupt (opt-in, off by default): while Nikki is
speaking, briefly listen for the user talking over her and stop her
speech, the same way a tap does (see ui_drag.py's _on_tapped). This is
deliberately NOT an always-on mic: the input stream is only ever open
during the bounded window Nikki is actually speaking (started/stopped
around each tts.py sd.play()/sd.wait() call), and it never transcribes or
stores audio -- the callback computes one RMS float per block and
discards the samples immediately, same privacy shape as audio_level.py's
waveform meter (which this module's detection loop is modeled on).

No new dependency: reuses sounddevice.InputStream + numpy RMS, the exact
mechanism audio_level.py already uses, rather than a VAD library like
webrtcvad. That's a deliberate choice, not a corner cut -- on a desktop
with the mic and speakers on the same machine (no headset, no echo
cancellation), Nikki's own voice bleeding into the input stream is the
dominant false-trigger risk, and no VAD library actually solves that
either (VAD classifies speech vs. silence, not whose speech it is; only
acoustic echo cancellation or a headset does). So detection here tracks
an adaptive rolling baseline of the input level (which naturally settles
around Nikki's own steady bleed level while she's talking) and only fires
on a sustained SPIKE above that baseline -- approximating "someone
started talking on top of whatever's already there" rather than "any
sound above silence." It's still an approximation, not real echo
cancellation, which is why this stays opt-in with a documented headset
caveat (.env.example) rather than defaulting on.
"""
from __future__ import annotations

import os
import threading
import time

import numpy as np
import sounddevice as sd

_ENV = "NIKKI_VOICE_INTERRUPT"
_SAMPLE_RATE = 16_000
_SPIKE_MULTIPLIER = 2.5  # current level must exceed the rolling baseline by this much
_MIN_SPIKE_S = 0.35  # sustained above-baseline duration before it counts as "someone's talking"
_BASELINE_ALPHA = 0.05  # exponential-moving-average smoothing for the adaptive baseline
_MIN_ABS_RMS = 0.01  # floor so near-silence rounding noise can never itself count as a spike


def enabled() -> bool:
    """Opt-in gate (same NIKKI_*=true, default-OFF pattern as
    NIKKI_APP_AWARENESS/NIKKI_PRESENCE_SCAN/NIKKI_PASSIVE_MEMORY). Off by
    default: false interrupts from Nikki's own voice bleeding into the mic
    are a real, not just theoretical, risk on a typical laptop without a
    headset -- see the module docstring."""
    return os.getenv(_ENV, "false").strip().lower() == "true"


class VoiceInterruptListener:
    """Bounded start()/stop() lifecycle -- only hot while Nikki is
    actually speaking (mirrors audio_level.LevelMeter's imperative
    start()/stop() around a listen window, not presence.PresenceMonitor's
    persistent poll loop). `on_trigger` is called at most once per
    start()/stop() window, from a fresh daemon thread (not the audio
    callback thread itself, which needs to stay fast and shouldn't block
    on whatever the trigger does)."""

    def __init__(
        self,
        on_trigger,
        spike_multiplier: float = _SPIKE_MULTIPLIER,
        min_spike_s: float = _MIN_SPIKE_S,
    ) -> None:
        self._on_trigger = on_trigger
        self._spike_multiplier = spike_multiplier
        self._min_spike_s = min_spike_s
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self._baseline = 0.0
        self._spike_started_at: float | None = None
        self._triggered = False
        self._generation: int | None = None

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002 (sounddevice callback signature)
        rms = float(np.sqrt(np.mean(np.square(indata))))
        should_fire = False
        with self._lock:
            if self._triggered:
                return
            if self._baseline <= 0.0:
                self._baseline = rms  # seed the baseline on the very first block
            else:
                self._baseline = (1 - _BASELINE_ALPHA) * self._baseline + _BASELINE_ALPHA * rms
            is_spike = rms > _MIN_ABS_RMS and rms > self._baseline * self._spike_multiplier
            now = time.monotonic()
            if is_spike:
                if self._spike_started_at is None:
                    self._spike_started_at = now
                elif now - self._spike_started_at >= self._min_spike_s:
                    self._triggered = True
                    should_fire = True
            else:
                self._spike_started_at = None
        if should_fire:
            threading.Thread(target=self._on_trigger, daemon=True).start()

    @property
    def generation(self) -> int | None:
        """Whatever `generation` was passed to the most recent start() --
        on_trigger stays a plain zero-arg callable (same contract as
        before), but a caller that needs to know which listen window a
        trigger belongs to (see tts.py's stale-interrupt guard) can read
        this from within its own on_trigger callback."""
        return self._generation

    def start(self, generation: int | None = None) -> None:
        """`generation` (the caller's own playback-generation counter, if it
        has one) is recorded on `self.generation` for on_trigger to read, so
        a trigger that only fires after this listen window has already ended
        -- because the callback thread hadn't run yet when stop() was called
        -- can be told apart from a still-current one instead of blindly
        stopping whatever line happens to be playing by the time it runs."""
        if self._stream is not None:
            return
        with self._lock:
            self._baseline = 0.0
            self._spike_started_at = None
            self._triggered = False
            self._generation = generation
        try:
            self._stream = sd.InputStream(channels=1, samplerate=_SAMPLE_RATE, callback=self._callback)
            self._stream.start()
        except Exception:
            # No input device, device busy in exclusive mode, etc -- the
            # interrupt just doesn't fire this window; never worth failing
            # the speech itself over.
            self._stream = None

    def stop(self) -> None:
        if self._stream is None:
            return
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            pass
        self._stream = None
