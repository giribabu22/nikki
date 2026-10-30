"""Micro-behavior library (Phase 7 of the Character 2.0 plan): "increase
perceived life without requiring hundreds of complete animations."

A small registry of brief idle flourishes, each backed by a mechanism that
already exists -- the "turn" clip _maybe_fidget (ui_speech.py) already
plays for its wordless glance, and the same bounce/hop flourish
reactions.py's click/petted entries already use. No new sprite art, no new
animation state. What's new is the *selection*: instead of always doing
the same glance every time the fidget timer fires, the caller now picks
among a few small variations -- weighted by mood and personality trait
(same `factor()` boost/reduce shape personality.py's own knob multipliers
use) -- so idle Nikki reads as varied without becoming chaotic. Per-
behavior cooldowns (independent of the shared fidget timer's own interval)
keep any single one from repeating back-to-back.

Only three of the plan's example names are actually wired to a visible
consequence here, deliberately: GLANCE (look_left/look_right/look_around
territory), HOP (tiny_hop), and LOOK_AROUND (a slower double-glance).
blink and look_at_cursor already exist as their own independent mechanisms
(the blink timer, and idle pupil-tracking in ui_animation.py) and don't
need a picker. The rest of the plan's list (head_tilt, stretch, yawn,
scratch_head, wave, peek, hide, recover, sit, stand) would need either new
art or a state change risky to fold into the already-elaborate wander/sit
system in one pass -- left for a later expansion of this same registry,
same "don't rewrite a working system in this phase" caution Phase 3's
daily-life goals took with the wander system.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

GLANCE = "glance"
HOP = "hop"
LOOK_AROUND = "look_around"


@dataclass(frozen=True)
class MicroBehavior:
    name: str
    base_weight: float
    cooldown_s: float
    # mood -> multiplier (moods not listed default to 1.0 -- neutral)
    mood_bias: dict[str, float] = field(default_factory=dict)
    # trait name -> "boost" | "reduce" (personality.factor()'s own shape:
    # boost scales 1.0x-2.0x with the trait, reduce scales 1.0x-0.5x)
    trait_bias: dict[str, str] = field(default_factory=dict)


MICRO_BEHAVIORS: tuple[MicroBehavior, ...] = (
    MicroBehavior(
        GLANCE,
        base_weight=3.0,
        cooldown_s=0.0,
        mood_bias={"curious": 1.6, "nervous": 1.3, "sleepy": 0.6},
        trait_bias={"curious": "boost"},
    ),
    MicroBehavior(
        HOP,
        base_weight=1.0,
        cooldown_s=60.0,
        mood_bias={"excited": 1.8, "playful": 1.5, "sleepy": 0.3, "grumpy": 0.4},
        trait_bias={"mischievous": "boost"},
    ),
    MicroBehavior(
        LOOK_AROUND,
        base_weight=0.8,
        cooldown_s=45.0,
        mood_bias={"curious": 1.8, "nervous": 1.4, "sleepy": 0.5},
        trait_bias={"curious": "boost", "shy": "reduce"},
    ),
)

_BY_NAME: dict[str, MicroBehavior] = {b.name: b for b in MICRO_BEHAVIORS}


def behavior_for(name: str) -> MicroBehavior | None:
    return _BY_NAME.get(name)


def _factor(trait_value: float, direction: str) -> float:
    return 1.0 + trait_value if direction == "boost" else 1.0 - 0.5 * trait_value


def _weight_for(behavior: MicroBehavior, mood: str, traits: dict[str, float]) -> float:
    weight = behavior.base_weight * behavior.mood_bias.get(mood, 1.0)
    for trait, direction in behavior.trait_bias.items():
        weight *= max(0.1, _factor(traits.get(trait, 0.0), direction))
    return max(0.01, weight)


def eligible_behaviors(last_fired: dict[str, float], now: float) -> list[MicroBehavior]:
    """Behaviors whose cooldown has elapsed -- GLANCE has zero cooldown, so
    this is never empty."""
    return [b for b in MICRO_BEHAVIORS if now - last_fired.get(b.name, -b.cooldown_s - 1.0) >= b.cooldown_s]


def pick_micro_behavior(
    mood: str, traits: dict[str, float], last_fired: dict[str, float], now: float, rng: random.Random | None = None
) -> MicroBehavior | None:
    """A mood/trait-weighted random pick among the eligible, off-cooldown
    behaviors. Pure -- the caller (ui_speech.py's _maybe_fidget) is
    responsible for actually playing the animation and recording
    last_fired[picked.name] = now."""
    candidates = eligible_behaviors(last_fired, now)
    if not candidates:
        return None
    rng = rng or random
    weights = [_weight_for(b, mood, traits) for b in candidates]
    return rng.choices(candidates, weights=weights, k=1)[0]
