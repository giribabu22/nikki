"""Character Brain (Phase 4 of the Character 2.0 plan): the central,
understandable decision pipeline for autonomous reactions.

Individual systems (needs, mood, affection, context) provide *signals*; this
module is where "should Nikki react, to what, how strongly, and should she
speak" actually gets decided, instead of that logic being scattered as ad
hoc `if` chains across ui_reactions.py's individual handlers. Critically,
the Brain never touches sprites/animation/TTS directly -- it returns a
BehaviorDecision (intent), and the caller (still ui_reactions.py) executes
it through the existing, already-tested systems (reactions.py's line pools,
_set_action, _say_ambient). "Brain decides, existing systems execute."

This phase intentionally does not migrate every reaction (proximity, music,
drag, ...) onto this pipeline -- reactions.py's declarative table already
gates those well and rewriting a dozen tested paths at once is exactly the
kind of regression risk Phase 0 exists to catch. Section 28 of the plan asks
for the smallest possible vertical slice instead: one real decision
(app-focus commentary) fully wired end to end, provably passing through one
pipeline, so later phases can widen it with confidence. decide_app_focus is
that slice; more `decide_*` functions land in later phases as the
equivalent ad hoc logic they replace is identified.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from nikki.ai import context as context_module
from nikki.ai import goals
from nikki.ai.agenda import IMPORTANT, URGENT, compose
from nikki.core import speech_arbiter, state_machine
from nikki.core.config import AMBIENT_SPEECH_GAP_S

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BehaviorDecision:
    """The Brain's output: intent, not execution. `reason` exists so every
    decision is explainable (Phase 0's whole point) without re-deriving it
    from logs after the fact."""

    action: str
    intensity: str = "subtle"  # "subtle" | "engaged"
    speech_required: bool = False
    animation_hint: str | None = None
    target: str | None = None
    duration: float | None = None
    priority: str = state_machine.AMBIENT
    reason: str = ""
    # Dynamic LLM communication additions:
    speech_text: str | None = None
    emotion: str | None = None
    body_action: str | None = None


@dataclass(frozen=True)
class BrainSignals:
    """Everything one decision needs, assembled by the caller from live
    state. Plain data -- keeps the pipeline pure and Qt-free, so it's
    testable without a running app."""

    status: str
    dragging: bool
    focus_mode: str
    app: str | None
    affection_level: str
    curiosity: float  # needs.snapshot()["curiosity"], 0-100
    last_reaction_at: float
    cooldown_s: float
    now: float
    roll: float = 0.5
    # Character 2.0 Phase 3: NikkiState.daily_life.current_goal, or None
    # before Phase 3 wiring existed / no goal system attached -- optional
    # and defaulted so every pre-Phase-3 caller/test keeps working.
    current_goal: str | None = None
    # She already saw this app recently (you're bouncing between windows),
    # so focusing it again isn't news worth a remark.
    app_seen_recently: bool = False
    # User availability & focus signals for SpeechArbiter
    in_meeting: bool = False
    muted: bool = False
    input_quiet_s: float | None = None
    away: bool = False
    idle: bool = False
    since_unprompted_s: float = 1e9


def _tier_ok(signals: BrainSignals) -> bool:
    current = state_machine.effective_tier(signals.status, dragging=signals.dragging)
    return state_machine.may_enter(current, state_machine.AMBIENT)


def _cooldown_ok(signals: BrainSignals) -> bool:
    return signals.now - signals.last_reaction_at >= signals.cooldown_s


def check_user_availability(
    signals: BrainSignals | AgentSignals,
    request: speech_arbiter.SpeechRequest | None = None,
    arbiter: speech_arbiter.SpeechArbiter | None = None,
) -> tuple[bool, str]:
    """Check user availability and focus using SpeechArbiter.
    Returns (available, reason). If available is False, Nikki must remain quiet."""
    if isinstance(signals, BrainSignals):
        speech_sigs = speech_arbiter.SpeechSignals(
            now=signals.now,
            tier_ok=_tier_ok(signals),
            away=signals.away,
            idle=signals.idle,
            in_meeting=signals.in_meeting,
            focus_mode=signals.focus_mode,
            since_unprompted_s=signals.since_unprompted_s,
            goal=signals.current_goal,
            muted=signals.muted,
            input_quiet_s=signals.input_quiet_s,
            ambient_gap_s=AMBIENT_SPEECH_GAP_S,
            min_beat_gap_s=_MIN_BEAT_GAP_S,
            typing_pause_s=TYPING_PAUSE_S,
        )
    elif isinstance(signals, AgentSignals):
        speech_sigs = to_speech_signals(signals)
    else:
        return True, "ok"

    # Fast-path checks for meetings, quiet focus modes (fullscreen/gaming/video), and rapid typing
    if speech_sigs.in_meeting:
        return False, "in_meeting"
    if speech_sigs.focus_mode in _QUIET_FOCUS_MODES:
        return False, f"focus_mode_{speech_sigs.focus_mode}"
    if speech_sigs.muted:
        return False, "muted"
    if speech_sigs.input_quiet_s is not None and speech_sigs.input_quiet_s < speech_sigs.typing_pause_s:
        return False, "mid_typing"

    req = request or speech_arbiter.SpeechRequest(
        kind="ambient",
        text="(proactive check)",
        source="proactive_brain",
        urgency=0.3,
    )
    if arbiter is not None:
        verdict = arbiter.check(req, speech_sigs)
        return verdict.allow, verdict.code

    held = speech_arbiter.hold_reason(req, speech_sigs)
    if held is not None:
        return False, held[0]
    return True, "ok"


def decide_proactive_opportunity(
    event_type: str,
    signals: BrainSignals | AgentSignals,
    state: Any = None,
    context: dict | None = None,
    arbiter: speech_arbiter.SpeechArbiter | None = None,
) -> BehaviorDecision | None:
    """Evaluate whether Nikki should proactively speak or react using dynamic LLM intelligence.
    
    1. Checks state priority and tier.
    2. Respects user availability and focus (meetings, fullscreen gaming, rapid typing, focus mode)
       using SpeechArbiter.
    3. Delegates the proactive opportunity to intelligence.evaluate_proactive_opportunity(state, event_type, context).
    4. The LLM decides whether to speak or remain silent (returns None if silence).
    5. Returns a rich BehaviorDecision with dynamic speech, emotion, and body animation.
    """
    # 1. State priority & tier
    if isinstance(signals, BrainSignals):
        if not _tier_ok(signals):
            return None
    elif isinstance(signals, AgentSignals):
        if not signals.tier_ok:
            return None

    # 2. Check user availability and focus using SpeechArbiter
    available, code = check_user_availability(signals, arbiter=arbiter)
    if not available:
        return None

    # 3. Call dynamic LLM intelligence
    ctx = dict(context or {})
    if isinstance(signals, BrainSignals):
        ctx.update({
            "app": signals.app,
            "focus_mode": signals.focus_mode,
            "curiosity": signals.curiosity,
            "affection_level": signals.affection_level,
            "current_goal": signals.current_goal,
        })
    elif isinstance(signals, AgentSignals):
        ctx.update({
            "focus_mode": signals.focus_mode,
            "goal": signals.goal,
            "chatter_ok": signals.chatter_ok,
        })

    try:
        from nikki.ai import intelligence
        if hasattr(intelligence, "evaluate_proactive_opportunity"):
            opp = intelligence.evaluate_proactive_opportunity(state, event_type, ctx)
            if opp is None:
                return None

            should_speak = opp.get("should_speak", True) if isinstance(opp, dict) else getattr(opp, "should_speak", True)
            if not should_speak:
                return None

            speech = opp.get("speech", "") if isinstance(opp, dict) else getattr(opp, "speech", "")
            if not speech or not str(speech).strip():
                return None

            emotion = opp.get("emotion") if isinstance(opp, dict) else getattr(opp, "emotion", None)
            body_action = opp.get("body_action") if isinstance(opp, dict) else getattr(opp, "body_action", None)

            return BehaviorDecision(
                action=f"proactive_{event_type}",
                intensity="engaged",
                speech_required=True,
                speech_text=str(speech).strip(),
                emotion=emotion,
                body_action=body_action,
                animation_hint=body_action,
                target=ctx.get("app") or event_type,
                priority=state_machine.AMBIENT,
                reason=f"LLM decided proactive speech for {event_type}: emotion={emotion} body={body_action}",
            )
    except Exception as exc:
        logger.debug("Dynamic proactive evaluation failed: %s", exc)

    return None


def decide_app_focus(
    signals: BrainSignals,
    state: Any = None,
    context: dict | None = None,
    arbiter: speech_arbiter.SpeechArbiter | None = None,
) -> BehaviorDecision | None:
    """The central app-focus commentary decision pipeline.
    
    1. Collect signals   -- BrainSignals, assembled by the caller
    2. Check state priority (_tier_ok)
    3. Check user availability and focus using SpeechArbiter (meetings, fullscreen gaming, rapid typing)
    4. Check cooldowns & novelty (signals.app_seen_recently)
    5. Evaluate emotional state (curiosity)
    6. Evaluate current goal (REST/NAP skip)
    7. Evaluate proactive opportunity dynamically via LLM reasoning
       (intelligence.evaluate_proactive_opportunity)
    8. Fall back gracefully to declarative reaction_for if LLM is offline/uninitialized.
    """
    if not signals.app:
        return None
    # 2/3. state priority + user availability via SpeechArbiter:
    if not _tier_ok(signals):
        return None
    available, code = check_user_availability(signals, arbiter=arbiter)
    if not available:
        return None
    # 4. cooldown, and novelty: switching back to an app you were just in
    # is not worth a comment, however long ago the last comment was.
    if not _cooldown_ok(signals):
        return None
    if signals.app_seen_recently:
        return None
    # 5. emotional state: higher curiosity raises both the chance of
    # reacting at all and how "engaged" the reaction reads.
    curiosity_factor = max(0.0, min(1.0, signals.curiosity / 100.0))
    if signals.roll > 0.3 + 0.7 * curiosity_factor:
        return None
    intensity = "engaged" if curiosity_factor >= 0.6 else "subtle"
    # 6. current goal: a pet pursuing REST/NAP skips unprompted commentary.
    if signals.current_goal in ("REST", "NAP"):
        return None

    # 7. Try dynamic proactive LLM opportunity evaluation first
    proactive = decide_proactive_opportunity(
        "app_focused",
        signals,
        state=state,
        context=context or {"app": signals.app},
        arbiter=arbiter,
    )
    if proactive is not None:
        return BehaviorDecision(
            action="comment_on_app",
            intensity=intensity,
            speech_required=True,
            target=signals.app,
            priority=state_machine.AMBIENT,
            reason=f"proactive LLM: {proactive.reason}",
            speech_text=proactive.speech_text,
            emotion=proactive.emotion,
            body_action=proactive.body_action,
            animation_hint=proactive.animation_hint,
        )

    # 8. Relationship/content check: fallback to context_module.reaction_for
    fallback_line = context_module.reaction_for(signals.app, state=state)
    if fallback_line is None:
        return None

    reason = (
        f"curiosity={signals.curiosity:.0f} focus_mode={signals.focus_mode!r} "
        f"app={signals.app!r} relationship={signals.affection_level!r} intensity={intensity} "
        f"goal={signals.current_goal!r}"
    )
    return BehaviorDecision(
        action="comment_on_app",
        intensity=intensity,
        speech_required=True,
        target=signals.app,
        priority=state_machine.AMBIENT,
        reason=reason,
        speech_text=fallback_line,
    )


def decide_proximity(
    signals: BrainSignals,
    state: Any = None,
    context: dict | None = None,
    arbiter: speech_arbiter.SpeechArbiter | None = None,
) -> BehaviorDecision | None:
    """Proactive opportunity when user cursor or presence comes close."""
    return decide_proactive_opportunity(
        "proximity",
        signals,
        state=state,
        context=context or {"status": signals.status},
        arbiter=arbiter,
    )


def decide_ambient_beat(
    signals: AgentSignals,
    state: Any = None,
    context: dict | None = None,
    arbiter: speech_arbiter.SpeechArbiter | None = None,
) -> BehaviorDecision | None:
    """Proactive opportunity during ambient idle beats."""
    return decide_proactive_opportunity(
        "ambient_beat",
        signals,
        state=state,
        context=context or {"focus_mode": signals.focus_mode},
        arbiter=arbiter,
    )


# -- M2 (docs/NIKKI_MASTER_PLAN.md): one decision for everything unprompted --


@dataclass(frozen=True)
class AgentSignals:
    """What decide_next needs about right now, assembled by the caller
    (ui_agenda.py) -- plain data, Qt-free, like BrainSignals."""

    now: float  # epoch seconds, the clock proposals use
    tier_ok: bool  # an AMBIENT-tier line may start (not mid-conversation/drag/flourish)
    away: bool  # locked screen, or the opt-in camera sees nobody
    idle: bool  # OS input idle -- maybe reading at the desk, maybe not there
    in_meeting: bool
    focus_mode: str  # DesktopContext.focus_mode
    since_unprompted_s: float  # since Nikki last spoke up on her own
    speech_factor: float = 1.0  # user_controls.quip_interval_factor(): >1 quieter, <1 chattier
    goal: str | None = None
    last_return_at: float = 0.0  # Availability.last_return_at
    chatter_ok: bool = True  # social_awareness.allows_chatter -- False while you work
    muted: bool = False  # "mute" / focus mode / a menu sleep pose
    question_pending: bool = False  # Nikki asked something moments ago that's still unanswered
    input_quiet_s: float | None = None  # since your last keystroke/mouse input; None = unknown


@dataclass(frozen=True)
class Delivery:
    proposals: tuple
    text: str
    mood: str | None
    thread: tuple[str, dict] | None
    gesture: str | None
    reason: str


# Two unprompted lines never start closer together than this, whatever
# their urgency -- one thing at a time, with a breath in between.
_MIN_BEAT_GAP_S = speech_arbiter.MIN_BEAT_GAP_S
# Fullscreen games/video: as quiet as a meeting.
_QUIET_FOCUS_MODES = ("fullscreen", "video")
# Mid-typing or mid-click: she waits for a lull this long before speaking up
# on her own, the way a person waits for you to finish your sentence.
TYPING_PAUSE_S = speech_arbiter.TYPING_PAUSE_S


def to_speech_signals(signals: AgentSignals) -> speech_arbiter.SpeechSignals:
    return speech_arbiter.SpeechSignals(
        now=signals.now,
        tier_ok=signals.tier_ok,
        away=signals.away,
        idle=signals.idle,
        in_meeting=signals.in_meeting,
        focus_mode=signals.focus_mode,
        since_unprompted_s=signals.since_unprompted_s,
        speech_factor=signals.speech_factor,
        goal=signals.goal,
        last_return_at=signals.last_return_at,
        chatter_ok=signals.chatter_ok,
        muted=signals.muted,
        question_pending=signals.question_pending,
        input_quiet_s=signals.input_quiet_s,
        ambient_gap_s=AMBIENT_SPEECH_GAP_S,
        min_beat_gap_s=_MIN_BEAT_GAP_S,
        typing_pause_s=TYPING_PAUSE_S,
    )


def proposal_request(proposal, text: str = "", cause: str = "") -> speech_arbiter.SpeechRequest:
    return speech_arbiter.SpeechRequest(
        kind="agenda",
        text=text or getattr(proposal, "text", ""),
        source=getattr(proposal, "source", "agenda"),
        cause=cause,
        urgency=getattr(proposal, "urgency", 0.0),
        requires_presence=getattr(proposal, "requires_presence", True),
        not_before=getattr(proposal, "not_before", 0.0),
        created_at=getattr(proposal, "created_at", 0.0),
        after_away=getattr(proposal, "after_away", False),
        has_thread=getattr(proposal, "thread", None) is not None,
    )


def hold_reason(proposal, signals: AgentSignals) -> str | None:
    """Why `proposal` can't be said right now, or None if it can. Delegates
    to the unified speak-or-not arbiter (speech_arbiter.hold_reason)."""
    held = speech_arbiter.hold_reason(proposal_request(proposal), to_speech_signals(signals))
    return held[0] if held is not None else None


def decide_next(signals: AgentSignals, proposals) -> tuple[Delivery | None, dict[int, str]]:
    """At most one thing to say right now, plus why each other proposal is
    waiting ({pid: reason}). The pick is the most urgent ready proposal
    (oldest first on a tie); every ready proposal sharing its merge_key
    rides along in the same utterance. Never touches TTS -- the caller
    speaks the Delivery ("brain decides, existing systems execute")."""
    if not signals.tier_ok:
        return None, {p.pid: "busy" for p in proposals}
    held = {}
    ready = []
    for proposal in proposals:
        reason = hold_reason(proposal, signals)
        if reason is None:
            ready.append(proposal)
        else:
            held[proposal.pid] = reason
    if not ready:
        return None, held
    top = max(ready, key=lambda p: (p.urgency, -p.created_at))
    group = [p for p in ready if p.merge_key == top.merge_key] if top.merge_key else [top]
    group.sort(key=lambda p: p.created_at)
    for proposal in ready:
        if proposal not in group:
            held[proposal.pid] = "next_beat"
    last = group[-1]
    return (
        Delivery(
            proposals=tuple(group),
            text=compose(group, signals.now, signals.last_return_at),
            mood=top.mood,
            thread=last.thread,
            gesture=top.gesture,
            reason=f"{top.source} urgency={top.urgency} merged={len(group)}",
        ),
        held,
    )


# -- Emotion -> behaviour: what her body does about what she just felt -------
#
# The emotion engine (nikki/ai/emotion_engine.py) decides *what she feels*;
# this decides *what she does about it*. The reaction table (avatar/
# reactions.py) still owns the spoken line for bus events; these gestures
# are wordless and never change Bubble.status, so one landing mid-reply
# can't end the conversation tier early. Keyed by the reaction's cause,
# optionally narrowed by the mood it produced -- teasing that read as banter
# (playful) gets a wink, teasing that annoyed her (grumpy) gets a huff.


@dataclass(frozen=True)
class GestureRule:
    variants: tuple[str, ...]  # the gestures to choose from, least recently used first
    tier: str  # the state_machine tier the gesture needs
    familiar: tuple[str, ...] = ()  # extra variants once you're friends (familiar greetings)
    flourish: bool = True  # decorative: skipped rather than repeated back to back


_CONVERSATION = state_machine.CONVERSATION
_ATTENTION = state_machine.ATTENTION
_AMBIENT = state_machine.AMBIENT

EMOTIONAL_BEHAVIOURS: dict[tuple[str, str | None], GestureRule] = {
    ("user_greeted", None): GestureRule(("wave",), _CONVERSATION, familiar=("hop",)),
    ("user_praised", None): GestureRule(("celebrate", "hop"), _CONVERSATION),
    ("praise", None): GestureRule(("celebrate", "hop"), _CONVERSATION),
    ("user_thanked", None): GestureRule(("thank_you",), _CONVERSATION),
    ("user_teased", "playful"): GestureRule(("tease",), _CONVERSATION),
    ("user_teased", "grumpy"): GestureRule(("huff",), _CONVERSATION),
    ("teased", "playful"): GestureRule(("tease",), _ATTENTION),
    ("teased", "grumpy"): GestureRule(("huff",), _ATTENTION),
    ("user_asked_help", None): GestureRule(("attend",), _CONVERSATION, flourish=False),
    ("user_interrupted", None): GestureRule(("attend",), _CONVERSATION, flourish=False),
    ("user_accomplished", None): GestureRule(("celebrate",), _CONVERSATION),
    ("build_success", None): GestureRule(("celebrate",), _AMBIENT),
    ("user_said_goodnight", "sleepy"): GestureRule(("yawn_sleep",), _CONVERSATION, flourish=False),
    ("user_said_goodnight", "content"): GestureRule(("wave",), _CONVERSATION),
    ("cursor_play", None): GestureRule(("chase",), _ATTENTION, flourish=False),
    # You smiled at the camera: she looks at you and brightens back.
    ("user_smiled", None): GestureRule(("look_at_user",), _ATTENTION, familiar=("hop",)),
    ("ignored", None): GestureRule(("look_at_user",), _AMBIENT, flourish=False),
}

# A decorative gesture isn't repeated within this long -- the second
# compliment in a row gets a different flourish, or none.
GESTURE_REPEAT_S = 45.0
_FAMILIAR_LEVELS = ("friend", "close friend", "best friend")


@dataclass(frozen=True)
class EmotionSignals:
    """What decide_emotional_response needs, assembled by the caller from
    the engine's new state and the live Bubble."""

    cause: str | None  # the event behind the reaction (EmotionalState.cause)
    mood: str | None
    intensity: float
    current_tier: str  # state_machine.effective_tier right now
    affection_level: str
    now: float
    last_gesture_at: dict[str, float]  # gesture -> monotonic time last played
    settling: bool = False


def _rule_for(cause: str | None, mood: str | None) -> GestureRule | None:
    if cause is None:
        return None
    return EMOTIONAL_BEHAVIOURS.get((cause, mood)) or EMOTIONAL_BEHAVIOURS.get((cause, None))


def decide_emotional_response(signals: EmotionSignals) -> BehaviorDecision | None:
    """The gesture for a reaction that just landed, or None. Settling and
    decaying back to baseline never gesture -- only a fresh cause does."""
    if signals.settling:
        return None
    rule = _rule_for(signals.cause, signals.mood)
    if rule is None:
        return None
    if not state_machine.may_enter(signals.current_tier, rule.tier):
        return None
    variants = rule.variants
    if rule.familiar and signals.affection_level in _FAMILIAR_LEVELS:
        variants = variants + rule.familiar
    never = float("-inf")
    ordered = sorted(variants, key=lambda g: signals.last_gesture_at.get(g, never))
    gesture = ordered[0]
    since = signals.now - signals.last_gesture_at.get(gesture, never)
    if rule.flourish and since < GESTURE_REPEAT_S:
        return None
    return BehaviorDecision(
        action="emotional_gesture",
        intensity="engaged" if signals.intensity >= 0.6 else "subtle",
        animation_hint=gesture,
        target=signals.cause,
        priority=rule.tier,
        reason=f"cause={signals.cause} mood={signals.mood} intensity={signals.intensity:.2f} gesture={gesture}",
    )


# Checking whether you're still around, while you're idle: she wakes from
# her doze, looks for you, and settles back. Unanswered checks back off
# (15 min, 30, 60) and stop after three until you come back -- curious,
# never nagging.
CHECK_ON_USER_BASE_S = 900.0
CHECK_ON_USER_MAX_UNANSWERED = 3


@dataclass(frozen=True)
class CheckSignals:
    now: float
    idle: bool  # OS input idle: maybe reading, maybe gone
    away: bool  # locked screen / camera sees nobody -- certainly gone
    tier_ok: bool  # nothing above IDLE in progress
    idle_since: float  # monotonic time the idle stretch began
    last_check_at: float
    unanswered: int  # checks since the user was last active


def decide_check_on_user(signals: CheckSignals) -> BehaviorDecision | None:
    if not signals.idle or signals.away or not signals.tier_ok:
        return None
    if signals.unanswered >= CHECK_ON_USER_MAX_UNANSWERED:
        return None
    wait = CHECK_ON_USER_BASE_S * (2 ** signals.unanswered)
    since = signals.now - max(signals.last_check_at, signals.idle_since)
    if since < wait:
        return None
    return BehaviorDecision(
        action="check_on_user",
        animation_hint="look_at_user",
        priority=state_machine.AMBIENT,
        reason=f"idle {since / 60:.0f} min, check {signals.unanswered + 1} of {CHECK_ON_USER_MAX_UNANSWERED}",
    )
