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
cancellation.

Echo-aware mode (the default since 2026-11-13): tts passes a `reference`,
how loud her own voice is at this moment (the audio envelope it is
playing, see performance.speech_envelope). The listener learns how much of
her voice leaks into the mic (`coupling`) and the room's own level
(`noise`), and only fires when the mic is louder than her voice plus the
room can explain, for MIN_SPIKE_S -- someone talking over her, whether she
is mid-word or between words. It stays quiet until it has heard her for
CALIBRATION_S, so a cold start can't mistake her for you. With no
reference (other callers, older behavior) it falls back to the rolling
baseline above. NIKKI_VOICE_INTERRUPT=false turns it off.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd

_ENV = "NIKKI_VOICE_INTERRUPT"
_SAMPLE_RATE = 16_000
_SPIKE_MULTIPLIER = 2.5  # current level must exceed the rolling baseline by this much
_MIN_SPIKE_S = 0.35  # sustained above-baseline duration before it counts as "someone's talking"
_BASELINE_ALPHA = 0.05  # exponential-moving-average smoothing for the adaptive baseline
_MIN_ABS_RMS = 0.01  # floor so near-silence rounding noise can never itself count as a spike

# -- echo-aware mode (a reference signal is given) --------------------------
BLOCK_S = 0.02  # 20 ms input blocks: steady timing for the sustain check
# Over this long, sustained, beyond what her voice + the room explain = you.
MIN_SPIKE_S = 0.2
# How far above what her voice and the room explain the mic must be. Tuned
# by simulation (her bleed 0.02-0.2 RMS, +-35% jitter, 20-40 ms echo delay):
# no self-triggers, ~0.26 s average to catch someone talking over her.
ECHO_MARGIN = 1.8
NOISE_MARGIN = 2.0
# Her gaps between words briefly read as "not over"; the sustain timer only
# drains at this share of real time there instead of resetting.
_SUSTAIN_LEAK = 0.25
# Her voice heard this long (while clearly speaking) before it may fire.
CALIBRATION_S = 0.6
_LEARN_ALPHA = 0.08  # EMA weight for noise/coupling updates
_REVERB_BLOCKS = 2  # expected bleed uses her loudest level of the last 40 ms
_SPEAKING_REF = 0.3  # reference above this: she's clearly mid-word (learn coupling)
_QUIET_REF = 0.05  # reference below this: she's silent (learn the room)


def enabled() -> bool:
    """On by default: talking over her stops her, like a tap (echo-aware,
    see the module docstring). NIKKI_VOICE_INTERRUPT=false turns it off."""
    return os.getenv(_ENV, "true").strip().lower() != "false"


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
        reference=None,
    ) -> None:
        self._on_trigger = on_trigger
        self._spike_multiplier = spike_multiplier
        self._min_spike_s = min_spike_s
        # Echo-aware mode: reference() is her own voice level now (0-1).
        # What it learns survives from line to line (same room, same mic).
        self._reference = reference
        self._noise: float | None = None
        self._coupling = 0.0
        self._calibrated_s = 0.0
        self._recent_ref: deque = deque(maxlen=_REVERB_BLOCKS)
        self._over_s = 0.0
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self._baseline = 0.0
        self._spike_started_at: float | None = None
        self._triggered = False
        self._generation: int | None = None

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002 (sounddevice callback signature)
        rms = float(np.sqrt(np.mean(np.square(indata))))
        if self._reference is not None:
            self._echo_aware(rms, frames / _SAMPLE_RATE)
            return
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

    def _echo_aware(self, rms: float, block_s: float) -> None:
        """One block in echo-aware mode: compare the mic with what her voice
        and the room explain, learn from blocks that aren't you, and fire
        after MIN_SPIKE_S of sustained excess."""
        try:
            ref = min(max(float(self._reference()), 0.0), 1.0)
        except Exception:
            ref = 0.0
        should_fire = False
        with self._lock:
            if self._triggered:
                return
            self._recent_ref.append(ref)
            loudest = max(self._recent_ref)
            if self._noise is None:
                self._noise = rms
            threshold = max(_MIN_ABS_RMS, NOISE_MARGIN * self._noise + ECHO_MARGIN * self._coupling * loudest)
            over = self._calibrated_s >= CALIBRATION_S and rms > threshold
            if over:
                self._over_s += block_s
                if self._over_s >= MIN_SPIKE_S - 1e-9:
                    self._triggered = True
                    should_fire = True
            else:
                self._over_s = max(0.0, self._over_s - block_s * _SUSTAIN_LEAK)
            if not over and self._over_s == 0.0:
                # Nobody talking over her: learn from it.
                if loudest < _QUIET_REF:
                    self._noise += _LEARN_ALPHA * (rms - self._noise)
                elif ref > _SPEAKING_REF:
                    sample = max(rms - self._noise, 0.0) / ref
                    if self._calibrated_s == 0.0:
                        self._coupling = sample
                    else:
                        self._coupling += _LEARN_ALPHA * (sample - self._coupling)
                    self._calibrated_s += block_s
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
            self._over_s = 0.0
            self._recent_ref.clear()
        try:
            blocksize = int(BLOCK_S * _SAMPLE_RATE) if self._reference is not None else 0
            self._stream = sd.InputStream(channels=1, samplerate=_SAMPLE_RATE, blocksize=blocksize, callback=self._callback)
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
