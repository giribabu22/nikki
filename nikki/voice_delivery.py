"""Voice delivery (Phase 10 of the Character 2.0 plan): "the improvement
should be delivery, not voice replacement." nikki/tts.py's cloned voice
identity (the one saved voice_clone_prompt) never changes -- every mood and
personality combination still speaks through the exact same voice. Only two
per-call knobs shift: speech *speed* (OmniVoice's own `speed` parameter to
model.generate()) and playback *gain* (a post-generation amplitude scale --
OmniVoice has no loudness/volume parameter of its own, so "softer" is
applied at the audio level rather than faked as a synthesis setting).

Pure multiplier lookups, relative to whatever base speed/gain the caller
already uses -- so retuning tts.py's own base pace doesn't require
retuning this table, and a caller with no mood/personality context (every
pre-Phase-10 tts.say() call site) gets an exact 1.0/1.0 no-op, unchanged
behavior.
"""
from __future__ import annotations

# mood -> (speed_multiplier, gain_multiplier), relative to the caller's own
# base speed/volume. The plan's own examples (happy/excited -> energetic,
# sleepy -> slower, grumpy -> short) map directly; the rest extrapolate the
# same idea across the other 8 moods moods.py defines.
_MOOD_DELIVERY: dict[str, tuple[float, float]] = {
    "happy": (1.10, 1.0),
    "excited": (1.20, 1.05),
    "playful": (1.10, 1.0),
    "silly": (1.10, 1.0),
    "curious": (1.05, 1.0),
    "proud": (0.95, 1.05),  # confident -- measured, not rushed
    "content": (1.0, 1.0),
    "grateful": (0.95, 1.0),
    "nervous": (1.08, 0.95),
    "shocked": (1.15, 1.0),
    "sleepy": (0.75, 0.85),  # slower, per the plan's own example
    "grumpy": (1.0, 0.9),  # short/clipped -- terse, not slow
}

_SPEED_MIN, _SPEED_MAX = 0.5, 1.6
_GAIN_MIN, _GAIN_MAX = 0.5, 1.3

# Mischievous (plan: "mischievous -> playful") and Shy (plan: "shy ->
# softer") are personality traits, not moods -- a further multiplier on
# top of the mood's own, scaled by how strongly the pet rolled that trait
# (0-1, personality.py's own trait scale).
_MISCHIEVOUS_SPEED_BOOST = 0.10  # up to +10% livelier at max Mischievous
_SHY_GAIN_REDUCTION = 0.20  # up to -20% quieter at max Shy


def speed_multiplier(mood: str | None, traits: dict[str, float] | None = None) -> float:
    if mood is None:
        return 1.0
    speed, _gain = _MOOD_DELIVERY.get(mood, (1.0, 1.0))
    speed *= 1.0 + _MISCHIEVOUS_SPEED_BOOST * (traits or {}).get("mischievous", 0.0)
    return max(_SPEED_MIN, min(_SPEED_MAX, speed))


def gain_multiplier(mood: str | None, traits: dict[str, float] | None = None) -> float:
    if mood is None:
        return 1.0
    _speed, gain = _MOOD_DELIVERY.get(mood, (1.0, 1.0))
    gain *= 1.0 - _SHY_GAIN_REDUCTION * (traits or {}).get("shy", 0.0)
    return max(_GAIN_MIN, min(_GAIN_MAX, gain))
