"""Her feeling in her whole body (E1 of docs/NIKKI_EMBODIMENT_PLAN.md).

avatar_3d.MOOD_POSTURE already turns her head and sets her pace by mood.
This adds the rest of the body on top of whatever clip is playing: the
chest (lifted when proud, curled when sad), the shoulders (raised when
nervous or startled, dropped when low) and the arms (drawn in when nervous
or hurt, a little open when proud). The blended model's posture pivots
(scripts/blend_3d_models.py, POSTURE) apply the numbers and ease between
them, so a feeling settles into her body rather than snapping.

Strength follows the emotion engine's intensity: a strong, fresh reaction
shows fully; a faint or fading one, a little. Seated, it is halved -- her
sitting clips already carry most of their own posture.

Pure: no Qt. ui_avatar_3d.py sends posture_for(...) to the scene each tick.
"""
from __future__ import annotations

import math

MODELS = frozenset({"michelle"})

MOOD_BODY: dict[str, tuple[float, float, float]] = {
    "proud": (9.0, 5.0, -3.0),
    "excited": (6.0, 6.0, 0.0),
    "happy": (4.0, 3.0, 0.0),
    "playful": (3.0, 3.0, 0.0),
    "silly": (2.0, 4.0, 0.0),
    "content": (1.5, 0.0, 0.0),
    "neutral": (0.0, 0.0, 0.0),
    "curious": (-4.0, 2.0, 0.0),
    "thoughtful": (-2.0, 0.0, 4.0),
    "confused": (-2.0, 4.0, 2.0),
    "grateful": (-3.0, 0.0, 6.0),
    "empathetic": (-4.0, -2.0, 5.0),
    "surprised": (5.0, 9.0, 4.0),
    "shocked": (6.0, 11.0, 6.0),
    "nervous": (-5.0, 10.0, 14.0),
    "grumpy": (-7.0, -3.0, 7.0),
    "sad": (-14.0, -8.0, 5.0),
    "sleepy": (-10.0, -8.0, 0.0),
}
FLOOR = 0.35
SEATED_SCALE = 0.5
SEATED_ACTIONS = frozenset({"sit", "sitting", "sit_down", "chair", "sleepy", "perch", "sit_sleep"})


SWAY = {
    "postureSpine": ((1.1, 4.3), (0.7, 11.7)),
    "postureShoulders": ((0.9, 4.3), (0.4, 7.9)),
    "postureArmsIn": ((0.8, 9.1), (0.5, 13.3)),
}
SWAY_PACE = {"sleepy": 0.6, "sad": 0.75, "content": 0.85, "excited": 1.35, "nervous": 1.4, "shocked": 1.3}


def idle_sway(t: float, mood: str | None = None, phase: float = 0.0) -> dict[str, float]:
    """Breathing / weight-shift offsets at time t seconds (any clock).
    `phase` decorrelates two copies (e.g. two avatars)."""
    pace = SWAY_PACE.get((mood or "").lower(), 1.0)
    out = {}
    for prop, waves in SWAY.items():
        out[prop] = sum(a * math.sin(2 * math.pi * (t * pace / period) + phase + i * 1.7)
                        for i, (a, period) in enumerate(waves))
    return out


def posture_for(mood: str | None, intensity: float | None, action: str = "", sway_t: float | None = None) -> dict[str, float]:
    """Scene properties (postureSpine, postureShoulders, postureArmsIn) for
    a mood at an intensity (0-1; None = a typical 0.5)."""
    spine, shoulders, arms = MOOD_BODY.get((mood or "").lower(), (0.0, 0.0, 0.0))
    level = 0.5 if intensity is None else min(max(float(intensity), 0.0), 1.0)
    scale = FLOOR + (1.0 - FLOOR) * level
    if action in SEATED_ACTIONS:
        scale *= SEATED_SCALE
    sway = idle_sway(sway_t, mood) if sway_t is not None else dict.fromkeys(SWAY, 0.0)
    return {
        "postureSpine": round((spine * scale + sway["postureSpine"]) * 2) / 2,
        "postureShoulders": round((shoulders * scale + sway["postureShoulders"]) * 2) / 2,
        "postureArmsIn": round((arms * scale + sway["postureArmsIn"]) * 2) / 2,
    }
