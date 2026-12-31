"""Keep the conversation going: after Nikki answers something you tapped
her for, the mic stays open a few seconds for your next sentence, so a
back-and-forth (or answering her own "Should I click Save?") needs one tap,
not one per sentence. And when she asks you something on her own -- a
reminder check-in, "want to take a break?" -- she listens for the answer
once she's finished asking, so that needs no tap either.

The mic only opens because you're talking with her or she just asked you a
question: never for her idle remarks, never in an open-ended loop. It stops
on silence, on a closing phrase, after a goodbye, when she's muted, or
after MAX_FOLLOW_UPS. Questions raised by a typed command expect a typed
answer, so they don't open the mic.

On by default; NIKKI_CONVERSATION_MODE=false turns it off, and the
right-click menu's "Keep listening after I answer" toggles it for the
session.
"""
from __future__ import annotations

import os
import re
from typing import Any

ENV = "NIKKI_CONVERSATION_MODE"
WAKE_WORD_ENV = "NIKKI_WAKE_WORD"
DEFAULT_WAKE_WORDS = ("nikki", "niki")
_FALSE_ENV_VALUES = frozenset({"", "false", "0", "no", "off"})
_TRUE_ENV_VALUES = frozenset({"true", "1", "yes", "on"})
FOLLOW_UP_WAIT_S = 6.0
QUESTION_ANSWER_WAIT_S = 7.5
MAX_FOLLOW_UPS = 10
QUESTION_START_WAIT_S = 1.5
QUESTION_SPEAK_MAX_S = 30.0
AFTER_QUESTION_PAUSE_S = 0.3

_QUIET_CLOSERS = frozenset({
    "that's all", "that is all", "that's it", "that is it", "stop listening", "never mind",
    "nevermind", "nothing", "nothing else", "all good", "no thanks", "no thank you",
    "i'm done", "im done", "done", "that will be all", "that's all for now",
    "bas", "bas ho gaya", "ho gaya", "aur kuch nahi",
})
_ENDINGS = (
    "bye", "goodbye", "good night", "goodnight", "see you",
    "thanks", "thank you", "thank you so much", "thanks a lot", "thanks so much", "thank you very much",
)

_INVERSION_STARTERS = (
    "can you", "could you", "would you", "will you",
    "do you", "did you", "have you", "are you", "is it", "is there",
    "shall we", "shall i", "should we", "should i",
    "want to", "wanna",
)
_WH_STARTERS = ("what", "why", "how", "when", "where", "who", "which")
_INVERSION_RE = re.compile(
    r"^(?:" + "|".join(re.escape(s) for s in _INVERSION_STARTERS) + r")\b"
)
_WH_RE = re.compile(
    r"^(?:" + "|".join(re.escape(s) for s in _WH_STARTERS) + r")\b"
)
_WH_QUESTION_RE = re.compile(
    r"^(?:what|why|how|when|where|who|which)(?:'s|'re|'m)?\s+"
    r"(?:is|are|was|were|am|do|does|did|can|could|will|would|shall|should|have|has|had|"
    r"about|else|time|one|ones|kind|type|happened)\b"
)
_EXCLAMATION_WH_RE = re.compile(
    r"^(?:what\s+(?:an?|the)\b|how\s+(?:nice|cool|awesome|great|sweet|funny|weird|sad|lovely|interesting)\b)"
)
_FOLLOW_UP_DISMISS_WORDS = frozenset({
    "never mind", "nevermind", "i got it", "got it", "no worries", "all good", "nothing", "forget it", "ignore that",
})


def _sentence_is_question(sentence: str) -> bool:
    raw = sentence.strip()
    if not raw:
        return False
    if raw.endswith("?"):
        return True
    if raw.endswith("!"):
        return False
    lower = re.sub(r"[.!]+$", "", raw).strip().lower()
    words = lower.split()
    if len(words) < 3:
        return False
    if _INVERSION_RE.match(lower):
        return True
    if _WH_RE.match(lower) and not _EXCLAMATION_WH_RE.match(lower):
        return bool(_WH_QUESTION_RE.match(lower) or " or " in lower)
    return False


def is_question_utterance(text: str, state: Any = None) -> bool:
    """Detects whether an utterance spoken by Nikki is asking the user a question.

    Returns True if:
    1. The utterance ends with a question mark ('?').
    2. An open question/confirmation thread is active in state.threads.
    3. The final sentence uses clear inversion or wh-question phrasing (even without '?'),
       or an earlier question is followed only by a brief invitation ("Let me know.").
    """
    if not text:
        return False

    cleaned = text.strip()
    if cleaned.endswith("?"):
        return True

    if state is not None:
        threads = getattr(state, "threads", None)
        if threads is not None and hasattr(threads, "active"):
            try:
                active_thread = threads.active()
                if active_thread is not None:
                    return True
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.follow_up:115", _nikki_exc)

    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", cleaned) if p.strip()]
    if not parts:
        return False
    last = parts[-1]
    if _sentence_is_question(last):
        return True
    if len(parts) >= 2 and parts[-2].endswith("?"):
        last_clean = re.sub(r"[^\w\s']", " ", last.lower()).strip()
        if last_clean not in _FOLLOW_UP_DISMISS_WORDS and len(last_clean.split()) <= 4:
            return True
    return False


def enabled_by_default() -> bool:
    return os.getenv(ENV, "true").strip().lower() != "false"


def wake_word_enabled() -> bool:
    """Opt-in wake-word gate (NIKKI_WAKE_WORD, default 'false')."""
    return os.getenv(WAKE_WORD_ENV, "false").strip().lower() not in _FALSE_ENV_VALUES


def configured_wake_words() -> tuple[str, ...]:
    raw = os.getenv(WAKE_WORD_ENV, "false").strip().lower()
    if raw in _FALSE_ENV_VALUES or raw in _TRUE_ENV_VALUES:
        return DEFAULT_WAKE_WORDS
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return tuple(parts) if parts else DEFAULT_WAKE_WORDS


def matches_wake_word(text: str, wake_word: str | None = None) -> bool:
    """Return True if `text` addresses Nikki (or the configured wake word)."""
    raw = (text or "").strip()
    if not raw:
        return False
    norm = " ".join(re.sub(r"[^\w\s']", " ", raw.lower()).split())
    if not norm:
        return False
    if wake_word is not None and wake_word.strip():
        candidates = tuple(p.strip().lower() for p in wake_word.split(",") if p.strip())
    else:
        candidates = configured_wake_words()
    for phrase in candidates:
        if re.search(rf"(?:^|\b)(?:(?:hey|ok|okay)\s+)?{re.escape(phrase)}\b", norm):
            return True
    return False


def strip_wake_word(text: str, wake_word: str | None = None) -> str:
    """Remove a leading wake word phrase from `text` if present."""
    raw = (text or "").strip()
    if not raw:
        return ""
    if wake_word is not None and wake_word.strip():
        candidates = tuple(p.strip() for p in wake_word.split(",") if p.strip())
    else:
        candidates = configured_wake_words()
    for phrase in candidates:
        stripped = re.sub(
            rf"^(?:(?:hey|ok|okay)\s+)?{re.escape(phrase)}(?:[\s,!?.:;-]+|$)",
            "",
            raw,
            count=1,
            flags=re.IGNORECASE,
        ).strip()
        if stripped != raw:
            return stripped
    return raw


_STOP_INTERRUPT_RE = re.compile(
    r"^(?:(?:hey|ok|okay)\s+)?(?:(?:nikki|niki)\s+)?(?:please\s+)?"
    r"(?:stop(?:\s+(?:it|that|this|now|right now|please|all|everything|the task|this task|task|working|talking|speaking|listening))?"
    r"|cancel(?:\s+(?:it|that|this|the task|this task|task|all|everything))?"
    r"|abort(?:\s+(?:it|that|this|the task|task|all|everything))?"
    r"|halt|shut up)"
    r"(?:\s+(?:please|now|right now|nikki|niki))*$",
    re.IGNORECASE,
)


def is_stop_interrupt(text: str) -> bool:
    """Detect an immediate spoken stop/cancel/abort command."""
    norm = " ".join(re.sub(r"[^\w\s']", " ", (text or "").lower()).split())
    if not norm:
        return False
    return bool(_STOP_INTERRUPT_RE.match(norm))


_NON_TASK_INTERRUPT_RE = re.compile(
    r"\b(?:music|song|songs|playback|video|timer|alarm|interview|reminder|meeting|recording|game|tab|volume)\b",
    re.IGNORECASE,
)

_PAUSE_INTERRUPT_RE = re.compile(
    r"^(?:(?:hey|ok|okay)\s+)?(?:(?:nikki|niki)\s+)?(?:please\s+)?"
    r"(?:pause(?:\s+(?:it|that|this|now|right now|please|the task|this task|task))?"
    r"|hold on|hang on|wait(?:\s+(?:a\s+)?(?:sec|second|moment|minute))?)"
    r"(?:\s+(?:please|now|right now|nikki|niki))*$",
    re.IGNORECASE,
)

_UNDO_INTERRUPT_RE = re.compile(
    r"^(?:(?:hey|ok|okay)\s+)?(?:(?:nikki|niki)\s+)?(?:please\s+)?"
    r"(?:(?:undo|revert)(?:\s+(?:that|it|this|the\s+last\s+(?:step|action|change|edit|move)|last\s+(?:step|action|change|edit|move)))?"
    r"|cancel\s+(?:the\s+)?last\s+(?:step|action))"
    r"(?:\s+(?:please|now|right now|nikki|niki))*$",
    re.IGNORECASE,
)

_GO_BACK_INTERRUPT_RE = re.compile(
    r"^(?:(?:hey|ok|okay)\s+)?(?:(?:nikki|niki)\s+)?(?:please\s+)?"
    r"(?:go back|go to the previous page|back one page|previous page)"
    r"(?:\s+(?:please|now|right now|nikki|niki))*$",
    re.IGNORECASE,
)


def _norm_utterance(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", (text or "").lower()).split())


def is_pause_interrupt(text: str) -> bool:
    """Detect an immediate spoken pause/hold command for an active task."""
    norm = _norm_utterance(text)
    if not norm or _NON_TASK_INTERRUPT_RE.search(norm):
        return False
    return bool(_PAUSE_INTERRUPT_RE.match(norm))


def is_undo_interrupt(text: str) -> bool:
    """Detect an immediate spoken undo/revert/cancel-last-step command."""
    norm = _norm_utterance(text)
    if not norm or "tab" in norm:
        return False
    return bool(_UNDO_INTERRUPT_RE.match(norm))


def is_go_back_interrupt(text: str) -> bool:
    """Detect an immediate spoken go-back navigation command."""
    norm = _norm_utterance(text)
    if not norm:
        return False
    return bool(_GO_BACK_INTERRUPT_RE.match(norm))


def classify_live_interrupt(text: str) -> str | None:
    """Return 'stop', 'pause', 'undo', 'go_back', or None for fast-path live interrupts."""
    if is_stop_interrupt(text):
        return "stop"
    if is_pause_interrupt(text):
        return "pause"
    if is_undo_interrupt(text):
        return "undo"
    if is_go_back_interrupt(text):
        return "go_back"
    return None


def is_live_interrupt(text: str) -> bool:
    """Return True if `text` is a fast-path live interrupt (stop/pause/undo/go_back)."""
    return classify_live_interrupt(text) is not None


def _clean(text: str) -> str:
    text = re.sub(r"[^\w\s']", " ", (text or "").lower())
    text = re.sub(r"\b(nikki|niki)\b", " ", text)
    return " ".join(text.split())


def is_quiet_closer(text: str) -> bool:
    """"that's all", "never mind, Nikki" -- end without a command."""
    return _clean(text) in _QUIET_CLOSERS


def ends_conversation(text: str) -> bool:
    """A goodbye or a thank-you at the end of what you said ("okay, thanks"):
    answer it, then stop listening. "Thanks, and what's the weather?" keeps
    the conversation going."""
    cleaned = _clean(text)
    return any(cleaned == e or cleaned.endswith(" " + e) for e in _ENDINGS)
