"""Text-to-speech. OmniVoice (k2-fsa/OmniVoice) -- a local, GPU-backed
zero-shot diffusion TTS model -- replaces the previous pyttsx3 backend for
more expressive, natural speech. Model weights download from Hugging Face
on first use; after that everything runs locally, offline, on the GPU.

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
import threading
import time

import sounddevice as sd
import torch
from omnivoice import OmniVoice, VoiceClonePrompt

from . import performance, voice_delivery
from .config import DATA_DIR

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
    cleaned = _EMOJI_RE.sub("", text)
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

_queue: "queue.Queue[tuple[str, float, float, str | None, threading.Event]]" = queue.Queue()
_worker_thread: threading.Thread | None = None
_lock = threading.Lock()

# Plain string assignment/read is atomic under the GIL, so this needs no
# lock of its own -- used by the "repeat that" voice command.
last_said: str | None = None

# Nikki performance timeline (nikki/performance.py): set right before
# sd.play() (real playback start), not before generation -- generation
# (GPU diffusion) can take real time, and anchoring here is what lets
# ui_speech.py's speech bubble reveal text in sync with actual audio
# instead of the instant last_said changes. Same GIL-atomic-assignment, no-
# lock-needed reasoning as last_said above.
current_performance: "performance.NikkiPerformance | None" = None
playback_started_at: float | None = None

# Voice Design attributes describing Nikki's character voice -- picked to
# land in the same calm/gentle female register the old pyttsx3 rate/volume/
# voice-name tuning aimed for (165wpm, 85% volume, Zira/Hazel). Must be
# drawn from OmniVoice's fixed instruct vocabulary (see the ValueError a
# model.generate() call raises for the full list) -- "medium pitch" is NOT
# valid, "moderate pitch" is.
_VOICE_INSTRUCT = "female, moderate pitch"
_SPEECH_SPEED = 0.9  # slightly slower than the model's default pace
_BOOTSTRAP_LINE = "Hi, I'm Nikki! It's nice to meet you."
_VOICE_PROMPT_FILE = DATA_DIR / "nikki_voice_prompt.pt"

# _SPEECH_RATE is no longer a real synthesizer setting (OmniVoice has no
# words-per-minute knob) -- it's kept as a words/minute estimate purely for
# ui.py's speech-bubble display-duration math (see ui_speech.py), which
# needs *some* rate to guess how long spoken text will take.
_SPEECH_RATE = 165

_NUM_DIFFUSION_STEPS = 16  # fewer steps trades some quality for latency
_SAMPLE_RATE = 24000  # OmniVoice always generates at 24kHz
_DEVICE = "cuda:0" if torch.cuda.is_available() else "cpu"
_DTYPE = torch.float16 if _DEVICE.startswith("cuda") else torch.float32


def _load_model() -> OmniVoice:
    print("Nikki: loading voice model (first run downloads weights)...", flush=True)
    return OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map=_DEVICE, dtype=_DTYPE)


def _load_or_bootstrap_voice(model: OmniVoice) -> VoiceClonePrompt:
    """Returns the saved voice-clone prompt if one exists; otherwise
    generates one line via Voice Design (instruct), clones a reusable voice
    from that audio, and saves it so this only ever happens once."""
    if _VOICE_PROMPT_FILE.exists():
        return VoiceClonePrompt.load(str(_VOICE_PROMPT_FILE))
    print("Nikki: no saved voice yet -- picking one now...", flush=True)
    audio = model.generate(
        text=_BOOTSTRAP_LINE,
        instruct=_VOICE_INSTRUCT,
        speed=_SPEECH_SPEED,
        num_step=_NUM_DIFFUSION_STEPS,
    )
    ref_audio = (torch.from_numpy(audio[0]), _SAMPLE_RATE)
    prompt = model.create_voice_clone_prompt(ref_audio=ref_audio, ref_text=_BOOTSTRAP_LINE)
    prompt.save(str(_VOICE_PROMPT_FILE))
    sd.play(audio[0], _SAMPLE_RATE)
    sd.wait()
    return prompt


def _worker() -> None:
    global current_performance, playback_started_at
    model = _load_model()
    voice_prompt = _load_or_bootstrap_voice(model)
    while True:
        text, speed, gain, mood, done = _queue.get()
        print(f"Nikki: {text}", flush=True)
        audio = model.generate(
            text=text,
            voice_clone_prompt=voice_prompt,
            speed=speed,
            num_step=_NUM_DIFFUSION_STEPS,
        )
        samples = audio[0] * gain if gain != 1.0 else audio[0]
        duration_s = len(audio[0]) / _SAMPLE_RATE
        current_performance = performance.build_performance(text, duration_s, mood)
        playback_started_at = time.monotonic()
        sd.play(samples, _SAMPLE_RATE)
        sd.wait()
        playback_started_at = None
        done.set()


def _ensure_worker() -> None:
    global _worker_thread
    with _lock:
        if _worker_thread is None or not _worker_thread.is_alive():
            _worker_thread = threading.Thread(target=_worker, daemon=True)
            _worker_thread.start()


def say(text: str, mood: str | None = None, traits: dict[str, float] | None = None) -> None:
    """Speaks `text` through Nikki's one saved voice. `mood`/`traits`
    (Character 2.0 Phase 10) shift *delivery* only -- speed and playback
    gain -- never which voice is used; omitted (the default, and every
    pre-Phase-10 call site) means exactly the old fixed pace/volume."""
    global last_said
    cleaned = _clean_for_speech(text)
    if not cleaned:
        return  # nothing left to say once decoration/symbols are stripped
    last_said = cleaned
    _ensure_worker()
    speed = _SPEECH_SPEED * voice_delivery.speed_multiplier(mood, traits)
    gain = voice_delivery.gain_multiplier(mood, traits)
    done = threading.Event()
    _queue.put((cleaned, speed, gain, mood, done))
    done.wait()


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


def stop_speaking() -> None:
    """Cuts off in-progress audio immediately (sd.stop() halts the active
    stream; the worker's sd.wait() returns as soon as playback stops,
    finished or not, so the normal done.set() cleanup still runs). A no-op
    if nothing is currently playing -- including while model.generate() is
    still synthesizing the *next* line, since there's no audio yet to stop
    at that point."""
    global playback_started_at
    sd.stop()
    playback_started_at = None
