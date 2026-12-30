"""Speech-to-text. The SpeechRecognition package captures the phrase from the
microphone (energy-based start and stop, with the calibrated threshold
below); Google Web Speech then turns it into text, which is the default
(NIKKI_STT_BACKEND=google): it is quick on any PC and follows ordinary
conversation, names and mixed Hindi, Telugu and English better than a small
local model. NIKKI_STT_BACKEND=whisper runs faster-whisper on this PC
instead, so nothing you say leaves the machine; listen() also uses it only if
that is chosen, and falls back to Google if the local model can't be loaded.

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

import inspect
import os
import re
import shutil
import sys
import sysconfig
import threading
import time
from contextlib import nullcontext
from typing import Any

import numpy as np
import speech_recognition as sr

from nikki.core import config, debug_log, language, latency, permissions, resources, windows_privacy
from nikki.core.config import MIC_DEVICE, OWNER_NAME, STT_BACKEND, STT_DEVICE, STT_LANGUAGE, STT_MODEL
from nikki.interaction import audio_duck, audio_lock, flac_audio, follow_up, speech_model, stt_filter, tts

_INITIAL_MIC_DEVICE = MIC_DEVICE
_last_mic_spec: str | None = None

_MIN_ENERGY = 40.0
_MAX_ENERGY = 4000.0
_CALIBRATION_S = 0.6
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
_baseline_threshold: float | None = None
_mic_lock = threading.Lock()

last_status: str | None = None
last_confidence: str | None = None
last_avg_logprob: float | None = None
last_alternatives: list[str] = []

_device_index: int | None = None
_device_resolved = False


_NO_SPEECH_PROB = 0.6
DEFAULT_STT_PROMPT = (
    "Nikki, Flipkart, Amazon, YouTube, GitHub, Notepad, Calculator, "
    "Downloads, Documents, Desktop, WhatsApp, Chrome, Edge, "
    "haan, achha, theek hai, yaar, dost, batao, suno, chalo, bohot, thoda, kaise ho, kya haal."
)
STT_PROMPT = os.getenv("NIKKI_STT_PROMPT", DEFAULT_STT_PROMPT).strip()
_context_hint = ""

_whisper_model = None
_whisper_failed: str | None = None
_whisper_lock = threading.Lock()
_whisper_active = 0
_last_whisper_use = 0.0
_preload_started = False
last_transcribe_s: float | None = None
_cuda_dirs_added = False
_GOOGLE_LOCALES = {
    "hi": "hi-IN", "te": "te-IN", "ta": "ta-IN", "kn": "kn-IN", "ml": "ml-IN", "bn": "bn-IN",
    "gu": "gu-IN", "mr": "mr-IN", "pa": "pa-IN", "or": "or-IN", "ur": "ur-IN",
}


def _cuda_library_dirs() -> list[str]:
    """Folders holding the CUDA 12 cuBLAS that CTranslate2 needs on the GPU
    (with torch gone nothing puts one on the path): the CUDA toolkit,
    NVIDIA's pip wheels, or the copy Ollama ships with."""
    folders = [os.path.join(value, "bin") for key, value in os.environ.items() if key.upper().startswith("CUDA_PATH")]
    folders.append(os.path.join(sysconfig.get_paths()["purelib"], "nvidia", "cublas", "bin"))
    ollama = shutil.which("ollama")
    roots = [os.path.dirname(ollama)] if ollama else []
    roots.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama"))
    folders += [os.path.join(root, "lib", "ollama", "cuda_v12") for root in roots]
    return [f for f in dict.fromkeys(folders) if os.path.isfile(os.path.join(f, "cublas64_12.dll"))]


def _add_cuda_library_dirs() -> None:
    global _cuda_dirs_added
    if _cuda_dirs_added or sys.platform != "win32":
        return
    _cuda_dirs_added = True
    for folder in _cuda_library_dirs():
        os.add_dll_directory(folder)
        os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + folder


def _has_nvidia_gpu() -> bool:
    """Is an NVIDIA driver installed? Asked before the GPU attempt, without
    importing torch: on a machine with no NVIDIA card that import is ~2 s and
    hundreds of MB of RAM spent only to learn the GPU isn't there."""
    if sys.platform == "win32":
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        return os.path.exists(os.path.join(system_root, "System32", "nvcuda.dll"))
    return shutil.which("nvidia-smi") is not None


def _stub_av() -> None:
    """faster-whisper imports PyAV (FFmpeg, ~67 MB) only to decode audio
    files; Nikki always passes it raw samples, so the slim build leaves PyAV
    out and this stand-in satisfies the import."""
    import importlib.util
    import types

    try:
        if importlib.util.find_spec("av") is not None:
            return
    except (ImportError, ValueError):
        pass
    sys.modules.setdefault("av", types.ModuleType("av"))


def whisper_cpu_threads() -> int:
    """Bounded CPU thread count for local Whisper inference.

    Honors NIKKI_STT_CPU_THREADS when set to a positive integer; otherwise
    picks a profile-aware cap so speech recognition stays responsive without
    starving the UI, avatar, or LLM on CPU-bound machines.
    """
    raw = os.getenv("NIKKI_STT_CPU_THREADS", "").strip()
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


def idle_unload_s() -> float:
    """Seconds the local Whisper model may sit unused before unloading
    (0 = never). Reads NIKKI_STT_IDLE_UNLOAD_S (seconds), else a profile
    default (low: 300s, balanced: 900s, high: 0s)."""
    raw = os.getenv("NIKKI_STT_IDLE_UNLOAD_S", "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            return 0.0
    minutes = {"low": 5, "balanced": 15, "high": 0}.get(resources.execution_profile().name, 15)
    return float(minutes) * 60.0


def unload_whisper(idle_s: float | None = None, *, force: bool = False) -> bool:
    """Drop the cached local Whisper model if idle and not transcribing.

    Never unloads mid-transcription. Returns True when a loaded model was
    released, False otherwise.
    """
    global _whisper_model, _last_whisper_use, _preload_started
    with _whisper_lock:
        if _whisper_model is None or _whisper_active > 0:
            return False
        if not force:
            threshold = idle_unload_s() if idle_s is None else max(0.0, float(idle_s))
            if idle_s is None and threshold <= 0:
                return False
            if (time.monotonic() - _last_whisper_use) < threshold:
                return False
        _whisper_model = None
        _last_whisper_use = 0.0
        _preload_started = False
    import gc

    gc.collect()
    debug_log.log("stt", action="unload_whisper", forced=force)
    return True


def _whisper_init_kwargs(cls, device: str, compute_type: str) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"device": device, "compute_type": compute_type}
    if device == "cpu":
        try:
            params = inspect.signature(cls).parameters
            if "cpu_threads" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            ):
                kwargs["cpu_threads"] = whisper_cpu_threads()
        except (TypeError, ValueError):
            kwargs["cpu_threads"] = whisper_cpu_threads()
    return kwargs


def _load_whisper():
    """The local model, loaded on first use: on the CPU in int8 by default
    (STT_DEVICE "cpu" -- no GPU, no torch), or with NIKKI_STT_DEVICE=cuda on
    the GPU if CTranslate2 can drive it, the CPU otherwise. None if it can't
    be loaded at all, with the reason in _whisper_failed (then Google Web
    Speech is used)."""
    global _whisper_model, _whisper_failed, _last_whisper_use
    with _whisper_lock:
        if _whisper_model is not None or _whisper_failed is not None:
            return _whisper_model
        gpu = STT_DEVICE != "cpu" and _has_nvidia_gpu()
        try:
            if gpu:
                try:
                    import torch
                except (ImportError, OSError):
                    pass
                _add_cuda_library_dirs()
            _stub_av()
            from faster_whisper import WhisperModel
        except (ImportError, OSError) as exc:
            _whisper_failed = f"faster-whisper isn't installed ({exc})"
            print(f"Nikki: {_whisper_failed} -- using Google Web Speech instead", flush=True)
            return None
        started = time.monotonic()
        reason = ""
        attempts = (("cuda", "float16"), ("cpu", "int8")) if gpu else (("cpu", "int8"),)
        for device, compute_type in attempts:
            init_kwargs = _whisper_init_kwargs(WhisperModel, device, compute_type)
            try:
                model = WhisperModel(speech_model.source(STT_MODEL), **init_kwargs)
                list(model.transcribe(np.zeros(8000, dtype=np.float32), language="en")[0])
            except Exception as exc:
                reason = f"{type(exc).__name__}: {exc}"
                continue
            _whisper_model = model
            _last_whisper_use = time.monotonic()
            seconds = round(time.monotonic() - started, 1)
            debug_log.log(
                "stt",
                action="load_model",
                model=STT_MODEL,
                device=device,
                cpu_threads=init_kwargs.get("cpu_threads"),
                seconds=seconds,
            )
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


def reload_config() -> None:
    """Refresh STT_BACKEND / STT_MODEL / STT_DEVICE / STT_LANGUAGE /
    STT_PROMPT from env and clear the cached Whisper model so the next
    listen loads the new choice."""
    global STT_BACKEND, STT_MODEL, STT_DEVICE, STT_LANGUAGE, STT_PROMPT
    global _whisper_model, _whisper_failed, _preload_started, _last_whisper_use
    from nikki.core import config as cfg

    with _whisper_lock:
        STT_BACKEND = os.getenv("NIKKI_STT_BACKEND", "google").strip().lower() or "google"
        STT_DEVICE = os.getenv("NIKKI_STT_DEVICE", cfg.STT_DEVICE).strip().lower() or "cpu"
        STT_LANGUAGE = os.getenv("NIKKI_STT_LANGUAGE", "").strip().lower() or "en"
        chosen = os.getenv("NIKKI_STT_MODEL", "").strip() or cfg.default_stt_model(STT_DEVICE, STT_LANGUAGE)
        STT_MODEL = cfg.STT_MODEL = cfg.stt_model_for(chosen, STT_LANGUAGE)
        STT_PROMPT = os.getenv("NIKKI_STT_PROMPT", DEFAULT_STT_PROMPT).strip()
        _whisper_model = None
        _whisper_failed = None
        _last_whisper_use = 0.0
        _preload_started = False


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


def is_low_confidence(threshold: float | None = None) -> bool:
    """True when the most recent STT transcription had low confidence."""
    if threshold is not None:
        return stt_filter.is_low_confidence(last_avg_logprob, threshold=threshold)
    if last_confidence == "low":
        return True
    if last_confidence == "high":
        return False
    return stt_filter.is_low_confidence(last_avg_logprob)


def _google_language() -> dict:
    """Google Web Speech hears one language a request: the first one listed.
    English is its default (en-US) -- except for someone who also listens for
    an Indian language, who speaks Indian English, which en-IN follows far
    better. NIKKI_STT_GOOGLE_LOCALE overrides all of it."""
    explicit = os.getenv("NIKKI_STT_GOOGLE_LOCALE", "").strip()
    if explicit:
        return {"language": explicit}
    wanted = language.listen_languages(STT_LANGUAGE)
    if not wanted:
        return {}
    if wanted[0] == "en":
        return {"language": "en-IN"} if _GOOGLE_LOCALES.keys() & set(wanted) else {}
    return {"language": _GOOGLE_LOCALES.get(wanted[0], wanted[0])}


def _language_for(model, samples) -> str | None:
    """The language to transcribe this phrase in: the one NIKKI_STT_LANGUAGE
    names, or the likeliest of the ones it lists (the first when Whisper
    can't tell them apart); None lets Whisper decide ("auto"). An
    English-only model always gets "en"."""
    wanted = language.listen_languages(STT_LANGUAGE)
    if getattr(getattr(model, "model", None), "is_multilingual", None) is False:
        return "en"
    if wanted is None or len(wanted) == 1:
        return wanted[0] if wanted else None
    try:
        _code, _probability, probabilities = model.detect_language(samples, vad_filter=True)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:369", _nikki_exc)
        return wanted[0]
    picked = language.choose(probabilities, wanted)
    debug_log.log("stt", action="language", picked=picked)
    return picked


_MIXED_UNSURE_LOGPROB = -0.6
_MIXED_SWITCH_MARGIN = 0.1


def _first_language() -> str | None:
    wanted = language.listen_languages(STT_LANGUAGE)
    return wanted[0] if wanted and len(wanted) > 1 else None


def _unsure(text: str, mean_lp: float | None) -> bool:
    return not text or (mean_lp is not None and mean_lp < _MIXED_UNSURE_LOGPROB)


def set_context_hint(topic: str) -> None:
    global _context_hint
    _context_hint = " ".join(str(topic or "").split())[:60]


def whisper_prompt() -> str:
    if not _context_hint:
        return STT_PROMPT
    return f"{STT_PROMPT} We are talking about {_context_hint}.".strip()


def _whisper_pass(model, samples, spoken: str | None) -> tuple[str, float | None]:
    kwargs: dict = {"language": spoken, "vad_filter": True, "condition_on_previous_text": False}
    prompt = whisper_prompt()
    if prompt and spoken == "en":
        kwargs["initial_prompt"] = prompt
    segments, info = model.transcribe(samples, **kwargs)
    spoken = spoken or getattr(info, "language", None)
    kept_parts: list[str] = []
    probs: list[float] = []
    for s in segments:
        txt = s.text.strip()
        if not txt or s.no_speech_prob >= _NO_SPEECH_PROB:
            continue
        avg_lp = getattr(s, "avg_logprob", None)
        comp = getattr(s, "compression_ratio", None)
        if stt_filter.keep_segment(s.no_speech_prob, avg_lp, comp):
            kept_parts.append(txt)
            if avg_lp is not None:
                probs.append(float(avg_lp))
    text = language.from_devanagari(" ".join(kept_parts), spoken or "")
    cleaned = stt_filter.clean_transcript(text)
    if cleaned != text:
        debug_log.log("stt", action="hallucination_dropped", heard=text[:120], kept=cleaned[:120])
    return cleaned, (sum(probs) / len(probs) if probs else None)


def _transcribe_whisper(audio: sr.AudioData, model) -> str:
    global last_confidence, last_avg_logprob
    raw = audio.get_raw_data(convert_rate=16_000, convert_width=2)
    if not raw:
        last_avg_logprob = None
        last_confidence = None
        return ""
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    spoken = _language_for(model, samples)
    cleaned, mean_lp = _whisper_pass(model, samples, spoken)
    first = _first_language()
    if spoken and first and spoken != first and _unsure(cleaned, mean_lp):
        alt, alt_lp = _whisper_pass(model, samples, first)
        better = alt and (mean_lp is None or (alt_lp is not None and alt_lp >= mean_lp + _MIXED_SWITCH_MARGIN))
        debug_log.log("stt", action="mixed_language_retry", picked=spoken, kept=first if better else spoken,
                      lp=None if mean_lp is None else round(mean_lp, 2),
                      alt_lp=None if alt_lp is None else round(alt_lp, 2))
        if better:
            cleaned, mean_lp = alt, alt_lp
    if cleaned and mean_lp is not None:
        last_avg_logprob = mean_lp
        last_confidence = "low" if stt_filter.is_low_confidence(mean_lp) else "high"
    else:
        last_avg_logprob = None
        last_confidence = "high" if cleaned else None
    return cleaned


_GOOGLE_LOW_CONFIDENCE = 0.5
_GOOGLE_SURE = 0.9
_CONTEXT_WORD_RE = re.compile(r"[a-z0-9]+")


def _context_words() -> tuple[set[str], set[str]]:
    """What this conversation is about and the names Nikki is likely to hear
    (the live topic and the vocabulary hint), and, weaker, the words people
    use to ask for her abilities."""
    names = {w for w in _CONTEXT_WORD_RE.findall(f"{_context_hint} {STT_PROMPT}".lower()) if len(w) > 1}
    try:
        from nikki.ai import capabilities

        return names, set(capabilities.vocabulary()) - names
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:468", _nikki_exc)
        return names, set()


def _context_score(text: str, words: tuple[set[str], set[str]]) -> int:
    heard = set(_CONTEXT_WORD_RE.findall(text.lower()))
    return 2 * len(words[0] & heard) + len(words[1] & heard)


def _pick_alternative(alternatives: list[dict], confidence: float | None) -> str:
    """Google ranks its guesses by acoustics alone. When it isn't sure of the
    best one, a lower-ranked guess that names what we are talking about (the
    topic, an app or a name Nikki knows) is the likelier thing that was said."""
    best = str(alternatives[0].get("transcript") or "").strip()
    if len(alternatives) < 2 or (confidence is not None and confidence >= _GOOGLE_SURE):
        return best
    words = _context_words()
    chosen, score = best, _context_score(best, words)
    for alt in alternatives[1:]:
        candidate = str(alt.get("transcript") or "").strip()
        candidate_score = _context_score(candidate, words) if candidate else 0
        if candidate_score > score:
            chosen, score = candidate, candidate_score
    if chosen != best:
        debug_log.log("stt", action="context_repair", heard=best[:80], kept=chosen[:80])
    return chosen


def _google_hear(audio: sr.AudioData) -> tuple[str, float | None]:
    """Google's best reading of the phrase and how sure it is (None when it
    doesn't say). Raises sr.UnknownValueError when nothing intelligible was
    heard, sr.RequestError when Google can't be reached."""
    global last_alternatives
    last_alternatives = []
    result = _recognizer.recognize_google(flac_audio.portable(audio), show_all=True, **_google_language())
    if isinstance(result, str):
        return result, None
    alternatives = [a for a in (result.get("alternative") if isinstance(result, dict) else None) or []
                    if str(a.get("transcript") or "").strip()]
    if not alternatives:
        raise sr.UnknownValueError()
    confidence = alternatives[0].get("confidence")
    confidence = float(confidence) if confidence is not None else None
    last_alternatives = [str(a["transcript"]).strip() for a in alternatives[:4]]
    return _pick_alternative(alternatives, confidence), confidence


def _hear_offline(audio: sr.AudioData) -> str | None:
    """The internet is down: use the downloaded speech model. None when there
    isn't one, "" when it heard no words."""
    global _whisper_active, _last_whisper_use
    if speech_model.local_path(STT_MODEL) is None:
        return None
    model = _load_whisper()
    if model is None:
        return None
    with _whisper_lock:
        _whisper_active += 1
        _last_whisper_use = time.monotonic()
    try:
        text = _transcribe_whisper(audio, model) or ""
    except Exception as exc:
        debug_log.log("stt", action="transcribe_error", backend="whisper", error=type(exc).__name__)
        return None
    finally:
        with _whisper_lock:
            _whisper_active = max(0, _whisper_active - 1)
            _last_whisper_use = time.monotonic()
    debug_log.log("stt", action="transcribe", backend="whisper_offline", heard=bool(text))
    return text


def _transcribe(audio: sr.AudioData) -> str | None:
    """Text for a captured phrase, or None with last_status saying why."""
    global last_status, last_transcribe_s, last_confidence, last_avg_logprob
    global _whisper_active, _last_whisper_use
    last_confidence = None
    last_avg_logprob = None
    if audio is None or (hasattr(audio, "frame_data") and not audio.frame_data):
        last_status = "unclear"
        return None
    started = time.monotonic()
    model = _load_whisper() if STT_BACKEND != "google" else None
    if model is not None:
        with _whisper_lock:
            _whisper_active += 1
            _last_whisper_use = time.monotonic()
        try:
            text = _transcribe_whisper(audio, model)
        except Exception as exc:
            last_confidence = None
            last_avg_logprob = None
            last_status = "unclear"
            debug_log.log("stt", action="transcribe_error", backend="whisper", error=type(exc).__name__)
            return None
        finally:
            with _whisper_lock:
                _whisper_active = max(0, _whisper_active - 1)
                _last_whisper_use = time.monotonic()
        last_transcribe_s = time.monotonic() - started
        latency.record("stt", last_transcribe_s)
        debug_log.log("stt", action="transcribe", backend="whisper", seconds=round(last_transcribe_s, 2), heard=bool(text))
        if not text:
            last_confidence = None
            last_avg_logprob = None
            last_status = "unclear"
            return None
        return text
    try:
        text, confidence = _google_hear(audio)
    except sr.UnknownValueError:
        last_confidence = None
        last_avg_logprob = None
        last_status = "unclear"
        return None
    except sr.RequestError:
        last_confidence = None
        last_avg_logprob = None
        offline = _hear_offline(audio)
        if offline is not None:
            last_transcribe_s = time.monotonic() - started
            if not offline:
                last_status = "unclear"
            return offline or None
        last_status = "network"
        tts.say(f"{config.owner_name()}, network error, check your wifi")
        return None
    last_transcribe_s = time.monotonic() - started
    latency.record("stt", last_transcribe_s)
    if not (text or "").strip():
        last_status = "unclear"
        return None
    last_confidence = None if confidence is None else ("low" if confidence < _GOOGLE_LOW_CONFIDENCE else "high")
    debug_log.log("stt", action="transcribe", backend="google", seconds=round(last_transcribe_s, 2), heard=True,
                  confidence=confidence, alternatives=len(last_alternatives))
    return text


def _configured_mic_device() -> str:
    if MIC_DEVICE != _INITIAL_MIC_DEVICE:
        return MIC_DEVICE
    return config.mic_device()


def _resolve_device() -> int | None:
    """The PyAudio input device NIKKI_MIC names (an index, or part of a
    device name, case-insensitive), or None for the system default. Re-resolves
    whenever NIKKI_MIC changes; an unmatched setting falls back to default."""
    global _device_index, _device_resolved, _last_mic_spec
    mic_spec = _configured_mic_device()
    if _device_resolved and _last_mic_spec == mic_spec:
        return _device_index
    _device_resolved = True
    _last_mic_spec = mic_spec
    _device_index = None
    if not mic_spec:
        return None
    try:
        import pyaudio

        with audio_lock.LOCK:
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
    if mic_spec.isdigit() and int(mic_spec) in {i for i, _ in inputs}:
        _device_index = int(mic_spec)
    else:
        _device_index = next((i for i, name in inputs if mic_spec.lower() in name.lower()), None)
    if _device_index is None:
        names = ", ".join(sorted({name for _, name in inputs}))
        print(f"Nikki: no microphone matches NIKKI_MIC={mic_spec!r} -- using the default. Microphones: {names}", flush=True)
    return _device_index


def list_microphones() -> list[tuple[int, str]]:
    """Return all available audio input devices as (index, name) tuples."""
    try:
        import pyaudio
        with audio_lock.LOCK:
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
                    except Exception as _nikki_exc:
                        from nikki.core.app_log import report_error as _nikki_report_error
                        _nikki_report_error("interaction.stt:668", _nikki_exc)
                return inputs
            finally:
                audio.terminate()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:673", _nikki_exc)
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


class _GuardedMicrophone:
    def __init__(self, mic) -> None:
        self._mic = mic

    def __enter__(self):
        with audio_lock.LOCK:
            return self._mic.__enter__()

    def __exit__(self, *exc):
        with audio_lock.LOCK:
            return self._mic.__exit__(*exc)


def _microphone() -> _GuardedMicrophone:
    index = _resolve_device()
    with audio_lock.LOCK:
        return _GuardedMicrophone(sr.Microphone() if index is None else sr.Microphone(device_index=index))


def microphone_name() -> str:
    """The name of the microphone listen() uses, for logs and diagnostics."""
    index = _resolve_device()
    try:
        import pyaudio

        with audio_lock.LOCK:
            audio = pyaudio.PyAudio()
            try:
                info = audio.get_default_input_device_info() if index is None else audio.get_device_info_by_index(index)
                return info["name"]
            finally:
                audio.terminate()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:724", _nikki_exc)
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
    if not permissions.is_granted("mic_access"):
        return None
    preload()
    with _mic_lock:
        try:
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
    if ambient < _SILENT_ENERGY and windows_privacy.is_blocked(windows_privacy.MICROPHONE):
        state = windows_privacy.status(windows_privacy.MICROPHONE)
        print(f"Nikki: {windows_privacy.explain(windows_privacy.MICROPHONE, state)}", flush=True)
    elif ambient < _SILENT_ENERGY:
        print(
            f"Nikki: the microphone {name!r} is sending near-total silence -- it may be muted, unplugged, or not "
            "the mic you talk into. Run `python scripts/mic_check.py` and set NIKKI_MIC to the one that hears you.",
            flush=True,
        )
    return ambient


_cancel_requested = threading.Event()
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
    user typed instead of talking (CommandWorker.submit_typed). No-op when
    the mic isn't open."""
    _cancel_requested.set()


def finish_listen() -> None:
    """End the listen in progress now and immediately transcribe what was
    spoken so far, without waiting for the silence pause threshold.
    No-op when the mic isn't open."""
    _finish_requested.set()


_stop_interrupt_event = threading.Event()
_stop_interrupt_lock = threading.Lock()
_stop_interrupt_text: str = ""
_stop_callbacks: list = []
_stop_monitor = None
_active_task_monitor = None


def wake_word_enabled() -> bool:
    """True when opt-in NIKKI_WAKE_WORD is enabled (default False)."""
    return follow_up.wake_word_enabled()


def matches_wake_word(text: str, wake_word: str | None = None) -> bool:
    """Return True if `text` matches Nikki's wake word."""
    return follow_up.matches_wake_word(text, wake_word=wake_word)


def is_stop_interrupt(text: str) -> bool:
    """Return True if `text` is an immediate spoken stop/cancel/abort command."""
    return follow_up.is_stop_interrupt(text)


def register_stop_callback(fn) -> None:
    with _stop_interrupt_lock:
        if fn not in _stop_callbacks:
            _stop_callbacks.append(fn)


def unregister_stop_callback(fn) -> None:
    with _stop_interrupt_lock:
        if fn in _stop_callbacks:
            _stop_callbacks.remove(fn)


def stop_interrupt_detected() -> bool:
    """Non-blocking check whether a spoken stop interrupt has been detected."""
    return _stop_interrupt_event.is_set()


def consume_stop_interrupt() -> str | None:
    """Return and clear the pending stop interrupt transcript, or None."""
    global _stop_interrupt_text
    with _stop_interrupt_lock:
        if not _stop_interrupt_event.is_set():
            return None
        text = _stop_interrupt_text
        _stop_interrupt_text = ""
        _stop_interrupt_event.clear()
        return text


def clear_stop_interrupt() -> None:
    global _stop_interrupt_text
    with _stop_interrupt_lock:
        _stop_interrupt_text = ""
        _stop_interrupt_event.clear()


def something_to_stop() -> bool:
    try:
        from nikki.agent import everyday

        if everyday.status_line() is not None:
            return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:878", _nikki_exc)
    try:
        from nikki.agent import task_runner

        if getattr(task_runner.peek(), "active", False):
            return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:885", _nikki_exc)
    try:
        from nikki.interaction import tts

        return bool(tts.is_busy() or tts.is_speaking())
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:891", _nikki_exc)
        return False


def _cancel_active_chains() -> None:
    try:
        from nikki.agent import everyday

        everyday.cancel()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:900", _nikki_exc)
    try:
        from nikki.agent import task_runner

        runner = task_runner.peek()
        if runner is not None and getattr(runner, "active", False):
            runner.cancel()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:908", _nikki_exc)


def check_stop_interrupt(text: str | None, *, on_interrupt=None, cancel_chains: bool = True) -> bool:
    """Immediately detect spoken stop commands and surface the interrupt
    non-blockingly without waiting for multi-step chains."""
    global _stop_interrupt_text
    raw = (text or "").strip()
    if not raw or not is_stop_interrupt(raw):
        return False
    with _stop_interrupt_lock:
        _stop_interrupt_text = raw
        _stop_interrupt_event.set()
        callbacks = list(_stop_callbacks)
    if cancel_chains:
        _cancel_active_chains()
    if on_interrupt is not None:
        try:
            on_interrupt(raw)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.stt:928", _nikki_exc)
    for cb in callbacks:
        try:
            cb(raw)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.stt:933", _nikki_exc)
    return True


class StopInterruptMonitor:
    """Background non-blocking monitor that listens in short windows while
    a multi-step chain runs so spoken 'stop' commands surface immediately."""

    def __init__(self, on_interrupt=None, listen_fn=None, cancel_chains: bool = True, poll_interval_s: float = 0.05) -> None:
        self._on_interrupt = on_interrupt
        self._listen_fn = listen_fn
        self._cancel_chains = bool(cancel_chains)
        self._poll_interval_s = max(0.01, float(poll_interval_s))
        self._stop = threading.Event()
        self._triggered = threading.Event()
        self._transcript = ""
        self._thread: threading.Thread | None = None

    @property
    def triggered(self) -> bool:
        return self._triggered.is_set()

    @property
    def transcript(self) -> str:
        return self._transcript

    def start(self) -> "StopInterruptMonitor":
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._triggered.clear()
        self._transcript = ""
        self._thread = threading.Thread(target=self._run, name="nikki-stop-monitor", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 0.2) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop.is_set() and not self._triggered.is_set():
            if self._listen_fn is None and _mic_lock.locked():
                self._stop.wait(self._poll_interval_s)
                continue
            try:
                if self._listen_fn is not None:
                    heard = self._listen_fn()
                else:
                    heard = listen(phrase_time_limit=1.5, timeout=0.8)
            except Exception:
                heard = None
            if self._stop.is_set():
                break
            if heard and is_stop_interrupt(heard):
                self._transcript = heard
                self._triggered.set()
                check_stop_interrupt(heard, on_interrupt=self._on_interrupt, cancel_chains=self._cancel_chains)
                break
            self._stop.wait(self._poll_interval_s)


def start_stop_monitor(on_interrupt=None, listen_fn=None, cancel_chains: bool = True) -> StopInterruptMonitor:
    """Start a non-blocking stop-command monitor and return it immediately."""
    global _stop_monitor
    stop_stop_monitor()
    _stop_monitor = StopInterruptMonitor(on_interrupt=on_interrupt, listen_fn=listen_fn, cancel_chains=cancel_chains)
    return _stop_monitor.start()


def stop_stop_monitor(timeout: float = 0.2) -> None:
    global _stop_monitor
    if _stop_monitor is not None:
        _stop_monitor.stop(timeout=timeout)
        _stop_monitor = None


def _invoke_control(fn_name: str, state: Any = None, *args: Any, **kwargs: Any) -> tuple[bool, str] | None:
    try:
        from nikki.agent import control
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:1016", _nikki_exc)
        return None
    fn = getattr(control, fn_name, None)
    if not callable(fn):
        return None
    try:
        import inspect

        params = inspect.signature(fn).parameters
        param_names = list(params.keys())
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        call_kw = {k: v for k, v in kwargs.items() if has_varkw or k in params}
        if state is not None and param_names and param_names[0] == "state" and "state" not in call_kw:
            return fn(state, *args, **call_kw)
        if state is not None and ("state" in params or has_varkw) and "state" not in call_kw:
            call_kw["state"] = state
        return fn(*args, **call_kw)
    except TypeError:
        try:
            return fn(*args)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.stt:1036", _nikki_exc)
            return None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.stt:1038", _nikki_exc)
        return None


def check_task_interrupt(
    text: str | None,
    *,
    state: Any = None,
    on_interrupt=None,
) -> str | None:
    """Handle fast-path live interrupts ('stop', 'pause', 'undo', 'go_back')
    while an agent task is running without blocking on _mic_lock."""
    raw = (text or "").strip()
    if not raw:
        return None
    kind = follow_up.classify_live_interrupt(raw)
    if kind is None:
        return None
    if kind == "stop":
        check_stop_interrupt(raw, on_interrupt=on_interrupt, cancel_chains=True)
        if "everything" in raw.lower() or "all" in raw.lower():
            _invoke_control("stop_everything", state, via="voice")
        return "stop"
    if kind == "pause":
        _invoke_control("pause", state)
    elif kind == "undo":
        res = _invoke_control("undo_last", state)
        if res is None:
            try:
                from nikki.agent import files

                files.undo_last()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.stt:1070", _nikki_exc)
    elif kind == "go_back":
        _invoke_control("go_back", state)
    if on_interrupt is not None:
        try:
            on_interrupt(raw)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.stt:1077", _nikki_exc)
    return kind


class ActiveTaskMonitor:
    """Non-blocking active-task voice monitor backed by ClauseStreamListener.

    Never acquires ``_mic_lock`` when idle (so foreground ``stt.listen()``
    taps never deadlock or starve), and handles fast-path interrupts
    ('stop', 'pause', 'undo that', 'go back') as well as mid-task redirects
    while a TaskRunner task is running.
    """

    def __init__(
        self,
        state: Any = None,
        *,
        on_command=None,
        on_interrupt=None,
        bus: Any = None,
        enabled_fn=None,
        transcribe_fn=None,
        **listener_kwargs: Any,
    ) -> None:
        from nikki.interaction import streaming_stt

        self._state = state
        self._on_command = on_command
        self._on_interrupt = on_interrupt
        self._bus = bus if bus is not None else getattr(state, "bus", None)
        self._listener = streaming_stt.ClauseStreamListener(
            on_clause=self._handle_clause,
            on_interrupt=self._handle_interrupt,
            bus=self._bus,
            enabled_fn=enabled_fn,
            transcribe_fn=transcribe_fn,
            **listener_kwargs,
        )

    @property
    def listener(self):
        return self._listener

    @property
    def running(self) -> bool:
        return self._listener.running

    def _handle_interrupt(self, text: str) -> None:
        check_task_interrupt(text, state=self._state, on_interrupt=self._on_interrupt)

    def _handle_clause(self, text: str, clause_idx: int, is_final: bool) -> None:
        if follow_up.is_live_interrupt(text):
            return
        from nikki.automation import commands

        if commands.needs_complete_memory_turn(self._state, text):
            return
        if self._on_command is not None:
            try:
                self._on_command(text, clause_idx, is_final)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.stt:1138", _nikki_exc)
            return
        try:
            from nikki.agent import control, intents as agent_intents

            if control.active_runner() is None:
                return
            if agent_intents.match_steer(text):
                what, mode = agent_intents._parse_steer(text)
                if _invoke_control("steer", self._state, what, mode=mode) is None:
                    _invoke_control("steer", self._state, what)
                return
            next_info = agent_intents.match_next_task(text)
            if next_info is not None:
                _invoke_control("research_next", self._state, next_info.get("goal") or text, next_info.get("mode") or "after")
                return
            if self._state is not None:
                commands.handle(text, None, self._state, source="voice")
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.stt:1157", _nikki_exc)

    def feed_audio_chunk(self, pcm_bytes: bytes, sample_rate: int = 16_000, *, finalize: bool = False):
        return self._listener.feed_audio_chunk(pcm_bytes, sample_rate=sample_rate, finalize=finalize)

    def start(self) -> bool:
        return self._listener.start()

    def stop(self) -> None:
        self._listener.stop()


def start_active_task_monitor(
    state: Any = None,
    *,
    on_command=None,
    on_interrupt=None,
    bus: Any = None,
    enabled_fn=None,
    transcribe_fn=None,
    **listener_kwargs: Any,
) -> ActiveTaskMonitor:
    """Start the non-blocking active-task voice monitor cleanly."""
    global _active_task_monitor
    stop_active_task_monitor()
    mon = ActiveTaskMonitor(
        state,
        on_command=on_command,
        on_interrupt=on_interrupt,
        bus=bus,
        enabled_fn=enabled_fn,
        transcribe_fn=transcribe_fn,
        **listener_kwargs,
    )
    mon.start()
    _active_task_monitor = mon
    return mon


def stop_active_task_monitor() -> None:
    global _active_task_monitor
    if _active_task_monitor is not None:
        _active_task_monitor.stop()
        _active_task_monitor = None


class WakeWordMonitor:
    """Continuously listen in short windows for an opt-in wake phrase.

    The monitor owns no command-routing policy.  It only recognizes a phrase,
    applies the same wake-word/stop filtering as :func:`listen`, and hands the
    accepted transcript to ``on_wake``.  ``can_listen`` lets the desktop
    runtime suspend ambient listening while Nikki is speaking, handling a
    command, or already in a conversation.
    """

    def __init__(self, on_wake, *, can_listen=None, listen_fn=None, poll_interval_s: float = 0.1) -> None:
        self._on_wake = on_wake
        self._can_listen = can_listen or (lambda: True)
        self._listen_fn = listen_fn
        self._poll_interval_s = max(0.02, float(poll_interval_s))
        self._stop = threading.Event()
        self._listening = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def start(self) -> "WakeWordMonitor":
        if not wake_word_enabled() or self.running:
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="nikki-wake-word", daemon=True)
        self._thread.start()
        return self

    def interrupt(self) -> None:
        """Release the microphone promptly when an explicit UI job arrives."""
        if self._listening.is_set():
            cancel_listen()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self.interrupt()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                allowed = bool(self._can_listen())
            except Exception:
                allowed = False
            if not allowed or _mic_lock.locked():
                self._stop.wait(self._poll_interval_s)
                continue
            try:
                self._listening.set()
                if self._listen_fn is not None:
                    heard = self._listen_fn()
                else:
                    heard = listen(phrase_time_limit=4.0, timeout=0.8, require_wake_word=True, duck=False)
            except Exception:
                heard = None
            finally:
                self._listening.clear()
            if self._stop.is_set():
                break
            if heard:
                try:
                    self._on_wake(heard)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("interaction.stt:1272", _nikki_exc)
            self._stop.wait(self._poll_interval_s)


def listen(phrase_time_limit: float = 4, timeout: float = 5, pause_threshold: float | None = None, source=None,
           require_wake_word: bool = False, duck: bool = True) -> str | None:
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

    `duck` lowers other apps' sound while the mic is open. The background
    wake-word monitor passes False: it reopens the mic every second, and
    ducking each time made laptop sound pump low and high all day.
    """
    global last_status, last_confidence, last_avg_logprob
    last_status = None
    last_confidence = None
    last_avg_logprob = None
    if source is None and not permissions.is_granted("mic_access"):
        last_status = "denied"
        return None
    if source is None and windows_privacy.is_blocked(windows_privacy.MICROPHONE):
        last_status = "blocked"
        return None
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
                with (audio_duck.ducked() if duck else nullcontext()), (source if source is not None else _microphone()) as mic:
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
                print(f"Nikki: no microphone available ({exc})", flush=True)
                last_status = "no_mic"
                return None
            except Exception as exc:
                print(f"Nikki: microphone listen failed ({type(exc).__name__}: {exc})", flush=True)
                last_status = "no_mic"
                return None
        finally:
            _recognizer.pause_threshold = previous_pause_threshold
    if _cancel_requested.is_set():
        last_status = "cancelled"
        return None
    phrase_ended = time.monotonic()
    text = _transcribe(audio)
    if _cancel_requested.is_set():
        last_status = "cancelled"
        return None
    if text is None:
        return None
    if require_wake_word and wake_word_enabled() and not matches_wake_word(text):
        if not (is_stop_interrupt(text) and something_to_stop()):
            last_status = "wake_word_missed"
            return None
    check_stop_interrupt(text, cancel_chains=True)
    latency.heard(phrase_ended)
    last_status = "heard"
    print(f"You: {text}", flush=True)
    return text
