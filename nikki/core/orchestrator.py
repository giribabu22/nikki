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
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from PySide6.QtCore import QTimer

from nikki.core import debug_log
from nikki.core.lifecycle import State, lifecycle
from nikki.core.speech_arbiter import SpeechArbiter, one_sentence, quote_snippet
from nikki.interaction import tts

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
    status: str | None = None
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


class ReminderScheduler:
    """Single serial worker. Missed ticks coalesce into one store scan."""

    def __init__(self, tick):
        self._tick = tick
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="nikki-reminders")
            self._thread.start()
            return True

    def stop(self):
        with self._lock:
            self._stop.set()
            worker = self._thread
        if worker and worker is not threading.current_thread():
            worker.join(timeout=5)
            if worker.is_alive():
                logging.getLogger(__name__).error("reminder_scheduler_stop_timeout")

    def _run(self):
        lifecycle.set("scheduler", State.RUNNING)
        try:
            self._poll()
        except BaseException as exc:
            lifecycle.set("scheduler", State.FAILED, error=exc)
            raise
        lifecycle.set("scheduler", State.STOPPED)

    def _poll(self):
        maintenance = 0
        while not self._stop.is_set():
            start = time.monotonic()
            try:
                self._tick(maintenance=start >= maintenance)
                if lifecycle.get("scheduler").state == State.DEGRADED:
                    lifecycle.set("scheduler", State.RUNNING)
                if start >= maintenance:
                    maintenance = start + 15
            except Exception as exc:
                lifecycle.set("scheduler", State.DEGRADED, error=exc)
                logging.getLogger(__name__).exception("reminder_scheduler_tick_failed")
            self._stop.wait(max(0.1, 1 - (time.monotonic() - start)))


class ScheduleCoordinator:
    """Owns the 60 s Qt housekeeping tick (affection decay, habit analysis, ...).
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


def _speak_with_reason(state: Any, text: str, *, reason: str, source: str) -> None:
    if not text:
        return
    orch = getattr(state, "orchestrator", None)
    trace = getattr(orch, "trace", None)
    if trace is not None:
        trace.expect_reason(text, reason, source)
    say = getattr(orch, "say", None) if orch is not None else None
    (say if callable(say) else tts.say)(text)


def proactive_guards_ok(
    state: Any, now: float | None = None, *, allow_during_focus: bool = False, ignore_quiet_hours: bool = False
) -> tuple[bool, str]:
    """Check quiet-hours, mute, meeting, presence, and focus guards before any
    proactive Mind workflow launches."""
    stamp = time.time() if now is None else now
    dt = datetime.fromtimestamp(stamp)
    if 0 <= dt.hour < 6 and not ignore_quiet_hours:
        return False, "quiet_hours"
    if state is None:
        return True, ""
    if getattr(state, "muted", False):
        return False, "muted"
    focus_until = getattr(state, "focus_until", None)
    if focus_until is not None and dt < focus_until:
        return False, "focus_until"
    if getattr(state, "meeting", None):
        return False, "in_meeting"
    availability = getattr(state, "availability", None)
    if availability is not None and getattr(availability, "away", False):
        return False, "away"
    focus_mode = getattr(state, "focus_mode", None) or getattr(getattr(state, "context", None), "focus_mode", None)
    if focus_mode in ("fullscreen", "video"):
        return False, "quiet_focus_mode"
    situation = getattr(state, "situation", None)
    if situation is not None and getattr(situation, "focus_state", None) == "deep" and not allow_during_focus:
        return False, "deep_focus"
    return True, ""


def _normalize_step(step: Any) -> tuple[str, str, dict | None]:
    if isinstance(step, dict):
        intent = str(step.get("intent") or "").strip()
        command = str(step.get("command") or "").strip()
        return intent, command, step
    if isinstance(step, (tuple, list)) and len(step) >= 2:
        return str(step[0] or "").strip(), str(step[1] or "").strip(), None
    return "", str(step or "").strip(), None


def _step_to_confirm_dict(step: Any) -> dict:
    intent, command, raw = _normalize_step(step)
    if raw is not None:
        return {
            "action": str(raw.get("action") or "run"),
            "intent": intent,
            "command": command,
            "tool": str(raw.get("tool") or ""),
            "args": dict(raw.get("args") or {}),
        }
    return {"action": "run", "intent": intent, "command": command, "tool": "", "args": {}}


def run_everyday_steps(
    state: Any,
    steps: list | tuple,
    *,
    source: str = "mind",
    browser: Any = None,
    confirmed: bool = False,
    confirm_question: str | None = None,
) -> dict:
    """Launch a multi-step `everyday.run_steps` workflow for Mind actions while
    enforcing Risk.HIGH refusal and Risk.MEDIUM user-confirmation rules."""
    raw_steps = list(steps or [])
    if not raw_steps:
        return {"status": "empty", "ok": False, "results": []}

    from nikki.agent import control, everyday
    from nikki.ai import threads
    from nikki.core.intents import REGISTRY, Risk

    normalized_out: list[Any] = []
    first_confirm: tuple[int, Any, dict, str] | None = None
    for idx, step in enumerate(raw_steps):
        intent_name, command, raw_dict = _normalize_step(step)
        if raw_dict is not None and raw_dict.get("tool") == "run_task":
            args = dict(raw_dict.get("args") or {})
            goal = str(args.get("goal") or command).strip()
            task_kind = args.get("kind") or None
            perm_ok, perm_name, refusal = control._check_permission(goal, task_kind)
            if not perm_ok:
                return {"status": "denied", "ok": False, "permission": perm_name, "reason": refusal, "results": []}
            if not confirmed and first_confirm is None:
                q = confirm_question or f"Should I start a background task to {goal}?"
                first_confirm = (idx, None, {"goal": goal, "kind": task_kind or ""}, q)
            normalized_out.append(raw_dict)
            continue

        if not command:
            continue
        matched = REGISTRY.match(command)
        if matched is not None:
            intent, info = matched
            if intent.risk == Risk.HIGH:
                if confirmed:
                    _speak_with_reason(state, "I can't do that one myself.", reason="That action is restricted.", source="safety")
                return {"status": "refused", "ok": False, "reason": "high_risk", "results": []}
            if intent.risk == Risk.MEDIUM and not confirmed and first_confirm is None:
                q = confirm_question or REGISTRY.confirm_question(intent, command, info) or f"Should I {command}?"
                first_confirm = (idx, intent, info, q)
        normalized_out.append(raw_dict if raw_dict is not None else (intent_name, command))

    if not normalized_out:
        return {"status": "empty", "ok": False, "results": []}

    if first_confirm is not None:
        idx, intent, info, question = first_confirm
        threads_store = getattr(state, "threads", None)
        if threads_store is None:
            return {"status": "confirm_required", "ok": False, "question": question, "results": []}
        step_dict = _step_to_confirm_dict(normalized_out[idx])
        remaining = [_step_to_confirm_dict(s) for s in normalized_out[idx + 1:]]
        ctx: dict[str, Any] = {"pending_steps": [ _step_to_confirm_dict(s) for s in normalized_out[idx:] ], "source": source}
        if remaining:
            ctx["remaining_steps"] = remaining
        if intent is not None:
            ctx.update({"pending_intent": intent.name, "text": step_dict["command"], "match_info": info, "browser": browser})
        else:
            ctx.update({
                "pending_intent": "AGENT_TASK",
                "text": f"agent task: {info['goal']}",
                "match_info": info,
                "tool": "run_task",
                "args": info,
                "pending_goal": info["goal"],
                "task_kind": info.get("kind") or "",
                "browser": browser,
            })
        threads_store.open(threads.CONFIRM, question, context=ctx)
        _speak_with_reason(state, question, reason="I asked first because that workflow needs your OK.", source="confirm")
        return {"status": "confirm_pending", "ok": False, "question": question, "results": []}

    orch = getattr(state, "orchestrator", None)
    trace = getattr(orch, "trace", None)
    scope = trace.reason_scope(f"I ran a proactive workflow from {source}.", source=source) if trace is not None else contextlib.nullcontext()
    with scope:
        results = everyday.run_steps(state, normalized_out, browser=browser, source=source)
    if trace is not None:
        trace.note(f"everyday:{source} steps={len(normalized_out)}")
    bus = getattr(state, "bus", None)
    if bus is not None:
        bus.publish(
            "proactive_everyday",
            source=source,
            steps=[_normalize_step(s)[1] for s in normalized_out],
            results=[r.status for r in results],
        )
    return {"status": "ran", "ok": bool(results) and all(r.status != "failed" for r in results), "results": results}


def start_autonomous_task(
    state: Any,
    goal: str,
    *,
    kind: str | None = None,
    source: str = "mind",
    confirmed: bool = False,
    confirm_question: str | None = None,
    urls: list[str] | None = None,
) -> tuple[bool, str]:
    """Launch `TaskRunner` via `control.start` while enforcing Nikki's permission
    gates (`control.enabled` / `_check_permission`) and user confirmation."""
    clean_goal = str(goal or "").strip(" .?!")
    if not clean_goal:
        return False, "No task goal provided."

    from nikki.agent import control
    from nikki.ai import threads

    orch = getattr(state, "orchestrator", None)
    trace = getattr(orch, "trace", None)

    perm_ok, perm_name, refusal = control._check_permission(clean_goal, kind)
    if not perm_ok:
        if trace is not None:
            trace.note(f"proactive_task_denied:{perm_name}")
        return False, refusal

    if control.active_runner() is not None:
        return False, "I'm already working on a task."

    if kind in ("research", "interactive"):
        resolved_kind = kind
    elif control._goal_domain(clean_goal) in ("files", "apps", "hybrid"):
        resolved_kind = "interactive"
    else:
        resolved_kind = control.task_kind(clean_goal)

    if not confirmed:
        threads_store = getattr(state, "threads", None)
        question = confirm_question or f"Should I start a background task to {clean_goal}?"
        if threads_store is None:
            return False, "Confirmation is required before starting that task."
        cmd_text = f"web research: {clean_goal}" if resolved_kind == "research" else f"agent task: {clean_goal}"
        threads_store.open(
            threads.CONFIRM,
            question,
            context={
                "pending_intent": "AGENT_TASK",
                "text": cmd_text,
                "match_info": {"goal": clean_goal, "kind": resolved_kind},
                "tool": "run_task",
                "args": {"goal": clean_goal, "kind": resolved_kind},
                "pending_goal": clean_goal,
                "task_kind": resolved_kind,
                "source": source,
            },
        )
        _speak_with_reason(
            state,
            question,
            reason="I asked first because starting an autonomous task needs your OK.",
            source="confirm",
        )
        return False, question

    scope = (
        trace.reason_scope(f"I started a {resolved_kind} task from {source}.", source=source)
        if trace is not None
        else contextlib.nullcontext()
    )
    with scope:
        ok, speech = control.start(state, clean_goal, kind=resolved_kind, urls=urls) if urls else control.start(
            state, clean_goal, kind=resolved_kind
        )
    if trace is not None:
        trace.note(f"proactive_task:{resolved_kind} ok={ok}")
    bus = getattr(state, "bus", None)
    if ok and bus is not None:
        bus.publish("proactive_task", goal=clean_goal, kind=resolved_kind, source=source)
    return ok, speech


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

    def can_run_proactive(self, now: float | None = None, *, allow_during_focus: bool = False) -> tuple[bool, str]:
        return proactive_guards_ok(self.state, now, allow_during_focus=allow_during_focus)

    def run_everyday_steps(
        self,
        steps: list | tuple,
        *,
        source: str = "mind",
        browser: Any = None,
        confirmed: bool = False,
        confirm_question: str | None = None,
    ) -> dict:
        return run_everyday_steps(
            self.state,
            steps,
            source=source,
            browser=browser,
            confirmed=confirmed,
            confirm_question=confirm_question,
        )

    def start_autonomous_task(
        self,
        goal: str,
        *,
        kind: str | None = None,
        source: str = "mind",
        confirmed: bool = False,
        confirm_question: str | None = None,
        urls: list[str] | None = None,
    ) -> tuple[bool, str]:
        return start_autonomous_task(
            self.state,
            goal,
            kind=kind,
            source=source,
            confirmed=confirmed,
            confirm_question=confirm_question,
            urls=urls,
        )

    def dispatch_proactive(
        self,
        target: Any,
        *,
        source: str = "mind",
        now: float | None = None,
        confirmed: bool = False,
        allow_autonomous: bool = False,
    ) -> dict:
        """Execute a `Suggestion` or `ProactivePlan` through Everyday, TaskRunner,
        or the Intent Registry while obeying focus/quiet-hours, permissions, and confirmation."""
        kind = getattr(target, "kind", "")
        ok_guard, guard_reason = self.can_run_proactive(now, allow_during_focus=(kind == "debug_offer"))
        if not ok_guard:
            return {"status": "held", "ok": False, "reason": guard_reason}

        mode = getattr(target, "action_kind", None) or getattr(target, "mode", "speech")
        requires_confirm = bool(getattr(target, "requires_confirmation", True))
        is_confirmed = confirmed or (
            allow_autonomous
            and not requires_confirm
            and bool(getattr(target, "autonomous", True))
        )

        if mode == "task":
            goal = getattr(target, "task_goal", None) or getattr(target, "goal", None) or ""
            task_kind = getattr(target, "task_type", None) or getattr(target, "task_kind", None)
            auto_confirmed = confirmed or (is_confirmed and task_kind == "research")
            ok, msg = self.start_autonomous_task(
                goal,
                kind=task_kind,
                source=source,
                confirmed=auto_confirmed,
            )
            status = "started" if ok else ("confirm_pending" if not auto_confirmed and getattr(getattr(self.state, "threads", None), "active", lambda: None)() is not None else "denied")
            return {"status": status, "ok": ok, "mode": "task", "message": msg}

        if mode == "steps":
            steps = getattr(target, "steps", ()) or ()
            res = self.run_everyday_steps(steps, source=source, confirmed=is_confirmed)
            res.setdefault("mode", "steps")
            return res

        if mode == "intent":
            from nikki.mind import triggers

            extra = dict(getattr(target, "extra", ()) or ())
            command = getattr(target, "command", None) or triggers.command_for(kind, extra)
            if not command:
                return {"status": "noop", "ok": False, "mode": "intent"}
            from nikki.core.intents import REGISTRY

            res = REGISTRY.dispatch(self.state, command, source=source, confirmed=is_confirmed)
            ok = bool(res is not None and getattr(res, "ok", True))
            status = "confirm_pending" if (res is not None and getattr(res, "intent", "") == "CONFIRM_REQUIRED") else ("ran" if ok else "failed")
            return {"status": status, "ok": ok, "mode": "intent", "result": res}

        text = getattr(target, "text", None) or getattr(target, "reason", "")
        if text:
            self.say(text, reason=getattr(target, "why", None) or source, source=source)
        return {"status": "spoken", "ok": bool(text), "mode": "speech"}
