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

import os
import queue
import re
import sys
import importlib.util
import threading
import time

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


class _LazySoundDevice:
    """Proxy that defers importing sounddevice until first used.
    Avoids ~300 ms PortAudio device probe on the main thread during startup."""

    def __init__(self) -> None:
        self.__dict__["_real"] = None

    def _load(self):
        real = self.__dict__["_real"]
        if real is None:
            import sounddevice as real_sd
            self.__dict__["_real"] = real_sd
            return real_sd
        return real

    def __getattr__(self, name: str):
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value):
        setattr(self._load(), name, value)


sd: Any = _LazySoundDevice()

# torch and OmniVoice are NOT imported here. Importing them costs seconds
# on the main thread and hundreds of MB of RAM before she has said a word
# (and this module is imported by stt.py and most of the UI). They are
# imported by _import_voice_stack(), on the voice worker's thread, the first
# time a line is actually synthesized. Here we only check they're installed.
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
from nikki.core import debug_log, latency, resources
from nikki.interaction import kokoro_voice, light_voice, voice_delivery, voice_interrupt
from nikki.core.config import DATA_DIR

# Strips characters that read badly out loud rather than sensibly: markdown/
# emphasis-style symbols (asterisks around "*yawn*", backticks, carets),
# and other decorative characters -- but keeps normal sentence punctuation
# (.,!?'-:;()) and every actual letter/digit, including non-Latin scripts
# (translate() can produce Telugu, etc.), since those are real content, not
# decoration. Underscore/slash/pipe/backslash are word *separators*
# ("Hello_World", "and/or") that get turned into a space rather than
# deleted outright -- deleting them would merge the words on either side
# into one mispronounced run-together word instead.
_SEPARATOR_RE = re.compile(r"[_/|\\]")
# A stage direction -- "*peeks up at you*", "*yawn*" -- is something she
# does, not something she says: dropped whole (her body plays it), instead
# of losing only the asterisks and reading "peeks up at you" aloud.
_STAGE_DIRECTION_RE = re.compile(r"\*[^*\n]{1,60}\*")
_SYMBOL_RE = re.compile(r"[*~^`#@<>{}\[\]+=]")
# Emoji/pictograph ranges, plus the variation-selector block (the invisible
# modifier that turns a base glyph into its emoji-colored form, e.g. the
# "️" hiding after a plain cloud character) -- without that block, a
# stripped emoji can still leave an invisible leftover character behind.
# SAPI5 usually just silently skips emoji rather than crashing, but
# stripping them avoids the rare glyph it does try to sound out, and keeps
# last_said (the speech-bubble text) free of stray boxes/tofu.
_EMOJI_RE = re.compile(
    "[" "\U0001f300-\U0001faff" "\U00002600-\U000027bf" "\U0001f1e6-\U0001f1ff" "\U0000fe00-\U0000fe0f" "]+",
    flags=re.UNICODE,
)


def _clean_for_speech(text: str) -> str:
    if not isinstance(text, (str, bytes)):
        text = str(text)
    cleaned = _STAGE_DIRECTION_RE.sub(" ", text)
    # A curly apostrophe mangled somewhere upstream ("I\ufffdm") reads as
    # noise; it was almost always an apostrophe.
    cleaned = cleaned.replace("\ufffd", "'")
    cleaned = _EMOJI_RE.sub("", cleaned)
    cleaned = _SEPARATOR_RE.sub(" ", cleaned)
    cleaned = _SYMBOL_RE.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()

# Windows consoles default to an encoding (cp1252-ish) that can't represent
# every character Nikki might say -- wttr.in weather replies include emoji,
# for example. A plain print() of such text raises UnicodeEncodeError inside
# this worker thread, killing it; say() then blocks forever on its done
# event and the pet looks alive but never speaks again. Reconfigure stdout/
# stderr once so logging can never crash; characters the console can't show
# degrade to "?" instead. Also, when launched via pythonw (double-click, no
# console) sys.stdout/stderr are None and any print() would crash the same
# way -- point them at devnull so logging is always a no-op there.
for _name in ("stdout", "stderr"):
    _stream = getattr(sys, _name)
    if _stream is None:
        setattr(sys, _name, open(os.devnull, "w"))
        continue
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError, OSError):
        pass

# (text, speed, gain, mood, body, priority, intensity, done) -- body/
# priority/intensity are the performance plan's (nikki/avatar/performance.py),
# carried onto the same timeline object the UI polls so voice, text reveal,
# and the emotion's body action all come off one clock.
_queue: "queue.Queue[tuple[str, float, float, str | None, str | None, str | None, float, threading.Event]]" = queue.Queue()
_worker_thread: threading.Thread | None = None
_lock = threading.Lock()

# Plain string assignment/read is atomic under the GIL, so this needs no
# lock of its own -- used by the "repeat that" voice command.
last_said: str | None = None
# time.monotonic() when her last line started playing -- for routine notices
# that should wait for a lull instead of landing right after a reply.
last_said_at = 0.0

# Called as fn(text, mood, priority) for every line say() accepts, on the
# caller's thread, before playback. This is the one place every spoken line
# passes through -- command replies, ambient remarks, reminders, companion
# modules that speak for themselves -- so NikkiState.record_spoken hooks in
# here to keep the session journal and conversation history complete.
_said_listeners: list = []


def add_said_listener(fn) -> None:
    if fn not in _said_listeners:
        _said_listeners.append(fn)


def remove_said_listener(fn) -> None:
    if fn in _said_listeners:
        _said_listeners.remove(fn)


def _notify_said(text: str, mood: str | None, priority: str | None) -> None:
    for fn in list(_said_listeners):
        try:
            fn(text, mood, priority)
        except Exception as exc:  # a broken listener must never cost the line itself
            print(f"Nikki: speech listener failed ({type(exc).__name__}: {exc})", flush=True)


# Interruption is a turn-level state, not a one-line one: a streamed reply
# is several say() calls, and cutting off the sentence that happens to be
# playing used to leave the rest of the reply queued up behind it -- she'd
# stop, then carry straight on. Set by stop_speaking(); while set, say()
# drops new lines and the worker skips anything it already synthesized.
# BrowserWorker clears it at each job boundary (clear_interrupt), so it
# only ever silences the turn that was interrupted.
_interrupted = threading.Event()
# Called as fn(source) -- "tap" or "voice" -- when the user cuts Nikki off.
_interrupt_listeners: list = []
# say() calls currently queued, synthesizing or playing: "is she in the
# middle of saying something", including the gap while the next sentence
# of a reply is still being generated (is_speaking() is False there).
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


# -- What an interruption left unsaid ---------------------------------------
# When she's cut off, the line she was in the middle of and every line
# dropped unplayed after it are kept for a while, so "go on" can pick the
# point back up (commands.py) and the model knows it was interrupted.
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


class _Done(threading.Event):
    """One say()'s completion, set once its line has played or been
    dropped. Setting it releases the line's in-flight count, so a line
    queued without waiting (say(wait=False)) still counts until it's over.
    `said` is (shown text, recorded text, mood, priority), announced when
    the line starts playing (_announce_said)."""

    def __init__(self, said: tuple | None = None) -> None:
        super().__init__()
        self.said = said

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

# Nikki performance timeline (nikki/avatar/performance.py): set right before
# sd.play() (real playback start), not before generation -- generation
# (GPU diffusion) can take real time, and anchoring here is what lets
# ui_speech.py's speech bubble reveal text in sync with actual audio
# instead of the instant last_said changes. Same GIL-atomic-assignment, no-
# lock-needed reasoning as last_said above.
current_performance: "performance.NikkiPerformance | None" = None
playback_started_at: float | None = None
# How long after sd.play() the sound actually leaves the speaker (the output
# stream's buffering). The mouth runs this far behind playback_started_at
# so it moves with what you hear, not with what was queued.
output_latency_s: float = 0.0

# Bumped each time a new line starts playing; a voice-interrupt trigger
# captures the generation at listen-start time and stop_speaking() checks
# it before acting. Without this, a trigger detected right as one line
# ends and the next begins can fire *after* the worker has already moved on
# to sd.play()-ing the next line, stopping the wrong (unrelated) utterance.
_playback_generation = 0
_generation_lock = threading.Lock()

# Voice Design attributes describing Nikki's character voice -- picked to
# give a cute, kid-like quality: high pitch for a bright/young tone, and a
# slightly livelier pace. Must be drawn from OmniVoice's fixed instruct
# vocabulary (see the ValueError a model.generate() call raises for the full
# list) -- "medium pitch" is NOT valid; "high pitch" and "moderate pitch" are.
_VOICE_INSTRUCT = "female, high pitch"
_SPEECH_SPEED = 1.0  # natural default pace -- the high pitch already adds energy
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
    # The same character in Kokoro (the default voice): a preset or a blend
    # of presets ("af_heart:70,af_sky:30") and a base pitch factor.
    kokoro: str = kokoro_voice.DEFAULT_VOICE
    kokoro_pitch: float = 1.0


# Her voice follows the avatar she's wearing (ui_avatar_3d.py calls
# set_voice): "nikki" is the original saved voice -- the 2D skins and the
# anime 3D Nikki keep it -- and each other 3D model gets a voice that suits
# it, designed the first time it's needed.
DEFAULT_VOICE = "nikki"
VOICES: dict[str, Voice] = {
    # Nikki: bright and a little young -- Kokoro's best voice with some of
    # its youngest-sounding one mixed in, nudged up in pitch.
    DEFAULT_VOICE: Voice(_VOICE_INSTRUCT, _VOICE_PROMPT_FILE, kokoro="af_heart:70,af_sky:30", kokoro_pitch=1.04),
    # Michelle: a realistic young woman -- a natural adult voice. (Adding an
    # accent made voice design fail 2 times in 3 -- a drone, not speech.)
    "michelle": Voice("female, young adult, moderate pitch", DATA_DIR / "voice_prompt_michelle.pt", kokoro="af_bella"),
    # CloneX: sleek and composed -- a calm, lower voice.
    "clonex": Voice(
        "female, young adult, low pitch", DATA_DIR / "voice_prompt_clonex.pt", kokoro="bf_emma", kokoro_pitch=0.97
    ),
    # The robot: a bright little voice with a metallic ring.
    "robot": Voice(
        "female, child, high pitch", DATA_DIR / "voice_prompt_robot.pt", effect="robot",
        kokoro="af_sky", kokoro_pitch=1.08,
    ),
}
_voice_name = DEFAULT_VOICE

_ROBOT_RING_HZ = 55.0  # ring modulation: the metallic buzz
_ROBOT_COMB_S = 0.006  # a short comb echo: the tinny "inside a can" resonance


def set_voice(name: str | None) -> str:
    """Which voice the next lines are spoken in (unknown names: the
    original). Takes effect from the next line synthesized."""
    global _voice_name
    _voice_name = name if name in VOICES else DEFAULT_VOICE
    return _voice_name


def current_voice() -> str:
    return _voice_name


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
    return (out * (float(np.abs(samples).max()) / peak)).astype(samples.dtype)

# _SPEECH_RATE is no longer a real synthesizer setting (OmniVoice has no
# words-per-minute knob) -- it's kept as a words/minute estimate purely for
# the speech-bubble display-duration math (see ui_speech.py), which
# needs *some* rate to guess how long spoken text will take.
_SPEECH_RATE = 165

_NUM_DIFFUSION_STEPS = 16  # fewer steps trades some quality for latency
_SAMPLE_RATE = 24000  # OmniVoice always generates at 24kHz
# The real device and dtype are chosen by _import_voice_stack(), once torch
# is actually loaded.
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


# Decided once at import (tests switch it off next to _HAS_OMNIVOICE); the
# worker also switches it on if OmniVoice turns out not to load.
_LIGHT_VOICE = _wants_light_voice()
# Kokoro, the default voice, wins over both when it's wanted
# (kokoro_voice.wanted(): installed, and NIKKI_TTS_BACKEND isn't
# light/omnivoice). Decided once at import like _LIGHT_VOICE; the worker
# switches it off (to the light voice) if Kokoro can't be loaded.
_KOKORO_VOICE = kokoro_voice.wanted()


def voice_available() -> bool:
    """Is there any voice to speak with -- Kokoro, OmniVoice or the light one?"""
    return _KOKORO_VOICE or _HAS_OMNIVOICE or _LIGHT_VOICE


def voice_backend() -> str:
    """Which voice she speaks with: "kokoro", "omnivoice", "light" or
    "none" -- the same precedence _load_model() follows."""
    if _KOKORO_VOICE:
        return "kokoro"
    if _LIGHT_VOICE:
        return "light"
    return "omnivoice" if _HAS_OMNIVOICE else "none"


def _idle_unload_s() -> float:
    """How long the voice model may sit unused before it is dropped from
    memory (it reloads on her next line); 0 = never. NIKKI_VOICE_UNLOAD_MINUTES
    sets it; by default 5 minutes on a low-memory machine, 20 on a middling
    one, and never where there is RAM to spare."""
    raw = os.getenv("NIKKI_VOICE_UNLOAD_MINUTES", "").strip()
    try:
        minutes = float(raw) if raw else float(resources.pick(low=5, balanced=20, high=0))
    except ValueError:
        minutes = 0.0
    return max(0.0, minutes) * 60.0


def _free_voice_memory() -> None:
    """After dropping the model: give its RAM/VRAM back now, not whenever."""
    import gc

    gc.collect()
    try:
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _load_kokoro(progress_cb=None) -> "kokoro_voice.KokoroVoice":
    """Kokoro, downloading its files first if this is the first run, then
    warmed up with a throwaway word: the first real synthesis otherwise
    pays ~5 s of one-time setup (espeak, ONNX Runtime's graph)."""
    if not kokoro_voice.files_present():
        print(f"Nikki: downloading my voice (~{kokoro_voice.download_size_mb()} MB, once)...", flush=True)
    try:
        model = kokoro_voice.load(progress_cb)
        model.generate("Hi.")
    except kokoro_voice.KokoroUnavailable as exc:
        raise VoiceStackUnavailable(str(exc)) from exc
    except Exception as exc:  # a broken install shows up on the first line, not at import
        raise VoiceStackUnavailable(f"Kokoro failed ({type(exc).__name__}: {exc})") from exc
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
        return None  # one built-in voice: nothing to clone or design
    if isinstance(model, kokoro_voice.KokoroVoice):
        return model.style(voice.kokoro, voice.kokoro_pitch)  # preset voices: nothing to design either
    if not _import_voice_stack():
        raise VoiceStackUnavailable(str(_OMNIVOICE_MISSING))
    if voice.prompt_file.exists():
        return VoiceClonePrompt.load(str(voice.prompt_file))
    print(f"Nikki: no saved voice yet for {voice.prompt_file.stem} -- picking one now...", flush=True)
    # Voice design is a random draw and occasionally yields a drone instead
    # of speech; that voice would be saved and used forever, so re-draw.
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
        sd.play(audio[0], _SAMPLE_RATE)
        sd.wait()
    return prompt


_DESIGN_ATTEMPTS = 4
# Speech crosses zero ~3-30% of samples; a designed voice that came out as a
# hum or drone sits far below (measured: 0.000-0.018 vs 0.06-0.18 for speech).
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
        item[-1].set()


def _worker() -> None:
    global _LIGHT_VOICE, _KOKORO_VOICE
    try:
        model = _load_model()
    except VoiceStackUnavailable as exc:
        if light_voice.installed():
            # Kokoro or OmniVoice is installed but won't load (no network
            # for the first download, a broken install): speak with the
            # light voice rather than not at all.
            print(f"Nikki: {'Kokoro' if _KOKORO_VOICE else 'OmniVoice'} couldn't be loaded ({exc})", flush=True)
            _KOKORO_VOICE = False
            _LIGHT_VOICE = True
            model = _load_model()
        else:
            # say() skips speech from here on (_HAS_OMNIVOICE is now False);
            # the lines already queued must not leave their callers waiting.
            _KOKORO_VOICE = False
            print(f"Nikki: TTS unavailable ({exc}) -- skipping speech", flush=True)
            _drain_unspoken()
            return
    prompts: dict = {}
    _prompt_for(model, DEFAULT_VOICE, prompts)  # her own voice is ready before the first line
    # Opt-in (NIKKI_VOICE_INTERRUPT): one listener instance, its input
    # stream started/stopped around each line's playback so the mic is
    # only ever hot while Nikki is actually speaking -- checked once here,
    # not per line, since the env var isn't expected to change mid-run.
    # on_trigger stays voice_interrupt's normal zero-arg callback contract;
    # it reads interrupt_listener.generation (set fresh by each line's
    # start() call below) at fire time, rather than the trigger carrying a
    # captured generation of its own -- see stop_speaking()'s docstring for
    # why the generation check matters at all.
    def _on_voice_interrupt() -> None:
        stop_speaking(interrupt_listener.generation if interrupt_listener is not None else None, source="voice")

    interrupt_listener = (
        voice_interrupt.VoiceInterruptListener(on_trigger=_on_voice_interrupt, reference=voice_level_now)
        if voice_interrupt.enabled() else None
    )
    # Synthesis runs on this thread and playback on its own, so the next
    # line of a reply is generated while this one plays instead of in a
    # silent gap after it. One synthesized line waits at most.
    playback: "queue.Queue[tuple]" = queue.Queue(maxsize=1)
    threading.Thread(target=_play_loop, args=(playback, interrupt_listener), name="nikki-tts-play", daemon=True).start()
    # Only the heavy model is worth unloading; the light voice costs nothing.
    idle_s = 0.0 if isinstance(model, light_voice.LightVoice) else _idle_unload_s()
    while True:
        try:
            item = _queue.get(timeout=idle_s) if (idle_s > 0 and model is not None) else _queue.get()
        except queue.Empty:
            # Unused for a while (muted, or just a quiet stretch): drop the
            # model and its voices; her next line loads them again.
            model = None
            prompts.clear()
            _free_voice_memory()
            print("Nikki: voice model unloaded after a quiet spell (it reloads when she next speaks)", flush=True)
            continue
        if item is None:  # shutdown signal (tests; nothing in the app sends it)
            return
        text, speed, gain, mood, body, priority, intensity, done = item
        if model is None:
            try:
                model = _load_model()
            except Exception as exc:
                print(f"Nikki: couldn't reload the voice model ({type(exc).__name__}: {exc})", flush=True)
                done.set()
                continue
        print(f"Nikki: {text}", flush=True)
        synth_started = time.monotonic()
        voice_name = _voice_name  # the avatar she's wearing as this line is made
        # Voice delivery's third knob: a per-mood pitch instruct ("high
        # pitch"/"low pitch") passed ALONGSIDE the clone prompt, so the
        # tone shifts without replacing the voice identity. None (most
        # moods, and every mood-less call) = the clone's natural pitch,
        # exactly the pre-tone generate() call.
        instruct = voice_delivery.instruct_for(mood)
        # The whole body below is wrapped so done.set() always fires, no
        # matter what fails -- say() blocks on done.wait(), and this queue
        # item is already dequeued, so any unhandled exception here used to
        # both kill the worker thread AND strand the caller waiting forever
        # on an event that would never come (worse than losing one line: a
        # dead worker silently swallows every future say() call queued
        # behind it too, since _ensure_worker() only restarts a thread that
        # has actually exited, not one hung mid-item). Once the line is
        # handed to the playback thread, setting done is its job.
        handed_off = False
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
            if _interrupted.is_set():
                # Cut off while this line was still being synthesized.
                debug_log.log("tts", action="playback", status="skipped_interrupted", text_len=len(text))
                _note_dropped(text)
                continue
            samples = audio[0] * gain if gain != 1.0 else audio[0]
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
            # Synthesis failed outright (both the primary and instruct-less
            # retry raised) -- log and move on to the next queued line
            # rather than taking the whole worker down with it.
            debug_log.log("tts", action="synthesize", status="error", error=type(exc).__name__)
            print(f"Nikki: speech synthesis failed ({type(exc).__name__}) for {text!r}", flush=True)
        finally:
            if not handed_off:
                done.set()


def _announce_said(done) -> None:
    """The line behind `done` has started playing: it's what Nikki last
    said, and the said-listeners hear about it now."""
    global last_said, last_said_at
    said = getattr(done, "said", None)
    if said is not None:
        done.said = None  # once, even if playback fails after starting
        shown, recorded, mood, priority = said
        last_said = shown
        last_said_at = time.monotonic()
        if recorded:  # record_as="": heard, but not part of the conversation
            _notify_said(recorded, mood, priority)


def voice_level_now() -> float:
    """How loud her voice is coming out of the speaker right now (0-1),
    from the playing line's audio envelope -- what the barge-in listener
    expects to hear of her in the mic."""
    perf, started = current_performance, playback_started_at
    if perf is None or started is None:
        return 0.0
    return performance.mouth_level(perf, time.monotonic() - started - output_latency_s)


def _stream_latency() -> float:
    """The running output stream's latency in seconds (0 if unknown)."""
    try:
        value = sd.get_stream().latency
        value = value[1] if isinstance(value, (tuple, list)) else value
        return min(max(float(value), 0.0), 0.5)
    except Exception:
        return 0.0


def _play_loop(playback: "queue.Queue[tuple]", interrupt_listener) -> None:
    """Plays synthesized lines in order. Same never-die, always-set-done
    contract as _worker(): a failed playback costs that line, nothing else."""
    global current_performance, playback_started_at, _playback_generation, output_latency_s
    while True:
        text, samples, duration_s, mood, body, priority, intensity, done = playback.get()
        try:
            if _interrupted.is_set():
                # Cut off while this line was waiting its turn.
                debug_log.log("tts", action="playback", status="skipped_interrupted", text_len=len(text))
                _note_dropped(text)
                continue
            try:
                envelope = performance.speech_envelope(samples, _SAMPLE_RATE)
            except Exception:  # lip sync is a nicety; the line still plays
                envelope = ()
            current_performance = performance.build_performance(
                text, duration_s, mood, body, priority, intensity, envelope=envelope
            )
            playback_started_at = time.monotonic()
            latency.playing(playback_started_at)
            with _generation_lock:
                _playback_generation += 1
                my_generation = _playback_generation
            if interrupt_listener is not None:
                interrupt_listener.start(my_generation)
            try:
                sd.play(samples, _SAMPLE_RATE)
                output_latency_s = _stream_latency()
                # After play() returns the audio is already running, so a
                # listener's disk write (the conversation history) can't
                # delay it.
                _announce_said(done)
                sd.wait()
            except Exception as exc:
                # No speaker/audio device, driver error mid-playback, etc --
                # the line just doesn't get heard, same "degrade, don't
                # crash" treatment as every other hardware-absence case
                # (camera.py's open_camera() returning None, stt.py's
                # OSError-on-no-microphone). The bubble still showed it, so
                # it still counts as said.
                debug_log.log("tts", action="playback", status="error", error=type(exc).__name__)
                print(f"Nikki: audio playback failed ({type(exc).__name__}) -- speaker unavailable?", flush=True)
                _announce_said(done)
            finally:
                if interrupt_listener is not None:
                    if interrupt_listener.triggered and voice_interrupt.handoff_allowed():
                        # What you said over her goes to the next listen.
                        voice_interrupt.offer_handoff(interrupt_listener.detach())
                    interrupt_listener.stop()
        except Exception as exc:
            debug_log.log("tts", action="playback", status="error", error=type(exc).__name__)
        finally:
            playback_started_at = None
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
    if _interrupted.is_set():
        debug_log.log("tts", action="say", status="dropped_interrupted", text_len=len(text))
        return None
    if not voice_available():
        print(f"Nikki: TTS unavailable ({_OMNIVOICE_MISSING}) -- skipping speech", flush=True)
        cleaned = _clean_for_speech(text)
        if cleaned:
            last_said = cleaned
            if record_as != "":
                _notify_said(cleaned if record_as is None else record_as, mood, priority)
            latency.playing()  # printing the line is this mode's "started talking"
        return None
    cleaned = _clean_for_speech(text)
    if not cleaned:
        return None  # nothing left to say once decoration/symbols are stripped
    _ensure_worker()
    speed = _SPEECH_SPEED * voice_delivery.speed_multiplier(mood, traits, intensity)
    gain = voice_delivery.gain_multiplier(mood, traits, intensity)
    # Recorded (last_said, said-listeners) when it starts playing, not here:
    # a line dropped by an interruption, or one that fails to synthesize,
    # was never heard and mustn't enter the conversation history.
    done = _Done(said=(cleaned, cleaned if record_as is None else record_as, mood, priority))
    with _in_flight_lock:
        _in_flight += 1
    _queue.put((cleaned, speed, gain, mood, body, priority, intensity, done))
    if not wait:
        return done
    done.wait()
    return None


def perform(
    text: str,
    emotion: str | None = None,
    body: str | None = None,
    priority: str | None = None,
    intensity: float | None = None,
    traits: dict[str, float] | None = None,
    wait: bool = True,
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
    # Only a non-blocking call passes `wait`, so the ordinary call reaches
    # say() exactly as it always has.
    extra = {} if wait else {"wait": False}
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
    to playback_started_at (set right before sd.play(), cleared as soon as
    sd.wait() returns, whether that's from finishing naturally or from
    stop_speaking()). Distinct from Bubble.status: the primary command-
    response path (handle() -> say(), synchronous) never sets a "speaking"
    status at all, so callers that need to know "is she actually talking
    right now" (e.g. tap-to-interrupt) should use this, not status."""
    if current_performance is None or playback_started_at is None:
        return False
    return (time.monotonic() - playback_started_at) < current_performance.duration_s


def stop_speaking(generation: int | None = None, source: str = "tap") -> None:
    """Cuts off in-progress audio immediately (sd.stop() halts the active
    stream; the worker's sd.wait() returns as soon as playback stops,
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
    tells the interrupt listeners -- BrowserWorker turns that into the
    "user_interrupted" event and, for a voice interrupt, a listen."""
    global playback_started_at
    if generation is not None:
        with _generation_lock:
            if generation != _playback_generation:
                return
    if playback_started_at is not None or is_busy():
        # Something was actually cut: remember it for "go on".
        playing = current_performance.text if (playback_started_at is not None and current_performance is not None) else None
        _start_cut_off(playing, time.monotonic())
    _interrupted.set()
    sd.stop()
    playback_started_at = None
    debug_log.log("tts", action="interrupt", source=source)
    for fn in list(_interrupt_listeners):
        try:
            fn(source)
        except Exception as exc:
            print(f"Nikki: interrupt listener failed ({type(exc).__name__}: {exc})", flush=True)
