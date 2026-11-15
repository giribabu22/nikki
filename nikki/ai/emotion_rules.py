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
"withdraw") and an `explain` string, so the debug panel and tests can show
*why* an emotional shift happened.

`reaction`/`intensity`/`hold_s` are the immediate half: what the event
makes her feel *right now* (emotion_engine.py's reaction layer), how
strongly, and for how long before it decays back to her baseline. The
mood_bias above only tilts the next periodic drift pick, minutes later --
on its own that left praise spoken "proud" by a body still showing the
previous mood. `reaction=None` means the event only tilts drift.

Emotions the vocabulary lacks map onto the nearest mood, the same way
performance.py's matrix does: lonely -> a low-intensity grumpy (the sulk),
focused/attentive -> curious.

The user_* events are social cues read from what the user said
(social_cues.py) -- distinct names from the bus events above so needs.py/
affection.py's own deltas for "praise"/"teased" are never applied twice.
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
    reaction: str | None = None  # the mood she shows right away; None = drift bias only
    intensity: float = 0.5  # 0-1, how strongly (before context/personality scaling)
    hold_s: float = 0.0  # how long the reaction lasts before decaying to baseline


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
        reaction="proud",
        intensity=0.7,
        hold_s=240.0,
    ),
    "game_win": EmotionRule(
        mood_bias={"proud": 0.12, "excited": 0.08},
        behavior_bias="engage",
        cooldown_s=5.0,
        explain="you won a game",
        reaction="excited",
        intensity=0.7,
        hold_s=120.0,
    ),
    "welcomed_back": EmotionRule(
        mood_bias={"happy": 0.10, "excited": 0.06},
        behavior_bias="engage",
        cooldown_s=60.0,
        explain="you came back after being away",
        reaction="happy",
        intensity=0.6,
        hold_s=180.0,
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
        reaction="grumpy",
        intensity=0.6,
        hold_s=180.0,
    ),
    "ignored": EmotionRule(
        mood_bias={"grumpy": 0.06, "sleepy": 0.05},
        behavior_bias="withdraw",
        cooldown_s=3600.0,
        explain="left alone a long while",
        reaction="grumpy",
        intensity=0.35,
        hold_s=600.0,
    ),
    "game_loss": EmotionRule(
        mood_bias={"silly": 0.05, "grumpy": 0.03},
        cooldown_s=5.0,
        explain="you lost a game",
        reaction="playful",
        intensity=0.6,
        hold_s=90.0,
    ),
    "battery_low": EmotionRule(
        mood_bias={"nervous": 0.10, "sleepy": 0.05},
        behavior_bias="withdraw",
        cooldown_s=1800.0,
        explain="the laptop battery is running low",
        reaction="nervous",
        intensity=0.5,
        hold_s=300.0,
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
    # -- direct interaction with her body (bus events) -------------------
    "petted": EmotionRule(
        mood_bias={"happy": 0.08, "content": 0.04},
        behavior_bias="engage",
        cooldown_s=10.0,
        explain="you petted her",
        reaction="happy",
        intensity=0.6,
        hold_s=120.0,
    ),
    "cursor_play": EmotionRule(
        mood_bias={"playful": 0.10, "excited": 0.04},
        behavior_bias="engage",
        cooldown_s=45.0,
        explain="you played with her using the cursor",
        reaction="playful",
        intensity=0.65,
        hold_s=120.0,
    ),
    "chase_start": EmotionRule(
        mood_bias={"playful": 0.08},
        behavior_bias="engage",
        cooldown_s=30.0,
        explain="she started chasing your cursor",
        reaction="playful",
        intensity=0.6,
        hold_s=120.0,
    ),
    "chase_caught": EmotionRule(
        mood_bias={"playful": 0.06, "excited": 0.04},
        behavior_bias="engage",
        cooldown_s=10.0,
        explain="she caught your cursor",
        reaction="excited",
        intensity=0.6,
        hold_s=60.0,
    ),
    "double_click": EmotionRule(
        mood_bias={"shocked": 0.03},
        cooldown_s=5.0,
        explain="you double-clicked her",
        reaction="shocked",
        intensity=0.6,
        hold_s=15.0,
    ),
    "fell": EmotionRule(
        mood_bias={"shocked": 0.03},
        cooldown_s=60.0,  # the second drop in a minute isn't a fresh shock
        explain="she was dropped and fell",
        reaction="shocked",
        intensity=0.7,
        hold_s=15.0,
    ),
    "build_success": EmotionRule(
        mood_bias={"proud": 0.08, "happy": 0.05},
        behavior_bias="engage",
        cooldown_s=30.0,
        explain="your build passed",
        reaction="proud",
        intensity=0.7,
        hold_s=180.0,
    ),
    "build_failure": EmotionRule(
        mood_bias={"nervous": 0.05},
        cooldown_s=30.0,
        explain="your build failed",
        reaction="grumpy",
        intensity=0.4,
        hold_s=90.0,
    ),
    "user_interrupted": EmotionRule(
        mood_bias={"curious": 0.03},
        behavior_bias="engage",
        cooldown_s=5.0,
        explain="you talked over her",
        reaction="curious",
        intensity=0.45,
        hold_s=30.0,
    ),
    # -- presence (emotion_engine.py maps idle_state/session_locked here) --
    "user_left": EmotionRule(
        mood_bias={"sleepy": 0.05, "content": 0.03},
        behavior_bias="withdraw",
        cooldown_s=300.0,
        explain="you stepped away from the desk",
        reaction="sleepy",
        intensity=0.4,
        hold_s=1800.0,
    ),
    # -- social cues from what you said (social_cues.py) -------------------
    "user_greeted": EmotionRule(
        mood_bias={"happy": 0.08, "excited": 0.04},
        behavior_bias="engage",
        cooldown_s=20.0,
        explain="you said hello",
        reaction="happy",
        intensity=0.6,
        hold_s=120.0,
    ),
    "user_thanked": EmotionRule(
        mood_bias={"grateful": 0.08, "happy": 0.04},
        behavior_bias="engage",
        cooldown_s=20.0,
        explain="you thanked her",
        reaction="grateful",
        intensity=0.6,
        hold_s=150.0,
    ),
    "user_praised": EmotionRule(
        mood_bias={"proud": 0.1, "happy": 0.05},
        behavior_bias="engage",
        cooldown_s=20.0,
        explain="you complimented her",
        reaction="proud",
        intensity=0.7,
        hold_s=240.0,
    ),
    "user_teased": EmotionRule(
        mood_bias={"grumpy": 0.06, "playful": 0.04},
        cooldown_s=20.0,
        explain="you teased her",
        reaction="grumpy",
        intensity=0.5,
        hold_s=150.0,
    ),
    "user_asked_help": EmotionRule(
        mood_bias={"curious": 0.06},
        behavior_bias="engage",
        cooldown_s=20.0,
        explain="you asked for her help",
        reaction="curious",
        intensity=0.55,
        hold_s=120.0,
    ),
    "user_accomplished": EmotionRule(
        mood_bias={"proud": 0.1, "excited": 0.06},
        behavior_bias="engage",
        cooldown_s=30.0,
        explain="you finished something",
        reaction="proud",
        intensity=0.8,
        hold_s=240.0,
    ),
    "user_said_goodnight": EmotionRule(
        mood_bias={"sleepy": 0.1},
        behavior_bias="withdraw",
        cooldown_s=60.0,
        explain="you said good night",
        reaction="sleepy",
        # Decisive: she mutes herself on it, so the sleep has to win over
        # whatever she was feeling (even a game win's excitement).
        intensity=0.95,
        hold_s=3600.0,
    ),
    "user_said_goodbye": EmotionRule(
        mood_bias={"content": 0.05},
        cooldown_s=60.0,
        explain="you said goodbye",
        reaction="content",
        intensity=0.4,
        hold_s=300.0,
    ),
    "user_apologized": EmotionRule(
        mood_bias={"content": 0.08},
        cooldown_s=15.0,
        explain="you apologized",
        reaction="content",
        intensity=0.5,
        hold_s=120.0,
    ),
    "user_expressed_tired": EmotionRule(
        mood_bias={"content": 0.06, "sleepy": 0.04},
        cooldown_s=30.0,
        explain="you are tired",
        reaction="content",
        intensity=0.5,
        hold_s=150.0,
    ),
    "user_expressed_stressed": EmotionRule(
        mood_bias={"content": 0.06},
        cooldown_s=30.0,
        explain="you feel stressed",
        reaction="content",
        intensity=0.5,
        hold_s=150.0,
    ),
    "user_expressed_sad": EmotionRule(
        mood_bias={"grateful": 0.05, "content": 0.05},
        cooldown_s=30.0,
        explain="you are feeling down",
        reaction="content",
        intensity=0.55,
        hold_s=180.0,
    ),
    "user_expressed_happy": EmotionRule(
        mood_bias={"happy": 0.1, "excited": 0.05},
        cooldown_s=20.0,
        explain="you feel happy",
        reaction="happy",
        intensity=0.7,
        hold_s=180.0,
    ),
    "user_smiled": EmotionRule(
        mood_bias={"happy": 0.08, "content": 0.04},
        cooldown_s=120.0,
        explain="you smiled at her",
        reaction="happy",
        intensity=0.55,
        hold_s=90.0,
    ),
    "user_expressed_bored": EmotionRule(
        mood_bias={"playful": 0.08, "curious": 0.05},
        cooldown_s=25.0,
        explain="you feel bored",
        reaction="playful",
        intensity=0.6,
        hold_s=150.0,
    ),
    "user_asked_chat": EmotionRule(
        mood_bias={"happy": 0.08, "content": 0.06},
        cooldown_s=15.0,
        explain="you want to chat with her",
        reaction="happy",
        intensity=0.6,
        hold_s=120.0,
    ),
    "user_curious_about_nikki": EmotionRule(
        mood_bias={"curious": 0.08, "happy": 0.05},
        cooldown_s=20.0,
        explain="you asked about her",
        reaction="curious",
        intensity=0.6,
        hold_s=120.0,
    ),
    "user_affectionate": EmotionRule(
        mood_bias={"grateful": 0.1, "happy": 0.08},
        cooldown_s=15.0,
        explain="you were affectionate",
        reaction="happy",
        intensity=0.75,
        hold_s=180.0,
    ),
    "user_friendly_bonding": EmotionRule(
        mood_bias={"grateful": 0.12, "happy": 0.08},
        cooldown_s=15.0,
        explain="you reaffirmed your friendship",
        reaction="grateful",
        intensity=0.75,
        hold_s=180.0,
    ),
    "user_expressed_frustrated": EmotionRule(
        mood_bias={"content": 0.08, "curious": 0.04},
        cooldown_s=25.0,
        explain="you feel frustrated",
        reaction="content",
        intensity=0.55,
        hold_s=150.0,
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
        "reaction": rule.reaction if rule else None,
    }
