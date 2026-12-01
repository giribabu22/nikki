"""Voice delivery (Phase 10 of the Character 2.0 plan): "the improvement
should be delivery, not voice replacement." nikki/interaction/tts.py's cloned voice
identity (the one saved voice_clone_prompt) never changes -- every mood and
personality combination still speaks through the exact same voice. Three
per-call knobs shift, all on TOP of the same cloned identity:
  - speech *speed* (OmniVoice's own `speed` parameter to model.generate())
  - playback *gain* (a post-generation amplitude scale -- OmniVoice has no
    loudness/volume parameter of its own, so "softer" is applied at the
    audio level rather than faked as a synthesis setting)
  - pitch *instruct* (OmniVoice's native voice-design instruct, passed
    ALONGSIDE the clone prompt so the tone shifts without replacing the
    voice -- the model's own vocabulary only has pitch for tone: "high
    pitch" for bright/energetic moods, "low pitch" for drowsy/grumbly
    ones, None (the clone's natural pitch) for the rest).

Pure multiplier lookups, relative to whatever base speed/gain the caller
already uses -- so retuning tts.py's own base pace doesn't require
retuning this table, and a caller with no mood/personality context (every
pre-Phase-10 tts.say() call site) gets an exact 1.0/1.0/no-instruct no-op,
unchanged behavior.

An optional `intensity` (0.0-1.0, Nikki Performance Controller) pulls the
mood's multiplier toward neutral as it drops -- a 0.3 happy response is
barely faster than the base pace, a 1.0 one gets the full happy liveliness.
Callers that don't pass it (every pre-Controller call site) get intensity
1.0: the mood's full multiplier, unchanged behavior.
"""
from __future__ import annotations

# mood -> (speed_multiplier, gain_multiplier, pitch_instruct), relative to
# the caller's own base speed/volume. The plan's own examples (happy/
# excited -> energetic, sleepy -> slower, grumpy -> short) map directly; the
# rest extrapolate the same idea across the other 8 moods moods.py defines.
# Pitch instructs are drawn from OmniVoice's fixed vocabulary (see the
# ValueError model.generate() raises for the full list): "high pitch"/"low
# pitch", kept subtle (never "very high/very low") so the cloned voice
# identity stays recognizably Nikki. None = the clone's natural pitch.
_MOOD_DELIVERY: dict[str, tuple[float, float, str | None]] = {
    "happy": (1.10, 1.0, "high pitch"),
    "excited": (1.20, 1.05, "high pitch"),
    "playful": (1.10, 1.0, "high pitch"),
    "silly": (1.10, 1.0, "high pitch"),
    "curious": (1.05, 1.0, None),  # questioning is intonation, not pitch -- no knob
    "proud": (0.95, 1.05, None),  # confident -- measured, not rushed
    "content": (1.0, 1.0, "low pitch"),  # warm and calm
    "grateful": (0.95, 1.0, None),
    "nervous": (1.08, 0.95, None),
    "shocked": (1.15, 1.0, "high pitch"),  # startled -- brighter
    "sleepy": (0.75, 0.85, "low pitch"),  # slower + lower, per the plan's own example
    "grumpy": (1.0, 0.9, "low pitch"),  # short/clipped -- terse, not slow; a low grumble
}

_SPEED_MIN, _SPEED_MAX = 0.5, 1.6
_GAIN_MIN, _GAIN_MAX = 0.5, 1.3

# Mischievous (plan: "mischievous -> playful") and Shy (plan: "shy ->
# softer") are personality traits, not moods -- a further multiplier on
# top of the mood's own, scaled by how strongly the pet rolled that trait
# (0-1, personality.py's own trait scale).
_MISCHIEVOUS_SPEED_BOOST = 0.10  # up to +10% livelier at max Mischievous
_SHY_GAIN_REDUCTION = 0.20  # up to -20% quieter at max Shy


def _toward_neutral(value: float, intensity: float) -> float:
    """Interpolate `value` toward 1.0 (neutral delivery) as intensity
    drops -- the multiplier at intensity 1.0 is the mood's own, at 0.0 it
    is exactly neutral. Clamped so a stray out-of-range intensity (or a
    negative one) can't push delivery past the table's own bounds."""
    return 1.0 + (value - 1.0) * max(0.0, min(1.0, intensity))


def speed_multiplier(mood: str | None, traits: dict[str, float] | None = None, intensity: float = 1.0) -> float:
    if mood is None:
        return 1.0
    speed, _gain, _instruct = _MOOD_DELIVERY.get(mood, (1.0, 1.0, None))
    speed *= 1.0 + _MISCHIEVOUS_SPEED_BOOST * (traits or {}).get("mischievous", 0.0)
    speed = _toward_neutral(speed, intensity)
    return max(_SPEED_MIN, min(_SPEED_MAX, speed))


def gain_multiplier(mood: str | None, traits: dict[str, float] | None = None, intensity: float = 1.0) -> float:
    if mood is None:
        return 1.0
    _speed, gain, _instruct = _MOOD_DELIVERY.get(mood, (1.0, 1.0, None))
    gain *= 1.0 - _SHY_GAIN_REDUCTION * (traits or {}).get("shy", 0.0)
    gain = _toward_neutral(gain, intensity)
    return max(_GAIN_MIN, min(_GAIN_MAX, gain))


def instruct_for(mood: str | None) -> str | None:
    """The OmniVoice voice-design instruct that shifts this mood's tone
    (pitch) on top of the cloned voice identity, or None to keep the
    clone's natural pitch. Drawn from OmniVoice's fixed vocabulary, so it
    is safe to pass to model.generate() as-is. None mood/unknown mood ->
    None (the clone's own pitch, exactly the pre-tone behavior)."""
    if mood is None:
        return None
    return _MOOD_DELIVERY.get(mood, (1.0, 1.0, None))[2]
