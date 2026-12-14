"""Signature Character Behaviors (Phase 9 of the Character 2.0 plan):
"make Nikki recognizable even without dialogue" by giving a handful of
moments -- greeting, goodbye, curiosity, and (declared, not yet wired to a
call site) surprise/thinking -- their own personality-weighted flavor,
layered on top of, never replacing, the existing pinned line pools those
moments already use elsewhere (reactions.py's DOUBLE_CLICK_LINES,
ui_menu.py's _FAREWELL_LINES, affection.py's _GREETINGS, ...).

Draws its lines from nikki/ai/character.py's signature_phrases (defined in
Phase 1, unconsumed until now) rather than a new pool, so "recognizable"
literally means recognizable -- the same five-category vocabulary Nikki's
fixed identity already declared.

Each category has a personality-weighted *chance* of firing at all (see
_BASE_CHANCE/_TRAIT_BIAS) -- these are meant to occasionally color an
existing moment, not dominate it, so every call site keeps its original
line pool as the fallback when this returns None. Only greeting/goodbye/
curiosity are actually wired to a call site this phase: every existing
"surprise" moment (double_click, quick_draw_hit, window_moved) already has
its own tested content, and "thinking" is purely visual (the glow/sparkles
in ui_animation.py) with no natural place to insert a spoken line without
disrupting the listen/respond timing -- left for a later pass rather than
touching either in this one.
"""
from __future__ import annotations

import random

from nikki.ai import character

CATEGORIES = ("greeting", "goodbye", "thinking", "surprise", "curiosity", "status", "proactive", "caring")

_BASE_CHANCE = {
    "greeting": 0.35,
    "goodbye": 0.35,
    "thinking": 0.2,
    "surprise": 0.25,
    "curiosity": 0.5,
    "status": 0.3,
    "proactive": 0.3,
    "caring": 0.4,
}

_TRAIT_BIAS = {
    "greeting": ("talkative", "boost"),
    "goodbye": ("talkative", "boost"),
    "thinking": ("smart", "boost"),
    "surprise": ("mischievous", "boost"),
    "curiosity": ("curious", "boost"),
    "status": ("helpful", "boost"),
    "proactive": ("curious", "boost"),
    "caring": ("helpful", "boost"),
}


def _chance(category: str, traits: dict[str, float]) -> float:
    base = _BASE_CHANCE.get(category, 0.3)
    trait, direction = _TRAIT_BIAS.get(category, (None, None))
    if trait is None:
        return base
    value = traits.get(trait, 0.0)
    multiplier = 1.0 + value if direction == "boost" else 1.0 - 0.5 * value
    return max(0.0, min(1.0, base * multiplier))


def maybe_signature_line(category: str, traits: dict[str, float], rng: random.Random | None = None) -> str | None:
    """A signature-phrase line for `category`, or None -- either the
    personality-weighted roll didn't hit, or the category isn't
    recognized. Callers should treat None as "use your normal line",
    never as an error, and always keep their existing fallback."""
    if category not in CATEGORIES:
        return None
    rng = rng or random
    if rng.random() >= _chance(category, traits):
        return None
    return character.signature_phrase(category, rng=rng)
