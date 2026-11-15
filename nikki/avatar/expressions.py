"""Mood -> facial expression weights for a 3D model with morph targets.

The robot (three.js's RobotExpressive) ships three facial blend shapes --
Angry, Surprised and Sad, in that order in the model, so "morphTarget",
"morphTarget22" and "morphTarget23" in its QML. Until now their weights were
keyframed only by the model's own clips, so her face moved with the clip
and never with her mood. The scene now adds these weights on top of the
clip's own (see the MorphTarget bindings in RobotExpressive.qml), and
AvatarDriver.frame() feeds them from the mood, or from the transient
emotion of the line she is speaking.

The robot has no "smile" shape: happiness already shows in her posture and
pace (avatar_3d.MOOD_POSTURE), so the cheerful moods map to a neutral face
rather than to a wrong one. Michelle has no morph targets at all (none in
the source model), so she is not listed in EXPRESSION_MODELS.
"""
from __future__ import annotations

EXPRESSIONS = ("angry", "surprised", "sad")

# Models whose scene exposes expressionAngry/expressionSurprised/expressionSad.
EXPRESSION_MODELS = frozenset({"robot"})

# mood -> partial weights (0-1); unlisted expressions are 0, unknown moods neutral.
MOOD_EXPRESSION: dict[str, dict[str, float]] = {
    "grumpy": {"angry": 0.75},
    "angry": {"angry": 1.0},
    "nervous": {"surprised": 0.3, "sad": 0.15},
    "shocked": {"surprised": 1.0},
    "excited": {"surprised": 0.45},
    "curious": {"surprised": 0.35},
    "silly": {"surprised": 0.2},
    "playful": {"surprised": 0.15},
    "sleepy": {"sad": 0.4},
    "sad": {"sad": 0.9},
    "bored": {"sad": 0.3},
    "surprised": {"surprised": 0.85},
    "confused": {"surprised": 0.3, "sad": 0.1},
    "thoughtful": {"surprised": 0.15},
    "empathetic": {"sad": 0.1},
    "neutral": {},
}

# Scene property each expression drives.
PROPERTY_FOR = {"angry": "expressionAngry", "surprised": "expressionSurprised", "sad": "expressionSad"}


def weights_for(mood: str | None, intensity: float = 1.0) -> dict[str, float]:
    """Every expression's weight for `mood`, scaled by `intensity` (0-1)."""
    partial = MOOD_EXPRESSION.get(mood or "", {})
    scale = max(0.0, min(1.0, float(intensity)))
    return {name: round(max(0.0, min(1.0, partial.get(name, 0.0) * scale)), 3) for name in EXPRESSIONS}


def scene_properties(mood: str | None, intensity: float = 1.0) -> dict[str, float]:
    """weights_for(), keyed by the scene property names the QML binds."""
    return {PROPERTY_FOR[name]: weight for name, weight in weights_for(mood, intensity).items()}
