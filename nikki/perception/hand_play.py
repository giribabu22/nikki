"""Hand play: your hand becomes a pointer that can click anything on screen,
and pinch gestures pick Nikki up, turn her, resize her and flip through her
poses -- plus held hand shapes that make her do things.

Adapted from the 3D Model Playground (github.com/collidingScopes/
3d-model-playground, MIT): its four interaction modes, mapped onto a 2D
desktop pet instead of a three.js model, on top of a real mouse pointer.

The pointer: your index knuckle moves the real OS cursor, trackpad-style
(relative, with speed-based gain -- slow moves stay precise, quick sweeps
cross the screen). The knuckle rather than the fingertip, because the
fingertip moves as you pinch and would drag every click off its target. A
thumb+index pinch is a real left mouse button (press on pinch, release on
let-go), so it clicks and drags anything -- including Nikki herself, whose
ordinary mouse handlers (ui_drag.py) pick her up and carry her.

What makes pinching and carrying feel solid (each was a real failure mode):
  - One hand tracked except in scale mode. MediaPipe re-runs its palm
    detector every frame until it has found max_num_hands hands, so asking
    for two with one in view made every frame pay for a full detection.
  - A pinch engages after 2 frames but lets go only after 3 open ones, and
    a hand that vanishes mid-pinch (motion blur on a fast carry) is waited
    for a few frames -- one bad frame used to drop her.
  - The cursor holds still for a moment around each press and release, so
    fingers closing/opening don't smear a click or nudge her on pickup.
  - _PointerGlide eases the cursor toward the hand's target ~120 times a
    second instead of jumping once per camera frame, so the pointer -- and
    Nikki, while carried -- glides.
  - Grab assist: a pinch that starts within a small margin of her counts as
    on her, and in drag mode snaps the cursor onto her before pressing, so
    a ~96px sprite doesn't need pixel-perfect aim (ui_hand_play.py reports
    where she is and brightens her glow when a pinch would catch her).

Modes decide what a pinch that STARTS with the pointer on Nikki does:
  - drag:    the plain mouse press above -- point, pinch, move, let go
  - rotate:  pinch, swipe sideways                 -> she turns to face that way
  - scale:   pinch, add the other hand's pinch,
             spread/close                          -> she grows/shrinks
  - animate: pinch, swipe up/down                  -> next/previous pose
A pinch that starts anywhere else is always a plain click. During a
rotate/scale/animate gesture the pointer stays put so the swipe doesn't
fling it off her.

Held hand shapes (hold still, no pinch) -- each fires once per hold:
  - peace sign (index+middle)  ~2/3 s -> next mode
  - open palm                  ~1.2 s -> she waves
  - fist                       ~1.2 s -> she cheers
  - thumbs up                  ~1.2 s -> she's happy
  - pointing finger (finger gun) ~1.2 s -> a random action
The action shapes need a longer, still hold than the mode switch so that
pausing to aim the pointer (often with an open hand) doesn't make her wave.
They publish reaction events (hand_play_wave/_fist/_thumbs_up/_point) that
reactions.py's table turns into lines and animations, same as every other
reaction.

Why this isn't a mode inside gestures.py: GestureController steers the
cursor with the head, tracks one hand, and runs FaceMesh every frame. Hand
play needs two hands for scale and no face tracking, so it's its own camera
loop; the two are mutually exclusive (commands.py/ui_hand_play.py stop one
before starting the other -- they'd fight over the webcam and the cursor).

Split like gestures.py's pure helpers: HandPlaySession is camera-free logic
(fed HandSamples, returns bus events plus the mouse/pointer intent) so tests
can drive it directly; HandPlayController is the MediaPipe/pyautogui thread
around it. Pinch detection reuses gestures.py's scale-invariant Schmitt
trigger and debounce rather than the playground's fixed 45px threshold.

Bus events (published from the controller thread; the bus delivers them on
the Qt main thread -- see bus.py):
  - "hand_play_mode"     {mode}            mode changed (or play started)
  - "hand_play_turn"     {direction}       rotate: 1 = face right, -1 = left
  - "hand_play_scale"    {factor, done}    scale: hand spread relative to where
                                           the two-hand pinch started;
                                           done=True on the final update
  - "hand_play_animate"  {step}            animate: 1 = next pose, -1 = previous
  - "hand_play_wave" / "hand_play_fist" / "hand_play_thumbs_up" /
    "hand_play_point"    {}                held shapes (reactions.py rows)
  - "hand_play_stopped"  {reason}          "stopped" or "no_camera"
"""
from __future__ import annotations

import math
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from nikki.interaction.system_control import pyautogui

cv2 = None


def _get_cv2():
    global cv2
    if cv2 is None:
        import cv2 as _cv2
        cv2 = _cv2
    return cv2

from nikki.core import debug_log, power
from nikki.perception import vision_games
from nikki.perception.camera import open_camera
from nikki.perception.gestures import (
    _DEBOUNCE_FRAMES,
    _EDGE_MARGIN_PX,
    _FPS_LOG_INTERVAL_S,
    _FRAME_CACHE_EVERY,
    _IDLE_HAND_FRAMES,
    _IDLE_SKIP_EVERY,
    _READ_RETRY_S,
    _SCREEN_H,
    _SCREEN_W,
    _OneEuroFilter,
    _clamp,
    _click_beep,
    _dist,
    _hand_scale,
    _pinch_active,
    _smoothstep,
)

if TYPE_CHECKING:
    from nikki.core.bus import EventBus

HAND_PLAY_MODE_EVENT = "hand_play_mode"
HAND_PLAY_TURN_EVENT = "hand_play_turn"
HAND_PLAY_SCALE_EVENT = "hand_play_scale"
HAND_PLAY_ANIMATE_EVENT = "hand_play_animate"
HAND_PLAY_STOPPED_EVENT = "hand_play_stopped"
HAND_PLAY_WAVE_EVENT = "hand_play_wave"
HAND_PLAY_FIST_EVENT = "hand_play_fist"
HAND_PLAY_THUMBS_UP_EVENT = "hand_play_thumbs_up"
HAND_PLAY_POINT_EVENT = "hand_play_point"

MODES = ("drag", "rotate", "scale", "animate")
DEFAULT_MODE = "drag"

# Spoken mode switches, playground-style aliases included ("rotation",
# "size", "zoom", "animation", "anime"). Each requires "mode" so ordinary
# speech containing "turn"/"size"/"drag" never flips anything.
MODE_PHRASES = {
    "drag mode": "drag",
    "move mode": "drag",
    "rotate mode": "rotate",
    "rotation mode": "rotate",
    "turn mode": "rotate",
    "scale mode": "scale",
    "size mode": "scale",
    "resize mode": "scale",
    "zoom mode": "scale",
    "animate mode": "animate",
    "animation mode": "animate",
    "anime mode": "animate",
    "pose mode": "animate",
}

# Held shape -> the reaction event it fires. "thumbs_up" comes from
# _thumbs_up() below; the rest are vision_games.classify_hand() labels.
SHAPE_EVENTS = {
    "paper": HAND_PLAY_WAVE_EVENT,
    "rock": HAND_PLAY_FIST_EVENT,
    "thumbs_up": HAND_PLAY_THUMBS_UP_EVENT,
    "gun": HAND_PLAY_POINT_EVENT,
}
_MODE_SHAPE = "scissors"  # peace sign: next mode

_TURN_SWIPE = 0.08  # rotate: sideways travel (fraction of frame width) that counts as one turn
_POSE_SWIPE = 0.06  # animate: vertical travel (fraction of frame height) per pose step
_MIN_SCALE_SPAN = 0.03  # scale: two pinch points closer than this can't give a stable ratio
_SCALE_EPSILON = 0.01  # scale: smaller factor changes than this aren't worth a resize
_MODE_SWITCH_FRAMES = 20  # peace-sign hold (~2/3 s at ~30fps)
_ACTION_HOLD_FRAMES = 36  # action-shape hold (~1.2 s) -- longer than a typical aiming pause
_ACTION_COOLDOWN_FRAMES = 60  # ~2 s between shape actions
_STILL_SPEED = 0.006  # knuckle travel per frame (normalized) below which a hand counts as held still

# Pointer: screen-widths of cursor travel per frame-width of knuckle travel,
# eased from SLOW to FAST as the knuckle speeds up (per-frame normalized
# speed between the two SPEED values).
_POINTER_GAIN_SLOW = 1.2
_POINTER_GAIN_FAST = 3.0
_POINTER_SPEED_SLOW = 0.003
_POINTER_SPEED_FAST = 0.025
_POINTER_DEADZONE = 0.0006  # knuckle tremor below this per frame doesn't move the cursor
_RELEASE_FRAMES = 3  # open frames before a pinch lets go (engaging takes _DEBOUNCE_FRAMES)
_HAND_LOSS_GRACE_FRAMES = 5  # frames a vanished hand is waited for mid-pinch before letting go
_PRESS_SETTLE_S = 0.12  # the pointer holds still this long after a press or release
_GLIDE_HZ = 120  # cursor easing rate, independent of the camera's frame rate
_GLIDE_ALPHA = 0.35  # fraction of the remaining distance covered per glide tick (~60 ms to settle)

# One Euro filter tuning for knuckle/pinch points, in normalized frame units
# (gestures.py tunes it in degrees for head pose, hence different values):
# heavy smoothing while still, cutoff rising quickly with speed.
_POINT_FILTER = {"min_cutoff": 1.2, "beta": 6.0}


def next_mode(mode: str) -> str:
    return MODES[(MODES.index(mode) + 1) % len(MODES)] if mode in MODES else DEFAULT_MODE


def mode_for_phrase(text: str) -> str | None:
    """The mode a spoken phrase names ("rotate mode" -> "rotate"), or None."""
    for phrase, mode in MODE_PHRASES.items():
        if phrase in text:
            return mode
    return None


def pointer_gain(speed: float) -> float:
    return _POINTER_GAIN_SLOW + (_POINTER_GAIN_FAST - _POINTER_GAIN_SLOW) * _smoothstep(
        _POINTER_SPEED_SLOW, _POINTER_SPEED_FAST, speed
    )


def _span(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _index_reaching(lm) -> bool:
    """The index fingertip sits farther from the wrist than its own knuckle
    -- true for a pinch (the finger reaches out to meet the thumb), false
    for a fist (curled into the palm), so a fist can't press the mouse."""
    return _dist(lm[8], lm[0]) > _dist(lm[5], lm[0])


def _thumbs_up(lm, shape: str | None) -> bool:
    """A fist (no fingers extended) with the thumb standing up clear above
    the index knuckle -- in image coordinates, smaller y is higher."""
    if shape != "rock":
        return False
    thumb_tip, thumb_ip, thumb_mcp = lm[4], lm[3], lm[2]
    return thumb_tip.y < thumb_ip.y < thumb_mcp.y and lm[5].y - thumb_tip.y > 0.5 * _hand_scale(lm)


@dataclass(frozen=True)
class HandSample:
    """One tracked hand on one frame.
    point: midpoint between thumb tip and index tip, normalized 0-1 in the
        mirrored camera frame (so moving your hand right increases x).
    pinching: debounced thumb+index pinch state.
    shape: classify_hand()'s label, or "thumbs_up", or None.
    still: the hand is being held still (see _STILL_SPEED).
    """

    point: tuple[float, float]
    pinching: bool
    shape: str | None = None
    still: bool = True


Event = tuple[str, dict]


class HandPlaySession:
    """Per-frame logic, camera-free. step() takes this frame's hands and
    whether the pointer is over Nikki, and returns the bus events to
    publish; mouse_down and cursor_frozen say what the real mouse should be
    doing afterwards."""

    def __init__(self, mode: str = DEFAULT_MODE) -> None:
        self.mode = mode if mode in MODES else DEFAULT_MODE
        # Set while a rotate/scale/animate gesture on Nikki is in progress:
        # the swipe start for rotate/animate (reset each time a swipe
        # registers, so a long swipe steps more than once).
        self._anchor: tuple[float, float] | None = None
        self._scale_span: float | None = None  # two-hand distance when the scale pinch started
        self._scale_factor = 1.0
        self._mouse_down = False
        self._was_pinching = False
        self._held_shape: str | None = None
        self._held_streak = 0
        self._held_fired = False
        self._cooldown = 0

    @property
    def mouse_down(self) -> bool:
        """The pinch is a plain mouse press -- hold the real left button."""
        return self._mouse_down

    @property
    def cursor_frozen(self) -> bool:
        """A gesture on Nikki is in progress -- don't move the pointer."""
        return self._anchor is not None

    def set_mode(self, mode: str) -> list[Event]:
        """Like the playground, switching modes mid-pinch lets go first."""
        if mode not in MODES or mode == self.mode:
            return []
        events = self.release()
        self.mode = mode
        events.append((HAND_PLAY_MODE_EVENT, {"mode": mode}))
        return events

    def release(self) -> list[Event]:
        """Ends whatever pinch interaction is in progress."""
        events: list[Event] = []
        if self._scale_span is not None:
            events.append((HAND_PLAY_SCALE_EVENT, {"factor": self._scale_factor, "done": True}))
        self._anchor = None
        self._scale_span = None
        self._scale_factor = 1.0
        self._mouse_down = False
        return events

    def step(self, hands: Sequence[HandSample], on_target: bool = False) -> list[Event]:
        pinching = [h.point for h in hands if h.pinching]
        # Pinches need a fresh start (none on the previous frame), so a
        # pinch held through a mode switch doesn't instantly act again.
        fresh_pinch = bool(pinching) and not self._was_pinching
        self._was_pinching = bool(pinching)
        if self._cooldown:
            self._cooldown -= 1

        if self._mouse_down:
            if not pinching:
                self._mouse_down = False
            self._reset_shape()
            return []
        if self._anchor is None:
            if pinching:
                self._reset_shape()
                if fresh_pinch:
                    if self.mode == "drag" or not on_target:
                        self._mouse_down = True
                    else:
                        self._anchor = pinching[0]
                return []
            return self._step_shapes(hands)
        if self.mode == "scale":
            return self._step_scale(pinching)
        return self._step_swipe(pinching)

    def _reset_shape(self) -> None:
        self._held_shape, self._held_streak, self._held_fired = None, 0, False

    def _step_shapes(self, hands: Sequence[HandSample]) -> list[Event]:
        """Fires once per continuous, still hold of a known shape."""
        shape = next(
            (h.shape for h in hands if h.still and (h.shape == _MODE_SHAPE or h.shape in SHAPE_EVENTS)),
            None,
        )
        if shape != self._held_shape:
            self._held_shape, self._held_streak, self._held_fired = shape, 0, False
        if shape is None or self._held_fired:
            return []
        self._held_streak += 1
        if shape == _MODE_SHAPE:
            if self._held_streak < _MODE_SWITCH_FRAMES:
                return []
            self._held_fired = True
            return self.set_mode(next_mode(self.mode))
        if self._held_streak < _ACTION_HOLD_FRAMES or self._cooldown:
            return []
        self._held_fired = True
        self._cooldown = _ACTION_COOLDOWN_FRAMES
        return [(SHAPE_EVENTS[shape], {})]

    def _step_swipe(self, pinching: list[tuple[float, float]]) -> list[Event]:
        if not pinching:
            return self.release()
        anchor = self._anchor
        point = min(pinching, key=lambda p: _span(p, anchor))  # the hand that's been doing the pinching
        if self.mode == "rotate":
            dx = point[0] - anchor[0]
            if abs(dx) < _TURN_SWIPE:
                return []
            self._anchor = point
            return [(HAND_PLAY_TURN_EVENT, {"direction": 1 if dx > 0 else -1})]
        dy = point[1] - anchor[1]
        if abs(dy) < _POSE_SWIPE:
            return []
        self._anchor = point
        # Hand up (smaller y) -> next pose, same direction as the playground.
        return [(HAND_PLAY_ANIMATE_EVENT, {"step": 1 if dy < 0 else -1})]

    def _step_scale(self, pinching: list[tuple[float, float]]) -> list[Event]:
        if not pinching:
            return self.release()
        if len(pinching) < 2:
            # Back to one hand: this resize is over, but the gesture on
            # Nikki holds until the last pinch lets go.
            if self._scale_span is None:
                return []
            events = [(HAND_PLAY_SCALE_EVENT, {"factor": self._scale_factor, "done": True})]
            self._scale_span = None
            self._scale_factor = 1.0
            return events
        span = _span(pinching[0], pinching[1])
        if self._scale_span is None:
            if span >= _MIN_SCALE_SPAN:
                self._scale_span = span
                self._scale_factor = 1.0
            return []
        factor = span / self._scale_span
        if abs(factor - self._scale_factor) < _SCALE_EPSILON:
            return []
        self._scale_factor = factor
        return [(HAND_PLAY_SCALE_EVENT, {"factor": factor, "done": False})]


class _PinchDebounce:
    """Per-hand pinch state: engages after _DEBOUNCE_FRAMES consecutive
    pinched frames (gestures.py's click debounce) and lets go only after
    _RELEASE_FRAMES consecutive open ones. Asymmetric on purpose: a missed
    click is a retry, but one blurred frame dropping her mid-carry is what
    makes carrying feel broken."""

    def __init__(self) -> None:
        self.engaged = False
        self._streak = 0

    def update(self, active: bool) -> bool:
        if active == self.engaged:
            self._streak = 0
        else:
            self._streak += 1
            if self._streak >= (_DEBOUNCE_FRAMES if active else _RELEASE_FRAMES):
                self.engaged = active
                self._streak = 0
        return self.engaged


def glide_step(current: tuple[float, float], target: tuple[float, float]) -> tuple[float, float]:
    """One easing step from current toward target, landing exactly once
    within a pixel and a half so the cursor settles instead of creeping."""
    dx, dy = target[0] - current[0], target[1] - current[1]
    if abs(dx) < 1.5 and abs(dy) < 1.5:
        return target
    return current[0] + dx * _GLIDE_ALPHA, current[1] + dy * _GLIDE_ALPHA


class _PointerGlide:
    """Moves the real cursor toward a target the camera loop nudges, at
    _GLIDE_HZ instead of once per camera frame, so the pointer -- and
    Nikki, while she's carried -- glides rather than steps. Gives way to a
    physical mouse: if the cursor turns up somewhere this didn't put it,
    the target is dropped instead of dragging the cursor back."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._target: tuple[float, float] | None = None
        self._placed: tuple[int, int] | None = None  # where this last put the cursor
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        self._thread = None
        self._target = self._placed = None

    def nudge(self, dx: float, dy: float) -> None:
        with self._lock:
            if self._target is None:
                x, y = pyautogui.position()
                self._target = (float(x), float(y))
            self._target = (
                _clamp(self._target[0] + dx, _EDGE_MARGIN_PX, _SCREEN_W - _EDGE_MARGIN_PX),
                _clamp(self._target[1] + dy, _EDGE_MARGIN_PX, _SCREEN_H - _EDGE_MARGIN_PX),
            )

    def jump_by(self, dx: float, dy: float) -> None:
        """Moves the cursor right now (grab assist) -- a press issued after
        this lands on the new spot, no easing in between."""
        with self._lock:
            x, y = pyautogui.position()
            nx = int(_clamp(x + dx, _EDGE_MARGIN_PX, _SCREEN_W - _EDGE_MARGIN_PX))
            ny = int(_clamp(y + dy, _EDGE_MARGIN_PX, _SCREEN_H - _EDGE_MARGIN_PX))
            pyautogui.moveTo(nx, ny)
            self._target = (float(nx), float(ny))
            self._placed = (nx, ny)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            # time.sleep, not Event.wait: on Windows only sleep gets the
            # high-resolution timer (Python 3.11+); wait() rounds up to the
            # ~15.6 ms system tick, halving the glide rate.
            time.sleep(1 / _GLIDE_HZ)
            try:
                with self._lock:
                    if self._target is None:
                        continue
                    current = pyautogui.position()
                    if self._placed is not None and max(abs(current[0] - self._placed[0]), abs(current[1] - self._placed[1])) > 2:
                        self._target = self._placed = None  # the physical mouse moved it
                        continue
                    x, y = glide_step(current, self._target)
                    placed = (round(x), round(y))
                    if placed != tuple(current):
                        pyautogui.moveTo(*placed)
                    self._placed = placed
            except pyautogui.FailSafeException:
                with self._lock:
                    self._target = self._placed = None


def _release_mouse() -> None:
    """mouseUp that can't be refused: pyautogui's corner fail-safe rejects
    every call while the cursor sits in a corner, which would leave a
    pinch's button stuck down exactly when the user is trying to abort."""
    failsafe, pyautogui.FAILSAFE = pyautogui.FAILSAFE, False
    try:
        pyautogui.mouseUp()
    finally:
        pyautogui.FAILSAFE = failsafe


def _hand_key(multi_handedness, index: int, taken: set[str]) -> str:
    """A per-hand identity that survives across frames, for the pinch
    debounce, filters and pointer ownership -- MediaPipe's "Left"/"Right"
    label, with the index appended if both hands come back with the same
    label."""
    label = "hand"
    if multi_handedness and index < len(multi_handedness):
        label = multi_handedness[index].classification[0].label
    return label if label not in taken else f"{label}{index}"


class HandPlayController:
    """Background camera thread, same lifecycle shape as GestureController
    (start/stop/running/attach_bus/latest_frame)."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.bus: "EventBus | None" = None
        self._frame_lock = threading.Lock()
        self._last_frame = None
        self._session = HandPlaySession()
        # Mode changes from other threads (voice worker, Qt menu) are handed
        # to _run rather than applied directly, so the session is only ever
        # touched from the camera thread while it's running.
        self._mode_lock = threading.Lock()
        self._requested_mode: str | None = None
        # Written by the pet (ui_hand_play.py) from the Qt thread: (cursor is
        # on her, cursor is within grab-assist range, offset from the cursor
        # to her center in pyautogui pixels). Worked out on the Qt side,
        # where her geometry lives; the offset is converted there since a
        # scaled display puts Qt and pyautogui in different pixel units.
        self.pointer_target: tuple[bool, bool, float, float] = (False, False, 0.0, 0.0)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def mode(self) -> str:
        with self._mode_lock:
            return self._requested_mode or self._session.mode

    def attach_bus(self, bus: "EventBus") -> None:
        self.bus = bus

    def start(self, mode: str | None = None) -> None:
        if self.running:
            if mode is not None:
                self.set_mode(mode)
            return
        self._session = HandPlaySession(mode or self._session.mode)
        with self._mode_lock:
            self._requested_mode = None
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            return
        if self.running:
            with self._mode_lock:
                self._requested_mode = mode
        else:
            self._session = HandPlaySession(mode)

    def latest_frame(self):
        """Most recent processed camera frame (flipped BGR) or None -- lets
        presence.py borrow it instead of opening the camera a second time,
        same as GestureController.latest_frame()."""
        with self._frame_lock:
            return None if self._last_frame is None else self._last_frame.copy()

    def _publish(self, events: list[Event]) -> None:
        if self.bus is None:
            return
        for name, payload in events:
            self.bus.publish(name, **payload)

    def _run(self) -> None:
        with power.full_speed():
            self._run_camera()

    def _run_camera(self) -> None:
        from nikki.perception.gestures import mediapipe_installed

        if not mediapipe_installed():  # an optional extra
            self._publish([(HAND_PLAY_STOPPED_EVENT, {"reason": "no_mediapipe"})])
            return
        max_hands = 2 if self._session.mode == "scale" else 1
        hands = _make_hands(max_hands)
        cam = open_camera()
        if cam is None:
            hands.close()
            self._publish([(HAND_PLAY_STOPPED_EVENT, {"reason": "no_camera"})])
            return
        # Announced only once the camera is actually open, so a failed start
        # never tells the user to start pinching.
        self._publish([(HAND_PLAY_MODE_EVENT, {"mode": self._session.mode})])

        glide = _PointerGlide()
        glide.start()
        pinches: dict[str, _PinchDebounce] = {}
        pinch_active: dict[str, bool] = {}
        filters: dict[str, tuple[_OneEuroFilter, ...]] = {}
        last_knuckle: dict[str, tuple[float, float]] = {}
        pointer_key: str | None = None  # the hand driving the cursor
        mouse_held = False
        was_frozen = False
        settle_until = 0.0
        missing_frames = 0
        frame_count = 0
        no_hand_streak = 0
        fps_window_start = time.monotonic()
        fps_window_frames = 0
        try:
            while not self._stop_event.is_set():
                try:
                    ok, frame = cam.read()
                    if not ok:
                        # A camera that stopped delivering returns at once:
                        # without a pause this spun a CPU core at 100%.
                        time.sleep(_READ_RETRY_S)
                        continue
                    _cv = _get_cv2()
                    frame = _cv.flip(frame, 1)
                    frame_count += 1
                    if frame_count % _FRAME_CACHE_EVERY == 0:
                        with self._frame_lock:
                            self._last_frame = frame.copy()

                    with self._mode_lock:
                        requested, self._requested_mode = self._requested_mode, None
                    if requested is not None:
                        self._publish(self._session.set_mode(requested))
                    wanted_hands = 2 if self._session.mode == "scale" else 1
                    if wanted_hands != max_hands:
                        hands.close()
                        max_hands = wanted_hands
                        hands = _make_hands(max_hands)

                    if no_hand_streak >= _IDLE_HAND_FRAMES and frame_count % _IDLE_SKIP_EVERY != 0:
                        continue  # no hands for a while -- halve inference cost, same as gestures.py
                    result = hands.process(_cv.cvtColor(frame, _cv.COLOR_BGR2RGB))
                    landmark_sets = result.multi_hand_landmarks or []
                    no_hand_streak = 0 if landmark_sets else no_hand_streak + 1

                    fps_window_frames += 1
                    fps_elapsed = time.monotonic() - fps_window_start
                    if fps_elapsed >= _FPS_LOG_INTERVAL_S:
                        debug_log.log(
                            "hand_play", action="fps", inference_fps=round(fps_window_frames / fps_elapsed, 1), max_hands=max_hands
                        )
                        fps_window_start, fps_window_frames = time.monotonic(), 0

                    in_pinch = self._session.mouse_down or self._session.cursor_frozen
                    if not landmark_sets and in_pinch and missing_frames < _HAND_LOSS_GRACE_FRAMES:
                        missing_frames += 1
                        continue  # likely motion blur mid-carry -- hold everything as it is
                    missing_frames = 0

                    samples: list[HandSample] = []
                    moves: dict[str, tuple[float, float]] = {}
                    seen: list[str] = []
                    for index, hand_landmarks in enumerate(landmark_sets):
                        lm = hand_landmarks.landmark
                        key = _hand_key(result.multi_handedness, index, set(seen))
                        seen.append(key)
                        if key not in filters:  # pinch point x/y, knuckle x/y
                            filters[key] = tuple(_OneEuroFilter(**_POINT_FILTER) for _ in range(4))
                            pinches[key] = _PinchDebounce()
                        fx, fy, kx, ky = filters[key]
                        knuckle = (kx.filter(lm[5].x), ky.filter(lm[5].y))
                        previous = last_knuckle.get(key, knuckle)
                        moves[key] = (knuckle[0] - previous[0], knuckle[1] - previous[1])
                        last_knuckle[key] = knuckle
                        active = _pinch_active(pinch_active.get(key, False), _dist(lm[4], lm[8]), _hand_scale(lm)) and _index_reaching(lm)
                        pinch_active[key] = active
                        shape = vision_games.classify_hand(lm)
                        if _thumbs_up(lm, shape):
                            shape = "thumbs_up"
                        samples.append(
                            HandSample(
                                point=(fx.filter((lm[4].x + lm[8].x) / 2), fy.filter((lm[4].y + lm[8].y) / 2)),
                                pinching=pinches[key].update(active),
                                shape=shape,
                                still=math.hypot(*moves[key]) < _STILL_SPEED,
                            )
                        )
                    for key in [k for k in filters if k not in seen]:
                        # A hand that left the frame starts fresh when it returns.
                        for table in (filters, pinches, last_knuckle, pinch_active):
                            table.pop(key, None)
                    if pointer_key not in seen:
                        pointer_key = seen[0] if seen else None

                    on, near, snap_dx, snap_dy = self.pointer_target
                    self._publish(self._session.step(samples, on or near))

                    # Button first, so a press lands where the cursor was
                    # when the pinch registered.
                    if self._session.mouse_down != mouse_held:
                        mouse_held = self._session.mouse_down
                        if mouse_held:
                            if self._session.mode == "drag" and near and not on:
                                glide.jump_by(snap_dx, snap_dy)  # grab assist: land the press on her
                            pyautogui.mouseDown()
                            _click_beep(880, 40)
                        else:
                            _release_mouse()
                        settle_until = time.monotonic() + _PRESS_SETTLE_S
                    frozen = self._session.cursor_frozen
                    if frozen != was_frozen:
                        was_frozen = frozen
                        settle_until = time.monotonic() + _PRESS_SETTLE_S

                    if pointer_key is None or frozen or time.monotonic() < settle_until:
                        continue
                    dx, dy = moves[pointer_key]
                    speed = math.hypot(dx, dy)
                    if speed < _POINTER_DEADZONE:
                        continue
                    # Normalized x and y are fractions of different frame
                    # dimensions -- scale y by the frame's aspect so equal
                    # hand travel moves the cursor equally either way.
                    gain = pointer_gain(speed) * _SCREEN_W
                    glide.nudge(dx * gain, dy * gain * frame.shape[0] / frame.shape[1])
                except pyautogui.FailSafeException:
                    # The real mouse was slammed into a screen corner --
                    # pyautogui's abort gesture. Let go of everything and
                    # keep running, same recovery as gestures.py.
                    if mouse_held:
                        _release_mouse()
                        mouse_held = False
                    self._publish(self._session.release())
                    time.sleep(0.2)
        finally:
            glide.stop()
            if mouse_held:
                _release_mouse()
            cam.release()
            hands.close()
            with self._frame_lock:
                self._last_frame = None
            self._publish([(HAND_PLAY_STOPPED_EVENT, {"reason": "stopped"})])


def _make_hands(max_hands: int):
    from nikki.perception.gestures import _mediapipe

    return _mediapipe().solutions.hands.Hands(max_num_hands=max_hands, min_detection_confidence=0.7, min_tracking_confidence=0.6)
