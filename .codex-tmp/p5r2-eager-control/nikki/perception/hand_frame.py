"""Normalized hand-tracking snapshot, published on the EventBus as
"hand_frame" -- the boundary between MediaPipe's raw API and everything else
in Nikki that wants to react to a hand. Consumers depend on this shape, not
on mediapipe.solutions.hands, so gesture control, games, reactions, and
future avatar/command work can all drive off the same event without each
opening their own camera + Hands model (see gestures.py, the one publisher).

Only nikki/perception/gestures.py constructs and publishes HandFrame today -- it already
runs the MediaPipe Hands loop for cursor control.

vision_games.py deliberately keeps its own camera + Hands session rather
than consuming this event: commands.py's _CameraPriority stops gesture
control (the only publisher) for the full duration of every camera-based
game turn (rock-paper-scissors, Quick Draw) before it starts, so there is
never a "hand_frame" stream to subscribe to while a game is reading gesture
shapes. That's existing, deliberate behavior (camera games take priority
over the mouse-driving loop), not a gap this event is meant to close.

presence.py/face_auth.py are a separate case again -- they need face
detection/recognition, not hand landmarks, so folding them into one shared
vision pipeline (hand + face + presence from a single camera owner) would
be its own future migration, not something HandFrame itself unlocks.
"""
from __future__ import annotations

from dataclasses import dataclass

HAND_FRAME_EVENT = "hand_frame"


@dataclass(frozen=True)
class HandFrame:
    """timestamp: time.monotonic() when the frame was processed.
    present: whether a hand was detected at all -- when False every other
        field below is None/zero, so a consumer can still use the frame to
        reset its own debounce/streak state on hand-loss.
    landmarks: MediaPipe's raw 21-point landmark list, or None. Kept as an
        escape hatch for consumers that need full hand geometry (e.g. a
        future avatar hand-pose mapping) -- classify_hand()/position/
        velocity below cover the common cases without touching this.
    handedness: "Left" / "Right" / None (MediaPipe's own label, mirrored
        since gestures.py runs on a flipped frame -- see camera.py).
    shape: vision_games.classify_hand()'s result -- "rock" / "paper" /
        "scissors" / "gun" / None.
    confidence: MediaPipe's handedness classification score, or 0.0.
    position: index fingertip (x, y), normalized 0-1, or None.
    velocity: frame-to-frame index fingertip delta (x, y), normalized 0-1
        units (zero on a hand's first frame, since there's no previous
        position yet), or None.
    """

    timestamp: float
    present: bool
    landmarks: object | None = None
    handedness: str | None = None
    shape: str | None = None
    confidence: float = 0.0
    position: tuple[float, float] | None = None
    velocity: tuple[float, float] | None = None
