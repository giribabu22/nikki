"""Text-to-speech. Three voices share one pipeline (queue, playback, mouth
sync, interruption): Kokoro (kokoro_voice.py, the default -- a small ONNX
model on the CPU, ~0.5 GB of RAM), OmniVoice (opt-in with
NIKKI_TTS_BACKEND=omnivoice -- a GPU diffusion model with designed, cloned
voices, but torch + CUDA and several GB of RAM/VRAM), and Windows' built-in
voice (light_voice.py -- a few MB, for tiny machines or as the fallback).
NIKKI_TTS_BACKEND=kokoro|omnivoice|light picks one outright.

The rest of this docstring is about OmniVoice. Model weights download from
Hugging Face on first use; after that everything runs locally, offline.

Voice Design mode (picking a voice via `instruct` alone, e.g. "female,
moderate pitch") re-samples a slightly different-sounding voice on EVERY
call -- there's no fixed seed, so back-to-back lines don't sound like the
same character. To keep Nikki's voice consistent, the very first run
bootstraps a real voice: one line is generated with `instruct`, then that
audio becomes a voice-clone reference (model.create_voice_clone_prompt) and
is saved to disk (_VOICE_PROMPT_FILE). Every call after that -- this run and
every future run -- clones from the saved prompt instead of re-rolling a
new voice each time.

A model instance isn't safe to touch from multiple threads at once, and the
floating-bubble UI calls say() from background worker threads (one per tap)
while timers fire on their own thread too. So there's a single dedicated
worker thread that owns the one model instance and processes a queue; say()
itself stays synchronous (blocks until speech finishes, same as before) by
waiting on a per-call event -- callers don't need to know any of this
happens behind a queue.
"""
from __future__ import annotations

import contextlib
import os
import queue
import re
import sys
import importlib.util
import inspect
import threading
import time

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


_MISSING = object()


class _LazySoundDevice:
    """Proxy that defers importing sounddevice until first used.
    Avoids ~300 ms PortAudio device probe on the main thread during startup."""

    def __init__(self) -> None:
        self.__dict__["_real"] = None

    def _load(self):
        real = self.__dict__["_real"]
        if real is None:
            if sys.platform == "win32":
                # Python 3.11's platform.win32_ver() runs `cmd /c ver` via shell=True
                # without CREATE_NO_WINDOW on first platform.system() call (which
                # sounddevice triggers at import time), flashing a console window.
                import platform

                orig_syscmd_ver = getattr(platform, "_syscmd_ver", None)
                if orig_syscmd_ver is not None and getattr(platform, "_uname_cache", None) is None:
                    platform._syscmd_ver = lambda *a, **kw: ("", "", "")
                    try:
                        import sounddevice as real_sd
                    finally:
                        platform._syscmd_ver = orig_syscmd_ver
                else:
                    import sounddevice as real_sd
            else:
                import sounddevice as real_sd
            self.__dict__["_real"] = real_sd
            return real_sd
        return real

    def __getattr__(self, name: str):
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value: Any):
        real = self._load()
        originals = self.__dict__.setdefault("_originals", {})
        if name not in originals:
            originals[name] = getattr(real, name, _MISSING)
        setattr(real, name, value)

    def __delattr__(self, name: str):
        real = self._load()
        original = self.__dict__.setdefault("_originals", {}).pop(name, _MISSING)
        if original is _MISSING:
            delattr(real, name)
        else:
            setattr(real, name, original)


sd: Any = _LazySoundDevice()

torch = None  # type: ignore[assignment]
OmniVoice = None  # type: ignore[assignment,misc]
VoiceClonePrompt = None  # type: ignore[assignment,misc]
_OMNIVOICE_MISSING: object = None
try:
    _HAS_OMNIVOICE = (
        importlib.util.find_spec("torch") is not None and importlib.util.find_spec("omnivoice") is not None
    )
    if not _HAS_OMNIVOICE:
        _OMNIVOICE_MISSING = ImportError("omnivoice (or torch) isn't installed")
except (ImportError, ValueError) as _err:
    _HAS_OMNIVOICE = False
    _OMNIVOICE_MISSING = _err
_voice_stack_lock = threading.Lock()


class VoiceStackUnavailable(RuntimeError):
    """torch/OmniVoice are installed but couldn't be imported (a broken DLL,
    a half-finished install)."""


def _import_voice_stack() -> bool:
    """Import torch and OmniVoice into this module's globals (once; safe from
    any thread) and pick the device. False -- with _HAS_OMNIVOICE switched
    off, so say() falls back to its no-voice path -- if they can't be loaded.
    A name a test already replaced with a stand-in is left alone."""
    global torch, OmniVoice, VoiceClonePrompt, _HAS_OMNIVOICE, _OMNIVOICE_MISSING, _DEVICE, _DTYPE
    with _voice_stack_lock:
        if torch is not None and OmniVoice is not None and VoiceClonePrompt is not None:
            return True
        try:
            import torch as real_torch
            from omnivoice import OmniVoice as real_omnivoice
            from omnivoice import VoiceClonePrompt as real_prompt
        except (ImportError, OSError) as err:
            _HAS_OMNIVOICE = False
            _OMNIVOICE_MISSING = err
            return False
        if torch is None:
            torch = real_torch
            _DEVICE = "cuda:0" if real_torch.cuda.is_available() else "cpu"
            _DTYPE = real_torch.float16 if _DEVICE.startswith("cuda") else real_torch.float32
        if OmniVoice is None:
            OmniVoice = real_omnivoice
        if VoiceClonePrompt is None:
            VoiceClonePrompt = real_prompt
        return True

from nikki.avatar import performance
from nikki.core import app_log, debug_log, latency, resources, settings
from nikki.interaction import audio_lock, kokoro_voice, light_voice, voice_delivery, voice_interrupt
from nikki.core.config import DATA_DIR


def _resample_linear(data: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Linearly resample `(frames, channels)` audio when an output device rejects 24 kHz."""
    if src_rate == dst_rate or len(data) < 2:
        return data
    new_len = max(1, int(round(len(data) * (dst_rate / float(src_rate)))))
    positions = np.linspace(0.0, len(data) - 1, new_len)
    src_x = np.arange(len(data))
    cols = [np.interp(positions, src_x, data[:, ch]) for ch in range(data.shape[1])]
    return np.ascontiguousarray(np.column_stack(cols).astype(np.float32))


def _output_default_samplerate() -> int | None:
    query = getattr(sd, "query_devices", None)
    if query is None:
        return None
    try:
        with audio_lock.LOCK:
            info = query(kind="output")
        sr = int(round(float(info.get("default_samplerate") or 0)))
        return sr if sr > 0 else None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.tts:178", _nikki_exc)
        return None


def _refresh_output_audio() -> bool:
    """Reinitialize PortAudio when Windows audio devices change mid-session."""
    global _speaker_spec_applied
    terminate = getattr(sd, "_terminate", None)
    initialize = getattr(sd, "_initialize", None)
    if not callable(terminate) or not callable(initialize):
        return False
    try:
        with audio_lock.LOCK:
            terminate()
            initialize()
        _speaker_spec_applied = False
        _apply_speaker_from_env()
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.tts:196", _nikki_exc)
        return False


class _Player:
    _GRACE_S = 3.0

    def __init__(self) -> None:
        self._stream = None
        self._done = threading.Event()
        self._halt = threading.Event()
        self._duration_s = 0.0

    def _start_stream(self, data: np.ndarray, rate: int) -> None:
        self._done.clear()
        self._halt.clear()
        self._duration_s = len(data) / float(rate)
        position = [0]
        halt = self._halt

        def callback(outdata, frames, _time_info, _status) -> None:
            if halt.is_set():
                outdata.fill(0)
                raise sd.CallbackAbort
            start = position[0]
            chunk = data[start:start + frames]
            count = len(chunk)
            outdata[:count] = chunk
            position[0] = start + count
            if count < frames:
                outdata[count:] = 0
                raise sd.CallbackStop

        with audio_lock.LOCK:
            stream = sd.OutputStream(
                samplerate=rate, channels=data.shape[1], dtype=data.dtype,
                callback=callback, finished_callback=self._done.set,
            )
            try:
                stream.start()
            except Exception:
                stream.close(ignore_errors=True)
                raise
            self._stream = stream

    def play(self, samples, rate: int) -> None:
        self._close()
        data = np.asarray(samples)
        if data.dtype.kind == "f" and data.dtype != np.float32:
            data = data.astype(np.float32)
        if data.ndim == 1:
            data = data.reshape(-1, 1)
        data = np.ascontiguousarray(data)
        try:
            self._start_stream(data, rate)
            return
        except Exception as first_exc:
            alt_rate = _output_default_samplerate()
            if alt_rate and alt_rate != rate:
                try:
                    self._start_stream(_resample_linear(data, rate, alt_rate), alt_rate)
                    return
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("interaction.tts:258", _nikki_exc)
            if _refresh_output_audio():
                try:
                    self._start_stream(data, rate)
                    return
                except Exception:
                    alt_rate = _output_default_samplerate()
                    if alt_rate and alt_rate != rate:
                        try:
                            self._start_stream(_resample_linear(data, rate, alt_rate), alt_rate)
                            return
                        except Exception as _nikki_exc:
                            from nikki.core.app_log import report_error as _nikki_report_error
                            _nikki_report_error("interaction.tts:270", _nikki_exc)
            raise first_exc

    def wait(self) -> bool | None:
        if self._stream is None:
            return
        finished = self._done.wait(self._duration_s + self._GRACE_S)
        self._close()
        return finished

    def stop(self) -> None:
        self._halt.set()
        self._done.set()

    def halted(self) -> bool:
        return self._halt.is_set()

    def get_stream(self):
        if self._stream is None:
            raise RuntimeError("nothing is playing")
        return self._stream

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        with audio_lock.LOCK:
            try:
                stream.close(ignore_errors=True)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.tts:300", _nikki_exc)


_player = _Player()

_SEPARATOR_RE = re.compile(r"[_/|\\]")
_STAGE_DIRECTION_RE = re.compile(r"\*[^*\n]{1,60}\*")
_SYMBOL_RE = re.compile(r"[*~^`#@<>{}\[\]+=]")
_EMOJI_RE = re.compile(
    "[" "\U0001f300-\U0001faff" "\U00002600-\U000027bf" "\U0001f1e6-\U0001f1ff" "\U0000fe00-\U0000fe0f" "]+",
    flags=re.UNICODE,
)


def _clean_for_speech(text: str) -> str:
    if not isinstance(text, (str, bytes)):
        text = str(text)
    cleaned = _STAGE_DIRECTION_RE.sub(" ", text)
    cleaned = cleaned.replace("\ufffd", "'")
    cleaned = _EMOJI_RE.sub("", cleaned)
    cleaned = _SEPARATOR_RE.sub(" ", cleaned)
    cleaned = _SYMBOL_RE.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()

for _name in ("stdout", "stderr"):
    _stream = getattr(sys, _name)
    if _stream is None:
        setattr(sys, _name, open(os.devnull, "w"))
        continue
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError, OSError):
        pass

_queue: "queue.Queue[tuple[str, float, float, str | None, str | None, str | None, float, threading.Event]]" = queue.Queue()
_worker_thread: threading.Thread | None = None
_lock = threading.Lock()

last_said: str | None = None
last_said_at = 0.0

_said_listeners: list = []


def add_said_listener(fn) -> None:
    if fn not in _said_listeners:
        _said_listeners.append(fn)


def remove_said_listener(fn) -> None:
    if fn in _said_listeners:
        _said_listeners.remove(fn)


_capture = threading.local()


@contextlib.contextmanager
def capture_lines(lines: list[str]):
    previous = getattr(_capture, "lines", None)
    _capture.lines = lines
    try:
        yield lines
    finally:
        _capture.lines = previous


def captured_lines() -> list[str] | None:
    return getattr(_capture, "lines", None)


def _capture_line(text: str, record_as: str | None) -> None:
    lines = getattr(_capture, "lines", None)
    if lines is None or record_as == "":
        return
    line = str(text if record_as is None else record_as).strip()
    if line and lines[-1:] != [line]:
        lines.append(line)


def _notify_said(text: str, mood: str | None, priority: str | None) -> None:
    for fn in list(_said_listeners):
        try:
            fn(text, mood, priority)
        except Exception as exc:
            print(f"Nikki: speech listener failed ({type(exc).__name__}: {exc})", flush=True)


_interrupted = threading.Event()
_interrupt_epoch = 0
_interrupt_epoch_lock = threading.Lock()
_interrupt_listeners: list = []
_in_flight = 0
_in_flight_lock = threading.Lock()


def add_interrupt_listener(fn) -> None:
    if fn not in _interrupt_listeners:
        _interrupt_listeners.append(fn)


def remove_interrupt_listener(fn) -> None:
    if fn in _interrupt_listeners:
        _interrupt_listeners.remove(fn)


def interrupted() -> bool:
    return _interrupted.is_set()


RESUME_WINDOW_S = 180.0
_cut_off: list[str] = []
_cut_off_at: float | None = None
_cut_lock = threading.Lock()


def _start_cut_off(line: str | None, now: float) -> None:
    global _cut_off, _cut_off_at
    with _cut_lock:
        _cut_off = [line] if line else []
        _cut_off_at = now


def _note_dropped(text: str) -> None:
    """A line skipped because of the interrupt joins the unsaid record."""
    with _cut_lock:
        if _cut_off_at is not None and text and text not in _cut_off:
            _cut_off.append(text)


def cut_off_record(now: float | None = None) -> tuple[list[str], float | None]:
    """(lines left unsaid by the last interruption, when it happened), or
    ([], None) when nothing was cut off in the last RESUME_WINDOW_S. The
    first line was partly heard; the rest were never played."""
    now = time.monotonic() if now is None else now
    with _cut_lock:
        if _cut_off_at is None or not _cut_off or now - _cut_off_at > RESUME_WINDOW_S:
            return [], None
        return list(_cut_off), _cut_off_at


def cut_off_lines(now: float | None = None) -> list[str]:
    return cut_off_record(now)[0]


def forget_cut_off(at: float | None = None) -> None:
    """Drop the unsaid record -- only the one from `at`, when given, so a
    fresh interruption during the resume itself survives."""
    global _cut_off, _cut_off_at
    with _cut_lock:
        if at is None or at == _cut_off_at:
            _cut_off, _cut_off_at = [], None


def clear_interrupt() -> None:
    _interrupted.clear()


OUTCOME_PLAYED = "played"
OUTCOME_SILENT = "silent"
OUTCOME_INTERRUPTED = "interrupted"
OUTCOME_FAILED = "failed"
OUTCOME_UNCERTAIN = "uncertain"
OUTCOME_UNAVAILABLE = "unavailable"
OUTCOME_EMPTY = "empty"


@dataclass(frozen=True)
class SpeechOutcome:
    status: str
    detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.status in (OUTCOME_PLAYED, OUTCOME_SILENT)


_thread_outcome = threading.local()


def clear_last_outcome() -> None:
    _thread_outcome.value = None


def last_outcome() -> SpeechOutcome | None:
    return getattr(_thread_outcome, "value", None)


def _set_thread_outcome(status: str, detail: str | None = None) -> SpeechOutcome:
    outcome = SpeechOutcome(status=status, detail=detail)
    _thread_outcome.value = outcome
    return outcome


def _set_done_outcome(done: Any, status: str, detail: str | None = None) -> None:
    if hasattr(done, "outcome"):
        done.outcome = SpeechOutcome(status=status, detail=detail)


def _was_stopped_since(done: Any) -> bool:
    enqueued_epoch = getattr(done, "enqueued_epoch", None)
    if enqueued_epoch is None:
        return False
    with _interrupt_epoch_lock:
        return _interrupt_epoch > enqueued_epoch


class _Done(threading.Event):
    """One say()'s completion, set once its line has played or been
    dropped. Setting it releases the line's in-flight count, so a line
    queued without waiting (say(wait=False)) still counts until it's over.
    `said` is (shown text, recorded text, mood, priority), announced when
    the line starts playing (_announce_said)."""

    def __init__(self, said: tuple | None = None, enqueued_epoch: int | None = None) -> None:
        super().__init__()
        self.said = said
        self.enqueued_epoch = enqueued_epoch
        self.outcome: SpeechOutcome | None = None
        self.before_playback = None

    def set(self) -> None:
        global _in_flight
        if not self.is_set():
            with _in_flight_lock:
                _in_flight -= 1
        super().set()


def is_busy() -> bool:
    """True while any say() is in flight -- queued, being synthesized, or
    playing."""
    return _in_flight > 0


SILENT_SETTING = "NIKKI_SILENT_MODE"
_SILENT_JOIN_S = 6.0
_SILENT_MAX_CHARS = 600
_silent_lock = threading.Lock()
_silent_line = ""
_silent_at = float("-inf")


def silent() -> bool:
    return settings.get_bool(SILENT_SETTING)


def set_silent(on: bool) -> bool:
    on = bool(on)
    settings.save(SILENT_SETTING, on)
    if on:
        _player.stop()
    return on


def _show_silently(cleaned: str, mood: str | None, priority: str | None, record_as: str | None) -> None:
    global last_said, last_said_at, last_finished_at, _silent_line, _silent_at
    if record_as == "" or not cleaned:
        return
    now = time.monotonic()
    with _silent_lock:
        joined = cleaned
        if now - _silent_at < _SILENT_JOIN_S and _silent_line and _silent_line == last_said:
            joined = _silent_line if _silent_line.endswith(cleaned) else f"{_silent_line} {cleaned}"
        if len(joined) > _SILENT_MAX_CHARS:
            joined = cleaned
        _silent_line, _silent_at = joined, now
        last_said, last_said_at, last_finished_at = joined, now, now
    _notify_said(cleaned if record_as is None else record_as, mood, priority)
    latency.playing()


def _allow_output(done) -> bool:
    guard = getattr(done, "before_playback", None)
    if guard is None:
        return True
    try:
        if guard():
            return True
    except Exception as exc:
        debug_log.log("tts", action="playback_guard_failed", error=type(exc).__name__)
    _set_done_outcome(done, OUTCOME_FAILED, "playback_not_authorized")
    return False


def _show_said_silently(done) -> None:
    said = getattr(done, "said", None)
    if said is not None:
        done.said = None
        shown, recorded, mood, priority = said
        _show_silently(shown, mood, priority, recorded)

current_performance: "performance.NikkiPerformance | None" = None
playback_started_at: float | None = None
last_finished_at: float | None = None
output_latency_s: float = 0.0

_playback_generation = 0
_generation_lock = threading.Lock()
_active_interrupt_listener = None
_current_recordable = True

_VOICE_INSTRUCT = "female, high pitch"
_SPEECH_SPEED = 1.0
_BOOTSTRAP_LINE = "Hi, I'm Nikki! It's so nice to meet you, teehee!"
_VOICE_PROMPT_FILE = DATA_DIR / "nikki_voice_prompt.pt"


@dataclass(frozen=True)
class Voice:
    """One character voice: designed once from `instruct` (OmniVoice's fixed
    vocabulary -- gender, age, pitch, accent), then cloned from the saved
    `prompt_file` on every line after, so it never drifts. `effect` is a
    post-processing color the vocabulary can't express (a robot's metal)."""

    instruct: str
    prompt_file: Path
    effect: str | None = None
    kokoro: str = kokoro_voice.DEFAULT_VOICE
    kokoro_pitch: float = 1.0


DEFAULT_VOICE = "nikki"
VOICES: dict[str, Voice] = {
    DEFAULT_VOICE: Voice(_VOICE_INSTRUCT, _VOICE_PROMPT_FILE, kokoro="af_heart:70,af_sky:30", kokoro_pitch=1.04),
    "michelle": Voice("female, young adult, moderate pitch", DATA_DIR / "voice_prompt_michelle.pt", kokoro="af_bella"),
    "clonex": Voice(
        "female, young adult, low pitch", DATA_DIR / "voice_prompt_clonex.pt", kokoro="bf_emma", kokoro_pitch=0.97
    ),
    "robot": Voice(
        "female, child, high pitch", DATA_DIR / "voice_prompt_robot.pt", effect="robot",
        kokoro="af_sky", kokoro_pitch=1.08,
    ),
}
_voice_name = DEFAULT_VOICE

_ROBOT_RING_HZ = 55.0
_ROBOT_COMB_S = 0.006


def set_voice(name: str | None) -> str:
    """Which voice the next lines are spoken in (unknown names: the
    original). Takes effect from the next line synthesized."""
    global _voice_name
    _voice_name = name if name in VOICES else DEFAULT_VOICE
    return _voice_name


def current_voice() -> str:
    return _voice_name


def _soft_clip(samples: np.ndarray) -> np.ndarray:
    """Soft-limit samples exceeding [-1.0, 1.0] to prevent harsh digital clipping."""
    if len(samples) == 0:
        return samples
    peak = float(np.abs(samples).max())
    if peak <= 1.0:
        return samples
    return np.tanh(samples).astype(samples.dtype)


def _robotize(samples: "np.ndarray") -> "np.ndarray":
    """A robot's voice from a human one: part ring-modulated (metallic
    buzz) plus a short comb echo (tinny resonance), at the same peak level."""
    if len(samples) == 0:
        return samples
    t = np.arange(len(samples)) / _SAMPLE_RATE
    mixed = 0.55 * samples + 0.45 * samples * np.sin(2 * np.pi * _ROBOT_RING_HZ * t)
    delay = int(_ROBOT_COMB_S * _SAMPLE_RATE)
    out = mixed.copy()
    out[delay:] += 0.35 * mixed[:-delay]
    peak = float(np.abs(out).max()) or 1.0
    return _soft_clip((out * (float(np.abs(samples).max()) / peak)).astype(samples.dtype))

_SPEECH_RATE = 165

_NUM_DIFFUSION_STEPS = 16
_SAMPLE_RATE = 24000
_DEVICE = "cpu"
_DTYPE = None


def _wants_light_voice() -> bool:
    """Should she speak with Windows' built-in voice (light_voice.py) instead
    of OmniVoice? NIKKI_TTS_BACKEND=light or omnivoice decides outright;
    otherwise ("auto") the light voice is used where OmniVoice can't be: on
    a low-memory machine (core/resources.py) or when it isn't installed."""
    if not light_voice.installed():
        return False
    backend = os.getenv("NIKKI_TTS_BACKEND", "").strip().lower()
    if backend == "light":
        return True
    if backend == "omnivoice":
        return False
    return resources.is_low() or not _HAS_OMNIVOICE


_LIGHT_VOICE = _wants_light_voice()
_KOKORO_VOICE = kokoro_voice.wanted()


def _playback_available() -> bool:
    try:
        return importlib.util.find_spec("sounddevice") is not None
    except (ImportError, ValueError):
        return False


def voice_available() -> bool:
    """Is there any voice to speak with -- Kokoro, OmniVoice or the light one --
    and an audio output module to play it through?"""
    return bool(_KOKORO_VOICE or _HAS_OMNIVOICE or _LIGHT_VOICE) and _playback_available()


def voice_backend() -> str:
    """Which voice she speaks with: "kokoro", "omnivoice", "light" or
    "none" -- the same precedence _load_model() follows."""
    if _KOKORO_VOICE:
        return "kokoro"
    if _LIGHT_VOICE:
        return "light"
    return "omnivoice" if _HAS_OMNIVOICE else "none"


_kokoro_lock = threading.Lock()
_kokoro_load_lock = threading.Lock()
_kokoro_model: "kokoro_voice.KokoroVoice | None" = None
_kokoro_active = 0
_last_kokoro_use = 0.0
_kokoro_unload_requested = False


def kokoro_cpu_threads() -> int:
    """Bounded intra-op CPU thread count for Kokoro ONNX Runtime sessions.

    Honors NIKKI_TTS_CPU_THREADS when set to a positive integer; otherwise
    uses a profile-aware cap so speech synthesis stays responsive without
    saturating the machine.
    """
    raw = os.getenv("NIKKI_TTS_CPU_THREADS", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return min(value, 16)
        except ValueError:
            pass
    cpus = os.cpu_count() or 2
    half = max(1, cpus // 2)
    cap = 2 if resources.execution_profile().name == "low" else 4
    return min(cap, half)


def _build_kokoro_session(path: Path):
    """Create an ONNX Runtime CPU session for Kokoro with bounded threads."""
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = kokoro_cpu_threads()
    return ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])


def _should_prewarm_kokoro() -> bool:
    """Skip eager Kokoro warm-up synthesis on low-profile machines unless
    NIKKI_TTS_BACKEND=kokoro explicitly requests Kokoro."""
    backend = os.getenv("NIKKI_TTS_BACKEND", "").strip().lower()
    if backend == "kokoro":
        return True
    return resources.execution_profile().name != "low"


def idle_unload_s() -> float:
    """How long the voice model may sit unused before it is dropped from
    memory (it reloads on her next line); 0 = never. NIKKI_TTS_IDLE_UNLOAD_S
    (seconds) wins over NIKKI_VOICE_UNLOAD_MINUTES (minutes); by default
    5 minutes on a low-memory machine, 20 on a middling one, and never where
    there is RAM to spare."""
    raw_s = os.getenv("NIKKI_TTS_IDLE_UNLOAD_S", "").strip()
    if raw_s:
        try:
            return max(0.0, float(raw_s))
        except ValueError:
            return 0.0
    raw = os.getenv("NIKKI_VOICE_UNLOAD_MINUTES", "").strip()
    if raw:
        try:
            return max(0.0, float(raw)) * 60.0
        except ValueError:
            return 0.0
    minutes = {"low": 5, "balanced": 20, "high": 0}.get(resources.execution_profile().name, 20)
    return float(minutes) * 60.0


def _idle_unload_s() -> float:
    return idle_unload_s()


def _free_voice_memory() -> None:
    """After dropping the model: give its RAM/VRAM back now, not whenever."""
    import gc

    gc.collect()
    try:
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.tts:809", _nikki_exc)


def unload_kokoro(idle_s: float | None = None, *, force: bool = False) -> bool:
    """Drop the cached Kokoro model if idle and not synthesizing.

    Never unloads mid-synthesis. Returns True when a loaded model was
    released, False otherwise.
    """
    global _kokoro_model, _last_kokoro_use, _kokoro_unload_requested
    with _kokoro_lock:
        if _kokoro_model is None or _kokoro_active > 0:
            return False
        if not force:
            threshold = idle_unload_s() if idle_s is None else max(0.0, float(idle_s))
            if idle_s is None and threshold <= 0:
                return False
            if (time.monotonic() - _last_kokoro_use) < threshold:
                return False
        _kokoro_model = None
        _last_kokoro_use = 0.0
        _kokoro_unload_requested = True
    _free_voice_memory()
    debug_log.log("tts", action="unload_kokoro", forced=force)
    return True


def _load_kokoro(progress_cb=None) -> "kokoro_voice.KokoroVoice":
    """Kokoro, downloading its files first if this is the first run, then
    warmed up with a throwaway word unless running on a low profile without
    NIKKI_TTS_BACKEND=kokoro: the first real synthesis otherwise pays ~5 s
    of one-time setup (espeak, ONNX Runtime's graph)."""
    global _kokoro_model, _kokoro_active, _last_kokoro_use, _kokoro_unload_requested
    if not kokoro_voice.files_present():
        print(f"Nikki: downloading my voice (~{kokoro_voice.download_size_mb()} MB, once)...", flush=True)
    try:
        with _kokoro_load_lock:
            prev_session_fn = kokoro_voice._onnx_session
            kokoro_voice._onnx_session = _build_kokoro_session
            try:
                model = kokoro_voice.load(progress_cb)
            finally:
                kokoro_voice._onnx_session = prev_session_fn
        if _should_prewarm_kokoro():
            with _kokoro_lock:
                _kokoro_active += 1
            try:
                model.generate("Hi.")
            finally:
                with _kokoro_lock:
                    _kokoro_active = max(0, _kokoro_active - 1)
    except kokoro_voice.KokoroUnavailable as exc:
        raise VoiceStackUnavailable(str(exc)) from exc
    except Exception as exc:
        raise VoiceStackUnavailable(f"Kokoro failed ({type(exc).__name__}: {exc})") from exc
    with _kokoro_lock:
        _kokoro_model = model
        _last_kokoro_use = time.monotonic()
        _kokoro_unload_requested = False
    print("Nikki: using the Kokoro voice", flush=True)
    return model


def _load_model() -> OmniVoice:
    global _DEVICE, _DTYPE
    if _KOKORO_VOICE:
        return _load_kokoro()
    if _LIGHT_VOICE:
        print("Nikki: using the light voice (Windows built-in speech)", flush=True)
        return light_voice.LightVoice(_SAMPLE_RATE)
    if not _import_voice_stack():
        raise VoiceStackUnavailable(str(_OMNIVOICE_MISSING))
    print("Nikki: loading voice model (first run downloads weights)...", flush=True)
    if torch is not None and torch.cuda.is_available():
        try:
            t = torch.zeros(1, 1, 1, 1, device="cuda")
            torch.nn.functional.conv2d(t, t)
        except Exception as exc:
            if "cudnn" in str(exc).lower():
                print(f"Nikki: cuDNN sublibrary check failed ({exc}) -- disabling cuDNN and using native CUDA kernels", flush=True)
                torch.backends.cudnn.enabled = False
    try:
        return OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map=_DEVICE, dtype=_DTYPE)
    except Exception as exc:
        if _DEVICE != "cpu":
            print(f"Nikki: loading voice model on {_DEVICE} failed ({exc}) -- falling back to CPU", flush=True)
            _DEVICE = "cpu"
            _DTYPE = torch.float32
            return OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map="cpu", dtype=torch.float32)
        raise


def _load_or_bootstrap_voice(model: OmniVoice, voice: Voice | None = None) -> VoiceClonePrompt:
    """Returns the voice's saved voice-clone prompt if one exists; otherwise
    generates one line via Voice Design (instruct), clones a reusable voice
    from that audio, and saves it so this only ever happens once per voice.
    The original voice's first line is played aloud (her very first words);
    a later voice is designed silently, since a line may be playing."""
    voice = voice or VOICES[DEFAULT_VOICE]
    if isinstance(model, light_voice.LightVoice):
        return None
    if isinstance(model, kokoro_voice.KokoroVoice):
        return model.style(voice.kokoro, voice.kokoro_pitch)
    if not _import_voice_stack():
        raise VoiceStackUnavailable(str(_OMNIVOICE_MISSING))
    if voice.prompt_file.exists():
        return VoiceClonePrompt.load(str(voice.prompt_file))
    print(f"Nikki: no saved voice yet for {voice.prompt_file.stem} -- picking one now...", flush=True)
    for _attempt in range(_DESIGN_ATTEMPTS):
        try:
            audio = model.generate(
                text=_BOOTSTRAP_LINE,
                instruct=voice.instruct,
                speed=_SPEECH_SPEED,
                num_step=_NUM_DIFFUSION_STEPS,
            )
        except Exception as exc:
            if "cudnn" in str(exc).lower() and torch is not None:
                print(f"Nikki: cuDNN sublibrary error during voice bootstrap ({exc}) -- disabling cuDNN and retrying...", flush=True)
                torch.backends.cudnn.enabled = False
                audio = model.generate(
                    text=_BOOTSTRAP_LINE,
                    instruct=voice.instruct,
                    speed=_SPEECH_SPEED,
                    num_step=_NUM_DIFFUSION_STEPS,
                )
            else:
                raise
        if _sounds_like_speech(audio[0]):
            break
        print("Nikki: that voice came out wrong -- trying again...", flush=True)
    ref_audio = (torch.from_numpy(audio[0]), _SAMPLE_RATE)
    prompt = model.create_voice_clone_prompt(ref_audio=ref_audio, ref_text=_BOOTSTRAP_LINE)
    prompt.save(str(voice.prompt_file))
    if voice is VOICES[DEFAULT_VOICE]:
        preview = _Player()
        preview.play(audio[0], _SAMPLE_RATE)
        preview.wait()
    return prompt


_DESIGN_ATTEMPTS = 4
_SPEECH_ZERO_CROSSING = (0.03, 0.35)


def _sounds_like_speech(samples) -> bool:
    if len(samples) < _SAMPLE_RATE // 2:
        return False
    rate = float(np.mean(np.abs(np.diff(np.sign(samples))) > 0))
    return _SPEECH_ZERO_CROSSING[0] <= rate <= _SPEECH_ZERO_CROSSING[1]


def _prompt_for(model: OmniVoice, name: str, cache: dict) -> VoiceClonePrompt:
    """The clone prompt for voice `name`, loaded (or designed) once."""
    if name not in cache:
        cache[name] = _load_or_bootstrap_voice(model) if name == DEFAULT_VOICE else _load_or_bootstrap_voice(model, VOICES[name])
    return cache[name]


def _drain_unspoken() -> None:
    """Release everyone waiting on a queued line that will never be spoken
    (_Done.set also gives back the line's in-flight count)."""
    while True:
        try:
            item = _queue.get_nowait()
        except queue.Empty:
            return
        done = item[-1]
        _set_done_outcome(done, OUTCOME_FAILED, "tts_worker_unavailable")
        done.set()


def _worker() -> None:
    global _LIGHT_VOICE, _KOKORO_VOICE, _kokoro_active, _last_kokoro_use, _kokoro_unload_requested
    try:
        model = _load_model()
    except VoiceStackUnavailable as exc:
        if light_voice.installed():
            print(f"Nikki: {'Kokoro' if _KOKORO_VOICE else 'OmniVoice'} couldn't be loaded ({exc})", flush=True)
            _KOKORO_VOICE = False
            _LIGHT_VOICE = True
            model = _load_model()
        else:
            _KOKORO_VOICE = False
            print(f"Nikki: TTS unavailable ({exc}) -- skipping speech", flush=True)
            _drain_unspoken()
            return
    prompts: dict = {}
    _prompt_for(model, DEFAULT_VOICE, prompts)
    listener_box = [
        voice_interrupt.VoiceInterruptListener(on_trigger=lambda: _on_voice_interrupt(), reference=voice_level_now)
        if voice_interrupt.enabled() else None
    ]

    def _on_voice_interrupt() -> None:
        listener = listener_box[0]
        stop_speaking(listener.generation if listener is not None else None, source="voice")

    def _make_interrupt_listener():
        listener = voice_interrupt.VoiceInterruptListener(on_trigger=_on_voice_interrupt, reference=voice_level_now)
        listener_box[0] = listener
        return listener

    interrupt_listener = listener_box[0]
    playback: "queue.Queue[tuple]" = queue.Queue(maxsize=1)
    play_kwargs: dict = {}
    try:
        params = inspect.signature(_play_loop).parameters
        if "listener_factory" in params:
            play_kwargs["listener_factory"] = _make_interrupt_listener
        if "listener_box" in params:
            play_kwargs["listener_box"] = listener_box
    except (TypeError, ValueError):
        pass
    threading.Thread(
        target=_play_loop,
        args=(playback, interrupt_listener),
        kwargs=play_kwargs,
        name="nikki-tts-play",
        daemon=True,
    ).start()
    idle_s = 0.0 if isinstance(model, light_voice.LightVoice) else _idle_unload_s()
    while True:
        try:
            item = _queue.get(timeout=idle_s) if (idle_s > 0 and model is not None) else _queue.get()
        except queue.Empty:
            is_kokoro = isinstance(model, kokoro_voice.KokoroVoice)
            if is_kokoro:
                unload_kokoro(force=True)
            model = None
            prompts.clear()
            if not is_kokoro:
                _free_voice_memory()
            print("Nikki: voice model unloaded after a quiet spell (it reloads when she next speaks)", flush=True)
            continue
        if item is None:
            return
        text, speed, gain, mood, body, priority, intensity, done = item
        if silent():
            try:
                if _allow_output(done):
                    _show_said_silently(done)
                    _set_done_outcome(done, OUTCOME_SILENT)
            except Exception:
                _set_done_outcome(done, OUTCOME_UNCERTAIN, "silent_display_error")
            finally:
                done.set()
            continue
        if isinstance(model, kokoro_voice.KokoroVoice):
            with _kokoro_lock:
                if _kokoro_model is None or _kokoro_unload_requested:
                    model = None
                    prompts.clear()
                    _kokoro_unload_requested = False
        if model is None:
            try:
                model = _load_model()
            except Exception as exc:
                print(f"Nikki: couldn't reload the voice model ({type(exc).__name__}: {exc})", flush=True)
                _set_done_outcome(done, OUTCOME_FAILED, f"{type(exc).__name__}: {exc}")
                done.set()
                continue
        print(f"Nikki: {text}", flush=True)
        synth_started = time.monotonic()
        voice_name = _voice_name
        instruct = voice_delivery.instruct_for(mood)
        handed_off = False
        is_kokoro = isinstance(model, kokoro_voice.KokoroVoice)
        if is_kokoro:
            with _kokoro_lock:
                _kokoro_active += 1
                _last_kokoro_use = time.monotonic()
        try:
            voice_prompt = _prompt_for(model, voice_name, prompts)
            try:
                audio = model.generate(
                    text=text,
                    voice_clone_prompt=voice_prompt,
                    speed=speed,
                    num_step=_NUM_DIFFUSION_STEPS,
                    instruct=instruct,
                )
            except Exception as exc:
                if "cudnn" in str(exc).lower() and torch is not None:
                    print(f"Nikki: cuDNN error during speech synthesis ({exc}) -- disabling cuDNN and retrying with native CUDA...", flush=True)
                    torch.backends.cudnn.enabled = False
                    audio = model.generate(
                        text=text,
                        voice_clone_prompt=voice_prompt,
                        speed=speed,
                        num_step=_NUM_DIFFUSION_STEPS,
                        instruct=instruct,
                    )
                elif instruct is not None:
                    print(f"Nikki: per-mood pitch instruct failed ({type(exc).__name__}), speaking without it", flush=True)
                    audio = model.generate(
                        text=text,
                        voice_clone_prompt=voice_prompt,
                        speed=speed,
                        num_step=_NUM_DIFFUSION_STEPS,
                    )
                else:
                    raise
            if is_kokoro:
                with _kokoro_lock:
                    _kokoro_active = max(0, _kokoro_active - 1)
                    _last_kokoro_use = time.monotonic()
                is_kokoro = False
            if _interrupted.is_set() or _was_stopped_since(done):
                debug_log.log("tts", action="playback", status="skipped_interrupted", text_len=len(text))
                if getattr(done, "said", None) is None or done.said[1] != "":
                    _note_dropped(text)
                _set_done_outcome(done, OUTCOME_INTERRUPTED, "interrupted_before_playback")
                continue
            samples = _soft_clip(audio[0] * gain) if gain != 1.0 else audio[0]
            if VOICES[voice_name].effect == "robot":
                samples = _robotize(samples)
            duration_s = len(audio[0]) / _SAMPLE_RATE
            debug_log.log(
                "tts",
                action="synthesize",
                status="ok",
                text_len=len(text),
                audio_duration_s=round(duration_s, 3),
                synth_duration_s=round(time.monotonic() - synth_started, 3),
            )
            latency.record("tts", time.monotonic() - synth_started)
            playback.put((text, samples, duration_s, mood, body, priority, intensity, done))
            handed_off = True
        except Exception as exc:
            debug_log.log("tts", action="synthesize", status="error", error=type(exc).__name__)
            print(f"Nikki: speech synthesis failed ({type(exc).__name__}) for {text!r}", flush=True)
            _set_done_outcome(done, OUTCOME_FAILED, f"{type(exc).__name__}: {exc}")
        finally:
            if is_kokoro:
                with _kokoro_lock:
                    _kokoro_active = max(0, _kokoro_active - 1)
                    _last_kokoro_use = time.monotonic()
            if not handed_off:
                done.set()


def _announce_said(done) -> None:
    """The line behind `done` has started playing: it's what Nikki last
    said, and the said-listeners hear about it now."""
    global last_said, last_said_at
    said = getattr(done, "said", None)
    if said is not None:
        done.said = None
        shown, recorded, mood, priority = said
        last_said = shown
        last_said_at = time.monotonic()
        if recorded:
            _notify_said(recorded, mood, priority)


def voice_level_now() -> float:
    """How loud her voice is coming out of the speaker right now (0-1),
    from the playing line's audio envelope -- what the barge-in listener
    expects to hear of her in the mic."""
    perf, started = current_performance, playback_started_at
    if perf is None or started is None:
        return 0.0
    return performance.mouth_level(perf, time.monotonic() - started - output_latency_s)


_speaker_spec_applied = False


def list_speakers() -> list[tuple[int, str]]:
    """All audio output devices as (index, name), one entry per name."""
    try:
        with audio_lock.LOCK:
            devices = sd.query_devices()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.tts:1184", _nikki_exc)
        return []
    speakers: list[tuple[int, str]] = []
    seen: set[str] = set()
    for index, dev in enumerate(devices):
        name = str(dev.get("name", f"Speaker {index}"))
        if dev.get("max_output_channels", 0) > 0 and name not in seen:
            speakers.append((index, name))
            seen.add(name)
    return speakers


def set_output_device(target: str | int | None) -> bool:
    """Route her voice to a speaker by index or partial name; None or ""
    goes back to the Windows default. False when nothing matches."""
    global _speaker_spec_applied
    _speaker_spec_applied = True
    try:
        if target is None or target == "" or target == -1:
            sd.default.reset()
            voice_interrupt.invalidate_calibration()
            return True
        if isinstance(target, int) or str(target).isdigit():
            index = int(target)
        else:
            index = next((i for i, name in list_speakers() if str(target).lower() in name.lower()), None)
            if index is None:
                return False
        sd.default.device[1] = index
        voice_interrupt.invalidate_calibration()
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.tts:1215", _nikki_exc)
        return False


def sync_voice_interrupt() -> None:
    """Apply live NIKKI_VOICE_INTERRUPT toggle immediately to any active listener."""
    listener = _active_interrupt_listener
    if listener is not None and not voice_interrupt.enabled():
        try:
            listener.stop()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.tts:1225", _nikki_exc)


def _apply_speaker_from_env() -> None:
    global _speaker_spec_applied
    if _speaker_spec_applied:
        return
    _speaker_spec_applied = True
    spec = os.getenv("NIKKI_SPEAKER", "").strip()
    if spec and not set_output_device(spec):
        print(f"Nikki: no speaker matches NIKKI_SPEAKER={spec!r} -- using the default.", flush=True)


def _stream_latency() -> float:
    """The running output stream's latency in seconds (0 if unknown)."""
    try:
        value = _player.get_stream().latency
        value = value[1] if isinstance(value, (tuple, list)) else value
        return min(max(float(value), 0.0), 0.5)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.tts:1245", _nikki_exc)
        return 0.0


def _play_loop(
    playback: "queue.Queue[tuple]",
    interrupt_listener,
    listener_factory=None,
    listener_box: list | None = None,
) -> None:
    """Plays synthesized lines in order. Same never-die, always-set-done
    contract as _worker(): a failed playback costs that line, nothing else."""
    global current_performance, playback_started_at, last_finished_at, _playback_generation, output_latency_s
    global _active_interrupt_listener, _current_recordable
    while True:
        text, samples, duration_s, mood, body, priority, intensity, done = playback.get()
        output_started = False
        try:
            if _interrupted.is_set() or _was_stopped_since(done):
                debug_log.log("tts", action="playback", status="skipped_interrupted", text_len=len(text))
                if getattr(done, "said", None) is None or done.said[1] != "":
                    _note_dropped(text)
                _set_done_outcome(done, OUTCOME_INTERRUPTED, "interrupted_before_playback")
                continue
            if silent():
                if _allow_output(done):
                    output_started = True
                    _show_said_silently(done)
                    _set_done_outcome(done, OUTCOME_SILENT)
                continue
            if listener_factory is not None:
                if voice_interrupt.enabled():
                    if interrupt_listener is None:
                        interrupt_listener = listener_factory()
                elif interrupt_listener is not None:
                    interrupt_listener.stop()
                    interrupt_listener = None
                    if listener_box is not None:
                        listener_box[0] = None
            active_listener = (
                interrupt_listener
                if interrupt_listener is not None and (listener_factory is not None or voice_interrupt.enabled())
                else None
            )
            try:
                envelope = performance.speech_envelope(samples, _SAMPLE_RATE)
            except Exception:
                envelope = ()
            current_performance = performance.build_performance(
                text, duration_s, mood, body, priority, intensity, envelope=envelope
            )
            _current_recordable = getattr(done, "said", None) is None or done.said[1] != ""
            with _generation_lock:
                _playback_generation += 1
                my_generation = _playback_generation
            _active_interrupt_listener = active_listener
            if active_listener is not None:
                active_listener.start(my_generation)
            try:
                if _interrupted.is_set() or _was_stopped_since(done):
                    debug_log.log("tts", action="playback", status="skipped_interrupted", text_len=len(text))
                    if getattr(done, "said", None) is None or done.said[1] != "":
                        _note_dropped(text)
                    _set_done_outcome(done, OUTCOME_INTERRUPTED, "interrupted_before_playback")
                    continue
                _apply_speaker_from_env()
                if not _allow_output(done):
                    continue
                if _interrupted.is_set() or _was_stopped_since(done):
                    _set_done_outcome(done, OUTCOME_INTERRUPTED, "interrupted_before_playback")
                    continue
                _player.play(samples, _SAMPLE_RATE)
                output_started = True
                playback_started_at = time.monotonic()
                output_latency_s = _stream_latency()
                latency.playing(playback_started_at)
                _announce_said(done)
                finished = _player.wait()
                if finished is False and getattr(done, "before_playback", None) is not None:
                    _set_done_outcome(done, OUTCOME_UNCERTAIN, "playback_timeout")
                    continue
                player_halted = bool(getattr(_player, "halted", None) and _player.halted())
                if (
                    _interrupted.is_set()
                    or _was_stopped_since(done)
                    or player_halted
                    or (active_listener is not None and active_listener.triggered)
                ):
                    _set_done_outcome(done, OUTCOME_INTERRUPTED, "interrupted_during_playback")
                else:
                    _set_done_outcome(done, OUTCOME_PLAYED)
            except Exception as exc:
                debug_log.log("tts", action="playback", status="error", error=type(exc).__name__, detail=str(exc)[:120])
                app_log.get("tts").warning("audio playback failed (%s: %s)", type(exc).__name__, exc)
                print(f"Nikki: audio playback failed ({type(exc).__name__}: {exc}) -- speaker unavailable?", flush=True)
                result = OUTCOME_UNCERTAIN if output_started else OUTCOME_FAILED
                _set_done_outcome(done, result, f"{type(exc).__name__}: {exc}")
                if getattr(done, "before_playback", None) is None:
                    _announce_said(done)
            finally:
                _active_interrupt_listener = None
                if active_listener is not None:
                    if active_listener.triggered and voice_interrupt.handoff_allowed():
                        voice_interrupt.offer_handoff(active_listener.detach())
                    active_listener.stop()
        except Exception as exc:
            debug_log.log("tts", action="playback", status="error", error=type(exc).__name__)
            result = OUTCOME_UNCERTAIN if output_started else OUTCOME_FAILED
            _set_done_outcome(done, result, f"{type(exc).__name__}: {exc}")
        finally:
            _current_recordable = True
            playback_started_at = None
            last_finished_at = time.monotonic()
            done.set()


def _ensure_worker() -> None:
    global _worker_thread
    with _lock:
        if _worker_thread is None or not _worker_thread.is_alive():
            _worker_thread = threading.Thread(target=_worker, daemon=True)
            _worker_thread.start()


def say(
    text: str,
    mood: str | None = None,
    traits: dict[str, float] | None = None,
    body: str | None = None,
    priority: str | None = None,
    intensity: float = 1.0,
    record_as: str | None = None,
    wait: bool = True,
    before_playback=None,
) -> threading.Event | None:
    """Speaks `text` through Nikki's one saved voice. Blocks until the line
    has played, unless `wait=False`: then it returns as soon as the line is
    queued, with an Event that's set once it has played or been dropped
    (None when nothing was queued) -- how a streamed reply gets its next
    sentence synthesizing while this one plays. `record_as`, when set,
    is what the said-listeners (conversation history -> the AI model, the
    session journal) receive instead of `text` -- for a line that reads
    private content aloud, e.g. a Notepad field (M9); "" keeps the line out
    of them entirely (a "Hmm, let me think" filler). `mood`/`traits`
    (Character 2.0 Phase 10 + pitch work) shift *delivery* only -- speed,
    playback gain, and a subtle per-mood pitch instruct -- never which
    voice is used; omitted (the default, and every pre-Phase-10 call site)
    means exactly the old fixed pace/volume/pitch.

    `body`/`priority`/`intensity` (Nikki Performance Controller) are the
    emotion's chosen body action, state-machine tier, and 0-1 strength,
    carried onto the shared performance timeline so the renderer plays the
    body as the audio starts (intensity also scales the voice delivery
    toward neutral, see nikki/interaction/voice_delivery.py). A caller that passes a
    mood for delivery/pacing ONLY (e.g. the interview's "curious" pacing)
    simply omits them -- the timeline then has no body, which is the
    point: the plan is explicit, never inferred."""
    global last_said, _in_flight
    _thread_outcome.value = None
    _capture_line(text, record_as)
    with _interrupt_epoch_lock:
        if _interrupted.is_set():
            debug_log.log("tts", action="say", status="dropped_interrupted", text_len=len(text))
            _set_thread_outcome(OUTCOME_INTERRUPTED, "interrupted_before_queue")
            return None
        enqueued_epoch = _interrupt_epoch
    if silent():
        if before_playback is not None and not before_playback():
            _set_thread_outcome(OUTCOME_FAILED, "playback_not_authorized")
            return None
        _show_silently(_clean_for_speech(text), mood, priority, record_as)
        _set_thread_outcome(OUTCOME_SILENT)
        return None
    if not voice_available():
        print(f"Nikki: TTS unavailable ({_OMNIVOICE_MISSING}) -- skipping speech", flush=True)
        cleaned = _clean_for_speech(text)
        if cleaned and before_playback is None:
            last_said = cleaned
            if record_as != "":
                _notify_said(cleaned if record_as is None else record_as, mood, priority)
            latency.playing()
        _set_thread_outcome(OUTCOME_UNAVAILABLE, _OMNIVOICE_MISSING or "tts_unavailable")
        return None
    cleaned = _clean_for_speech(text)
    if not cleaned:
        _set_thread_outcome(OUTCOME_EMPTY, "empty_text")
        return None
    _ensure_worker()
    speed = _SPEECH_SPEED * voice_delivery.speed_multiplier(mood, traits, intensity)
    gain = voice_delivery.gain_multiplier(mood, traits, intensity)
    done = _Done(
        said=(cleaned, cleaned if record_as is None else record_as, mood, priority),
        enqueued_epoch=enqueued_epoch,
    )
    done.before_playback = before_playback
    with _in_flight_lock:
        _in_flight += 1
    _queue.put((cleaned, speed, gain, mood, body, priority, intensity, done))
    if not wait:
        return done
    done.wait()
    outcome = done.outcome or SpeechOutcome(OUTCOME_FAILED, "tts_uncompleted")
    _thread_outcome.value = outcome
    return None


def perform(
    text: str,
    emotion: str | None = None,
    body: str | None = None,
    priority: str | None = None,
    intensity: float | None = None,
    traits: dict[str, float] | None = None,
    wait: bool = True,
    before_playback=None,
) -> threading.Event | None:
    """Speak `text` as ONE full performance in `emotion` -- the Nikki
    Performance Controller's single-call form, and the one place the
    mood/body/priority/intensity resolution lives. The emotion selects
    voice mood, body action, priority tier, and intensity together from
    performance.py's matrix (a win line is spoken excited WITH a cheer
    body; a farewell is spoken happy with a wave), so a caller only has to
    say *which* emotion -- never re-derive the four fields. Explicit
    body/priority/intensity overrides win for callers that picked their
    own flourish (e.g. the farewell's wave).

    `emotion=None` degrades to exactly the old plain say() -- no body, no
    tier, neutral delivery. Callers that pass a mood for DELIVERY PACING
    only (e.g. the interview's "curious" questions) keep calling say()
    directly for precisely that reason: a mood alone must not imply a
    body action."""
    extra = {} if wait else {"wait": False}
    if before_playback is not None:
        extra["before_playback"] = before_playback
    if emotion is None:
        return say(text, traits=traits, **extra)
    return say(
        text,
        mood=emotion,
        traits=traits,
        body=performance.body_for(emotion) if body is None else body,
        priority=performance.priority_for(emotion) if priority is None else priority,
        intensity=performance.intensity_for(emotion) if intensity is None else intensity,
        **extra,
    )


def is_speaking() -> bool:
    """True while audio from a say() call is actually playing -- anchored
    to playback_started_at (set right before _player.play(), cleared as soon as
    _player.wait() returns, whether that's from finishing naturally or from
    stop_speaking()). Distinct from Bubble.status: the primary command-
    response path (handle() -> say(), synchronous) never sets a "speaking"
    status at all, so callers that need to know "is she actually talking
    right now" (e.g. tap-to-interrupt) should use this, not status."""
    if current_performance is None or playback_started_at is None:
        return False
    return (time.monotonic() - playback_started_at) < current_performance.duration_s


def stop_speaking(generation: int | None = None, source: str = "tap") -> None:
    """Cuts off in-progress audio immediately (_player.stop() aborts the
    active stream; the worker's _player.wait() returns as soon as playback stops,
    finished or not, so the normal done.set() cleanup still runs). A no-op
    if nothing is currently playing -- including while model.generate() is
    still synthesizing the *next* line, since there's no audio yet to stop
    at that point.

    `generation`, when passed (voice_interrupt's trigger path does this),
    must match the line currently playing or the call is dropped as stale --
    see _playback_generation's docstring for the race this guards against.
    A direct call with no generation (e.g. tap-to-interrupt) always acts,
    same as before.

    It also marks the turn interrupted (see _interrupted), so the rest of a
    multi-sentence reply is dropped rather than spoken after the cut, and
    tells the interrupt listeners -- CommandWorker turns that into the
    "user_interrupted" event and, for a voice interrupt, a listen."""
    global playback_started_at, _interrupt_epoch
    if generation is not None:
        with _generation_lock:
            if generation != _playback_generation:
                return
    if playback_started_at is not None or is_busy():
        playing = (
            current_performance.text
            if (_current_recordable and playback_started_at is not None and current_performance is not None)
            else None
        )
        _start_cut_off(playing, time.monotonic())
    with _interrupt_epoch_lock:
        _interrupt_epoch += 1
        _interrupted.set()
    _player.stop()
    playback_started_at = None
    if source == "voice":
        listener = _active_interrupt_listener
        if listener is not None and getattr(listener, "triggered", False) and voice_interrupt.handoff_allowed():
            voice_interrupt.offer_handoff(listener.detach())
    debug_log.log("tts", action="interrupt", source=source)
    for fn in list(_interrupt_listeners):
        try:
            fn(source)
        except Exception as exc:
            print(f"Nikki: interrupt listener failed ({type(exc).__name__}: {exc})", flush=True)
