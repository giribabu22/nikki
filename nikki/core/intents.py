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
  - When a MEDIUM or HIGH risk intent is triggered from a non-voice source
    (gestures, AI planner), Nikki asks first via a "confirm" thread (yes/no).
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

from nikki.ai import threads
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
    emotion: str = ""  # mood override for speech delivery
    data: dict[str, Any] = field(default_factory=dict)
    detail: str = ""  # detail string for action_done bus events (e.g. app name, reminder text)
    is_action: bool = False  # if True, announces action_done on the bus
    follow_up: tuple[str, str, dict] | None = None  # (kind, question, context) to open a thread
    record_as: str | None = None  # recorded in history/journal instead of speech when speech is private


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


# ── Multimodal Gesture -> Intent Mapping ─────────────────────────────────────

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


# ── Response Delivery (M1 moved to M4) ───────────────────────────────────────

def respond(state: Any, result: ActionResult, source: str = "voice") -> None:
    """Handle an ActionResult: speak in Nikki's current mood, publish action_done
    on the bus for actions with lasting effect, and open follow-up threads."""
    if not result:
        return

    bus = getattr(state, "bus", None)

    # 1. Action announcement: only for actions with lasting effect (is_action=True or detail present)
    if result.is_action and bus is not None:
        bus.publish("action_done", intent=result.intent, detail=result.detail, ok=result.ok)

    # 2. Spoken response in her current mood
    if result.speech:
        # Delivery mood: the result's own emotion wins, else her current
        # mood (NikkiState.mood -- there is no "current_mood" attribute).
        mood = result.emotion or getattr(state, "mood", None)
        # Through the Orchestrator's speech gateway when state carries one
        # (BrowserWorker wires this); plain tts.say otherwise, exactly as
        # before -- this is a pacing-only mood (tts.say, never perform: see
        # Orchestrator.say's docstring), so no body action is implied here.
        orchestrator = getattr(state, "orchestrator", None)
        say = orchestrator.say if orchestrator is not None else tts.say
        try:
            if result.record_as is None:
                say(result.speech, mood=mood)
            else:
                say(result.speech, mood=mood, record_as=result.record_as)
        except Exception as exc:
            debug_log.log("intent", action="respond_failed", error=str(exc))

    # 3. Follow-up thread
    if result.follow_up and getattr(state, "threads", None):
        kind, question, ctx = result.follow_up
        state.threads.open(kind, question, context=ctx)


# ── Intent Registry ──────────────────────────────────────────────────────────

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

    def list_intents(self) -> list[Intent]:
        return list(self._intents.values())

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

            # Callable matcher
            if callable(matcher):
                res = matcher(cleaned)
                if res is True:
                    return candidate, {}
                elif isinstance(res, dict):
                    return candidate, res

            # Regex pattern matcher
            elif isinstance(matcher, re.Pattern):
                m = matcher.search(cleaned)
                if m:
                    return candidate, m.groupdict()

            # Sequence of keyword phrases matcher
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
    def confirm_question(intent: Intent, text: str, match_info: dict[str, Any]) -> str | None:
        desc = intent.description or intent.name.replace("_", " ").lower()
        default = f"Do you want me to {desc}?"
        if intent.confirm_prompt is None:
            return default
        try:
            return intent.confirm_prompt(text, match_info)
        except Exception as exc:
            debug_log.log("intent", action="confirm_prompt_failed", intent=intent.name, error=str(exc))
            return default  # never skip the question because wording it failed

    def dispatch(
        self,
        state: Any,
        text: str,
        browser: Any = None,
        source: str = "voice",
        confirmed: bool = False,
    ) -> ActionResult | None:
        """Match and execute an intent from text.

        If a MEDIUM or HIGH risk intent comes from a non-voice source
        (e.g. gesture or AI planner) and has not been pre-confirmed,
        it requests confirmation via a thread instead of executing directly.
        """
        matched = self.match(text)
        if not matched:
            return None

        intent, match_info = matched

        # Safety gate: non-voice execution of MEDIUM/HIGH risk requires
        # confirmation, and so does voice for confirm_voice intents.
        q = None
        if intent.risk in (Risk.MEDIUM, Risk.HIGH) and (source != "voice" or intent.confirm_voice) and not confirmed:
            q = self.confirm_question(intent, text, match_info)
        orchestrator = getattr(state, "orchestrator", None)
        trace = getattr(orchestrator, "trace", None)
        if q is not None:
            thread_ctx = {
                "pending_intent": intent.name,
                "text": text,
                "source": source,
                "match_info": match_info,
            }
            res = ActionResult(
                intent="CONFIRM_REQUIRED",
                ok=False,
                speech=q,
                emotion="curious",
                follow_up=("confirm", q, thread_ctx),
            )
            reason = f"I asked for confirmation because you requested {speech_arbiter.quote_snippet(text)}."
            scope = trace.reason_scope(reason, source="confirm") if trace is not None else contextlib.nullcontext()
            with scope:
                respond(state, res, source=source)
            return res

        # Execute handler
        if intent.handler:
            if intent.name == "WHY_SAID_THAT":
                reason = "I said that because you asked why I spoke earlier."
            else:
                desc = (intent.description or intent.name.replace("_", " ")).strip().rstrip(".").lower()
                reason = f"I said that because you asked {speech_arbiter.quote_snippet(text)} and I handled {desc}."
            scope = trace.reason_scope(reason, source=intent.name) if trace is not None else contextlib.nullcontext()
            with scope:
                try:
                    res = intent.handler(state, text, browser=browser, match_info=match_info, source=source)
                    if res:
                        respond(state, res, source=source)
                    return res
                except Exception as exc:
                    debug_log.log("intent", action="handler_failed", intent=intent.name, error=str(exc))
                    failed = ActionResult(intent=intent.name, ok=False, speech="Sorry, that one didn't work.")
                    respond(state, failed, source=source)  # never fail silently
                    return failed

        return None


# Global intent registry instance
REGISTRY = IntentRegistry()
