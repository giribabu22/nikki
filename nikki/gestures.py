"""Hand-gesture mouse control via MediaPipe hand landmarks + pyautogui.

Runs as a background thread you toggle with a voice command ("start gesture
control" / "stop gesture control") rather than always-on, since while it's
running it is literally driving your OS cursor -- you don't want that fighting
your actual mouse by accident.

v5: a "virtual trackpad", not an absolute pointer. v4 tried two absolute-
mapping schemes (finger position -> screen position directly, then head
orientation -> screen position) and both had the same fundamental problem:
mapping some input's raw value to an ABSOLUTE screen position means the
cursor jumps to match that input the instant it changes, which fights a real
trackpad/mouse (whichever moved the cursor last "wins", they can't both hold
an absolute position) and can't be made both simple and precise at once --
a full range of motion has to cover the whole screen, so any position error
is unavoidably a big one.

v5 instead treats your index fingertip exactly like a physical trackpad:
frame-to-frame fingertip MOVEMENT (not position) becomes a small cursor
DELTA, added on top of wherever the OS cursor already is (read fresh each
frame -- see _run). Consequences, all deliberate:
  - Precision is tunable via _FINGER_GAIN independent of screen size, and
    small movements just produce small nudges -- there's no "whole screen in
    one sweep" requirement the way absolute mapping had.
  - It never jumps anywhere: with no hand up, or no meaningful movement, this
    module makes zero pyautogui calls, so a real trackpad/mouse works
    completely normally in between -- and even while gesture control IS
    running, deltas add onto the cursor's real live position, not some
    internally-tracked one, so the two never fight for "whose position is
    correct".
  - Crossing the whole screen still may take a couple of strokes on a slow
    move, same as lifting and repositioning a real mouse/trackpad finger --
    that's what the open-palm pause gesture is for (see below) -- but v6
    added speed-based acceleration (see _accel_multiplier) so a fast swipe
    now covers much more ground in one stroke, the same "pointer ballistics"
    curve OS trackpad drivers use: gain stays exactly as gentle as before at
    slow speeds (precise clicking unaffected) and ramps up, smoothly and
    capped, at fast ones.

Head-pose tracking (an earlier attempt at Vision-Pro-style "look to point")
is still in this module but OFF by default (see HEAD_TRACKING_ENABLED) --
real testing showed it fighting itself (jaw movement corrupting the signal,
then just being awkward to aim with even after fixing that) twice in a row.
It's kept as an opt-in rather than deleted in case a much gentler secondary
nudge is worth revisiting later; flip the flag to turn it back on.

Gestures:
  - index fingertip MOVEMENT (while hand is up)      -> nudges the cursor,
    trackpad-style (see above)
  - thumb tip + index tip pinch                      -> left click
  - thumb tip + middle tip pinch                      -> right click
  - thumb+index pinch held while moving               -> drag (mouseDown/mouseUp)
  - index+middle fingers together, moving up/down     -> scroll
  - open palm (all four fingers extended, held)       -> pause: reposition
    your hand without moving the cursor, exactly like lifting a mouse off
    the pad -- movement resumes the moment you close your hand again.
  - closed fist / finger-gun point, held               -> a spoken reaction
    (see _GESTURE_REACTION_EVENTS and reactions.py's "gesture_fist"/
    "gesture_point" table rows) -- mouse-control side effects, not just
    cosmetic flavor: every processed frame also publishes "hand_frame" on
    the bus (nikki/hand_frame.py) so other Nikki features can react to hand
    state without opening their own camera.

pyautogui's corner fail-safe stays on: slam the cursor into a screen corner
to abort if a gesture goes haywire. A FailSafeException from it is caught
per-frame (see _run) rather than left to kill the thread -- it used to crash
the whole background thread with an unhandled traceback and silently leave
state.gestures.running False with no feedback that gesture control had died.

Accuracy notes (see git history for v1-v4, the absolute-mapping versions):
  - Pinch detection is scale-invariant: fingertip distances are compared
    against a per-frame hand-size estimate (wrist-to-middle-knuckle span)
    rather than a fixed number, so a pinch reads the same whether your hand
    is close to the camera or far from it.
  - Clicks/right-clicks/pause all require a few consecutive matching frames
    (_DEBOUNCE_FRAMES / _PAUSE_DEBOUNCE_FRAMES) before firing, so one noisy
    landmark frame can't trigger or cancel anything by itself.
  - A small deadzone on the raw fingertip delta (_FINGER_DEADZONE) filters
    hand tremor so an idle hand doesn't keep nudging the cursor.
  - Every click/right-click that actually fires plays a short system beep
    (Windows only, silently skipped elsewhere) so a registered pinch and a
    missed one don't look/feel identical.
"""
from __future__ import annotations

import math
import threading
import time
from typing import TYPE_CHECKING

import cv2
import mediapipe as mp
import pyautogui

from . import vision_games
from .camera import open_camera
from .hand_frame import HAND_FRAME_EVENT, HandFrame

if TYPE_CHECKING:
    from .bus import EventBus

try:
    import winsound
except ImportError:  # non-Windows -- click feedback is a silent no-op there
    winsound = None

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0

_SCREEN_W, _SCREEN_H = pyautogui.size()
_PINCH_RATIO = 0.4  # pinch distance, as a fraction of hand size, that counts as "pinched"
_CLICK_COOLDOWN = 0.4
_DEBOUNCE_FRAMES = 3
_PAUSE_DEBOUNCE_FRAMES = 5  # slightly stricter than clicks -- an open palm mid-transition is common

# Held-shape -> reaction bridge: while gesture control is running, holding a
# shape from vision_games.classify_hand() for _GESTURE_REACTION_FRAMES
# consecutive frames publishes a one-shot bus event (see reactions.py's
# REACTIONS table for the line/animation), same debounce idea as the pause
# gesture above but edge-triggered -- fires once per continuous hold, not
# once per frame, so holding a fist doesn't spam a line every ~30ms. "paper"
# is deliberately excluded: it's already the pause gesture and gets held
# constantly during normal cursor repositioning, so reacting to it too would
# be near-continuous noise. "scissors" has no assigned reaction (not a
# meaningful desktop-control gesture on its own).
_GESTURE_REACTION_FRAMES = 8
_GESTURE_REACTION_EVENTS = {"rock": "gesture_fist", "gun": "gesture_point"}

# How often (in processed frames) GestureController.latest_frame()'s cache
# refreshes -- see its docstring. 10 frames at this loop's typical ~30fps is
# roughly a third of a second, plenty fresh for presence.py's 60s scan
# cadence, at a fraction of the copy() cost of doing it every frame.
_FRAME_CACHE_EVERY = 10

# Trackpad-style fingertip movement. _FINGER_GAIN is screen pixels of cursor
# movement per 1.0 unit of fingertip movement (a full camera-frame-width/
# height sweep) at rest speed -- deliberately gentle so small real movements
# stay precise. _FINGER_DEADZONE filters hand tremor (as a fraction of frame
# width/height) so an idle hand produces zero movement, not a slow drift.
_FINGER_GAIN = 900.0
_FINGER_DEADZONE = 0.0015

# Speed-based acceleration (pointer-ballistics style, same idea as OS trackpad
# drivers): a slow fingertip move keeps _FINGER_GAIN as-is for precise
# clicking, a fast swipe multiplies it up so crossing the whole screen no
# longer needs multiple pause-reposition-resume strokes. _ACCEL_SPEED_LOW/HIGH
# are fingertip speed in frame-fraction-per-frame (same units as raw_dx/dy);
# below LOW the multiplier is 1.0x, at/above HIGH it's the capped max, and a
# smoothstep interpolates in between so there's no sudden jump in gain that
# a single noisy frame could turn into a wild cursor throw. Multiplier is
# capped (_ACCEL_MAX_MULT) rather than scaling with speed unboundedly, for
# the same reason.
_ACCEL_SPEED_LOW = 0.004
_ACCEL_SPEED_HIGH = 0.035
_ACCEL_MIN_MULT = 1.0
_ACCEL_MAX_MULT = 3.5

# Keep the cursor a hair inside the true screen edges -- pyautogui's own
# corner fail-safe checks for the literal (0, 0)/(W-1, H-1) corners, and
# should stay reserved for "the user manually slammed it there to abort",
# not something normal tracking can trigger on its own.
_EDGE_MARGIN_PX = 4

# Off by default -- see the module docstring's "Head-pose tracking" section.
# Flip to True to re-enable the FaceMesh-driven secondary nudge.
HEAD_TRACKING_ENABLED = False
_HEAD_GAIN = 250.0  # deliberately much gentler than _FINGER_GAIN -- a secondary nudge, not primary input
_HEAD_DEADZONE = 0.004
_NOSE_TIP = 1
_EYE_MID = 168  # between the eyebrows -- stable, not jaw-dependent
_LEFT_EYE = 33
_RIGHT_EYE = 263


def _click_beep(hz: int, ms: int) -> None:
    """winsound.Beep() blocks for its full duration -- fired on a throwaway
    daemon thread so a click's feedback beep never stalls frame processing
    in the tracking loop (same non-blocking-audio pattern tts.say uses
    elsewhere, just without needing the shared queue/worker tts.py has)."""
    if winsound is None:
        return

    def _beep() -> None:
        try:
            winsound.Beep(hz, ms)
        except RuntimeError:
            pass  # no audio device -- feedback is a nice-to-have, never worth crashing over

    threading.Thread(target=_beep, daemon=True).start()


def _dist(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    """0->1 ease between edge0 and edge1, flat outside that range -- the
    standard cubic smoothstep, used so the acceleration multiplier below has
    no slope discontinuity a jittery frame could exploit into a visible
    pointer jerk."""
    t = _clamp((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _shape_hold_event(
    shape: str | None, held_shape: str | None, hold_streak: int, announced_shape: str | None
) -> tuple[str | None, int, str | None, str | None]:
    """One debounce step for the held-shape -> reaction bridge (see
    _GESTURE_REACTION_FRAMES above). Pure so the edge-trigger logic is
    testable without a camera, same reasoning as _accel_multiplier.

    Returns (new_held_shape, new_hold_streak, new_announced_shape, event) --
    event is the bus event name to publish this frame, or None. Fires at
    most once per continuous hold: announced_shape tracks the last shape
    that already got its event, so a hold past _GESTURE_REACTION_FRAMES
    doesn't keep re-firing every subsequent frame."""
    if shape == held_shape:
        hold_streak += 1
    else:
        held_shape, hold_streak = shape, 1
    event = None
    if hold_streak >= _GESTURE_REACTION_FRAMES and held_shape != announced_shape:
        event = _GESTURE_REACTION_EVENTS.get(held_shape)
        announced_shape = held_shape
    return held_shape, hold_streak, announced_shape, event


def _accel_multiplier(speed: float) -> float:
    """Fingertip speed (frame-fraction per frame, i.e. hypot(raw_dx, raw_dy))
    -> gain multiplier, from _ACCEL_MIN_MULT at rest/slow speeds up to the
    capped _ACCEL_MAX_MULT at fast-swipe speeds. See the _ACCEL_* constants'
    docstring above for the reasoning."""
    t = _smoothstep(_ACCEL_SPEED_LOW, _ACCEL_SPEED_HIGH, speed)
    return _ACCEL_MIN_MULT + (_ACCEL_MAX_MULT - _ACCEL_MIN_MULT) * t


def _head_fracs(face_lm) -> tuple[float, float]:
    """Nose-tip position relative to the point between the eyebrows,
    measured in interocular-distance units -- a scale-free offset (~0, 0
    facing the camera dead-on) that shifts as the head rotates. Only used
    when HEAD_TRACKING_ENABLED is flipped on (see module docstring). Every
    landmark used here (eyebrow midpoint, both eye corners) is rigid
    regardless of jaw/mouth movement -- an earlier version measured against
    the chin, which moves every time you talk and corrupted the signal with
    TTS-timed jitter even while the head was actually still."""
    nose, eye_mid = face_lm[_NOSE_TIP], face_lm[_EYE_MID]
    left_eye, right_eye = face_lm[_LEFT_EYE], face_lm[_RIGHT_EYE]
    scale = max(_dist(left_eye, right_eye), 1e-4)
    x_frac = (nose.x - eye_mid.x) / scale
    y_frac = (nose.y - eye_mid.y) / scale
    return x_frac, y_frac


class GestureController:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.bus: "EventBus | None" = None
        self._frame_lock = threading.Lock()
        self._last_frame = None  # cv2 BGR ndarray, or None -- see latest_frame()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def latest_frame(self):
        """The most recent camera frame this loop processed (flipped BGR,
        same orientation _run itself works in), or None if not running / no
        frame captured yet. Lets other opt-in camera consumers (see
        presence.py's opportunistic reuse) borrow a frame instead of opening
        a second cv2.VideoCapture on the same device -- most webcam drivers
        don't support two concurrent readers cleanly. Refreshed every few
        frames (see _FRAME_CACHE_EVERY in _run), not every single one, since
        the only consumer today (a 60s presence scan) doesn't need
        frame-perfect freshness and a copy() on every frame would add
        needless overhead to the cursor-tracking hot path."""
        with self._frame_lock:
            return None if self._last_frame is None else self._last_frame.copy()

    def attach_bus(self, bus: "EventBus") -> None:
        """Called once at startup (see ui.py's BrowserWorker.__init__, same
        place state.bus is attached) so _run can publish "hand_frame" without
        this module needing a bus at construction time -- GestureController
        is built in NikkiState.__init__, before the bus exists."""
        self.bus = bus

    def start(self) -> None:
        if self.running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def _publish_hand_frame(
        self,
        present: bool,
        landmarks=None,
        handedness: str | None = None,
        shape: str | None = None,
        confidence: float = 0.0,
        position: tuple[float, float] | None = None,
        velocity: tuple[float, float] | None = None,
    ) -> None:
        """No-op when no bus is attached (e.g. in unit tests, or if _run is
        ever driven standalone) -- publishing hand data is additive, never a
        requirement for gesture control itself to work."""
        if self.bus is None:
            return
        self.bus.publish(
            HAND_FRAME_EVENT,
            frame=HandFrame(
                timestamp=time.monotonic(),
                present=present,
                landmarks=landmarks,
                handedness=handedness,
                shape=shape,
                confidence=confidence,
                position=position,
                velocity=velocity,
            ),
        )

    def _run(self) -> None:
        hands = mp.solutions.hands.Hands(
            max_num_hands=1, min_detection_confidence=0.7, min_tracking_confidence=0.7
        )
        face_mesh = (
            mp.solutions.face_mesh.FaceMesh(
                max_num_faces=1, refine_landmarks=False, min_detection_confidence=0.6, min_tracking_confidence=0.6
            )
            if HEAD_TRACKING_ENABLED
            else None
        )
        cam = open_camera()

        prev_index: tuple[float, float] | None = None
        prev_head: tuple[float, float] | None = None
        dragging = False
        last_click_time = 0.0
        left_pinch_streak = 0
        right_pinch_streak = 0
        pause_streak = 0
        paused = False
        held_shape: str | None = None
        hold_streak = 0
        announced_shape: str | None = None
        frame_count = 0

        try:
            while not self._stop_event.is_set():
                try:
                    ok, frame = cam.read()
                    if not ok:
                        continue
                    frame = cv2.flip(frame, 1)

                    frame_count += 1
                    if frame_count % _FRAME_CACHE_EVERY == 0:
                        with self._frame_lock:
                            self._last_frame = frame.copy()

                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    hand_result = hands.process(rgb)

                    dx = 0.0
                    dy = 0.0

                    if face_mesh is not None:
                        face_result = face_mesh.process(rgb)
                        if face_result.multi_face_landmarks:
                            x_frac, y_frac = _head_fracs(face_result.multi_face_landmarks[0].landmark)
                            if prev_head is not None:
                                raw_dx = x_frac - prev_head[0]
                                raw_dy = y_frac - prev_head[1]
                                if abs(raw_dx) > _HEAD_DEADZONE or abs(raw_dy) > _HEAD_DEADZONE:
                                    dx += raw_dx * _HEAD_GAIN
                                    dy += raw_dy * _HEAD_GAIN
                            prev_head = (x_frac, y_frac)
                        else:
                            prev_head = None

                    if not hand_result.multi_hand_landmarks:
                        left_pinch_streak = 0
                        right_pinch_streak = 0
                        pause_streak = 0
                        paused = False
                        held_shape, hold_streak, announced_shape = None, 0, None
                        prev_index = None  # next appearance starts a fresh delta, no jump
                        if dragging:
                            pyautogui.mouseUp()
                            dragging = False
                        self._publish_hand_frame(present=False)
                    else:
                        lm = hand_result.multi_hand_landmarks[0].landmark
                        wrist, middle_mcp = lm[0], lm[9]
                        thumb, index, middle = lm[4], lm[8], lm[12]
                        shape = vision_games.classify_hand(lm)

                        was_paused = paused
                        pause_streak = pause_streak + 1 if shape == "paper" else 0
                        paused = pause_streak >= _PAUSE_DEBOUNCE_FRAMES
                        if paused != was_paused:
                            _click_beep(300, 50) if paused else _click_beep(500, 50)

                        held_shape, hold_streak, announced_shape, gesture_event = _shape_hold_event(
                            shape, held_shape, hold_streak, announced_shape
                        )
                        if gesture_event is not None and self.bus is not None:
                            self.bus.publish(gesture_event)

                        raw_dx, raw_dy = 0.0, 0.0
                        if prev_index is not None:
                            raw_dx = index.x - prev_index[0]
                            raw_dy = index.y - prev_index[1]
                            if not paused and (abs(raw_dx) > _FINGER_DEADZONE or abs(raw_dy) > _FINGER_DEADZONE):
                                gain = _FINGER_GAIN * _accel_multiplier(math.hypot(raw_dx, raw_dy))
                                dx += raw_dx * gain
                                dy += raw_dy * gain
                        # Always updated, even while paused -- that's what
                        # makes pausing a clean "lift and reposition" instead
                        # of causing one big delta the instant it releases.
                        prev_index = (index.x, index.y)

                        handedness, confidence = None, 0.0
                        if hand_result.multi_handedness:
                            classification = hand_result.multi_handedness[0].classification[0]
                            handedness, confidence = classification.label, classification.score
                        self._publish_hand_frame(
                            present=True,
                            landmarks=lm,
                            handedness=handedness,
                            shape=shape,
                            confidence=confidence,
                            position=(index.x, index.y),
                            velocity=(raw_dx, raw_dy),
                        )

                        if not paused:
                            # A per-frame "how big does the hand look right
                            # now" unit so pinch detection doesn't depend on
                            # distance from the camera.
                            hand_scale = max(_dist(wrist, middle_mcp), 1e-4)
                            pinch_threshold = hand_scale * _PINCH_RATIO
                            pinch_click = _dist(thumb, index) < pinch_threshold
                            pinch_right = _dist(thumb, middle) < pinch_threshold
                            fingers_together = _dist(index, middle) < pinch_threshold
                            now = time.monotonic()

                            left_pinch_streak = left_pinch_streak + 1 if pinch_click else 0
                            right_pinch_streak = right_pinch_streak + 1 if pinch_right else 0

                            if left_pinch_streak >= _DEBOUNCE_FRAMES:
                                if not dragging and now - last_click_time > _CLICK_COOLDOWN:
                                    pyautogui.mouseDown()
                                    dragging = True
                                    _click_beep(880, 40)
                            elif dragging:
                                pyautogui.mouseUp()
                                dragging = False
                                last_click_time = now

                            if (
                                not dragging
                                and right_pinch_streak >= _DEBOUNCE_FRAMES
                                and now - last_click_time > _CLICK_COOLDOWN
                            ):
                                pyautogui.click(button="right")
                                last_click_time = now
                                right_pinch_streak = 0
                                _click_beep(600, 60)

                            if not dragging and fingers_together:
                                scroll_delta = (0.5 - index.y) * 40
                                if abs(scroll_delta) > 1:
                                    pyautogui.scroll(int(scroll_delta))

                    if paused or (dx == 0.0 and dy == 0.0):
                        continue  # nothing to do -- leaves a real trackpad/mouse completely uncontested

                    # Read the cursor's REAL current position fresh every
                    # frame (not an internally-tracked one) so a physical
                    # trackpad/mouse moving it in between gesture nudges is
                    # never fought or overwritten -- this delta always
                    # builds on top of wherever the cursor actually is.
                    current_x, current_y = pyautogui.position()
                    target_x = _clamp(current_x + dx, _EDGE_MARGIN_PX, _SCREEN_W - _EDGE_MARGIN_PX)
                    target_y = _clamp(current_y + dy, _EDGE_MARGIN_PX, _SCREEN_H - _EDGE_MARGIN_PX)
                    pyautogui.moveTo(target_x, target_y)
                except pyautogui.FailSafeException:
                    # The cursor genuinely reached a real screen corner --
                    # pyautogui treats that as "user wants to abort", but an
                    # unhandled exception here used to kill this whole
                    # background thread silently (state.gestures.running
                    # would just go False with no feedback). Recover instead.
                    print("Gesture control: cursor hit a screen corner (fail-safe) -- recovering, still running.")
                    if dragging:
                        pyautogui.mouseUp()
                        dragging = False
                    time.sleep(0.2)  # let the physical mouse settle before resuming
        finally:
            if dragging:
                pyautogui.mouseUp()
            cam.release()
            hands.close()
            if face_mesh is not None:
                face_mesh.close()
            with self._frame_lock:
                self._last_frame = None  # stopped -- latest_frame() must not hand out a stale frame
