"""Autonomous goal registry (Phase 3 of the Character 2.0 plan): "make Nikki
feel alive even when the user isn't directly interacting."

Not a rigid schedule (the plan is explicit about that) -- a small set of
possible goals, each with an eligibility condition over the signals that
already exist (hour, mood, the needs vector, focus_mode/environment,
affection/relationship, and needs.py's own idle-tick counter as the "how
long since anything happened" signal), a priority used as a selection
weight when several are eligible at once, a duration range, and a cooldown
so the same goal can't immediately repeat.

Deliberately data + pure functions only, same shape as reactions.py's
declarative table and emotion_rules.py's EMOTION_RULES -- the actual
picking is pure (pick_goal), so it's unit-testable without Qt or a running
scheduler. nikki/daily_life.py owns the scheduler (when to re-evaluate,
cooldown bookkeeping); this module owns what the goals *are*.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable

# The plan's example goal roster (section 7), unchanged.
EXPLORE = "EXPLORE"
OBSERVE = "OBSERVE"
REST = "REST"
NAP = "NAP"
PLAY = "PLAY"
GET_ATTENTION = "GET_ATTENTION"
STAY_NEAR_USER = "STAY_NEAR_USER"
PEEK_AT_WINDOW = "PEEK_AT_WINDOW"
DANCE = "DANCE"
WANDER = "WANDER"
# M2 (docs/NIKKI_MASTER_PLAN.md): the first goal about the *user* rather
# than Nikki herself -- you've been heads-down in code for a while, so she
# settles down and the brain holds everything but urgent lines
# (character_brain.hold_reason's "user_focused").
SUPPORT_FOCUS = "SUPPORT_FOCUS"

# How long coding focus has to hold before SUPPORT_FOCUS applies.
_FOCUS_SETTLE_MINUTES = 25.0


@dataclass(frozen=True)
class GoalSignals:
    """Everything goal selection needs, assembled by the caller from live
    state -- plain data, same "pure pipeline, Qt-free" seam
    character_brain.BrainSignals uses."""

    hour: int
    mood: str
    energy: float  # needs.snapshot()["energy"], 0-100
    sleepiness: float
    curiosity: float
    playfulness: float
    focus_mode: str  # DesktopContext.focus_mode: fullscreen/music/video/coding/normal
    affection_level: str
    idle_ticks: int  # needs.idle_ticks -- consecutive idle 60s ticks since any interaction
    status: str
    dragging: bool
    # Minutes the current focus_mode has held (M2) -- defaulted so callers
    # predating SUPPORT_FOCUS keep working.
    focus_minutes: float = 0.0


@dataclass(frozen=True)
class Goal:
    name: str
    priority: float
    duration_s: tuple[float, float]
    cooldown_s: float
    eligible: Callable[[GoalSignals], bool]
    # A dominant goal isn't one weighted option among others: when it's
    # eligible, it's the pick. Reserved for goals about respecting the
    # user, where "usually" isn't good enough.
    dominant: bool = False


def _busy(signals: GoalSignals) -> bool:
    """Every goal is autonomous/idle-tier behavior -- none of them are
    eligible while the pet is being handled or mid-conversation."""
    return signals.dragging or signals.status not in ("idle",)


GOALS: tuple[Goal, ...] = (
    Goal(
        WANDER,
        priority=1.0,
        duration_s=(60.0, 180.0),
        cooldown_s=0.0,
        # Always eligible (while not busy) -- the baseline fallback so
        # pick_goal never comes back empty.
        eligible=lambda s: not _busy(s),
    ),
    Goal(
        EXPLORE,
        priority=2.0,
        duration_s=(90.0, 240.0),
        cooldown_s=300.0,
        eligible=lambda s: not _busy(s) and s.curiosity >= 55.0 and s.energy >= 30.0,
    ),
    Goal(
        OBSERVE,
        priority=1.8,
        duration_s=(60.0, 180.0),
        cooldown_s=180.0,
        eligible=lambda s: not _busy(s) and s.focus_mode == "coding" and s.curiosity >= 35.0,
    ),
    Goal(
        REST,
        priority=1.5,
        duration_s=(60.0, 150.0),
        cooldown_s=120.0,
        eligible=lambda s: not _busy(s) and s.energy <= 35.0 and s.sleepiness < 75.0,
    ),
    Goal(
        NAP,
        priority=3.0,  # outranks REST -- a genuinely sleepy pet naps, it doesn't just sit
        duration_s=(120.0, 300.0),
        cooldown_s=600.0,
        eligible=lambda s: not _busy(s) and s.sleepiness >= 75.0,
    ),
    Goal(
        PLAY,
        priority=2.0,
        duration_s=(60.0, 150.0),
        cooldown_s=300.0,
        eligible=lambda s: not _busy(s) and s.playfulness >= 60.0 and s.affection_level != "stranger",
    ),
    Goal(
        GET_ATTENTION,
        priority=2.5,
        duration_s=(20.0, 45.0),
        cooldown_s=600.0,
        # idle_ticks is a 60s-tick counter (needs.py) -- 12+ means roughly
        # 12 minutes with no interaction at all.
        eligible=lambda s: not _busy(s) and s.idle_ticks >= 12,
    ),
    Goal(
        STAY_NEAR_USER,
        priority=1.6,
        duration_s=(90.0, 200.0),
        cooldown_s=240.0,
        eligible=lambda s: not _busy(s)
        and s.focus_mode == "normal"
        and s.affection_level in ("close friend", "best friend"),
    ),
    Goal(
        PEEK_AT_WINDOW,
        priority=1.4,
        duration_s=(30.0, 90.0),
        cooldown_s=180.0,
        eligible=lambda s: not _busy(s) and s.focus_mode in ("coding", "normal") and s.curiosity >= 45.0,
    ),
    Goal(
        SUPPORT_FOCUS,
        priority=1.0,
        duration_s=(300.0, 600.0),
        cooldown_s=0.0,
        eligible=lambda s: not _busy(s) and s.focus_mode == "coding" and s.focus_minutes >= _FOCUS_SETTLE_MINUTES,
        dominant=True,
    ),
    Goal(
        DANCE,
        priority=2.2,
        duration_s=(20.0, 60.0),
        cooldown_s=180.0,
        eligible=lambda s: not _busy(s) and s.focus_mode == "music" and s.playfulness >= 40.0,
    ),
)

_BY_NAME: dict[str, Goal] = {g.name: g for g in GOALS}


def goal_for(name: str) -> Goal | None:
    return _BY_NAME.get(name)


def eligible_goals(signals: GoalSignals, last_fired: dict[str, float], now: float) -> list[Goal]:
    """Goals whose eligibility condition holds AND whose cooldown has
    elapsed. WANDER (zero cooldown, near-always eligible) guarantees this
    is never empty while the pet isn't busy."""
    return [
        g
        for g in GOALS
        if g.eligible(signals) and now - last_fired.get(g.name, -g.cooldown_s - 1.0) >= g.cooldown_s
    ]


def pick_goal(
    signals: GoalSignals, last_fired: dict[str, float], now: float, rng: random.Random | None = None
) -> Goal | None:
    """A priority-weighted random pick among the eligible, off-cooldown
    goals -- or None while busy (dragging/mid-conversation/reacting), which
    the caller should treat as "leave the current goal alone"."""
    if _busy(signals):
        return None
    candidates = eligible_goals(signals, last_fired, now)
    if not candidates:
        return None
    candidates = [g for g in candidates if g.dominant] or candidates
    rng = rng or random
    return rng.choices(candidates, weights=[g.priority for g in candidates], k=1)[0]
