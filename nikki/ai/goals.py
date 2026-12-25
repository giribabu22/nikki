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

EXPLORE = "EXPLORE"
OBSERVE = "OBSERVE"
REST = "REST"
NAP = "NAP"
SLEEP = "SLEEP"
PLAY = "PLAY"
GET_ATTENTION = "GET_ATTENTION"
STAY_NEAR_USER = "STAY_NEAR_USER"
PEEK_AT_WINDOW = "PEEK_AT_WINDOW"
DANCE = "DANCE"
WANDER = "WANDER"
SUPPORT_FOCUS = "SUPPORT_FOCUS"

_FOCUS_SETTLE_MINUTES = 25.0


def _is_sleep_hour(hour: int) -> bool:
    h = int(hour) % 24
    return h >= 23 or h < 6


@dataclass(frozen=True)
class GoalSignals:
    """Everything goal selection needs, assembled by the caller from live
    state -- plain data, same "pure pipeline, Qt-free" seam
    character_brain.BrainSignals uses."""

    hour: int
    mood: str
    energy: float
    sleepiness: float
    curiosity: float
    playfulness: float
    focus_mode: str
    affection_level: str
    idle_ticks: int
    status: str
    dragging: bool
    focus_minutes: float = 0.0
    deep_focus: bool = False
    working: bool = False


@dataclass(frozen=True)
class Goal:
    name: str
    priority: float
    duration_s: tuple[float, float]
    cooldown_s: float
    eligible: Callable[[GoalSignals], bool]
    dominant: bool = False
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
        priority=3.0,
        duration_s=(120.0, 300.0),
        cooldown_s=600.0,
        eligible=lambda s: not _busy(s) and s.sleepiness >= 75.0,
    ),
    Goal(
        SLEEP,
        priority=4.0,
        duration_s=(300.0, 900.0),
        cooldown_s=180.0,
        eligible=lambda s: not _busy(s) and _is_sleep_hour(s.hour) and (not s.working or s.idle_ticks >= 2 or s.sleepiness >= 40.0),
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

INCUMBENT_BONUS = 5.0

_BY_NAME: dict[str, Goal] = {g.name: g for g in GOALS}


@dataclass(frozen=True)
class GoalStyle:
    """How Nikki carries herself for as long as a goal holds. The wander
    loop (ui_wander.py) reads this on every step, so a goal shapes
    everything she does for its whole duration -- mood, where she walks,
    whether she sits, how much she plays with the cursor -- instead of one
    action when it starts and independent dice rolls after that, which is
    what made her read as random ("naps", then chases the cursor 20s
    later)."""

    mood: str | None = None
    stay: bool = False
    sit: float | None = None
    follow: float = 1.0
    cursor_mode: str | None = None
    roam: str | None = None
    pause: float = 1.0


_PLAIN = GoalStyle()

STYLES: dict[str, GoalStyle] = {
    WANDER: _PLAIN,
    EXPLORE: GoalStyle(mood="curious", roam="explore", follow=0.3, sit=0.05, pause=0.6),
    OBSERVE: GoalStyle(mood="curious", roam="observe", follow=0.3, sit=0.3),
    PEEK_AT_WINDOW: GoalStyle(mood="curious", roam="observe", follow=0.5),
    REST: GoalStyle(mood="content", stay=True, sit=1.0, follow=0.0),
    NAP: GoalStyle(mood="sleepy", stay=True, follow=0.0),
    SLEEP: GoalStyle(mood="sleepy", stay=True, sit=1.0, follow=0.0),
    SUPPORT_FOCUS: GoalStyle(mood="content", stay=True, sit=1.0, follow=0.0),
    DANCE: GoalStyle(mood="excited", stay=True, follow=0.0),
    PLAY: GoalStyle(mood="playful", follow=3.0, sit=0.0, pause=0.5),
    GET_ATTENTION: GoalStyle(mood="happy", follow=4.0, cursor_mode="follow", pause=0.5),
    STAY_NEAR_USER: GoalStyle(mood="happy", roam="near_user", follow=1.5, cursor_mode="follow", sit=0.6, pause=1.3),
}


def style_for(name: str | None) -> GoalStyle:
    return STYLES.get(name or WANDER, _PLAIN)


RHYTHM: dict[str, dict[str, float]] = {
    "morning": {EXPLORE: 2.0, OBSERVE: 1.5, PEEK_AT_WINDOW: 1.5, NAP: 0.3, REST: 0.5, SLEEP: 0.05},
    "midday": {PLAY: 1.8, GET_ATTENTION: 1.3, DANCE: 1.3, EXPLORE: 1.2, SLEEP: 0.05},
    "evening": {STAY_NEAR_USER: 2.0, DANCE: 1.5, PLAY: 1.2, EXPLORE: 0.7, SLEEP: 0.05},
    "late_evening": {STAY_NEAR_USER: 2.0, REST: 1.8, PLAY: 0.5, EXPLORE: 0.5, SLEEP: 0.4},
    "night": {SLEEP: 5.0, NAP: 2.5, REST: 2.0, STAY_NEAR_USER: 1.0, PLAY: 0.05, EXPLORE: 0.05, DANCE: 0.02},
}
_LUNCH_HOURS = (12, 13)
_LUNCH = {REST: 1.8, STAY_NEAR_USER: 1.5, OBSERVE: 1.3, PLAY: 0.6}
_SIESTA_HOURS = (14, 15)
_SIESTA = {REST: 2.0, NAP: 2.0, PLAY: 0.8}


def rhythm_weight(goal: str, hour: int) -> float:
    if hour in _LUNCH_HOURS and goal in _LUNCH:
        return _LUNCH[goal]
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
