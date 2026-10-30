"""Declarative event -> emotional-response rules (Phase 2 of the Character
2.0 plan): "make emotions feel caused by events instead of randomly
selected."

needs.py and affection.py already do half of this -- interaction events
(tap/drag/teased/ignored/game_win/praise/...) already carry a need_delta
and/or an affection_delta, applied directly where they always have been.
Untouched here; see needs.event_delta()/affection.event_delta() below,
which read those tables without re-implementing them.

What's genuinely new is the *mood* side: today mood only drifts on a
periodic weighted pick from hour + the needs vector + a handful of ambient
sensor events (mood_weighting.py's RecentEvents: music/notification/
battery_low). A direct interaction -- getting tapped, praised, teased,
winning a game -- doesn't nudge mood at all until it happens to show up
indirectly through needs drifting. EMOTION_RULES adds that missing
"Event -> Mood influence" edge from the plan's diagram, per-event and
cooldown-gated so a burst of the same event doesn't overweight one mood.

Each rule also carries a `behavior_bias` hint (a short tag like "engage" or
"withdraw") and an `explain` string -- neither is consumed by anything yet
(that starts with the Character Brain, Phase 4), but recording them now
means the debug panel and tests can already show *why* an emotional shift
happened, which is Phase 0's whole point.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from nikki.ai import affection, needs


@dataclass(frozen=True)
class EmotionRule:
    mood_bias: dict[str, float] = field(default_factory=dict)
    behavior_bias: str | None = None
    cooldown_s: float = 0.0
    explain: str = ""


# Mood-bias magnitudes are deliberately the same small scale as
# mood_weighting.py's existing _EVENT_MOODS (~0.04-0.10) -- they tilt the
# next weighted mood pick, they don't override it.
EMOTION_RULES: dict[str, EmotionRule] = {
    # -- positive ------------------------------------------------------
    "tap": EmotionRule(
        mood_bias={"happy": 0.08, "excited": 0.05},
        behavior_bias="engage",
        cooldown_s=10.0,
        explain="you tapped/greeted her",
    ),
    "praise": EmotionRule(
        mood_bias={"proud": 0.12, "happy": 0.06},
        behavior_bias="engage",
        cooldown_s=30.0,
        explain="you praised her",
    ),
    "game_win": EmotionRule(
        mood_bias={"proud": 0.12, "excited": 0.08},
        behavior_bias="engage",
        cooldown_s=5.0,
        explain="she won a game",
    ),
    "welcomed_back": EmotionRule(
        mood_bias={"happy": 0.10, "excited": 0.06},
        behavior_bias="engage",
        cooldown_s=60.0,
        explain="you came back after being away",
    ),
    "music_state": EmotionRule(
        mood_bias={"playful": 0.08, "excited": 0.05},
        behavior_bias="engage",
        cooldown_s=120.0,
        explain="music started playing",
    ),
    # -- negative --------------------------------------------------------
    "teased": EmotionRule(
        mood_bias={"grumpy": 0.10, "nervous": 0.05},
        behavior_bias="withdraw",
        cooldown_s=30.0,
        explain="picked up/dragged repeatedly",
    ),
    "ignored": EmotionRule(
        mood_bias={"grumpy": 0.06, "sleepy": 0.05},
        behavior_bias="withdraw",
        cooldown_s=3600.0,
        explain="left alone a long while",
    ),
    "game_loss": EmotionRule(
        mood_bias={"silly": 0.05, "grumpy": 0.03},
        cooldown_s=5.0,
        explain="she lost a game",
    ),
    "battery_low": EmotionRule(
        mood_bias={"nervous": 0.10, "sleepy": 0.05},
        behavior_bias="withdraw",
        cooldown_s=1800.0,
        explain="the laptop battery is running low",
    ),
    # -- neutral / contextual --------------------------------------------
    "app_focused": EmotionRule(
        mood_bias={"curious": 0.05},
        cooldown_s=60.0,
        explain="you switched to a new app",
    ),
    "idle_state": EmotionRule(
        mood_bias={"sleepy": 0.05, "content": 0.03},
        cooldown_s=300.0,
        explain="you stepped away",
    ),
    "meeting_started": EmotionRule(
        mood_bias={"content": 0.05},
        behavior_bias="withdraw",
        cooldown_s=300.0,
        explain="a meeting started",
    ),
    "weather_state": EmotionRule(
        mood_bias={"curious": 0.04},
        cooldown_s=1800.0,
        explain="the weather changed",
    ),
}


def rule_for(event: str) -> EmotionRule | None:
    return EMOTION_RULES.get(event)


def full_effect(event: str) -> dict[str, object]:
    """Every documented consequence of `event` -- need_delta and
    affection_delta straight from needs.py/affection.py's own tables (not
    re-applied, just reported), plus this module's mood_bias/behavior_bias/
    cooldown -- as one dict, for the debug panel and "why did that happen"
    tooling. Never raises: an event with no rule and no store deltas just
    yields empty/zero fields."""
    rule = rule_for(event)
    return {
        "need_delta": needs.event_delta(event),
        "affection_delta": affection.event_delta(event),
        "mood_bias": dict(rule.mood_bias) if rule else {},
        "behavior_bias": rule.behavior_bias if rule else None,
        "cooldown_s": rule.cooldown_s if rule else 0.0,
        "explain": rule.explain if rule else "",
    }
