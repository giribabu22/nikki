"""Voice-triggered interrupt (on by default; NIKKI_VOICE_INTERRUPT=false
turns it off): while Nikki is speaking, briefly listen for the user talking
over her and stop her speech, the same way a tap does (see ui_drag.py's _on_tapped). This is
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
import speech_recognition as sr
from nikki.core import permissions
from nikki.interaction import audio_lock
from nikki.interaction.tts import sd

_ENV = "NIKKI_VOICE_INTERRUPT"
_SAMPLE_RATE = 16_000
_SPIKE_MULTIPLIER = 2.5
_MIN_SPIKE_S = 0.35
_BASELINE_ALPHA = 0.05
_MIN_ABS_RMS = 0.01

BLOCK_S = 0.02
MIN_SPIKE_S = 0.2
ECHO_MARGIN = 1.8
NOISE_MARGIN = 2.0
_SUSTAIN_LEAK = 0.25
CALIBRATION_S = 0.6
_LEARN_ALPHA = 0.08
_REVERB_BLOCKS = 4
_SPEAKING_REF = 0.3
_QUIET_REF = 0.05

_calibration_epoch = 0


def invalidate_calibration() -> None:
    """Signal listeners to re-adapt noise/echo calibration (e.g. after a speaker
    or microphone change)."""
    global _calibration_epoch
    _calibration_epoch += 1


def _resolve_input_device() -> int | None:
    """Resolve NIKKI_MIC dynamically to a sounddevice input device index, or
    None for the system default."""
    spec = os.getenv("NIKKI_MIC", "").strip()
    if not spec:
        return None
    try:
        with audio_lock.LOCK:
            devices = sd.query_devices()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.voice_interrupt:87", _nikki_exc)
        return None
    inputs = [
        (i, str(dev.get("name", f"Microphone {i}")))
        for i, dev in enumerate(devices)
        if dev.get("max_input_channels", 0) > 0
    ]
    if spec.isdigit():
        idx = int(spec)
        return idx if any(i == idx for i, _ in inputs) else None
    lower = spec.lower()
    return next((i for i, name in inputs if lower in name.lower()), None)

_RING_S = 1.5
PREROLL_S = 0.25
HANDOFF_CLAIM_S = 3.0
_READ_WAIT_S = 0.5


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
        self._reference = reference
        self._noise: float | None = None
        self._coupling = 0.0
        self._calibrated_s = 0.0
        self._recent_ref: deque = deque(maxlen=_REVERB_BLOCKS)
        self._over_s = 0.0
        self._ring: deque = deque(maxlen=max(1, int(_RING_S / BLOCK_S)))
        self._blocks_seen = 0
        self._spike_start_block: int | None = None
        self._stream_sink: dict | None = None
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self._baseline = 0.0
        self._spike_started_at: float | None = None
        self._triggered = False
        self._generation: int | None = None
        self._epoch = _calibration_epoch
        self._last_device: int | None = None

    def reset_calibration(self) -> None:
        with self._lock:
            self._noise = None
            self._coupling = 0.0
            self._calibrated_s = 0.0
            self._over_s = 0.0
            self._recent_ref.clear()

    def _callback(self, indata, frames, time_info, status) -> None:
        rms = float(np.sqrt(np.mean(np.square(indata))))
        if self._reference is not None:
            self._ring.append(_pcm16(indata))
            self._blocks_seen += 1
            self._echo_aware(rms, frames / _SAMPLE_RATE)
            return
        should_fire = False
        with self._lock:
            if self._triggered:
                return
            if self._baseline <= 0.0:
                self._baseline = rms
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
                if self._over_s == 0.0:
                    self._spike_start_block = self._blocks_seen - 1
                self._over_s += block_s
                if self._over_s >= MIN_SPIKE_S - 1e-9:
                    self._triggered = True
                    should_fire = True
            else:
                self._over_s = max(0.0, self._over_s - block_s * _SUSTAIN_LEAK)
            if not over and self._over_s == 0.0:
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
    def triggered(self) -> bool:
        return self._triggered

    def _preroll_locked(self) -> bytes:
        blocks = list(self._ring)
        first = self._blocks_seen - len(blocks)
        spike = self._spike_start_block if self._spike_start_block is not None else self._blocks_seen
        start = max(0, spike - int(PREROLL_S / BLOCK_S) - first)
        return b"".join(blocks[start:])

    def preroll(self) -> bytes:
        """The mic audio from PREROLL_S before the sound that fired, as
        16-bit PCM -- what you'd said by the time she stopped."""
        with self._lock:
            return self._preroll_locked()

    def detach(self) -> "HandoffSource | None":
        """After firing: hand the still-open mic stream over as a
        HandoffSource (preroll first, then live) and free this listener for
        the next line. None if there is no stream or it hasn't fired."""
        with self._lock:
            if self._stream is None or not self._triggered or self._stream_sink is None:
                return None
            handoff = HandoffSource(self._stream, self._preroll_locked())
            self._stream_sink["sink"] = handoff
            self._stream = None
            self._stream_sink = None
            return handoff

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
        if not permissions.is_granted("mic_access"):
            return
        if self._stream is not None:
            return
        device = _resolve_input_device()
        if self._epoch != _calibration_epoch or device != self._last_device:
            self.reset_calibration()
            self._epoch = _calibration_epoch
            self._last_device = device
        with self._lock:
            self._baseline = 0.0
            self._spike_started_at = None
            self._triggered = False
            self._generation = generation
            self._over_s = 0.0
            self._recent_ref.clear()
            self._ring.clear()
            self._blocks_seen = 0
            self._spike_start_block = None
        sink: dict = {"sink": None}

        def callback(indata, frames, time_info, status):
            target = sink["sink"]
            if target is not None:
                target.feed(indata)
            else:
                self._callback(indata, frames, time_info, status)

        self._stream_sink = sink
        blocksize = int(BLOCK_S * _SAMPLE_RATE) if self._reference is not None else 0
        with audio_lock.LOCK:
            targets = (device, None) if device is not None else (None,)
            for target_dev in targets:
                stream = None
                try:
                    kw: dict = {
                        "channels": 1,
                        "samplerate": _SAMPLE_RATE,
                        "blocksize": blocksize,
                        "callback": callback,
                    }
                    if target_dev is not None:
                        kw["device"] = target_dev
                    stream = sd.InputStream(**kw)
                    stream.start()
                    self._stream = stream
                    return
                except Exception:
                    if stream is not None:
                        try:
                            stream.close(ignore_errors=True)
                        except Exception as _nikki_exc:
                            from nikki.core.app_log import report_error as _nikki_report_error
                            _nikki_report_error("interaction.voice_interrupt:323", _nikki_exc)
            self._stream = None

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        with audio_lock.LOCK:
            try:
                stream.stop()
                stream.close()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.voice_interrupt:335", _nikki_exc)


def _pcm16(indata) -> bytes:
    """A float block (-1..1, first channel) as 16-bit little-endian PCM."""
    mono = np.asarray(indata, dtype=np.float32).reshape(len(indata), -1)[:, 0]
    return (np.clip(mono, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class HandoffSource(sr.AudioSource):
    """A speech_recognition AudioSource over the barge-in listener's
    still-open stream: reads return the preroll first, then live audio as it
    arrives. Closing it (leaving the `with`, or nobody claiming it within
    HANDOFF_CLAIM_S) stops the stream."""

    SAMPLE_RATE = _SAMPLE_RATE
    SAMPLE_WIDTH = 2
    CHUNK = 1024

    def __init__(self, stream, preroll: bytes = b"") -> None:
        self._stream = stream
        self._buffer = bytearray(preroll)
        self._cond = threading.Condition()
        self._closed = False
        self.stream = self
        self._expiry = threading.Timer(HANDOFF_CLAIM_S, self._expire)
        self._expiry.daemon = True
        self._expiry.start()
        self.claimed = False

    def feed(self, indata) -> None:
        with self._cond:
            if not self._closed:
                self._buffer.extend(_pcm16(indata))
                self._cond.notify_all()

    def read(self, frames: int) -> bytes:
        wanted = frames * self.SAMPLE_WIDTH
        with self._cond:
            self._cond.wait_for(lambda: len(self._buffer) >= wanted or self._closed, timeout=_READ_WAIT_S)
            if self._closed and not self._buffer:
                return b""
            chunk = bytes(self._buffer[:wanted])
            del self._buffer[:wanted]
        return chunk + b"\0" * (wanted - len(chunk))

    def _expire(self) -> None:
        if not self.claimed:
            self.close()

    def close(self) -> None:
        with self._cond:
            if self._closed:
                return
            self._closed = True
            self._cond.notify_all()
        self._expiry.cancel()
        with audio_lock.LOCK:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.voice_interrupt:397", _nikki_exc)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
        return False


_handoff: HandoffSource | None = None
_handoff_lock = threading.Lock()


def handoff_allowed() -> bool:
    """Only with the default microphone: NIKKI_MIC may name a device the
    interrupt stream (system default) isn't."""
    from nikki.core import config

    return not config.mic_device()


def offer_handoff(source: HandoffSource | None) -> None:
    """The latest interruption's audio, waiting for the next listen."""
    global _handoff
    if source is None:
        return
    with _handoff_lock:
        previous, _handoff = _handoff, source
    if previous is not None:
        previous.close()


def claim_handoff() -> HandoffSource | None:
    """Take the waiting interruption audio, if it's still open."""
    global _handoff
    with _handoff_lock:
        source, _handoff = _handoff, None
    if source is None or source._closed:
        return None
    source.claimed = True
    return source
