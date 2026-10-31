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

ENV = "NIKKI_CONVERSATION_MODE"
FOLLOW_UP_WAIT_S = 6.0  # how long she waits for you to *start* the next sentence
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
