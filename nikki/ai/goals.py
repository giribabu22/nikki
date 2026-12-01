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
scheduler. nikki/ai/daily_life.py owns the scheduler (when to re-evaluate,
cooldown bookkeeping); this module owns what the goals *are*.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable

from nikki.ai.routine import bucket_for_hour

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
    # The situation model's verdict (nikki/mind/situation.py): long, steady
    # work in one app, whatever the app -- not only VS Code.
    deep_focus: bool = False
    # You're working: a coding app is in front (whether or not music is
    # playing -- focus_mode reports "music" then) or the situation model
    # says deep focus. No dancing, tag or attention-seeking over your work.
    working: bool = False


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
    # A moment (a dance, a bid for attention, a peek, a game of tag) ends
    # when its time is up instead of carrying on as the incumbent.
    can_continue: bool = True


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
        can_continue=False,
        cooldown_s=300.0,
        eligible=lambda s: not _busy(s) and not s.working and s.playfulness >= 60.0 and s.affection_level != "stranger",
    ),
    Goal(
        GET_ATTENTION,
        priority=2.5,
        duration_s=(20.0, 45.0),
        can_continue=False,
        cooldown_s=600.0,
        # idle_ticks is a 60s-tick counter (needs.py) -- 12+ means roughly
        # 12 minutes with no interaction at all.
        eligible=lambda s: not _busy(s) and not s.working and s.idle_ticks >= 12,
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
        can_continue=False,
        cooldown_s=180.0,
        eligible=lambda s: not _busy(s) and s.focus_mode in ("coding", "normal") and s.curiosity >= 45.0,
    ),
    Goal(
        SUPPORT_FOCUS,
        priority=1.0,
        duration_s=(300.0, 600.0),
        cooldown_s=0.0,
        eligible=lambda s: not _busy(s)
        and (s.deep_focus or (s.focus_mode == "coding" and s.focus_minutes >= _FOCUS_SETTLE_MINUTES)),
        dominant=True,
    ),
    Goal(
        DANCE,
        priority=1.4,
        duration_s=(20.0, 45.0),
        can_continue=False,
        cooldown_s=300.0,
        eligible=lambda s: not _busy(s) and not s.working and s.focus_mode == "music" and s.playfulness >= 50.0,
    ),
)

# When the current goal's time is up and it is still eligible, it competes
# with this much extra weight to simply carry on (its own cooldown doesn't
# apply: continuing isn't repeating). Without this, cooldowns longer than
# durations forced a new activity every two to four minutes.
INCUMBENT_BONUS = 5.0

_BY_NAME: dict[str, Goal] = {g.name: g for g in GOALS}


# -- Character: how she lives a goal, and how her day goes --------------------


@dataclass(frozen=True)
class GoalStyle:
    """How Nikki carries herself for as long as a goal holds. The wander
    loop (ui_wander.py) reads this on every step, so a goal shapes
    everything she does for its whole duration -- mood, where she walks,
    whether she sits, how much she plays with the cursor -- instead of one
    action when it starts and independent dice rolls after that, which is
    what made her read as random ("naps", then chases the cursor 20s
    later)."""

    mood: str | None = None  # the mood this activity brings; None leaves mood drift alone
    stay: bool = False  # hold still for the whole activity instead of wandering
    sit: float | None = None  # chance to sit on arriving somewhere; None = the mood's own chance
    follow: float = 1.0  # multiplier on the chance a wander becomes cursor play
    cursor_mode: str | None = None  # pin which cursor play it becomes (follow/chase/run_away)
    roam: str | None = None  # where walks head: "explore", "observe", "near_user"; None = anywhere
    pause: float = 1.0  # multiplier on the pause between walks


_PLAIN = GoalStyle()

STYLES: dict[str, GoalStyle] = {
    WANDER: _PLAIN,
    # Curious and on the move: new places, other monitors, the icons.
    EXPLORE: GoalStyle(mood="curious", roam="explore", follow=0.3, sit=0.05, pause=0.6),
    # Watching what you're doing: perches on/peeks over your window.
    OBSERVE: GoalStyle(mood="curious", roam="observe", follow=0.3, sit=0.3),
    PEEK_AT_WINDOW: GoalStyle(mood="curious", roam="observe", follow=0.5),
    # Settled: sits down and stays down until the activity ends.
    REST: GoalStyle(mood="content", stay=True, sit=1.0, follow=0.0),
    NAP: GoalStyle(mood="sleepy", stay=True, follow=0.0),
    SUPPORT_FOCUS: GoalStyle(mood="content", stay=True, sit=1.0, follow=0.0),
    DANCE: GoalStyle(mood="excited", stay=True, follow=0.0),
    # Wants you: plays tag with the cursor, or tags along beside it.
    PLAY: GoalStyle(mood="playful", follow=3.0, sit=0.0, pause=0.5),
    GET_ATTENTION: GoalStyle(mood="happy", follow=4.0, cursor_mode="follow", pause=0.5),
    STAY_NEAR_USER: GoalStyle(mood="happy", roam="near_user", follow=1.5, cursor_mode="follow", sit=0.6, pause=1.3),
}


def style_for(name: str | None) -> GoalStyle:
    return STYLES.get(name or WANDER, _PLAIN)


# Nikki's day: how much each part of it pulls toward each goal (a multiplier
# on priority in pick_goal). Not a schedule -- needs still decide what's
# possible (no nap unless she's sleepy) -- but it's why mornings are for
# exploring, afternoons for play (with a post-lunch lull), evenings for
# keeping you company and late nights for dozing near you.
RHYTHM: dict[str, dict[str, float]] = {
    "morning": {EXPLORE: 2.0, OBSERVE: 1.5, PEEK_AT_WINDOW: 1.5, NAP: 0.3, REST: 0.5},
    "midday": {PLAY: 1.8, GET_ATTENTION: 1.3, DANCE: 1.3, EXPLORE: 1.2},
    "evening": {STAY_NEAR_USER: 2.0, DANCE: 1.5, PLAY: 1.2, EXPLORE: 0.7},
    "late_evening": {STAY_NEAR_USER: 2.0, REST: 1.8, PLAY: 0.5, EXPLORE: 0.5},
    "night": {NAP: 2.5, REST: 2.0, STAY_NEAR_USER: 1.5, PLAY: 0.3, EXPLORE: 0.3, DANCE: 0.5},
}
_SIESTA_HOURS = (14, 15)  # the post-lunch lull inside "midday"
_SIESTA = {REST: 2.0, NAP: 2.0, PLAY: 0.8}


def rhythm_weight(goal: str, hour: int) -> float:
    if hour in _SIESTA_HOURS and goal in _SIESTA:
        return _SIESTA[goal]
    return RHYTHM.get(bucket_for_hour(hour), {}).get(goal, 1.0)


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
    signals: GoalSignals,
    last_fired: dict[str, float],
    now: float,
    rng: random.Random | None = None,
    incumbent: str | None = None,
) -> Goal | None:
    """A priority-weighted random pick among the eligible, off-cooldown
    goals, each weight shaped by the time of day (RHYTHM) -- or None while
    busy (dragging/mid-conversation/reacting), which the caller should
    treat as "leave the current goal alone". `incumbent` (the goal now
    running) may continue if still eligible, with INCUMBENT_BONUS weight."""
    if _busy(signals):
        return None
    candidates = eligible_goals(signals, last_fired, now)
    current = _BY_NAME.get(incumbent or "")
    if current is not None and not current.can_continue:
        current = None
    if current is not None and current not in candidates and current.eligible(signals):
        candidates.append(current)
    if not candidates:
        return None
    candidates = [g for g in candidates if g.dominant] or candidates
    rng = rng or random
    weights = [
        g.priority * rhythm_weight(g.name, signals.hour) * (INCUMBENT_BONUS if g is current else 1.0)
        for g in candidates
    ]
    return rng.choices(candidates, weights=weights, k=1)[0]
