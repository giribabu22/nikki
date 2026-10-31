"""Speech-to-text via the SpeechRecognition package (Google Web Speech backend,
same as before). No changes needed here for the Selenium swap -- this part of
the original project never touched a browser.

How loud counts as speech (the recognizer's energy threshold) is calibrated
ONCE, by calibrate() at startup while the room is quiet, then kept current
by the recognizer's own dynamic adjustment during every listen's wait for
speech. It used to be recalibrated at the start of every listen() -- the
first 0.4s after the mic opened were spent "measuring the background noise",
which is exactly when someone answering Nikki's question starts talking. A
prompt answer was swallowed by the calibration AND raised the threshold
above the speaker's own voice, so it was never heard at all: in games
("rock!", "go!"), the interview, and quick tap commands alike.
"""
from __future__ import annotations

import threading

import numpy as np
import speech_recognition as sr

from nikki.core import debug_log
from nikki.core.config import MIC_DEVICE, OWNER_NAME
from nikki.interaction import tts

# The energy threshold (16-bit RMS) is kept within these bounds however it's
# set -- by calibrate(), or by listen()'s own dynamic adjustment. Without a
# floor, a mic that delivers near-perfect silence between words (noise-
# suppressing headsets do) drags the threshold to ~0 and every flicker of
# noise "starts" a phrase, so each listen runs its full time limit. Without
# a ceiling, one listen next to loud music can leave the bar so high the
# next one can't hear an ordinary voice. Typical speech is several hundred
# to a few thousand; a quiet room tens.
_MIN_ENERGY = 40.0
_MAX_ENERGY = 4000.0
_CALIBRATION_S = 0.6
# Ambient energy below this is digital silence, not a quiet room -- a muted
# or disconnected mic, or the wrong default device.
_SILENT_ENERGY = 1.0


class _Recognizer(sr.Recognizer):
    """sr.Recognizer with energy_threshold clamped to [_MIN_ENERGY,
    _MAX_ENERGY] -- including the adjustments listen() makes internally
    while it waits for speech, which go through this same attribute."""

    @property
    def energy_threshold(self) -> float:
        return self._energy_threshold

    @energy_threshold.setter
    def energy_threshold(self, value: float) -> None:
        self._energy_threshold = min(max(float(value), _MIN_ENERGY), _MAX_ENERGY)


_recognizer = _Recognizer()
# One mic user at a time: calibrate() and listen() must not interleave.
_mic_lock = threading.Lock()

# What the most recent listen() ended with, for callers that want to react
# differently to "nobody spoke" vs "spoke but couldn't be understood":
# "heard", "silence", "unclear", "network", "no_mic", or None before any
# listen. Written and read on the same (worker) thread in practice.
last_status: str | None = None

_device_index: int | None = None
_device_resolved = False


def _resolve_device() -> int | None:
    """The PyAudio input device NIKKI_MIC names (an index, or part of a
    device name, case-insensitive), or None for the system default. Looked
    up once; an unmatched setting is reported and falls back to the
    default rather than leaving Nikki deaf."""
    global _device_index, _device_resolved
    if _device_resolved:
        return _device_index
    _device_resolved = True
    if not MIC_DEVICE:
        return None
    try:
        import pyaudio

        audio = pyaudio.PyAudio()
        try:
            inputs = [
                (i, info["name"])
                for i in range(audio.get_device_count())
                if (info := audio.get_device_info_by_index(i))["maxInputChannels"] > 0
            ]
        finally:
            audio.terminate()
    except Exception as exc:
        print(f"Nikki: couldn't list microphones ({type(exc).__name__}: {exc}) -- using the default", flush=True)
        return None
    if MIC_DEVICE.isdigit() and int(MIC_DEVICE) in {i for i, _ in inputs}:
        _device_index = int(MIC_DEVICE)
    else:
        # Windows lists each mic once per audio API; the first match is the
        # MME entry, the same API sr.Microphone uses for the default device.
        _device_index = next((i for i, name in inputs if MIC_DEVICE.lower() in name.lower()), None)
    if _device_index is None:
        names = ", ".join(sorted({name for _, name in inputs}))
        print(f"Nikki: no microphone matches NIKKI_MIC={MIC_DEVICE!r} -- using the default. Microphones: {names}", flush=True)
    return _device_index


def _microphone() -> sr.Microphone:
    index = _resolve_device()
    return sr.Microphone() if index is None else sr.Microphone(device_index=index)


def microphone_name() -> str:
    """The name of the microphone listen() uses, for logs and diagnostics."""
    index = _resolve_device()
    try:
        import pyaudio

        audio = pyaudio.PyAudio()
        try:
            info = audio.get_default_input_device_info() if index is None else audio.get_device_info_by_index(index)
            return info["name"]
        finally:
            audio.terminate()
    except Exception:
        return "unknown microphone"


def _energy(chunk: bytes) -> float:
    samples = np.frombuffer(chunk, dtype="<i2").astype(np.float64)
    return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0


def calibrate(duration: float = _CALIBRATION_S) -> float | None:
    """Measure the room's background noise and set the speech threshold from
    it. Call at a moment nobody is expected to be talking -- startup, before
    Nikki's first line. Returns the measured ambient energy (None if no
    microphone could be opened), and warns when the mic delivers digital
    silence, which no threshold can fix."""
    with _mic_lock:
        try:
            with _microphone() as source:
                chunks = max(1, int(duration * source.SAMPLE_RATE / source.CHUNK))
                ambient = float(np.mean([_energy(source.stream.read(source.CHUNK)) for _ in range(chunks)]))
        except OSError as exc:
            print(f"Nikki: no microphone available ({exc})", flush=True)
            return None
    _recognizer.energy_threshold = ambient * _recognizer.dynamic_energy_ratio
    name = microphone_name()
    debug_log.log("stt", action="calibrate", microphone=name, ambient=round(ambient, 1), threshold=round(_recognizer.energy_threshold, 1))
    print(f"Nikki: listening on {name!r} (background level {ambient:.1f}, speech threshold {_recognizer.energy_threshold:.0f})", flush=True)
    if ambient < _SILENT_ENERGY:
        print(
            f"Nikki: the microphone {name!r} is sending near-total silence -- it may be muted, unplugged, or not "
            "the mic you talk into. Run `python scripts/mic_check.py` and set NIKKI_MIC to the one that hears you.",
            flush=True,
        )
    return ambient


def listen(phrase_time_limit: float = 4, timeout: float = 5, pause_threshold: float | None = None) -> str | None:
    """Listen on the configured microphone and return recognized text, or
    None (see last_status for why).

    `timeout` bounds how long we wait for speech to *start* (phrase_time_limit
    only caps the phrase once it begins). Without a timeout a silent room
    would hold the microphone -- and the pet's "listening" state -- open
    forever; with one, a quiet tap returns None after a few seconds and the
    pet settles back to idle. Voice mini-games rely on this too.

    `pause_threshold` overrides how long a silence has to run before the
    recognizer decides the phrase is over (library default ~0.8s) -- a
    considered interview answer has longer natural mid-thought pauses than
    that, so callers like Interview Buddy pass a larger value here rather
    than reading as "done" the moment the speaker takes a breath. Only
    applied for this one call and restored after, since `_recognizer` is
    shared across every other listen() call site (quick taps, games).

    Recording starts the moment the mic opens -- no per-listen noise
    calibration (see the module docstring) -- and the recognizer keeps half
    a second of audio from before speech crossed the threshold, so a
    prompt answer's first syllable isn't clipped.
    """
    global last_status
    last_status = None
    with _mic_lock:
        previous_pause_threshold = _recognizer.pause_threshold
        if pause_threshold is not None:
            _recognizer.pause_threshold = pause_threshold
        try:
            try:
                with _microphone() as source:
                    audio = _recognizer.listen(source, phrase_time_limit=phrase_time_limit, timeout=timeout)
            except sr.WaitTimeoutError:
                last_status = "silence"
                return None
            except OSError as exc:
                # No microphone connected/available -- sr.Microphone()'s constructor
                # (PyAudio underneath) raises this instead of one of SpeechRecognition's
                # own exceptions, so it fell through uncaught before and crashed the
                # worker thread. Degrades the same way a timeout does (None, no TTS)
                # rather than speaking it here, since this can fire many times in a
                # row (e.g. every turn of a voice game); callers that want to say so
                # check last_status.
                print(f"Nikki: no microphone available ({exc})", flush=True)
                last_status = "no_mic"
                return None
        finally:
            _recognizer.pause_threshold = previous_pause_threshold
    try:
        text = _recognizer.recognize_google(audio)
    except sr.UnknownValueError:
        last_status = "unclear"
        return None
    except sr.RequestError:
        last_status = "network"
        tts.say(f"{OWNER_NAME}, network error, check your wifi")
        return None
    last_status = "heard"
    print(f"You: {text}", flush=True)
    return text
