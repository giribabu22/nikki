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
from nikki.core import state_machine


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
