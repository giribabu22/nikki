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
from nikki.core.db import Database, ensure_reminder_schema, resolve_store_db
import json
import re
import threading
import time
import uuid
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
MEMORY_CONFLICT = "memory_conflict"
REFERENCE_CHOICE = "reference_choice"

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
    MEMORY_CONFLICT: ("free", 600.0),
    REFERENCE_CHOICE: ("free", 300.0),
}


@dataclass
class OpenThread:
    kind: str
    question: str
    expects: str
    opened_at: float
    expires_at: float
    context: dict = field(default_factory=dict)
    id: str | None = None


_PERSISTED_THREAD_KINDS = frozenset({REMINDER_TIME, REMINDER_ACK})

_OUTCOME_TO_STATUS = {
    "answered": "answered",
    "yes": "answered",
    "no": "answered",
    "done": "answered",
    "later": "answered",
    "cancelled": "cancelled",
    "expired": "expired",
    "superseded": "superseded",
}


def _question_type_for(kind: str, context: dict[str, Any]) -> str:
    if kind == REMINDER_TIME:
        return "confirm" if context.get("suggested") else "time"
    if kind == REMINDER_ACK:
        return "done_or_later"
    return THREAD_KINDS.get(kind, ("free", 0.0))[0]


def _reminder_ids_from_context(context: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    raw_many = context.get("reminder_ids")
    if isinstance(raw_many, (list, tuple)):
        ids.extend(str(x) for x in raw_many if x)
    single = context.get("reminder_id")
    if single and str(single) not in ids:
        ids.append(str(single))
    return ids


class ThreadStore:
    def __init__(
        self,
        db: Database | None = None,
        *,
        use_default_db: bool = False,
        session_id: str | None = None,
    ) -> None:
        self._threads: list[OpenThread] = []
        self._lock = threading.Lock()
        self._bus = None
        self._session_id = session_id or uuid.uuid4().hex
        self._db = resolve_store_db(db, use_default_db, require_sqlite_if_enabled=True)
        if self._db is not None:
            ensure_reminder_schema(self._db)
            self.restore()

    def attach_bus(self, bus) -> None:
        self._bus = bus

    def _publish(self, event: str, **payload) -> None:
        if self._bus is not None:
            self._bus.publish(event, **payload)

    def restore(self, now: float | None = None, *, ack_ids: set[str] | None = None) -> list[OpenThread]:
        """Restore unexpired persisted reminder questions from SQLite and
        expire any stale ones."""
        if self._db is None:
            return []
        now = time.time() if now is None else now
        expired_threads: list[OpenThread] = []
        restored: list[OpenThread] = []
        with self._lock:
            with self._db.transaction() as conn:
                rows = conn.execute(
                    "SELECT * FROM reminder_questions WHERE status = 'open' ORDER BY created_at ASC"
                ).fetchall()
                for r in rows:
                    try:
                        ctx = json.loads(r["context"] or "{}")
                        if not isinstance(ctx, dict):
                            ctx = {}
                    except Exception:
                        ctx = {}
                    expects = THREAD_KINDS.get(r["kind"], ("free", 0.0))[0]
                    thread = OpenThread(
                        kind=r["kind"],
                        question=r["question"],
                        expects=expects,
                        opened_at=float(r["created_at"]),
                        expires_at=float(r["expires_at"]),
                        context=ctx,
                        id=r["id"],
                    )
                    if thread.expires_at <= now:
                        conn.execute(
                            "UPDATE reminder_questions SET status = 'expired', outcome = 'expired', closed_at = ? "
                            "WHERE id = ? AND status = 'open'",
                            (now, r["id"]),
                        )
                        expired_threads.append(thread)
                    elif thread.kind == REMINDER_ACK and ack_ids is not None and (
                        not _reminder_ids_from_context(ctx) or not set(_reminder_ids_from_context(ctx)) <= ack_ids
                    ):
                        # A question can be written before playback, or outlive a snooze/cancellation.
                        conn.execute(
                            "UPDATE reminder_questions SET status='dismissed', outcome='stale', closed_at=? "
                            "WHERE id=? AND status='open'", (now, thread.id),
                        )
                    else:
                        restored.append(thread)
            # Keep non-persisted in-memory threads and replace persisted ones with DB state
            non_persisted = [t for t in self._threads if t.kind not in _PERSISTED_THREAD_KINDS]
            self._threads = non_persisted + restored
        for thread in expired_threads:
            self._publish_closed(thread, "expired")
        return restored

    def recover_ack(self, row: dict) -> OpenThread | None:
        """Restore a single response opportunity without auto-listening or replacing another question."""
        if self._db is None:
            return None
        rid = row["id"]
        generation = row["snooze_count"]
        qid = f"recovery:{rid}:{generation}"
        uncertain = row.get("delivery_outcome") == "uncertain"
        question = "Playback wasn't confirmed." if uncertain else "A reminder is awaiting your response."
        ctx = {"what": row["what"], "reminder_id": rid, "reminder_ids": [rid], "recovered": True}
        now = time.time()
        expects, ttl = THREAD_KINDS[REMINDER_ACK]
        thread = OpenThread(REMINDER_ACK, question, expects, now, now + ttl, ctx, id=qid)
        with self._lock:
            if self._threads:
                return None
            with self._db.transaction() as conn:
                # A single persisted question per generation, including across concurrent starts.
                ids = json.dumps([rid])
                inserted = conn.execute(
                    "INSERT INTO reminder_questions "
                    "(id, kind, question_type, question, what, reminder_ids, context, session_id, status, created_at, expires_at) "
                    "SELECT ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ? FROM reminders "
                    "WHERE id=? AND snooze_count=? AND status=? "
                    "AND NOT EXISTS (SELECT 1 FROM reminder_questions WHERE status='open' AND expires_at>?) "
                    "AND NOT EXISTS (SELECT 1 FROM reminder_questions WHERE kind=? AND reminder_ids=? "
                    "AND status IN ('cancelled','dismissed') AND outcome != 'stale' AND closed_at >= ?) "
                    "ON CONFLICT(id) DO NOTHING",
                    (qid, REMINDER_ACK, _question_type_for(REMINDER_ACK, ctx), question, row["what"], ids,
                     json.dumps(ctx), self._session_id, now, thread.expires_at, rid, generation, row["status"],
                     now, REMINDER_ACK, ids, row["snoozed_at"] or row["created_at"]),
                )
                if not inserted.rowcount:
                    return None
            self._threads.append(thread)
        return thread

    def open(self, kind: str, question: str, context: dict | None = None, now: float | None = None) -> OpenThread:
        expects, ttl_s = THREAD_KINDS[kind]
        now = time.time() if now is None else now
        ctx = dict(context or {})
        qid = uuid.uuid4().hex if (self._db is not None and kind in _PERSISTED_THREAD_KINDS) else None
        thread = OpenThread(kind, question, expects, now, now + ttl_s, ctx, id=qid)
        with self._lock:
            self._threads = [t for t in self._threads if t.kind != kind]
            self._threads.append(thread)
            if self._db is not None and kind in _PERSISTED_THREAD_KINDS:
                with self._db.transaction() as conn:
                    conn.execute(
                        "UPDATE reminder_questions SET status = 'superseded', outcome = 'superseded', closed_at = ? "
                        "WHERE kind = ? AND status = 'open'",
                        (now, kind),
                    )
                    conn.execute(
                        "INSERT INTO reminder_questions ("
                        "id, kind, question_type, question, what, requested_day, suggested_at, "
                        "reminder_ids, context, session_id, status, created_at, expires_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)",
                        (
                            qid,
                            kind,
                            _question_type_for(kind, ctx),
                            question,
                            str(ctx.get("what") or ""),
                            ctx.get("day"),
                            ctx.get("suggested"),
                            json.dumps(_reminder_ids_from_context(ctx)),
                            json.dumps(ctx),
                            self._session_id,
                            now,
                            now + ttl_s,
                        ),
                    )
        self._publish("thread_opened", thread=kind, question=question)
        return thread

    def _expire(self, now: float) -> list[OpenThread]:
        """Drops expired threads; caller holds the lock and publishes."""
        expired = [t for t in self._threads if t.expires_at <= now]
        if expired:
            self._threads = [t for t in self._threads if t.expires_at > now]
            if self._db is not None:
                with self._db.transaction() as conn:
                    for thread in expired:
                        if thread.id is not None:
                            conn.execute(
                                "UPDATE reminder_questions SET status = 'expired', outcome = 'expired', closed_at = ? "
                                "WHERE id = ? AND status = 'open'",
                                (now, thread.id),
                            )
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

    def finish(self, thread: OpenThread, outcome: str, now: float | None = None) -> None:
        if self._db is not None and thread.id is not None:
            closed_at = time.time() if now is None else now
            status = _OUTCOME_TO_STATUS.get(outcome, "dismissed")
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE reminder_questions SET status = ?, outcome = ?, closed_at = ? "
                    "WHERE id = ? AND status = 'open'",
                    (status, outcome, closed_at, thread.id),
                )
        self._publish_closed(thread, outcome)

    def _publish_closed(self, thread: OpenThread, outcome: str) -> None:
        extra = {"context": dict(thread.context)} if thread.context else {}
        self._publish("thread_closed", thread=thread.kind, outcome=outcome, **extra)

    def clear(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._threads.clear()
            if self._db is not None:
                with self._db.transaction() as conn:
                    conn.execute(
                        "UPDATE reminder_questions SET status = 'dismissed', outcome = 'cleared', closed_at = ? "
                        "WHERE status = 'open'",
                        (now,),
                    )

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
                if self._db is not None and current.id is not None:
                    ctx = current.context
                    with self._db.transaction() as conn:
                        conn.execute(
                            "UPDATE reminder_questions SET what = ?, requested_day = ?, suggested_at = ?, "
                            "reminder_ids = ?, context = ?, question_type = ? "
                            "WHERE id = ? AND status = 'open'",
                            (
                                str(ctx.get("what") or ""),
                                ctx.get("day"),
                                ctx.get("suggested"),
                                json.dumps(_reminder_ids_from_context(ctx)),
                                json.dumps(ctx),
                                _question_type_for(current.kind, ctx),
                                current.id,
                            ),
                        )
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


_NO_THEN_MORE_RE = re.compile(
    r"^\s*(?:no+|nope|nah|not really)\b[\s,.!]*(?:no\b[\s,.!]*)?"
    r"(?:(?:i'?m|i am|i was|i|what i'?m)\s+(?:just\s+)?(?:saying|asking|telling you|meant|mean)\b[\s,]*)?"
    r"(?:that\s+|like\s+)*(?P<rest>.*)$",
    re.IGNORECASE,
)


_CORRECTION_RE = re.compile(r"^\s*(?:no+|nope|nah)\b[\s,.!]*(?:no\b[\s,.!]*)?i\s+(?:meant|mean)\b", re.IGNORECASE)


def rest_after_no(text: str) -> str:
    found = _NO_THEN_MORE_RE.match(text or "")
    if not found:
        return ""
    rest = found.group("rest").strip(" ,.!?")
    corrects = _CORRECTION_RE.match(text or "") is not None
    if len(rest.split()) < (1 if corrects else 3) or parse_yes_no(rest) is False:
        return ""
    return rest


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
