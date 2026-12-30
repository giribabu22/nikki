"""One intent language (M4 of docs/NIKKI_MASTER_PLAN.md): unified vocabulary
of actions used by voice, gestures, the brain, and the AI planner.

Every action in Nikki has:
  - An intent name (e.g. "CONFIRM", "CANCEL", "SYSTEM_TIME", "SYSTEM_LOCK", "OPEN_APP")
  - A risk level:
      * LOW: read-only lookups (time, weather, battery, cpu, stats, jokes)
      * MEDIUM: system/desktop state changes (launch apps, lock screen, mute, clear history, focus)
      * HIGH: destructive/external effects (delete data, send messages -- reserved/confirmed)
  - A priority: higher numbers match earlier (e.g. "full system report" > "system")
  - A handler returning an ActionResult(intent, ok, speech, emotion, data, detail, is_action, follow_up)

Safety & Confirmation:
  - HIGH risk always asks. MEDIUM risk asks for non-voice sources
    (gestures, AI planner) via a "confirm" thread (yes/no).
  - An intent with confirm_voice=True asks even when spoken (M9: clicking
    and typing inside apps, where a misheard command acts on someone's
    work). Its confirm_prompt, if set, words the question from the request
    ("Should I click Save in Notepad?"); returning None means nothing will
    happen that needs confirming (the feature is off, the app isn't
    allowed), so the handler runs and explains instead of asking first.
  - A spoken "yes", a nod (GESTURE_NOD), and a confirm pinch all map to CONFIRM.
  - A spoken "no", a shake (GESTURE_SHAKE) map to CANCEL.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
import contextlib
from typing import Any, Callable

from nikki.core import debug_log, speech_arbiter
from nikki.interaction import tts
from nikki.perception.gesture_event import (
    GESTURE_CLICK,
    GESTURE_DRAG_END,
    GESTURE_DRAG_START,
    GESTURE_FIST,
    GESTURE_NOD,
    GESTURE_PAUSE,
    GESTURE_POINT,
    GESTURE_RESUME,
    GESTURE_SCROLL,
    GESTURE_SHAKE,
    GESTURE_ZOOM,
    GestureEvent,
)


class Risk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class ActionResult:
    intent: str
    ok: bool = True
    speech: str = ""
    emotion: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    detail: str = ""
    is_action: bool = False
    follow_up: tuple[str, str, dict] | None = None
    record_as: str | None = None


@dataclass
class Intent:
    name: str
    description: str = ""
    risk: Risk = Risk.LOW
    priority: int = 50
    category: str = "general"
    matcher: Callable[[str], bool | dict[str, Any] | None] | list[str] | re.Pattern | None = None
    handler: Callable[..., ActionResult | None] | None = None
    confirm_voice: bool = False
    confirm_prompt: Callable[[str, dict[str, Any]], str | None] | None = None
    # Require a direct answer to this action's question, even in a pre-approved workflow.
    explicit_confirmation: bool = False


GESTURE_TO_INTENT: dict[str, str] = {
    GESTURE_NOD: "CONFIRM",
    GESTURE_SHAKE: "CANCEL",
    GESTURE_CLICK: "CLICK",
    GESTURE_PAUSE: "PAUSE",
    GESTURE_RESUME: "RESUME",
    GESTURE_DRAG_START: "DRAG_START",
    GESTURE_DRAG_END: "DRAG_END",
    GESTURE_SCROLL: "SCROLL",
    GESTURE_ZOOM: "ZOOM",
    GESTURE_FIST: "FIST",
    GESTURE_POINT: "POINT",
}


def gesture_to_intent(gesture: str | GestureEvent) -> str | None:
    """Map a GestureEvent or raw gesture name to an intent name."""
    g_name = gesture.gesture if isinstance(gesture, GestureEvent) else str(gesture)
    return GESTURE_TO_INTENT.get(g_name.upper())


def respond(state: Any, result: ActionResult, source: str = "voice") -> None:
    """Handle an ActionResult: speak in Nikki's current mood, publish action_done
    on the bus for actions with lasting effect, and open follow-up threads."""
    if not result:
        return

    bus = getattr(state, "bus", None)

    if result.is_action and bus is not None:
        bus.publish("action_done", intent=result.intent, detail=result.detail, ok=result.ok)

    if result.speech:
        mood = result.emotion or getattr(state, "mood", None)
        orchestrator = getattr(state, "orchestrator", None)
        say = orchestrator.say if orchestrator is not None else tts.say
        try:
            if result.record_as is None:
                say(result.speech, mood=mood)
            else:
                say(result.speech, mood=mood, record_as=result.record_as)
        except Exception as exc:
            debug_log.log("intent", action="respond_failed", error=str(exc))

    if result.follow_up and getattr(state, "threads", None):
        kind, question, ctx = result.follow_up
        state.threads.open(kind, question, context=ctx)


def _note_action(state: Any, intent: Intent, text: str, res: ActionResult | None, source: str) -> None:
    try:
        from nikki.ai import references

        references.note_action(state, intent.name, text, res, source=source, risk=intent.risk.value)
    except Exception as exc:
        debug_log.log("intent", action="reference_note_failed", intent=intent.name, error=str(exc))

class IntentRegistry:
    def __init__(self) -> None:
        self._intents: dict[str, Intent] = {}
        self._sorted_intents: list[Intent] | None = None
        self._compiled_matchers: dict[str, tuple[re.Pattern | None, Any]] = {}

    def register(self, intent: Intent) -> None:
        self._intents[intent.name] = intent
        self._sorted_intents = None
        self._compiled_matchers.pop(intent.name, None)

    def get(self, name: str) -> Intent | None:
        return self._intents.get(name)

    def _get_sorted_intents(self) -> list[Intent]:
        if self._sorted_intents is None:
            self._sorted_intents = sorted(self._intents.values(), key=lambda i: i.priority, reverse=True)
        return self._sorted_intents

    def match(self, text: str) -> tuple[Intent, dict[str, Any]] | None:
        """Find the highest-priority matching intent for spoken/input text."""
        cleaned = text.strip().lower()
        if not cleaned:
            return None

        for candidate in self._get_sorted_intents():
            matcher = candidate.matcher
            if matcher is None:
                continue

            if callable(matcher):
                res = matcher(cleaned)
                if res is True:
                    return candidate, {}
                elif isinstance(res, dict):
                    return candidate, res

            elif isinstance(matcher, re.Pattern):
                m = matcher.search(cleaned)
                if m:
                    return candidate, m.groupdict()

            elif isinstance(matcher, (list, tuple, set)):
                entry = self._compiled_matchers.get(candidate.name)
                if entry is None or entry[1] is not matcher:
                    sorted_phrases = sorted(matcher, key=len, reverse=True)
                    pat = re.compile(
                        r"\b(" + "|".join(re.escape(p.lower()) for p in sorted_phrases) + r")\b"
                    ) if sorted_phrases else None
                    entry = (pat, matcher)
                    self._compiled_matchers[candidate.name] = entry

                pat = entry[0]
                if pat is not None:
                    m = pat.search(cleaned)
                    if m:
                        matched_str = m.group(1)
                        orig_phrase = next((p for p in matcher if p.lower() == matched_str), matched_str)
                        return candidate, {"matched_phrase": orig_phrase}

        return None

    @staticmethod
    def _prompt_desc(desc: str) -> str:
        if desc and desc[0].isupper() and (len(desc) < 2 or not desc[1].isupper()):
            return desc[0].lower() + desc[1:]
        return desc

    @staticmethod
    def confirm_question(intent: Intent, text: str, match_info: dict[str, Any]) -> str | None:
        desc = IntentRegistry._prompt_desc(intent.description or intent.name.replace("_", " ").lower())
        default = f"Do you want me to {desc}?"
        if intent.confirm_prompt is None:
            return default
        try:
            question = intent.confirm_prompt(text, match_info)
            return (question or default) if intent.risk == Risk.HIGH else question
        except Exception as exc:
            debug_log.log("intent", action="confirm_prompt_failed", intent=intent.name, error=str(exc))
            return default

    def dispatch(
        self,
        state: Any,
        text: str,
        browser: Any = None,
        source: str = "voice",
        confirmed: bool = False,
        *,
        request_id: str | None = None,
        require_confirmation: bool = False,
    ) -> ActionResult | None:
        """Match and execute, reserving sensitive approvals for their own thread."""
        matched = self.match(text)
        if not matched:
            return None

        intent, match_info = matched
        request = {}
        if request_id is not None and intent.name in {"REMIND_ONESHOT", "REMIND_APP", "REMIND_RECURRING", "TIMER_SET"}:
            request["request_id"] = request_id

        refusal = permission_refusal(intent, text, source, confirmed=confirmed)
        if refusal is not None:
            respond(state, refusal, source=source)
            return refusal

        q = None
        if intent.risk == Risk.HIGH or intent.explicit_confirmation or (
            intent.risk == Risk.MEDIUM and (source != "voice" or intent.confirm_voice or require_confirmation)
            and not confirmed
        ):
            q = self.confirm_question(intent, text, match_info)
            if require_confirmation and not q:
                q = f"Do you want me to {IntentRegistry._prompt_desc(intent.description or intent.name.lower())}?"
        orchestrator = getattr(state, "orchestrator", None)
        trace = getattr(orchestrator, "trace", None)
        if q is not None:
            thread_ctx = {
                "pending_intent": intent.name,
                "text": text,
                "source": source,
                "match_info": match_info,
                **request,
            }
            res = ActionResult(
                intent="CONFIRM_REQUIRED",
                ok=False,
                speech=q,
                emotion="curious",
                follow_up=("confirm", q, thread_ctx),
            )
            audit_intent(intent, text, source, "asked to confirm")
            reason = f"I asked for confirmation because you requested {speech_arbiter.quote_snippet(text)}."
            scope = trace.reason_scope(reason, source="confirm") if trace is not None else contextlib.nullcontext()
            with scope:
                respond(state, res, source=source)
            return res

        if intent.handler:
            if intent.name == "WHY_SAID_THAT":
                reason = "I said that because you asked why I spoke earlier."
            else:
                desc = (intent.description or intent.name.replace("_", " ")).strip().rstrip(".").lower()
                reason = f"I said that because you asked {speech_arbiter.quote_snippet(text)} and I handled {desc}."
            scope = trace.reason_scope(reason, source=intent.name) if trace is not None else contextlib.nullcontext()
            with scope:
                try:
                    res = intent.handler(state, text, browser=browser, match_info=match_info, source=source, **request)
                    audit_intent(intent, audited_text(res, text), source, outcome_of(res), confirmed=confirmed)
                    _note_action(state, intent, text, res, source)
                    if res:
                        respond(state, res, source=source)
                    return res
                except Exception as exc:
                    debug_log.log("intent", action="handler_failed", intent=intent.name, error=str(exc))
                    audit_intent(intent, text, source, "error", detail=str(exc), confirmed=confirmed)
                    failed = ActionResult(intent=intent.name, ok=False, speech="Sorry, that one didn't work.")
                    respond(state, failed, source=source)
                    return failed

        return None


def audited_text(res: Any, text: str) -> str:
    data = getattr(res, "data", None)
    replacement = data.get("audit_text") if isinstance(data, dict) else None
    return replacement if isinstance(replacement, str) and replacement else text


def outcome_of(res: Any) -> str:
    if res is None:
        return "no result"
    if getattr(res, "intent", "") == "CONFIRM_REQUIRED":
        return "asked to confirm"
    ok = getattr(res, "ok", None)
    if ok is None:
        return "done"
    return "ok" if ok else "failed"


def permission_refusal(intent: Intent, text: str, source: str, confirmed: bool = False) -> ActionResult | None:
    try:
        from nikki.agent import gateway

        denial = gateway.intent_denial(intent)
    except Exception as exc:
        debug_log.log("intent", action="permission_check_failed", intent=intent.name, error=str(exc))
        code, permission, reason = "permission_check_failed", "", "I couldn't check my permissions, so I didn't do that."
    else:
        if denial is None:
            return None
        code, permission, reason = denial.code, denial.permission, denial.reason
    audit_intent(intent, text, source, "refused", detail=code, confirmed=confirmed)
    return ActionResult(intent=intent.name, ok=False, speech=reason, data={"error": code, "permission": permission})


def audit_intent(
    intent: Intent, text: str, source: str, outcome: str, detail: str | None = None, confirmed: bool = False
) -> None:
    from nikki.core import audit

    audit.record(
        "intent",
        intent.name,
        actor="user" if source == "voice" or source == "text" else source,
        risk=intent.risk.value if isinstance(intent.risk, Risk) else str(intent.risk),
        args={"text": text[:200], "source": source, "confirmed": confirmed},
        outcome=outcome,
        detail=detail,
    )


REGISTRY = IntentRegistry()
