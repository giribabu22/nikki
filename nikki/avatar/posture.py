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

# Models whose blended rig has posture pivots (blend_3d_models.POSTURE).
MODELS = frozenset({"michelle"})

# mood -> (spine, shoulders, arms_in) in degrees at full intensity.
#   spine     chest up / leaning back +, curled forward -
#   shoulders raised +, dropped -
#   arms_in   arms drawn toward the body +, a little open -
MOOD_BODY: dict[str, tuple[float, float, float]] = {
    "proud": (9.0, 5.0, -3.0),
    "excited": (6.0, 6.0, 0.0),
    "happy": (4.0, 3.0, 0.0),
    "playful": (3.0, 3.0, 0.0),
    "silly": (2.0, 4.0, 0.0),
    "content": (1.5, 0.0, 0.0),
    "neutral": (0.0, 0.0, 0.0),
    "curious": (-4.0, 2.0, 0.0),  # leans in toward what interests her
    "thoughtful": (-2.0, 0.0, 4.0),
    "confused": (-2.0, 4.0, 2.0),
    "grateful": (-3.0, 0.0, 6.0),  # a small, soft bow of the chest
    "empathetic": (-4.0, -2.0, 5.0),
    "surprised": (5.0, 9.0, 4.0),
    "shocked": (6.0, 11.0, 6.0),
    "nervous": (-5.0, 10.0, 14.0),
    "grumpy": (-7.0, -3.0, 7.0),
    "sad": (-14.0, -8.0, 5.0),
    "sleepy": (-10.0, -8.0, 0.0),
}
# Even a settled, faint feeling shows a little; intensity scales the rest.
FLOOR = 0.35
SEATED_SCALE = 0.5
SEATED_ACTIONS = frozenset({"sit", "sitting", "sit_down", "chair", "sleepy", "perch", "sit_sleep"})


def posture_for(mood: str | None, intensity: float | None, action: str = "") -> dict[str, float]:
    """Scene properties (postureSpine, postureShoulders, postureArmsIn) for
    a mood at an intensity (0-1; None = a typical 0.5)."""
    spine, shoulders, arms = MOOD_BODY.get((mood or "").lower(), (0.0, 0.0, 0.0))
    level = 0.5 if intensity is None else min(max(float(intensity), 0.0), 1.0)
    scale = FLOOR + (1.0 - FLOOR) * level
    if action in SEATED_ACTIONS:
        scale *= SEATED_SCALE
    # Rounded to half degrees so a slowly decaying intensity doesn't resend
    # the scene every tick (the QML eases between values anyway).
    return {
        "postureSpine": round(spine * scale * 2) / 2,
        "postureShoulders": round(shoulders * scale * 2) / 2,
        "postureArmsIn": round(arms * scale * 2) / 2,
    }
