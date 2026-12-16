"""Open threads (M1 of docs/NIKKI_MASTER_PLAN.md): what Nikki is waiting on.

When she asks something -- "Weather where?", "Want a break?", "What are we
starting with?" -- or gives a reminder that wants a "done" or a "later",
the question is recorded here, so the user's next tap is heard as the
answer instead of as a fresh command to a Nikki who already forgot she
asked. commands.py resolves the answer (it owns what an answer *does*);
this module is pure state plus the small yes/no/done/later parsers.

Replaces ConversationContext's single pending-clarification slot, which
only the weather question ever used. Thread kinds are declared in one
table (THREAD_KINDS) with what answer each expects and how long the
question stays open -- a stale question quietly expires rather than
swallowing an unrelated tap an hour later. One thread per kind: asking the
same kind again replaces the older one, and the newest open thread is the
one a tap answers.

Publishes thread_opened / thread_closed (payload key "thread", never
"kind") for the session journal.
"""
from __future__ import annotations

from nikki.core.config import INTENT_CONFIRM_TIMEOUT_S
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

WEATHER_PLACE = "weather_place"
BREAK_OFFER = "break_offer"
PLAN_TODAY = "plan_today"
REMINDER_ACK = "reminder_ack"
MEETING_CHECKIN = "meeting_checkin"
PRACTICE_OFFER = "practice_offer"
CONFIRM = "confirm"
AI_QUESTION = "ai_question"
NOTE_CAPTURE = "note_capture"
TODO_CAPTURE = "todo_capture"
CONFIRM_SITUATION = "confirm_situation"
TASK_STRIKE = "task_strike"
SUGGESTION = "suggestion"
REMINDER_TIME = "reminder_time"

THREAD_KINDS: dict[str, tuple[str, float]] = {
    WEATHER_PLACE: ("place", 120.0),
    BREAK_OFFER: ("yes_no", 600.0),
    PLAN_TODAY: ("free", 1800.0),
    REMINDER_ACK: ("done_or_later", 900.0),
    MEETING_CHECKIN: ("free", 1800.0),
    PRACTICE_OFFER: ("yes_no", 1800.0),
    CONFIRM: ("yes_no", INTENT_CONFIRM_TIMEOUT_S),
    AI_QUESTION: ("free", 600.0),
    NOTE_CAPTURE: ("free", 180.0),
    TODO_CAPTURE: ("free", 180.0),
    CONFIRM_SITUATION: ("yes_no", 600.0),
    TASK_STRIKE: ("free", 4 * 3600.0),
    SUGGESTION: ("yes_no", 15 * 60.0),
    REMINDER_TIME: ("time", 300.0),
}


@dataclass
class OpenThread:
    kind: str
    question: str
    expects: str
    opened_at: float
    expires_at: float
    context: dict = field(default_factory=dict)


class ThreadStore:
    def __init__(self) -> None:
        self._threads: list[OpenThread] = []
        self._lock = threading.Lock()
        self._bus = None

    def attach_bus(self, bus) -> None:
        self._bus = bus

    def _publish(self, event: str, **payload) -> None:
        if self._bus is not None:
            self._bus.publish(event, **payload)

    def open(self, kind: str, question: str, context: dict | None = None, now: float | None = None) -> OpenThread:
        expects, ttl_s = THREAD_KINDS[kind]
        now = time.time() if now is None else now
        thread = OpenThread(kind, question, expects, now, now + ttl_s, dict(context or {}))
        with self._lock:
            self._threads = [t for t in self._threads if t.kind != kind]
            self._threads.append(thread)
        self._publish("thread_opened", thread=kind, question=question)
        return thread

    def _expire(self, now: float) -> list[OpenThread]:
        """Drops expired threads; caller holds the lock and publishes."""
        expired = [t for t in self._threads if t.expires_at <= now]
        if expired:
            self._threads = [t for t in self._threads if t.expires_at > now]
        return expired

    def active(self, now: float | None = None) -> OpenThread | None:
        """The newest unexpired thread, without consuming it."""
        now = time.time() if now is None else now
        with self._lock:
            expired = self._expire(now)
            current = self._threads[-1] if self._threads else None
        for thread in expired:
            self._publish_closed(thread, "expired")
        return current

    def take(self, now: float | None = None) -> OpenThread | None:
        """Removes and returns the thread the next utterance answers. The
        caller reports how it went with finish()."""
        now = time.time() if now is None else now
        with self._lock:
            expired = self._expire(now)
            current = self._threads.pop() if self._threads else None
        for thread in expired:
            self._publish_closed(thread, "expired")
        return current

    def finish(self, thread: OpenThread, outcome: str) -> None:
        self._publish_closed(thread, outcome)

    def _publish_closed(self, thread: OpenThread, outcome: str) -> None:
        extra = {"context": dict(thread.context)} if thread.context else {}
        self._publish("thread_closed", thread=thread.kind, outcome=outcome, **extra)

    def clear(self) -> None:
        with self._lock:
            self._threads.clear()

    def update_active_context(
        self,
        kind: str | None = None,
        now: float | None = None,
        **updates: Any,
    ) -> OpenThread | None:
        """Merge updates into the newest unexpired thread's context."""
        now = time.time() if now is None else now
        with self._lock:
            expired = self._expire(now)
            current = self._threads[-1] if self._threads else None
            if current is not None and (kind is None or current.kind == kind):
                current.context.update(updates)
            else:
                current = None
        for thread in expired:
            self._publish_closed(thread, "expired")
        return current


_UNSURE = ("not sure", "don't know", "dont know", "maybe")
_NO = ("no", "nope", "nah", "not now", "not yet", "no thanks", "not really",
       "i'm good", "im good", "skip", "don't", "dont", "do not", "pass")
_YES = ("yes", "yeah", "yep", "yup", "sure", "okay", "ok", "alright", "all right", "of course",
        "definitely", "absolutely", "go ahead", "why not", "sounds good", "good idea",
        "let's do it", "lets do it", "let's go", "please")
_LATER = ("later", "snooze", "not yet", "not now", "remind me again", "in a bit", "give me")
_SNOOZE = ("later", "snooze", "remind me again", "in a bit", "give me")
_DONE = ("done", "did it", "i did", "finished", "already", "completed", "took care")
_CANCEL = ("never mind", "nevermind", "cancel", "forget it", "nothing")


def _normalized(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9' ]+", " ", text.lower()).strip() + " "


def _has_any(text: str, phrases: tuple[str, ...]) -> bool:
    padded = _normalized(text)
    return any(f" {phrase} " in padded for phrase in phrases)


def parse_yes_no(text: str) -> bool | None:
    """True / False for a clear yes or no, None when it's neither (or
    hedged) -- negatives win, so "no thanks, okay" reads as no."""
    if _has_any(text, _UNSURE):
        return None
    if _has_any(text, _NO):
        return False
    if _has_any(text, _YES):
        return True
    return None


def parse_later(text: str) -> bool:
    """True when the user asks to snooze/defer an offer ("later", "snooze",
    "in 10 minutes", "maybe in 10 minutes") rather than declining outright."""
    return _has_any(text, _SNOOZE) or bool(re.search(r"\bin \d+|\bminutes?\b", text.lower()))


def parse_done_or_later(text: str) -> str | None:
    """'later' (snooze), 'done', or None -- checked in that order so
    "not yet" is a snooze, and a plain yes counts as done."""
    if _has_any(text, _LATER) or re.search(r"\bin \d+|\bminutes?\b", text.lower()):
        return "later"
    if _has_any(text, _DONE) or parse_yes_no(text) is True:
        return "done"
    return None


def is_cancel(text: str) -> bool:
    """A bare "never mind" -- short, so a real request that happens to
    contain the word ("cancel my reminder about X") is never mistaken for
    dropping the question."""
    return len(text.split()) <= 3 and _has_any(text, _CANCEL)
