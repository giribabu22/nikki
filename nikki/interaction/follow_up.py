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
FOLLOW_UP_WAIT_S = 6.0  # how long she waits for you to *start* the next sentence
QUESTION_ANSWER_WAIT_S = 7.5  # generous window when answering a direct question
MAX_FOLLOW_UPS = 10
# Listening for the answer to her own question: wait for her to start
# asking (she usually already has), then to finish, then a breath.
QUESTION_START_WAIT_S = 1.5
QUESTION_SPEAK_MAX_S = 30.0
AFTER_QUESTION_PAUSE_S = 0.3

# End the conversation without being treated as a command.
_QUIET_CLOSERS = frozenset({
    "that's all", "that is all", "that's it", "that is it", "stop listening", "never mind",
    "nevermind", "nothing", "no thanks", "no thank you", "i'm done", "im done", "done", "that will be all",
})
# Answered as usual (she says goodbye, you're welcome...), then the conversation ends.
_ENDINGS = ("bye", "goodbye", "good night", "goodnight", "see you", "thanks", "thank you")

_QUESTION_STARTERS = (
    "what", "why", "how", "when", "where", "who", "which",
    "can you", "could you", "would you", "will you",
    "do you", "did you", "have you", "are you", "is it", "is there",
    "shall we", "shall i", "should we", "should i",
    "want to", "wanna",
)


def is_question_utterance(text: str, state: Any = None) -> bool:
    """Detects whether an utterance spoken by Nikki is asking the user a question.

    Returns True if:
    1. The utterance ends with a question mark ('?').
    2. An open question/confirmation thread is active in state.threads.
    3. The utterance begins with clear questioning phrasing.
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
            except Exception:
                pass

    lower = cleaned.lower()
    first_words = " ".join(lower.split()[:3])
    if any(first_words.startswith(starter) for starter in _QUESTION_STARTERS):
        if any(term in lower for term in ("?", " or ", "what", "how", "why", "who", "where", "when", "which")):
            return True

    return False


def enabled_by_default() -> bool:
    return os.getenv(ENV, "true").strip().lower() != "false"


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
