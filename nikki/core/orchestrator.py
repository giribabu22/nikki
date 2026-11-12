"""The Companion Orchestrator: the thin layer that coordinates the engines
Nikki already has. It owns four things and no engine: the turn (listen,
understand, act, respond), the behavioural schedule (the 60 s tick), the
door spoken lines go through, and the trace of why she did what she did.

It is introduced strangler-fig style: BrowserWorker (nikki/ui/bubble.py)
keeps its thread and job queue and hands each concern over here one at a
time, with behaviour unchanged at every step. This module starts with the
trace; the others follow.
"""
from __future__ import annotations

import contextlib
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from PySide6.QtCore import QTimer

from nikki.core import debug_log
from nikki.core.speech_arbiter import SpeechArbiter, one_sentence, quote_snippet
from nikki.interaction import tts

# The 60 s behavioural tick (see BrowserWorker.submit_tick). The other ten
# timers bubble.py creates for itself -- animation, blink, wander, mood,
# gesture polling, window follow -- are tied deeply into Bubble's own
# painting and physics state; folding those into the schedule too is a
# separate, larger migration, not attempted here.
TICK_MS = 60_000


@dataclass
class Turn:
    """One job the worker ran -- a tap, a menu command, an answer listen or
    a tick -- and what happened in it."""

    id: int
    trigger: str
    started: float
    heard: list[str] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    status: str | None = None  # the last listen's stt.last_status
    reply_reason: str | None = None
    error: str | None = None
    ended: float | None = None

    @property
    def outcome(self) -> str:
        if self.error:
            return "error"
        if self.said:
            return "replied"
        if self.heard:
            return "heard"
        return self.status or "quiet"

    @property
    def seconds(self) -> float | None:
        return None if self.ended is None else self.ended - self.started


@dataclass(frozen=True)
class Utterance:
    """One spoken line and the true reason Nikki said it."""

    text: str
    reason: str
    mood: str | None = None
    ts: float = 0.0
    source: str = "direct"


class Trace:
    """Why she did what she did: a ring buffer of turns, plus the lines she
    spoke on her own (an agenda beat, a reaction) between them. Every spoken
    line reaches it through tts's said-listener, so no call site has to
    report; a line played while a turn is open belongs to that turn.
    Recorded from the worker, Qt and playback threads alike."""

    def __init__(self, keep: int = 50) -> None:
        self._turns: deque[Turn] = deque(maxlen=keep)
        self._unprompted: deque[tuple[float, str, str | None]] = deque(maxlen=keep)
        self._utterances: deque[Utterance] = deque(maxlen=keep)
        self._expected_reasons: deque[tuple[str, str, str]] = deque(maxlen=32)
        self._current: Turn | None = None
        self._next_id = 1
        self._lock = threading.Lock()
        self._thread_reason = threading.local()

    @property
    def current(self) -> Turn | None:
        return self._current

    def begin(self, trigger: str) -> Turn:
        with self._lock:
            turn = Turn(self._next_id, trigger, time.monotonic())
            self._next_id += 1
            self._current = turn
            self._turns.append(turn)
        debug_log.log("turn", event="begin", id=turn.id, trigger=trigger)
        return turn

    def heard(self, text: str | None, status: str | None) -> None:
        with self._lock:
            if self._current is None:
                return
            self._current.status = status
            if text:
                self._current.heard.append(text)

    def note(self, what: str) -> None:
        with self._lock:
            if self._current is not None:
                self._current.notes.append(what)

    def set_turn_reason(self, reason: str) -> None:
        """Attach a one-sentence explanation to the active turn's reply."""
        with self._lock:
            if self._current is not None:
                self._current.reply_reason = one_sentence(reason)

    @contextlib.contextmanager
    def reason_scope(self, reason: str, source: str = "turn"):
        """Attach a truthful default reason for any speech emitted on this
        thread inside the block (even without an open Turn)."""
        stack = getattr(self._thread_reason, "stack", None)
        if stack is None:
            stack = []
            self._thread_reason.stack = stack
        stack.append((one_sentence(reason), source))
        try:
            yield
        finally:
            stack.pop()

    def expect_reason(self, text: str, reason: str, source: str = "arbiter") -> None:
        """Register the true reason for `text` right before speaking it."""
        if not text:
            return
        with self._lock:
            self._expected_reasons.append((text, one_sentence(reason), source))

    def _pop_expected_reason(self, text: str) -> tuple[str, str] | None:
        for idx, (expected_text, reason, source) in enumerate(self._expected_reasons):
            if expected_text == text:
                del self._expected_reasons[idx]
                return reason, source
        return None

    def said(self, text: str, mood: str | None = None, priority: str | None = None) -> None:
        now = time.monotonic()
        with self._lock:
            matched = self._pop_expected_reason(text)
            if matched is not None:
                reason, source = matched
            elif getattr(self._thread_reason, "stack", None):
                reason, source = self._thread_reason.stack[-1]
            elif self._current is not None and self._current.reply_reason:
                reason, source = self._current.reply_reason, self._current.trigger
            elif self._current is not None and self._current.heard:
                reason = one_sentence(f"I said that in reply to {quote_snippet(self._current.heard[-1])}")
                source = self._current.trigger
            elif self._current is not None:
                reason = one_sentence(f"I said that while handling a {self._current.trigger} turn")
                source = self._current.trigger
            else:
                reason = "I spoke that directly without going through the speech arbiter."
                source = "direct"

            self._utterances.append(Utterance(text=text, reason=reason, mood=mood, ts=now, source=source))
            if self._current is not None:
                self._current.said.append(text)
            else:
                self._unprompted.append((now, text, mood))

    def failed(self, exc: BaseException) -> None:
        with self._lock:
            if self._current is not None:
                self._current.error = f"{type(exc).__name__}: {exc}"

    def end(self) -> Turn | None:
        with self._lock:
            turn, self._current = self._current, None
            if turn is None:
                return None
            turn.ended = time.monotonic()
        debug_log.log(
            "turn", event="end", id=turn.id, trigger=turn.trigger, outcome=turn.outcome,
            heard=len(turn.heard), said=len(turn.said), seconds=round(turn.seconds or 0.0, 2),
        )
        return turn

    def recent(self, limit: int = 10) -> list[Turn]:
        with self._lock:
            return list(self._turns)[-limit:]

    def unprompted(self, limit: int = 10) -> list[tuple[float, str, str | None]]:
        with self._lock:
            return list(self._unprompted)[-limit:]

    def last_utterance(self) -> Utterance | None:
        with self._lock:
            return self._utterances[-1] if self._utterances else None

    def explain_last_utterance(self) -> str:
        """One-sentence true answer to 'Why did you say that?'."""
        with self._lock:
            if not self._utterances:
                return "I haven't said anything yet in this session."
            return one_sentence(self._utterances[-1].reason)

    def describe_last(self) -> str:
        """One HUD line for the most recent finished turn."""
        with self._lock:
            finished = [t for t in self._turns if t.ended is not None]
            if not finished:
                return "(no turn yet)"
            turn = finished[-1]
            heard = f' "{turn.heard[-1][:40]}"' if turn.heard else ""
            return f"#{turn.id} {turn.trigger}{heard} -> {turn.outcome} ({turn.seconds:.1f}s)"


class ScheduleCoordinator:
    """Owns the one timer that drives Nikki's behaviour independent of the
    UI: the 60 s tick (reminders, affection decay, habit analysis, ...).
    Constructed any time; the QTimer itself is only created once Qt's event
    loop is running (start()), same as the raw timer this replaces."""

    def __init__(self, submit_tick, interval_ms: int = TICK_MS) -> None:
        self._submit_tick = submit_tick
        self._interval_ms = interval_ms
        self._timer: QTimer | None = None

    @property
    def running(self) -> bool:
        return self._timer is not None

    def start(self) -> None:
        if self._timer is not None:
            return
        self._timer = QTimer()
        self._timer.timeout.connect(self._submit_tick)
        self._timer.start(self._interval_ms)

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None


class CompanionOrchestrator:
    def __init__(self, state, bus, submit_tick=None) -> None:
        self.state = state
        self.bus = bus
        self.trace = Trace()
        self.arbiter = SpeechArbiter(trace=self.trace)
        self.schedule = ScheduleCoordinator(submit_tick) if submit_tick is not None else None
        tts.add_said_listener(self._on_said)

    def close(self) -> None:
        tts.remove_said_listener(self._on_said)
        if self.schedule is not None:
            self.schedule.stop()

    def _on_said(self, text: str, mood: str | None, priority: str | None) -> None:
        self.trace.said(text, mood, priority)

    # The two doors spoken lines pass through -- today a direct,
    # behaviour-preserving forward to tts.say/perform (every call already
    # reaches the trace through the said-listener hook regardless of which
    # door it came in by). Deliberately TWO methods, mirroring tts.say and
    # tts.perform exactly, rather than one method that branches on whether a
    # mood was given: tts.say(text, mood=X) is pacing/pitch ONLY, no body
    # action, while tts.perform(text, emotion=X) resolves a body, priority
    # and intensity FROM that emotion (see tts.py's module docstring --
    # "a mood alone must not imply a body action"). Collapsing those into
    # one method would make a migrated call site silently gain a body
    # flourish it never had. A migration is a pure rename: `tts.say(...)` to
    # `orchestrator.say(...)`, `tts.perform(...)` to `orchestrator.perform(...)`.
    #
    # The point of having these doors at all is so the speak-or-not gate
    # merge (Phase 2's consolidation of the eight overlapping gates:
    # state_machine tiers, reactions cooldowns, the ambient gap,
    # social_awareness, character_brain.hold_reason, agenda TTLs,
    # dialogue_quality, the Behavior Director) adds its check here, once,
    # instead of at each remaining direct-tts call site. Callers migrate one
    # at a time, as the plan calls for -- this is not a mass rewrite of
    # command_intents.py.
    def say(self, text: str, mood: str | None = None, *, reason: str | None = None, source: str = "reply", **kwargs):
        if reason:
            self.trace.expect_reason(text, reason, source)
        return tts.say(text, mood=mood, **kwargs)

    def perform(self, text: str, emotion: str | None = None, *, reason: str | None = None, source: str = "reply", **kwargs):
        if reason:
            self.trace.expect_reason(text, reason, source)
        return tts.perform(text, emotion, **kwargs)

    def explain_last_utterance(self) -> str:
        return self.trace.explain_last_utterance()
