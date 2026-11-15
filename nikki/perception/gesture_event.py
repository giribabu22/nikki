"""Normalized, cross-source gesture snapshot, published on the EventBus as
"gesture_event" -- the common shape every input source (hand, head, eye) that
wants to drive a discrete action funnels through, so a consumer (a future
gesture-fusion/intent engine, logging, avatar reactions) can react to "a
click happened" without caring whether it came from a hand pinch, a future
head nod, or a future gaze+pinch combo.

This is deliberately a *sibling* of HandFrame (see hand_frame.py), not a
replacement: HandFrame is a per-frame continuous snapshot of raw hand state
(published every processed frame, present or not) that a consumer polls or
diffs itself. GestureEvent is edge-triggered -- published once when a
discrete, named gesture actually fires (a click, a drag starting, a pause
engaging), the same "fires once per occurrence, not once per frame" idea
_shape_hold_event() already uses for held-shape reactions in gestures.py.

Only nikki/perception/gestures.py publishes GestureEvent today, alongside
its existing raw pyautogui actions (click, drag, scroll, zoom, pause) --
publishing this is additive, it changes nothing about how those actions
already execute. head/eye sources have no publisher yet (see
docs/gesture-system-audit.md, sections 3-4): no nod/shake or gaze tracking
exists in this codebase yet. The GESTURE_* constants below only cover hand
gestures that exist today; add new ones here as head/eye detection lands
rather than inventing ad hoc strings at each call site.
"""
from __future__ import annotations

from dataclasses import dataclass

GESTURE_EVENT = "gesture_event"

# Sources a GestureEvent can come from. A plain string (not an enum) so it
# round-trips cleanly through the EventBus/debug_log the same way HandFrame's
# `shape`/`handedness` strings do -- these three are the only values used.
SOURCE_HAND = "hand"
SOURCE_HEAD = "head"
SOURCE_EYE = "eye"
SOURCE_FACE = "face"

# Gesture names hand-tracking (gestures.py) can publish today. DRAG is
# split into START/END (not a single "DRAG") because, unlike click/scroll/
# zoom which are momentary, a drag has a duration a consumer may care about
# (e.g. suppressing other actions while dragging is in progress).
GESTURE_CLICK = "CLICK"
GESTURE_RIGHT_CLICK = "RIGHT_CLICK"
GESTURE_DRAG_START = "DRAG_START"
GESTURE_DRAG_END = "DRAG_END"
GESTURE_SCROLL = "SCROLL"
GESTURE_ZOOM = "ZOOM"
GESTURE_PAUSE = "PAUSE"
GESTURE_RESUME = "RESUME"
# The held-shape -> reaction bridge (_shape_hold_event/_GESTURE_REACTION_EVENTS
# in gestures.py) has published its own raw bus event names ("gesture_fist",
# "gesture_point") straight to reactions.py since before GestureEvent existed
# -- these two constants let it ALSO publish a standard GestureEvent (T019,
# see docs/hci/hand-gesture-audit.md Finding 2) without touching that
# existing raw-event wiring.
GESTURE_FIST = "FIST"
GESTURE_POINT = "POINT"

# Gesture names head-tracking (head_gestures/nod.py, head_gestures/shake.py)
# can publish. See docs/gesture-system-audit.md section 3 -- no nod/shake
# detection existed at all before this; these are new, not a rename of
# anything.
GESTURE_NOD = "NOD"
GESTURE_SHAKE = "SHAKE"

# Eye / gaze gestures (Phase 4, G013 / T090-T095)
GESTURE_GAZE_DWELL = "GAZE_DWELL"
GESTURE_GAZE_BLINK = "GAZE_BLINK"

# Camera-based AirCursor hands-free gestures
GESTURE_WINK_LEFT = "WINK_LEFT"
GESTURE_WINK_RIGHT = "WINK_RIGHT"
GESTURE_DOUBLE_BLINK = "DOUBLE_BLINK"
GESTURE_DOUBLE_CLICK = "DOUBLE_CLICK"
GESTURE_CURSOR_DWELL = "CURSOR_DWELL"
GESTURE_EMERGENCY_PAUSE = "EMERGENCY_PAUSE"
GESTURE_MOUTH_OPEN = "MOUTH_OPEN"
GESTURE_SMILE = "SMILE"


@dataclass(frozen=True)
class GestureEvent:
    """source: SOURCE_HAND / SOURCE_HEAD / SOURCE_EYE -- which input this
        gesture was recognized from.
    gesture: one of the GESTURE_* constants above (or a new source's own
        constants, once head/eye detection exists).
    timestamp: time.monotonic() when the gesture fired.
    confidence: 0.0-1.0. Hand gestures today derive this from MediaPipe's
        handedness classification score (see HandFrame.confidence) -- it is
        NOT yet the blended detection+stability score
        docs/gesture-system-audit.md section 8 recommends building; that's
        still open work, this field is just where it will land.
    position: normalized (x, y) in 0-1 camera-frame coordinates, where the
        gesture occurred (e.g. index fingertip for a hand click), or None
        for gestures with no meaningful single point (e.g. a future head
        nod).
    target: normalized (x, y) the gesture is directed AT, distinct from
        `position` -- meaningful once eye/gaze tracking exists (a gaze
        target is a different point than wherever the pinching hand
        physically is). None for hand-only gestures today.
    hand: "Left" / "Right" / None -- which hand, for hand-sourced gestures.
        None for head/eye sources.
    """

    source: str
    gesture: str
    timestamp: float
    confidence: float = 0.0
    position: tuple[float, float] | None = None
    target: tuple[float, float] | None = None
    hand: str | None = None
