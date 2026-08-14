"""Nikki performance timeline: text + voice on one real clock, not
independent timers.

OmniVoice (nikki/tts.py) gives no word/phoneme alignment data -- `model.
generate()` returns only raw audio (`list[numpy.ndarray]`). So this module
*estimates* per-word timing, proportional to word length, scaled against
the real measured audio duration (known only after generation finishes) --
not true forced alignment, but a real improvement over showing the full
line the instant say() is called (which happens before generation even
starts) and holding it for a word-count-based guess.

Pure, Qt/torch-free -- easy to unit test with fixed durations.
"""
from __future__ import annotations

from dataclasses import dataclass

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


def build_performance(text: str, duration_s: float, mood: str | None = None) -> NikkiPerformance:
    words = tuple(estimate_word_timings(text, duration_s))
    return NikkiPerformance(text=text, words=words, duration_s=duration_s, mood=mood)


def revealed_text(performance: NikkiPerformance, elapsed_s: float) -> str:
    """The text revealed so far at `elapsed_s` into the performance --
    every word whose end_s has passed, joined with spaces. Returns the full
    text once elapsed_s reaches duration_s (or immediately, for a
    performance with no word timings -- e.g. one word, or zero-duration)."""
    if not performance.words:
        return performance.text
    if elapsed_s >= performance.duration_s:
        return performance.text
    return " ".join(w.word for w in performance.words if w.end_s <= elapsed_s)
