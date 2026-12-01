"""Nikki Performance Controller: one response = one synchronized
performance, and one object owns the timing.

Two layers live here:

1. The performance TIMELINE (text + voice on one real clock). OmniVoice
   (nikki/interaction/tts.py) gives no word/phoneme alignment data -- `model.generate()`
   returns only raw audio (`list[numpy.ndarray]`). So this module
   *estimates* per-word timing, proportional to word length, scaled against
   the real measured audio duration (known only after generation finishes)
   -- not true forced alignment, but a real improvement over showing the
   full line the instant say() is called (which happens before generation
   even starts) and holding it for a word-count-based guess.

2. The emotion->performance MATRIX: which body action, drawn-face
   expression, priority tier, and intensity an emotion selects, so
   "emotion decides the whole performance" instead of face/body/voice/text
   each drifting independently (the Classic-avatar sync problem). The
   matrix is keyed by the existing 12-mood vocabulary (moods.py) because
   the whole pipeline -- voice delivery, base clips, glow, face fallback --
   already keys off moods. Emotions the plan wanted that aren't moods map
   onto the nearest mood: sad/angry -> grumpy, confused/thinking ->
   curious, love -> grateful, laughing -> happy, surprised -> shocked.

   Intensity (0.0-1.0) is how strongly the emotion comes through: it
   scales voice delivery (voice_delivery.py pulls the mood's speed/gain
   toward neutral as intensity drops) and the happy-hop bounce height --
   a 0.3-intensity happy response is a calm smile, a 0.9 one is a real
   leap. Callers that don't opt in (every pre-Controller tts.say) keep
   exactly the old full-strength behavior.

Pure, Qt/torch-free -- easy to unit test with fixed durations.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# -- emotion -> performance matrix ------------------------------------------
#
# What each emotion selects for a spoken line, all at once:
#   expression  drawn-face expression (the vocabulary ui_animation.py's
#               fallback face painter already understands)
#   body        one-shot sprite action to play as the line starts, or None
#               ("jump" is the paint-only happy hop, works on every sheet)
#   priority    state_machine tier the flourish holds: "reacting" means the
#               body must play out uninterrupted (a celebration, a sulk, a
#               startled recoil); "ambient" lines never demand that.
#   intensity   0.0-1.0, how strongly the emotion comes through -- scales
#               voice delivery toward neutral and the happy-hop height.
#
# Bodies reuse only clips that already exist (generated skins ship all of
# them; the built-in sheet degrades gracefully -- the renderer guards each
# on sprites.<CLIP> being available).
EMOTION_SPECS: dict[str, dict] = {
    "happy":      {"expression": "smile",   "body": "jump",      "priority": "ambient",   "intensity": 0.6},
    "excited":    {"expression": "smile",   "body": "cheer",     "priority": "reacting",  "intensity": 0.9},
    "playful":    {"expression": "smile",   "body": "jump",      "priority": "ambient",   "intensity": 0.7},
    "silly":      {"expression": "smile",   "body": "tease",     "priority": "ambient",   "intensity": 0.8},
    "curious":    {"expression": "neutral", "body": "turn",      "priority": "ambient",   "intensity": 0.5},
    "thoughtful": {"expression": "neutral", "body": "turn",      "priority": "ambient",   "intensity": 0.5},
    "empathetic": {"expression": "smile",   "body": "thank_you", "priority": "ambient",   "intensity": 0.6},
    "proud":      {"expression": "smile",   "body": "cheer",     "priority": "ambient",   "intensity": 0.7},
    "grateful":   {"expression": "smile",   "body": "thank_you", "priority": "ambient",   "intensity": 0.5},
    "grumpy":     {"expression": "frown",   "body": "sad",       "priority": "reacting",  "intensity": 0.6},
    "nervous":    {"expression": "frown",   "body": None,        "priority": "ambient",   "intensity": 0.4},
    "content":    {"expression": "smile",   "body": None,        "priority": "ambient",   "intensity": 0.3},
    "sleepy":     {"expression": "neutral", "body": "stretch",   "priority": "ambient",   "intensity": 0.3},
    "shocked":    {"expression": "o",       "body": "jump",      "priority": "reacting",  "intensity": 0.9},
    "surprised":  {"expression": "o",       "body": "jump",      "priority": "reacting",  "intensity": 0.8},
    "confused":   {"expression": "neutral", "body": "turn",      "priority": "ambient",   "intensity": 0.5},
    "neutral":    {"expression": "neutral", "body": None,        "priority": "ambient",   "intensity": 0.5},
}

BODY_ACTION_ALIASES: dict[str, str] = {
    "bounce": "jump",
    "celebrate": "cheer",
    "sulk": "sad",
    "shrug": "apology",
    "nod": "agree",
    "tilt_head": "turn",
}

_DEFAULT_SPEC = {"expression": "neutral", "body": None, "priority": "ambient", "intensity": 0.5}


@dataclass(frozen=True)
class PerformancePlan:
    """Everything one spoken line should be, decided together -- text,
    emotion, expression, body action, priority, and intensity. The renderer
    asks this one object "what should Nikki be doing right now" rather than
    each system (voice, face, sprite, bubble) reading a different source."""

    text: str
    emotion: str | None = None
    expression: str = "neutral"
    body: str | None = None
    priority: str = "ambient"
    intensity: float = 0.5


def emotion_spec(emotion: str | None) -> dict:
    """The matrix row for an emotion, or a neutral no-op row for an unknown
    one -- never raises, so a bad emotion tag from anywhere degrades to a
    plain line instead of a crash."""
    return EMOTION_SPECS.get(emotion) or _DEFAULT_SPEC


def expression_for(emotion: str | None) -> str:
    return emotion_spec(emotion)["expression"]


def body_for(emotion: str | None) -> str | None:
    return emotion_spec(emotion)["body"]


def priority_for(emotion: str | None) -> str:
    return emotion_spec(emotion)["priority"]


def intensity_for(emotion: str | None) -> float:
    return emotion_spec(emotion)["intensity"]


def plan_for(
    text: str,
    emotion: str | None = None,
    body: str | None = None,
    priority: str | None = None,
    intensity: float | None = None,
) -> PerformancePlan:
    """Build the performance plan for one spoken line. Emotion selects the
    expression/body/priority/intensity from the matrix; explicit
    body/priority/intensity overrides win (a caller that already picked
    its own flourish, e.g. a reaction table entry with its own animation)."""
    spec = emotion_spec(emotion)
    resolved_body = body if body is not None else spec["body"]
    if resolved_body in BODY_ACTION_ALIASES:
        resolved_body = BODY_ACTION_ALIASES[resolved_body]
    return PerformancePlan(
        text=text,
        emotion=emotion,
        expression=spec["expression"],
        body=resolved_body,
        priority=spec["priority"] if priority is None else priority,
        intensity=spec["intensity"] if intensity is None else intensity,
    )

# Extra weight per word so a one-letter word ("I", "a") still gets a
# perceptible slice of time instead of reading as instantaneous.
_FIXED_OVERHEAD_CHARS = 3.0


@dataclass(frozen=True)
class WordTiming:
    word: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class NikkiPerformance:
    text: str
    words: tuple[WordTiming, ...]
    duration_s: float
    mood: str | None = None
    # The plan's body action + priority + intensity ride on the SAME
    # timeline object as the word timings, so the renderer's one poll of
    # the shared clock gets voice, text reveal, AND the emotion's body
    # action together.
    body: str | None = None
    priority: str | None = None
    intensity: float | None = None
    # Loudness of the real synthesized audio, ENVELOPE_HZ values per second
    # (0-1, see speech_envelope). Empty when only the text is known; the
    # mouth then falls back to the estimated word clock.
    envelope: tuple[float, ...] = ()


def estimate_word_timings(text: str, duration_s: float) -> list[WordTiming]:
    """Splits `text` on whitespace and distributes `duration_s` across the
    words, weighted by length -- longer words take proportionally more of
    the clock. Returns [] for empty text or a non-positive duration (the
    caller should fall back to showing the full text immediately in that
    case, not to a broken/empty timeline)."""
    words = text.split()
    if not words or duration_s <= 0.0:
        return []
    weights = [len(w) + _FIXED_OVERHEAD_CHARS for w in words]
    total_weight = sum(weights)
    timings: list[WordTiming] = []
    cursor = 0.0
    for word, weight in zip(words, weights):
        start = cursor
        cursor += duration_s * (weight / total_weight)
        timings.append(WordTiming(word=word, start_s=start, end_s=cursor))
    return timings


def build_performance(
    text: str,
    duration_s: float,
    mood: str | None = None,
    body: str | None = None,
    priority: str | None = None,
    intensity: float | None = None,
    envelope: tuple[float, ...] = (),
) -> NikkiPerformance:
    words = tuple(estimate_word_timings(text, duration_s))
    return NikkiPerformance(
        text=text,
        words=words,
        duration_s=duration_s,
        mood=mood,
        body=body,
        priority=priority,
        intensity=intensity,
        envelope=tuple(envelope),
    )


# -- lip sync from the real audio ---------------------------------------------
# The mouth follows how loud her voice actually is, frame by frame, instead
# of guessing syllables from letter counts: pauses, commas and stressed
# words all show up because they are in the audio.
ENVELOPE_HZ = 50  # one mouth value per 20 ms, faster than the UI tick
# Quieter than this share of the line's loud parts counts as a closed mouth
# (breaths, the tail of a word).
_ENVELOPE_GATE = 0.12
# Lips close a little slower than they open: each frame keeps this share of
# the previous level when the voice drops, so the mouth doesn't flicker --
# and still shuts within ~60 ms, inside an ordinary gap between words.
_ENVELOPE_RELEASE = 0.45
# The 2D face's open/closed mouth flips at this level.
MOUTH_OPEN_LEVEL = 0.3


def speech_envelope(samples, sample_rate: int, hz: int = ENVELOPE_HZ) -> tuple[float, ...]:
    """The loudness of `samples` (mono audio) as ENVELOPE_HZ values per
    second between 0 and 1, normalized to the line's own loud parts so a
    quiet whisper and a cheer both move the mouth fully."""
    import numpy as np

    data = np.asarray(samples, dtype=np.float32).reshape(-1)
    hop = max(1, int(sample_rate // hz))
    count = len(data) // hop
    if count == 0:
        return ()
    rms = np.sqrt(np.mean(data[: count * hop].reshape(count, hop) ** 2, axis=1))
    loud = float(np.percentile(rms, 95))
    if loud <= 1e-6:
        return (0.0,) * count
    levels = np.clip(rms / loud, 0.0, 1.0)
    levels[levels < _ENVELOPE_GATE] = 0.0
    out: list[float] = []
    previous = 0.0
    for value in levels.tolist():
        previous = value if value >= previous else max(value, previous * _ENVELOPE_RELEASE)
        if previous < _ENVELOPE_GATE:
            previous = 0.0
        out.append(round(previous, 3))
    return tuple(out)


def mouth_level(performance: NikkiPerformance, elapsed_s: float) -> float:
    """How open her mouth is (0-1) `elapsed_s` into the line: the real
    audio's loudness when it is known, else the estimated syllable clock
    (mouth_viseme_level)."""
    if performance.envelope:
        index = int(elapsed_s * ENVELOPE_HZ)
        if 0 <= index < len(performance.envelope) and elapsed_s >= 0.0:
            return performance.envelope[index]
        return 0.0
    return mouth_viseme_level(performance, elapsed_s)


def revealed_text(performance: NikkiPerformance, elapsed_s: float) -> str:
    """The text revealed so far at `elapsed_s` into the performance --
    every word whose start_s has passed, joined with spaces. Uses start_s
    (not end_s) so the first word appears the instant the performance goes
    live (elapsed_s == 0.0) instead of only after it finishes being
    "spoken" -- with end_s, revealed_text() returns "" for the whole first
    word's duration, which showed up as the speech bubble blanking out for
    a beat right as real playback took over from the word-count-estimate
    fallback text (tts.last_said) ui_speech.py shows while generation is
    still running. Returns the full text once elapsed_s reaches
    duration_s (or immediately, for a performance with no word timings --
    e.g. one word, or zero-duration)."""
    if not performance.words:
        return performance.text
    if elapsed_s >= performance.duration_s:
        return performance.text
    return " ".join(w.word for w in performance.words if w.start_s <= elapsed_s)


# The mouth closes for this share of each word's slice at either end, so
# word boundaries read as distinct shapes rather than one long open "o".
_WORD_EDGE = 0.12
_LETTERS_PER_SYLLABLE = 3


def mouth_open(performance: NikkiPerformance, elapsed_s: float) -> bool:
    """Whether her mouth is open `elapsed_s` into the line, on the same
    estimated word clock that reveals the bubble text: shut at each word's
    edges, and flapping inside a word at roughly one open-close per
    syllable (~3 letters). Closed outside the line or with no timings --
    an estimate, like the word timings themselves, not phoneme alignment.
    With the real audio's envelope, open whenever her voice is loud enough."""
    if performance.envelope:
        return mouth_level(performance, elapsed_s) >= MOUTH_OPEN_LEVEL
    if not performance.words or elapsed_s < 0.0 or elapsed_s >= performance.duration_s:
        return False
    for word in performance.words:
        if word.start_s <= elapsed_s < word.end_s:
            position = (elapsed_s - word.start_s) / max(word.end_s - word.start_s, 1e-6)
            if position < _WORD_EDGE or position > 1.0 - _WORD_EDGE:
                return False
            letters = sum(ch.isalpha() for ch in word.word)
            syllables = max(1, round(letters / _LETTERS_PER_SYLLABLE))
            inner = (position - _WORD_EDGE) / (1.0 - 2 * _WORD_EDGE)
            return int(inner * syllables * 2) % 2 == 0
    return False


def mouth_viseme_level(performance: NikkiPerformance, elapsed_s: float) -> float:
    """Continuous mouth aperture level (0.0 to 1.0) at `elapsed_s`.
    Smoothly models resonant syllable peaks and inter-word closures for
    natural lip movement and audio-visual synchronization."""
    if not performance.words or elapsed_s < 0.0 or elapsed_s >= performance.duration_s:
        return 0.0
    for word in performance.words:
        if word.start_s <= elapsed_s < word.end_s:
            position = (elapsed_s - word.start_s) / max(word.end_s - word.start_s, 1e-6)
            if position < _WORD_EDGE or position > 1.0 - _WORD_EDGE:
                return 0.0
            letters = sum(ch.isalpha() for ch in word.word)
            syllables = max(1, round(letters / _LETTERS_PER_SYLLABLE))
            inner = (position - _WORD_EDGE) / (1.0 - 2 * _WORD_EDGE)
            # Cycle through syllables with smooth sine peak
            phase = (inner * syllables * 2) % 2
            if 0.0 <= phase <= 1.0:
                return round(float(math.sin(phase * math.pi)), 3)
            return 0.0
    return 0.0
