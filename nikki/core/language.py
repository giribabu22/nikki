"""Which languages Nikki listens for, and which language a line is in.

NIKKI_STT_LANGUAGE lists the languages speech recognition listens for: "en"
(the default), one code such as "te", several such as "en,te,hi" (Whisper
picks among those, and takes the first when it can't tell them apart), or
"auto" for any language. A line written in an Indian script is told by its
letters, so a Telugu or Hindi line can be answered, and spoken, in kind.
"""
from __future__ import annotations

import os
import unicodedata

NAMES = {
    "en": "English", "hi": "Hindi", "te": "Telugu", "ta": "Tamil", "kn": "Kannada", "ml": "Malayalam",
    "bn": "Bengali", "gu": "Gujarati", "pa": "Punjabi", "or": "Odia", "mr": "Marathi", "ur": "Urdu",
}

_SCRIPTS = (
    (0x0900, 0x097F, "hi", "Devanagari"),
    (0x0980, 0x09FF, "bn", "Bengali"),
    (0x0A00, 0x0A7F, "pa", "Gurmukhi"),
    (0x0A80, 0x0AFF, "gu", "Gujarati"),
    (0x0B00, 0x0B7F, "or", "Odia"),
    (0x0B80, 0x0BFF, "ta", "Tamil"),
    (0x0C00, 0x0C7F, "te", "Telugu"),
    (0x0C80, 0x0CFF, "kn", "Kannada"),
    (0x0D00, 0x0D7F, "ml", "Malayalam"),
)
_BLOCK_START = {lang: start for start, _end, lang, _script in _SCRIPTS}
_SCRIPT_NAMES = {lang: script for _start, _end, lang, script in _SCRIPTS}
_DEVANAGARI = 0x0900
_DANDAS = {0x0964: ".", 0x0965: "."}
_NUKTA = 0x093C
_DRAVIDIAN_FIXES = {0x090D: 0x0E, 0x0911: 0x12, 0x0945: 0x46, 0x0949: 0x4A}
_MIN_SCRIPT_SHARE = 0.3
UNSURE_SHARE = 0.6


def listen_languages(value: str | None = None) -> list[str] | None:
    """The languages to listen for, first one first; None means any."""
    raw = (os.getenv("NIKKI_STT_LANGUAGE", "") if value is None else value).strip().lower()
    if raw in ("auto", "any", "*"):
        return None
    codes: list[str] = []
    for part in raw.replace(";", ",").replace(" ", ",").split(","):
        if part.isalpha() and 2 <= len(part) <= 3 and part not in codes:
            codes.append(part)
    return codes or ["en"]


def english_only(languages: list[str] | None) -> bool:
    return languages == ["en"]


def name(code: str | None) -> str:
    return NAMES.get(code or "", code or "")


def script_name(code: str | None) -> str:
    return _SCRIPT_NAMES.get(code or "", "")


def choose(probabilities, allowed: list[str], unsure_share: float = UNSURE_SHARE) -> str:
    """The language to transcribe in, from Whisper's detection
    [(code, probability), ...] narrowed to `allowed`: the likeliest of them,
    or the first one listed when none of them clearly leads."""
    scores = {code: float(p) for code, p in probabilities if code in allowed}
    total = sum(scores.values())
    if total <= 0:
        return allowed[0]
    best = max(allowed, key=lambda code: scores.get(code, 0.0))
    return best if scores.get(best, 0.0) / total >= unsure_share else allowed[0]


def script_language(text: str | None) -> str | None:
    """The language of the Indian script most of the letters are in, or None
    for Latin-script (or empty) text. Devanagari counts as Hindi."""
    counts: dict[str, int] = {}
    letters = 0
    for ch in text or "":
        category = unicodedata.category(ch)
        if not (category.startswith("L") or category.startswith("M")):
            continue
        letters += 1
        point = ord(ch)
        for start, end, lang, _script in _SCRIPTS:
            if start <= point <= end:
                counts[lang] = counts.get(lang, 0) + 1
                break
    if not counts:
        return None
    lang, count = max(counts.items(), key=lambda item: item[1])
    return lang if count >= 2 and count / letters >= _MIN_SCRIPT_SHARE else None


def from_devanagari(text: str, lang: str) -> str:
    """`text` moved from Devanagari into `lang`'s own script, letter for
    letter (the Indian scripts share one layout). Whisper's smaller models
    often write Telugu in Devanagari. Unchanged when a letter has no
    counterpart, or `lang` has no parallel script."""
    start = _BLOCK_START.get(lang)
    if start is None or start == _DEVANAGARI:
        return text
    out: list[str] = []
    for ch in text:
        point = ord(ch)
        if not _DEVANAGARI <= point <= _DEVANAGARI + 0x7F:
            out.append(ch)
            continue
        if point in _DANDAS:
            out.append(_DANDAS[point])
            continue
        if point == _NUKTA:
            continue
        offset = point - _DEVANAGARI
        if lang in ("te", "kn", "ml") and point in _DRAVIDIAN_FIXES:
            offset = _DRAVIDIAN_FIXES[point]
        mapped = chr(start + offset)
        if not unicodedata.name(mapped, ""):
            return text
        out.append(mapped)
    return "".join(out)


def reply_note(text: str | None) -> str:
    """What the brain is told when the user wrote or spoke in an Indian
    script; "" for anything else."""
    lang = script_language(text)
    if lang is None:
        return ""
    language, script = name(lang), script_name(lang)
    return (f" They're talking to you in {language} ({script} script; it may be another language written in it): "
            f"understand it, and reply in the same language and script, just as naturally.")
