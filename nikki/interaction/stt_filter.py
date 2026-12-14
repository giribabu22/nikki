"""Drop what Whisper invents from background sound.

Whisper was trained on subtitled video, so on music, a TV or a video playing
in the room it "hears" subtitle boilerplate and loops: "Thank you very much.
Thank you very much. Thank you very much.", "Please like, comment and
subscribe.", "I will be able to do this in a moment." three times over. The
journal from real use (watching an anime with the mic open) was full of
these, and each one reached the brain as if the user had said it.

Two layers:
  * per segment, the standard Whisper quality signals: a very repetitive
    segment (high gzip compression ratio) or one the decoder itself was
    unsure was speech at all (low average log-probability together with a
    noticeable no-speech probability);
  * per transcript, the text: known video-outro phrases, and a transcript
    that is one short sentence said three or more times.

A real "thank you" said once still gets through -- only the loop is dropped.
"""
from __future__ import annotations

import re
import unicodedata

MAX_COMPRESSION_RATIO = 2.4
MIN_AVG_LOGPROB = -1.0
GARBLED_AVG_LOGPROB = -1.8
UNSURE_NO_SPEECH = 0.3

_OUTRO_RE = re.compile(
    r"^(?:please )?(?:like,? )?(?:comment,? )?(?:and )?subscribe(?: to (?:my|our|the) channel)?"
    r"|^thanks? (?:you )?for watching"
    r"|^see you (?:in the )?next (?:video|time|episode)"
    r"|^subtitles? (?:by|from)\b"
    r"|^(?:transcribed|translated|captioned) by\b"
    r"|^don'?t forget to (?:like|subscribe)"
    r"|^(?:www\.|https?:)"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।॥])\s+")
LOOP_REPEATS = 3


def _tokens(text: str) -> list[str]:
    """The words in `text`, lowercased, in any alphabet: Telugu and Hindi
    letters (with their vowel signs) count as much as English ones."""
    return "".join(
        ch if ch.isalnum() or ch == "'" or unicodedata.category(ch).startswith("M") else " "
        for ch in text.lower()
    ).split()


def _norm(text: str) -> str:
    return " ".join(_tokens(text))


def keep_segment(no_speech_prob: float, avg_logprob: float | None = None, compression_ratio: float | None = None) -> bool:
    """Should this Whisper segment's text be kept? Missing signals (an older
    faster-whisper, a stub in a test) never drop a segment."""
    if compression_ratio is not None and compression_ratio > MAX_COMPRESSION_RATIO:
        return False
    if avg_logprob is not None and avg_logprob < GARBLED_AVG_LOGPROB:
        return False
    if avg_logprob is not None and avg_logprob < MIN_AVG_LOGPROB and no_speech_prob > UNSURE_NO_SPEECH:
        return False
    return True


def clean_transcript(text: str) -> str:
    """The transcript with invented text removed: "" when all of it was
    background-sound boilerplate; a looped sentence kept once when the
    transcript also had other content."""
    text = (text or "").strip()
    if not text:
        return ""
    sentences = [s for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    normed = [_norm(s) for s in sentences]
    kept: list[str] = []
    counts: dict[str, int] = {}
    for sentence, key in zip(sentences, normed):
        if not key or _OUTRO_RE.search(key):
            continue
        counts[key] = counts.get(key, 0) + 1
        if counts[key] == 1:
            kept.append(sentence)
    if not kept:
        return ""
    distinct = {k for k in normed if k and not _OUTRO_RE.search(k)}
    looped = {k for k, n in counts.items() if n >= LOOP_REPEATS}
    if looped and all(k in looped or any(k in loop for loop in looped) for k in distinct):
        return ""
    return " ".join(kept).strip()
