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

from dataclasses import dataclass

from nikki.ai import context as context_module
from nikki.ai import goals
from nikki.ai.agenda import IMPORTANT, URGENT, compose
from nikki.core import state_machine
from nikki.core.config import AMBIENT_SPEECH_GAP_S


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


def _tier_ok(signals: BrainSignals) -> bool:
    current = state_machine.effective_tier(signals.status, dragging=signals.dragging)
    return state_machine.may_enter(current, state_machine.AMBIENT)


def _cooldown_ok(signals: BrainSignals) -> bool:
    return signals.now - signals.last_reaction_at >= signals.cooldown_s


def decide_app_focus(signals: BrainSignals) -> BehaviorDecision | None:
    """The Phase 4 vertical slice (plan section 28): a newly-focused app ->
    an observe/comment decision. Each step below is named so a rejection is
    traceable to exactly one gate, not a tangle of combined conditions:

      1. Collect signals   -- BrainSignals, assembled by the caller
      2. Check state priority
      3. Check user availability
      4. Check cooldowns
      5. Evaluate emotional state
      6. Evaluate relationship
      7. Evaluate current goal   -- no goal system yet (Phase 3); always
         skipped, documented rather than silently absent
      8. Select behavior
      9. Decide whether speech is appropriate
      10. Execute   -- NOT here. The caller looks up the actual line (still
          context.reaction_for, the existing content system) and plays it
          through _say_ambient -- the Brain only decided that it should.
    """
    if not signals.app:
        return None
    # 2/3. state priority + user availability: a lower-tier reaction never
    # preempts an in-progress higher-or-equal one, and fullscreen (a game or
    # a fullscreen video) means "don't talk" outright.
    if not _tier_ok(signals):
        return None
    if signals.focus_mode == "fullscreen":
        return None
    # 4. cooldown
    if not _cooldown_ok(signals):
        return None
    # 5. emotional state: higher curiosity raises both the chance of
    # reacting at all and how "engaged" the reaction reads.
    curiosity_factor = max(0.0, min(1.0, signals.curiosity / 100.0))
    if signals.roll > 0.3 + 0.7 * curiosity_factor:
        return None
    intensity = "engaged" if curiosity_factor >= 0.6 else "subtle"
    # 6. relationship: content itself stays context.reaction_for's job (no
    # per-app text lives in the Brain); this just confirms there's
    # something to say before committing to the decision.
    if context_module.reaction_for(signals.app) is None:
        return None
    # 7. current goal (Phase 3): a pet currently pursuing REST/NAP is
    # deliberately winding down -- an app-focus comment would contradict
    # that, so it's skipped rather than talked over. Any other goal
    # (including None, for callers that don't wire daily_life in) doesn't
    # constrain this decision.
    if signals.current_goal in ("REST", "NAP"):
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
_MIN_BEAT_GAP_S = 20.0
# Fullscreen games/video: as quiet as a meeting.
_QUIET_FOCUS_MODES = ("fullscreen", "video")


def hold_reason(proposal, signals: AgentSignals) -> str | None:
    """Why `proposal` can't be said right now, or None if it can. One named
    gate per reason, so every held line is explainable (the HUD shows
    them)."""
    if proposal.not_before > signals.now:
        return "scheduled"
    if proposal.after_away and signals.last_return_at <= proposal.created_at:
        return "waiting_for_return"
    if proposal.requires_presence and signals.away:
        return "away"
    if proposal.requires_presence and signals.idle and proposal.urgency < URGENT:
        return "idle"
    if signals.in_meeting:
        return "meeting"
    if signals.muted and proposal.urgency < URGENT:
        return "muted"  # "focus mode ... I'll stay quiet" -- but your own reminders still come through
    if signals.focus_mode in _QUIET_FOCUS_MODES:
        return "fullscreen"
    if signals.goal == goals.SUPPORT_FOCUS and proposal.urgency < URGENT:
        return "user_focused"
    if signals.since_unprompted_s < _MIN_BEAT_GAP_S:
        return "spacing"
    if proposal.thread is not None and signals.question_pending:
        # Never a second question before the first is answered -- the next
        # tap answers the newest one, so the earlier would be misheard.
        return "question_pending"
    if proposal.urgency < IMPORTANT and not signals.chatter_ok:
        return "user_working"
    if proposal.urgency < IMPORTANT and signals.since_unprompted_s < AMBIENT_SPEECH_GAP_S * signals.speech_factor:
        return "chatter_gap"
    return None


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
