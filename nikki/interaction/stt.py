"""Speech-to-text. The SpeechRecognition package captures the phrase from the
microphone (energy-based start and stop, with the calibrated threshold
below); faster-whisper then turns it into text on this PC, so nothing you say
leaves the machine. NIKKI_STT_BACKEND=google keeps the old Google Web Speech
path, which is also what listen() falls back to if the local model can't be
loaded at all.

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

import os
import shutil
import sys
import threading
import time

import numpy as np
import speech_recognition as sr

from nikki.core import debug_log, latency
from nikki.core.config import MIC_DEVICE, OWNER_NAME, STT_BACKEND, STT_DEVICE, STT_MODEL
from nikki.interaction import audio_duck, stt_filter, tts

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
# The quiet-room threshold calibrate() measured. Each listen starts from it:
# the recognizer's own adjustment while waiting for speech can climb next
# to loud music, and must not leave the next listen unable to hear you.
_baseline_threshold: float | None = None
# One mic user at a time: calibrate() and listen() must not interleave.
_mic_lock = threading.Lock()

# What the most recent listen() ended with, for callers that want to react
# differently to "nobody spoke" vs "spoke but couldn't be understood":
# "heard", "silence", "unclear", "network", "no_mic", or None before any
# listen. Written and read on the same (worker) thread in practice.
last_status: str | None = None

_device_index: int | None = None
_device_resolved = False

# -- local transcription ----------------------------------------------------------

# Whisper invents words for breath and silence ("Thank you.", "you"). With
# its VAD filter on little gets through; a segment the model itself doubts
# was speech is dropped as well.
_NO_SPEECH_PROB = 0.6

_whisper_model = None
_whisper_failed: str | None = None  # why the local model is unavailable, once known
_whisper_lock = threading.Lock()
_preload_started = False
# How long the last transcription took, for the latency readout.
last_transcribe_s: float | None = None


def _has_nvidia_gpu() -> bool:
    """Is an NVIDIA driver installed? Asked before the GPU attempt, without
    importing torch: on a machine with no NVIDIA card that import is ~2 s and
    hundreds of MB of RAM spent only to learn the GPU isn't there."""
    if sys.platform == "win32":
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        return os.path.exists(os.path.join(system_root, "System32", "nvcuda.dll"))
    return shutil.which("nvidia-smi") is not None


def _load_whisper():
    """The local model, loaded on first use: on the CPU in int8 by default
    (STT_DEVICE "cpu" -- no GPU, no torch), or with NIKKI_STT_DEVICE=cuda on
    the GPU if CTranslate2 can drive it, the CPU otherwise. None if it can't
    be loaded at all, with the reason in _whisper_failed (then Google Web
    Speech is used)."""
    global _whisper_model, _whisper_failed
    with _whisper_lock:
        if _whisper_model is not None or _whisper_failed is not None:
            return _whisper_model
        gpu = STT_DEVICE != "cpu" and _has_nvidia_gpu()
        try:
            if gpu:
                try:
                    import torch  # noqa: F401 -- puts its cuDNN/cuBLAS DLLs where CTranslate2 looks for them
                except (ImportError, OSError):
                    pass
            from faster_whisper import WhisperModel
        except (ImportError, OSError) as exc:
            _whisper_failed = f"faster-whisper isn't installed ({exc})"
            print(f"Nikki: {_whisper_failed} -- using Google Web Speech instead", flush=True)
            return None
        started = time.monotonic()
        reason = ""
        attempts = (("cuda", "float16"), ("cpu", "int8")) if gpu else (("cpu", "int8"),)
        for device, compute_type in attempts:
            try:
                model = WhisperModel(STT_MODEL, device=device, compute_type=compute_type)
                # A GPU whose libraries are missing fails here, not at load.
                list(model.transcribe(np.zeros(8000, dtype=np.float32), language="en")[0])
            except Exception as exc:  # noqa: BLE001 -- whatever went wrong, the next device may work
                reason = f"{type(exc).__name__}: {exc}"
                continue
            _whisper_model = model
            seconds = round(time.monotonic() - started, 1)
            debug_log.log("stt", action="load_model", model=STT_MODEL, device=device, seconds=seconds)
            print(f"Nikki: speech recognition is local ({STT_MODEL} on {device}, loaded in {seconds}s)", flush=True)
            return model
        _whisper_failed = reason
        print(f"Nikki: couldn't load the speech model {STT_MODEL!r} ({reason}) -- using Google Web Speech instead", flush=True)
        return None


def warmup(blocking: bool = True, force_retry: bool = False) -> bool:
    """Load and warm up the local Whisper model, blocking until loaded if requested."""
    if STT_BACKEND == "google":
        return True
    if force_retry:
        global _whisper_failed, _whisper_model
        with _whisper_lock:
            if _whisper_model is None:
                _whisper_failed = None
    if blocking:
        return _load_whisper() is not None
    preload()
    return ready()


def preload() -> None:
    """Start loading the local model in the background now, so the first
    listen doesn't pay for it (on the very first run that is a download)."""
    global _preload_started
    if _preload_started or STT_BACKEND == "google":
        return
    _preload_started = True
    threading.Thread(target=_load_whisper, name="nikki-stt-load", daemon=True).start()


def ready() -> bool:
    """Whether listen() can answer without first waiting for the model, so a
    tap during the first-run download can be told so instead of hanging."""
    if STT_BACKEND == "google" or _whisper_model is not None or _whisper_failed is not None:
        return True
    preload()
    return False


def _transcribe_whisper(audio: sr.AudioData, model) -> str:
    raw = audio.get_raw_data(convert_rate=16_000, convert_width=2)
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    segments, _info = model.transcribe(samples, language="en", vad_filter=True, condition_on_previous_text=False)
    text = " ".join(
        s.text.strip()
        for s in segments
        if s.no_speech_prob < _NO_SPEECH_PROB
        and s.text.strip()
        and stt_filter.keep_segment(s.no_speech_prob, getattr(s, "avg_logprob", None), getattr(s, "compression_ratio", None))
    )
    cleaned = stt_filter.clean_transcript(text)
    if cleaned != text:
        debug_log.log("stt", action="hallucination_dropped", heard=text[:120], kept=cleaned[:120])
    return cleaned


def _transcribe(audio: sr.AudioData) -> str | None:
    """Text for a captured phrase, or None with last_status saying why."""
    global last_status, last_transcribe_s
    started = time.monotonic()
    model = _load_whisper() if STT_BACKEND != "google" else None
    if model is not None:
        text = _transcribe_whisper(audio, model)
        last_transcribe_s = time.monotonic() - started
        latency.record("stt", last_transcribe_s)
        debug_log.log("stt", action="transcribe", backend="whisper", seconds=round(last_transcribe_s, 2), heard=bool(text))
        if not text:
            last_status = "unclear"
            return None
        return text
    try:
        text = _recognizer.recognize_google(audio)
    except sr.UnknownValueError:
        last_status = "unclear"
        return None
    except sr.RequestError:
        last_status = "network"
        tts.say(f"{OWNER_NAME}, network error, check your wifi")
        return None
    last_transcribe_s = time.monotonic() - started
    latency.record("stt", last_transcribe_s)
    debug_log.log("stt", action="transcribe", backend="google", seconds=round(last_transcribe_s, 2), heard=True)
    return text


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


def list_microphones() -> list[tuple[int, str]]:
    """Return all available audio input devices as (index, name) tuples."""
    try:
        import pyaudio
        audio = pyaudio.PyAudio()
        try:
            inputs = []
            seen_names = set()
            for i in range(audio.get_device_count()):
                try:
                    info = audio.get_device_info_by_index(i)
                    if info.get("maxInputChannels", 0) > 0:
                        name = info.get("name", f"Microphone {i}")
                        if name not in seen_names:
                            inputs.append((i, name))
                            seen_names.add(name)
                except Exception:
                    pass
            return inputs
        finally:
            audio.terminate()
    except Exception:
        return []


def set_microphone_device(target: str | int | None) -> None:
    """Dynamically set the active microphone device by index or partial name."""
    global _device_index, _device_resolved
    if target is None or target == "":
        _device_index = None
    elif isinstance(target, int):
        _device_index = target
    elif str(target).isdigit():
        _device_index = int(target)
    else:
        mics = list_microphones()
        _device_index = next((i for i, name in mics if str(target).lower() in name.lower()), None)
    _device_resolved = True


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
    preload()
    with _mic_lock:
        try:
            # Measured with other apps' music turned down: the bar is for
            # the quiet room, not for whatever was playing at startup.
            with audio_duck.ducked(), _microphone() as source:
                chunks = max(1, int(duration * source.SAMPLE_RATE / source.CHUNK))
                ambient = float(np.mean([_energy(source.stream.read(source.CHUNK)) for _ in range(chunks)]))
        except OSError as exc:
            print(f"Nikki: no microphone available ({exc})", flush=True)
            return None
    global _baseline_threshold
    _recognizer.energy_threshold = ambient * _recognizer.dynamic_energy_ratio
    _baseline_threshold = _recognizer.energy_threshold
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


# Set by cancel_listen(): the listen in progress stops at its next chunk of
# audio. Cleared when a listen starts, so it never cancels a later one.
_cancel_requested = threading.Event()
# Set by finish_listen(): the active listen stops recording and returns the audio
# collected so far for transcription immediately.
_finish_requested = threading.Event()


class _ListenCancelled(Exception):
    pass


class _CancellableStream:
    """The microphone's stream, but:
    1) a read() after cancel_listen() raises _ListenCancelled to abort immediately.
    2) a read() after finish_listen() returns empty bytes (b"") to cleanly close
       the active phrase and transcribe whatever was spoken so far.
    """

    def __init__(self, stream, cancel: threading.Event, finish: threading.Event | None = None) -> None:
        self._stream = stream
        self._cancel = cancel
        self._finish = finish

    def read(self, size):
        if self._cancel.is_set():
            raise _ListenCancelled
        if self._finish is not None and self._finish.is_set():
            return b""
        return self._stream.read(size)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def cancel_listen() -> None:
    """End the listen in progress now, with last_status "cancelled": the
    user typed instead of talking (BrowserWorker.submit_typed). No-op when
    the mic isn't open."""
    _cancel_requested.set()


def finish_listen() -> None:
    """End the listen in progress now and immediately transcribe what was
    spoken so far, without waiting for the silence pause threshold.
    No-op when the mic isn't open."""
    _finish_requested.set()


def listen(phrase_time_limit: float = 4, timeout: float = 5, pause_threshold: float | None = None, source=None) -> str | None:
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

    `source` replaces the microphone for this one listen -- the barge-in
    listener's audio (voice_interrupt.HandoffSource), which starts with
    what you said while she was still talking.
    """
    global last_status
    last_status = None
    _cancel_requested.clear()
    _finish_requested.clear()
    with _mic_lock:
        previous_pause_threshold = _recognizer.pause_threshold
        if pause_threshold is not None:
            _recognizer.pause_threshold = pause_threshold
        if _baseline_threshold is not None:
            _recognizer.energy_threshold = _baseline_threshold
        try:
            try:
                # Other apps' sound turned down while the mic is open, so
                # music doesn't drown out (or out-threshold) your voice.
                with audio_duck.ducked(), (source if source is not None else _microphone()) as mic:
                    if getattr(mic, "stream", None) is not None:
                        mic.stream = _CancellableStream(mic.stream, _cancel_requested, _finish_requested)
                    audio = _recognizer.listen(mic, phrase_time_limit=phrase_time_limit, timeout=timeout)
            except sr.WaitTimeoutError:
                last_status = "silence"
                return None
            except _ListenCancelled:
                last_status = "cancelled"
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
            except Exception as exc:
                print(f"Nikki: microphone listen failed ({type(exc).__name__}: {exc})", flush=True)
                last_status = "no_mic"
                return None
        finally:
            _recognizer.pause_threshold = previous_pause_threshold
    phrase_ended = time.monotonic()  # the mic just closed: the user stopped talking
    text = _transcribe(audio)
    if text is None:
        return None
    latency.heard(phrase_ended)
    last_status = "heard"
    print(f"You: {text}", flush=True)
    return text
