"""Head-steered mouse control, with hand gestures for clicks, via MediaPipe
FaceMesh + Hand landmarks + pyautogui.

Runs as a background thread you toggle with a voice command ("start gesture
control" / "stop gesture control") rather than always-on, since while it's
running it is literally driving your OS cursor -- you don't want that fighting
your actual mouse by accident.

v8 keeps v7's split -- the head steers the cursor joystick-style, the hand
does everything else -- and fixes what made v7 misbehave in use (see git
history for v1-v6, and for why finger-trackpad and absolute mappings were
each dropped from the cursor path):

  - The cursor is steered from head_pose.steering_angles(), yaw/pitch built
    from rigid landmarks only. v7 used extract_head_pose(), whose pitch sat
    on the +/-180 wrap for a face looking at the camera (a 1-degree nod read
    as a 358-degree jump and flung the cursor vertically) and whose chin/
    mouth landmarks moved the cursor every time the user talked.
  - Cursor speeds are per second, not per frame, so a slower camera or the
    idle frame skip no longer changes how fast it goes. FaceMesh runs on
    every frame; only hand inference is skipped while no hand is in view.
  - Auto-recentering only nudges the center while the head rests inside
    the deadzone -- v7 also did it during a held turn, so the cursor slowed
    to a stop mid-move and then crept backwards once the head came back.
    A brief face dropout no longer recalibrates the center either.
  - The hand: open palm pauses again (v7 had lost the gate); a fist no
    longer reads as a pinch; scroll needs two raised fingers held together
    (v7 scrolled whenever the index and middle tips were near each other,
    which a relaxed open hand and a fist both are); right-click fires once
    per pinch instead of repeating while held; a pinch lets go only after a
    few open frames and a hand that vanishes mid-drag is waited for, so one
    bad frame no longer drops a drag; the click cooldown is short enough to
    double-click; pinch geometry is measured in square units (see
    _isotropic) rather than skewed by the frame's aspect ratio.
  - Clicks land where you aimed: the cursor holds still while fingers
    close, briefly around each press/release, and while scrolling/zooming.

Gestures (left > right > zoom > scroll by priority, since closing the whole
hand brings every fingertip near the thumb at once):
  - head turn/tilt away from center, held   -> steers the cursor; further
    off-center = faster (see _head_angle_speed), back to center = stop.
    Works with no hand in view. Whatever pose tracking (re)acquires the
    face in becomes center; recenter() (voice: "recenter") resets it.
  - thumb tip + index tip pinch             -> left click; held = drag
  - thumb tip + middle tip pinch            -> right click
  - thumb tip + pinky tip pinch (other fingers up), raise/lower the hand
                                            -> zoom in/out (Ctrl+scroll)
  - index + middle raised and held together, raise/lower the hand -> scroll
    Scroll and zoom are joysticks too: the height they engage at is neutral.
  - open palm, held                         -> pause: freezes click/drag/
    scroll/zoom recognition so repositioning your hand can't misfire one;
    head steering keeps working. Resumes when the palm closes.
  - closed fist / finger-gun point, held    -> a spoken reaction (see
    _GESTURE_REACTION_EVENTS and reactions.py's "gesture_fist"/
    "gesture_point" rows).

Every processed hand frame publishes "hand_frame" on the bus (hand_frame.py)
so other Nikki features can react to hand state without opening their own
camera, and every action above also publishes a standard GestureEvent
(gesture_event.py) -- additive, the pyautogui side effects don't depend on
it. A left pinch always publishes GESTURE_DRAG_START/GESTURE_DRAG_END
(mouseDown/mouseUp is how a click is performed here); one released within
_CLICK_DURATION_S also publishes GESTURE_CLICK (T019, see
docs/hci/hand-gesture-audit.md Finding 1). Fist/finger-gun reactions
publish GESTURE_FIST/GESTURE_POINT alongside their raw "gesture_fist"/
"gesture_point" bus events (Finding 2), which stay since reactions.py's
table depends on them.

GestureController also exposes read-only lifecycle state (T021):
`drag_state` (DragState -- a held gesture doesn't fit
gesture_state.GestureState's single-step ACTION model) and
`right_click_state` (the shared GestureStateMachine, since right-click is
discrete). Purely observational; neither gates an action.

The per-frame logic lives in _update_hand()/_update_cursor(), which drive
the OS through a small mouse adapter (_OsMouse by default) -- so tests and
the dry-run overlay in scripts/gesture_diagnostics.py can feed them
synthetic or live landmarks without moving the real cursor. _run is just
the camera/MediaPipe loop around them.

pyautogui's corner fail-safe stays on: slam the cursor into a screen corner
to abort if a gesture goes haywire. A FailSafeException is caught per frame
(see _run) rather than left to kill the thread, and the mouse button and
Ctrl key are released through _without_failsafe(), since pyautogui refuses
every call -- mouseUp included -- while the cursor sits in a corner.
"""
from __future__ import annotations

from nikki.core.config import GAZE_TRACKING
import math
import threading
import time
from enum import Enum
from typing import TYPE_CHECKING, NamedTuple

from nikki.perception.camera import cv2

# mediapipe is imported the first time the camera loop builds a tracker, not
# here: importing it costs ~5 s and pulls in matplotlib (~100 MB RSS), and
# this module is imported at startup even when gesture control is off.
mp = None


def _mediapipe():
    global mp
    if mp is None:
        import mediapipe

        mp = mediapipe
    return mp


def mediapipe_installed() -> bool:
    """mediapipe is an optional extra (it pulls in jax + matplotlib, ~350 MB):
    the camera features that need it check first and say they're off,
    rather than dying on an ImportError in their thread."""
    import importlib.util

    try:
        return mp is not None or importlib.util.find_spec("mediapipe") is not None
    except (ImportError, ValueError):
        return False


from nikki.interaction.system_control import pyautogui

from nikki.core import debug_log, power
from nikki.core.config import GESTURE_CURSOR_SPEED, GESTURE_DEADZONE_DEG
from nikki.perception import fusion
from nikki.perception import face_expression
from nikki.perception.fusion import GazeMemory
from nikki.perception.gesture_tuning import GestureTuning
from nikki.perception import vision_games
from nikki.perception.camera import open_camera
from nikki.perception.gesture_confidence import gesture_confidence
from nikki.perception.gesture_state import GestureState, GestureStateMachine
from nikki.perception.gesture_event import (
    GESTURE_CLICK,
    GESTURE_DRAG_END,
    GESTURE_DRAG_START,
    GESTURE_EVENT,
    GESTURE_FIST,
    GESTURE_PAUSE,
    GESTURE_POINT,
    GESTURE_RESUME,
    GESTURE_NOD,
    GESTURE_RIGHT_CLICK,
    GESTURE_SCROLL,
    GESTURE_SHAKE,
    GESTURE_ZOOM,
    SOURCE_HAND,
    SOURCE_HEAD,
    GestureEvent,
)
from nikki.perception.head_gestures.coordinator import HeadGestureCoordinator
from nikki.perception.hand_frame import HAND_FRAME_EVENT, HandFrame
from nikki.perception import head_pose as _head_pose_mod
from nikki.perception.eyes import (
    compute_eye_state,
    compute_iris_features,
    estimate_gaze,
    GazeSmoother,
    compute_gaze_confidence,
    GazeStateMachine,
    GazeState,
    CalibrationSession,
    GazeCalibration,
    load_calibration,
    save_calibration,
    VirtualGazeCursor,
    GazeDwellDetector,
    GAZE_DWELL,
    GAZE_ENTER,
    GAZE_EXIT,
    GAZE_STABLE,
    DwellEvent,
    WinkBlinkDetector,
    WinkEvent,
)
from nikki.perception.aircursor_settings import AirCursorSettings
from nikki.perception.cursor_dwell import CursorDwellController, CursorDwellEvent
from nikki.perception.head_gestures import HeadTiltScrollController, TiltScrollEvent
from nikki.perception.mouth_gesture import MouthGestureDetector, MouthEvent
from nikki.perception.gesture_event import (
    SOURCE_EYE,
    SOURCE_FACE,
    GESTURE_GAZE_DWELL,
    GESTURE_WINK_LEFT,
    GESTURE_WINK_RIGHT,
    GESTURE_DOUBLE_BLINK,
    GESTURE_DOUBLE_CLICK,
    GESTURE_CURSOR_DWELL,
    GESTURE_EMERGENCY_PAUSE,
    GESTURE_MOUTH_OPEN,
    GESTURE_SMILE,
)

if TYPE_CHECKING:
    from nikki.core.bus import EventBus

try:
    import winsound
except ImportError:  # non-Windows -- click feedback is a silent no-op there
    winsound = None

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0

_SCREEN_W, _SCREEN_H = pyautogui.size()

# Published when the camera thread exits, with reason "stopped" (stop() was
# called), "no_camera" (it never opened) or "camera_lost" (it stopped
# delivering frames) -- so the UI can say why gesture control went quiet.
GESTURE_CONTROL_STOPPED_EVENT = "gesture_control_stopped"

# Pinch distance, as a fraction of hand size, that counts as "pinched" --
# two different ratios (a Schmitt trigger, see _pinch_active) rather than
# one fixed threshold: ENGAGE is tight so a pinch has to be deliberate to
# start, RELEASE is looser so a fingertip distance hovering right at the
# boundary (ordinary hand tremor) can't flicker a click on/off every other
# frame once it's already registered.
_PINCH_ENGAGE_RATIO = 0.48
_PINCH_RELEASE_RATIO = 0.72
# Minimum gap between one press/right-click and the next. Short on purpose:
# the engage/release debounce below already stops tremor re-clicking, and a
# longer lockout made double-clicks impossible (the second pinch's press
# landed outside the OS's double-click window, or never happened).
_CLICK_COOLDOWN = 0.1
# A left pinch released within this long of engaging is "click-shaped" --
# it also publishes GESTURE_CLICK (see the module docstring).
_CLICK_DURATION_S = 0.35
_DEBOUNCE_FRAMES = 2
# A pinch engages after _DEBOUNCE_FRAMES pinched frames but lets go only
# after _RELEASE_FRAMES open ones, and a hand that vanishes mid-drag/scroll/
# zoom (motion blur) is waited for _HAND_LOSS_GRACE_FRAMES before letting
# go -- a missed click is a retry, a drag dropped by one bad frame is not.
# Same numbers as hand_play.py, which hit the same failure modes.
_RELEASE_FRAMES = 3
_HAND_LOSS_GRACE_FRAMES = 5
# The cursor holds still this long after each press, release and
# right-click, so a click lands where it was aimed and a double-click's two
# presses land on the same spot.
_PRESS_SETTLE_S = 0.15
# T020: GestureEvent.confidence for pinch-based gestures used to just be
# MediaPipe's handedness classification score (a "which hand is this"
# signal, not "how sure are we this gesture is real") -- see
# docs/hci/hand-gesture-audit.md Finding 3/T020.1. These feed the shared
# gesture_confidence.gesture_confidence() blend instead. Purely a
# confidence INPUT -- neither changes what makes a pinch/click/drag
# actually fire (T020.3).
_CONFIDENCE_TARGET_FRAMES = _DEBOUNCE_FRAMES
# A fingertip moving faster than this (normalized 0-1 frame-units per
# frame) between consecutive frames scores as "unstable" -- roughly a
# fingertip covering 5%+ of the frame width in a single frame, well
# beyond ordinary tremor while holding a pinch still.
_CONFIDENCE_MAX_VELOCITY = 0.05
_PAUSE_DEBOUNCE_FRAMES = 5  # slightly stricter than clicks -- an open palm mid-transition is common

# Scroll and zoom are joysticks like the head: the hand's height when the
# gesture engages is neutral, and raising/lowering it from there scrolls or
# zooms at a rate that eases up with the distance (frame-height units).
_HAND_JOY_DEADZONE = 0.03
_HAND_JOY_FULL = 0.20
_SCROLL_MAX_UNITS_S = 1200.0  # wheel units/sec at full deflection (120 units = one notch)
_ZOOM_MAX_UNITS_S = 360.0
# Zoom is sent in whole notches -- plenty of apps ignore partial Ctrl+wheel
# deltas, while partial plain-scroll deltas are what make scrolling smooth.
_WHEEL_NOTCH = 120
_MAX_HAND_DT = 0.1  # a longer gap between hand frames (a stall) isn't scrolled through

# Held-shape -> reaction bridge: while gesture control is running, holding a
# shape from vision_games.classify_hand() for _GESTURE_REACTION_FRAMES
# consecutive frames publishes a one-shot bus event (see reactions.py's
# REACTIONS table for the line/animation), same debounce idea as the pause
# gesture above but edge-triggered -- fires once per continuous hold, not
# once per frame, so holding a fist doesn't spam a line every ~30ms. "paper"
# is deliberately excluded: it's already the pause gesture and gets held
# constantly during normal cursor repositioning, so reacting to it too would
# be near-continuous noise. "scissors" has no assigned reaction (it's the
# scroll shape).
_GESTURE_REACTION_FRAMES = 8
_GESTURE_REACTION_EVENTS = {"rock": "gesture_fist", "gun": "gesture_point"}
# Maps the raw bus event names above to a standard GestureEvent constant --
# _shape_hold_event's raw "gesture_fist"/"gesture_point" bus events predate
# GestureEvent and stay as-is (reactions.py's table depends on them
# unchanged); this lets the hand logic ALSO publish a GestureEvent for the
# same occurrence (T019, see docs/hci/hand-gesture-audit.md Finding 2).
_GESTURE_REACTION_TO_GESTURE_EVENT = {"gesture_fist": GESTURE_FIST, "gesture_point": GESTURE_POINT}

# How often (in processed frames) GestureController.latest_frame()'s cache
# refreshes -- see its docstring. 10 frames at this loop's typical ~30fps is
# roughly a third of a second, plenty fresh for presence.py's 60s scan
# cadence, at a fraction of the copy() cost of doing it every frame.
_FRAME_CACHE_EVERY = 10

# Once no hand has been seen for this many consecutive frames, hand
# inference only runs on every _IDLE_SKIP_EVERY-th frame -- there's no hand
# to track, so the full-rate cost is wasted CPU. FaceMesh still runs every
# frame since it steers the cursor, and full-rate hand inference resumes the
# instant a hand reappears in a processed frame.
_IDLE_HAND_FRAMES = 20
_IDLE_SKIP_EVERY = 2

# How often the background gesture thread logs its own throughput (see
# debug_log.py) -- once every few seconds, never per-frame; logging inside
# a ~30fps loop on every iteration would itself become a meaningful CPU/IO
# cost and defeat the point of measuring performance.
_FPS_LOG_INTERVAL_S = 5.0

# Keep the cursor a hair inside the true screen edges -- pyautogui's own
# corner fail-safe checks for the literal (0, 0)/(W-1, H-1) corners, and
# should stay reserved for "the user manually slammed it there to abort",
# not something normal tracking can trigger on its own.
_EDGE_MARGIN_PX = 4

# Camera robustness: right after another camera user (a presence scan, hand
# play, a camera game) lets go, the device can take a moment to free up, so
# opening is retried briefly; and a camera that stops delivering frames
# (unplugged, grabbed by another app) ends the thread instead of spinning a
# CPU core on failed reads forever.
_CAMERA_OPEN_ATTEMPTS = 3
_CAMERA_RETRY_S = 0.5
_MAX_READ_FAILURES = 60
_READ_RETRY_S = 0.03
# M8: when the camera stops delivering frames (unplugged, taken by another
# app), keep trying to reopen it this long before giving up.
_RECOVERY_WINDOW_S = 60.0
_RECOVERY_RETRY_S = 2.0

# M8: two faces in view for this many frames in a row pauses all control
# (head steering, clicks, nod answers) -- a bystander must never drive the
# cursor; this many single-face frames resumes it. The asymmetry keeps a
# one-frame double detection from flickering control off and on.
_CROWD_ENTER_FRAMES = 3
_CROWD_EXIT_FRAMES = 15


def _crowd_step(crowded: bool, multi_streak: int, single_streak: int, faces: int) -> tuple[bool, int, int]:
    """Pure hysteresis for the multiple-people guard: returns the new
    (crowded, multi_streak, single_streak)."""
    if faces > 1:
        multi_streak, single_streak = multi_streak + 1, 0
    else:
        multi_streak, single_streak = 0, single_streak + 1
    if not crowded and multi_streak >= _CROWD_ENTER_FRAMES:
        crowded = True
    elif crowded and single_streak >= _CROWD_EXIT_FRAMES:
        crowded = False
    return crowded, multi_streak, single_streak

# ── Head joystick ────────────────────────────────────────────────────────────
# Head POSITION relative to a calibrated center drives cursor VELOCITY.
# Angles come from head_pose.steering_angles() on the mirrored frame:
# positive yaw = face toward the image's left edge = the user turning to
# THEIR left (cursor left, so -1); positive pitch = looking up (cursor up,
# i.e. negative screen y, so -1).
_YAW_SIGN: float = -1.0
_PITCH_SIGN: float = -1.0

# Inside this cone (per axis) the cursor stops completely -- comfortably
# above the estimator's at-rest jitter, so a still head is a still cursor.
_HEAD_DEADZONE_DEG: float = GESTURE_DEADZONE_DEG

# Speed curve: zero at the deadzone edge, _HEAD_MAX_SPEED at _HEAD_MAX_DEG
# and beyond. The exponent > 1 keeps small turns slow enough to land on a
# small button while a big turn still crosses the screen in a couple of
# seconds -- with a fast top speed, a curve that rises steeply off the
# deadzone (exponent < 1) makes fine aiming impossible.
_HEAD_MAX_DEG: float = 18.0
_HEAD_CURVE_POWER: float = 1.7
_HEAD_MAX_SPEED: float = 1000.0 * GESTURE_CURSOR_SPEED  # px/sec


def apply_tuning(speed_factor: float, deadzone_deg: float) -> None:
    """M8: per-user sensitivity (gesture_tuning.py). The speed curve reads
    these module values on every frame, so a change takes effect on the
    next one -- no restart."""
    global _HEAD_MAX_SPEED, _HEAD_DEADZONE_DEG
    _HEAD_MAX_SPEED = 1000.0 * GESTURE_CURSOR_SPEED * speed_factor
    _HEAD_DEADZONE_DEG = deadzone_deg
_PRECISION_SPEED_SCALE: float = 0.3  # precision mode's fraction of every speed

# The velocity eases toward its target with this time constant (smooth
# start, no lurch) and snaps to zero on re-entering the deadzone (a crisp
# stop on the target).
_RAMP_TAU_S: float = 0.15
_CALIBRATION_FRAMES = 8  # frames averaged into the center on face (re)acquire
# While the head rests (inside the deadzone, turning slower than
# _REST_SPEED_DEG_S) the center drifts toward it with this time constant,
# following slow posture changes so they don't slowly push the head out of
# the deadzone. Never during a held turn -- that's the user steering.
_RECENTER_TAU_S: float = 2.0
_REST_SPEED_DEG_S: float = 30.0
_FACE_LOSS_GRACE_FRAMES = 10  # a face missing for longer than this recalibrates on return
_NOMINAL_DT = 1.0 / 30.0  # frame time assumed when no timestamp is given
_MAX_DT = 0.1  # a longer stall isn't integrated into one giant cursor jump

# ── One Euro Filter (head) ───────────────────────────────────────────────────
_OEF_HEAD_FREQ: float = 30.0
_OEF_HEAD_MIN_CUTOFF: float = 0.8   # Hz -- tight at-rest smoothing
_OEF_HEAD_BETA: float = 0.8         # speed coeff (per deg/s) -- opens the cutoff on turns

# MediaPipe hand landmark indices.
_WRIST = 0
_THUMB_TIP = 4
_INDEX_MCP, _INDEX_TIP = 5, 8
_MIDDLE_MCP, _MIDDLE_TIP = 9, 12
_RING_MCP, _RING_TIP = 13, 16
_PINKY_TIP = 20

_CLICK_HZ = 880
_CLICK_MS = 40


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


def _without_failsafe(action, *args) -> None:
    """Run a pyautogui call that must not be refused: the corner fail-safe
    rejects every call while the cursor sits in a corner, which would leave
    a pinch's mouse button or zoom's Ctrl stuck down exactly when the user
    is trying to abort (same idea as hand_play.py's _release_mouse)."""
    failsafe, pyautogui.FAILSAFE = pyautogui.FAILSAFE, False
    try:
        action(*args)
    finally:
        pyautogui.FAILSAFE = failsafe


class _OsMouse:
    """The real cursor, buttons and keys, via pyautogui -- what
    GestureController drives unless it's handed a stand-in with the same
    methods (tests, the dry-run diagnostics overlay)."""

    def move_by(self, dx: int, dy: int) -> None:
        # Read the cursor's REAL position fresh every time so a physical
        # mouse moving it in between is never fought or overwritten.
        x, y = pyautogui.position()
        pyautogui.moveTo(
            _clamp(x + dx, _EDGE_MARGIN_PX, _SCREEN_W - _EDGE_MARGIN_PX),
            _clamp(y + dy, _EDGE_MARGIN_PX, _SCREEN_H - _EDGE_MARGIN_PX),
        )

    def position(self) -> tuple[int, int]:
        x, y = pyautogui.position()
        return int(x), int(y)

    def move_to(self, x: int, y: int) -> None:
        """M7: jump to where you looked, inside the same edge margin move_by
        keeps (pyautogui's corner fail-safe stays reachable only by hand)."""
        pyautogui.moveTo(
            _clamp(x, _EDGE_MARGIN_PX, _SCREEN_W - _EDGE_MARGIN_PX),
            _clamp(y, _EDGE_MARGIN_PX, _SCREEN_H - _EDGE_MARGIN_PX),
        )

    def press(self) -> None:
        pyautogui.mouseDown()

    def release(self) -> None:
        _without_failsafe(pyautogui.mouseUp)

    def right_click(self) -> None:
        pyautogui.click(button="right")

    def double_click(self) -> None:
        pyautogui.doubleClick()

    def scroll(self, units: int) -> None:
        pyautogui.scroll(units)

    def hold_ctrl(self, held: bool) -> None:
        if held:
            pyautogui.keyDown("ctrl")
        else:
            _without_failsafe(pyautogui.keyUp, "ctrl")


class _Point(NamedTuple):
    x: float
    y: float
    z: float = 0.0


def _isotropic(lm, aspect: float) -> list[_Point]:
    """Landmarks with y rescaled into x's units (aspect = frame height /
    width). MediaPipe normalizes x by the frame's width and y by its
    height, so on a 4:3 frame the same physical distance reads 1.33x longer
    vertically (1.78x on 16:9) -- enough to skew every pinch-ratio threshold
    with how the hand happens to be turned. z is already on x's scale."""
    return [_Point(p.x, p.y * aspect, getattr(p, "z", 0.0)) for p in lm]


def _dist(a, b) -> float:
    """Euclidean distance between two landmarks. Automatically uses 3-D
    coordinates (x, y, z) if z is present on the landmarks, falling back
    gracefully to 2-D (x, y) for synthetic 2-D test landmarks."""
    z_a = getattr(a, "z", 0.0)
    z_b = getattr(b, "z", 0.0)
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (z_a - z_b) ** 2)


def _hand_scale(lm) -> float:
    """3-D structural scale: average of palm length (wrist to middle MCP)
    and palm width (index MCP to pinky MCP). Invariant to hand tilt and
    camera perspective foreshortening."""
    palm_len = _dist(lm[0], lm[9])
    palm_width = _dist(lm[5], lm[17])
    return max((palm_len + palm_width) * 0.5, 1e-4)


def _reaching(lm, tip: int, knuckle: int) -> bool:
    """The fingertip sits farther from the wrist than its own base knuckle
    -- true for a finger reaching out (raised, or meeting the thumb in a
    pinch), false for one curled into a fist, so a fist can't press the
    mouse (same check as hand_play.py's _index_reaching)."""
    return _dist(lm[tip], lm[_WRIST]) > _dist(lm[knuckle], lm[_WRIST])


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    """0->1 ease between edge0 and edge1, flat outside that range -- the
    standard cubic smoothstep, used so a rate ramp has no slope
    discontinuity a jittery frame could exploit into a visible jerk."""
    t = _clamp((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _joystick_rate(offset: float, max_rate: float) -> float:
    """Signed hand offset from where scroll/zoom engaged (frame-height
    units, positive = raised) -> signed rate: zero inside
    _HAND_JOY_DEADZONE, easing up to max_rate at _HAND_JOY_FULL. Pure."""
    magnitude = abs(offset)
    if magnitude <= _HAND_JOY_DEADZONE:
        return 0.0
    return math.copysign(_smoothstep(_HAND_JOY_DEADZONE, _HAND_JOY_FULL, magnitude) * max_rate, offset)


def _shape_hold_event(
    shape: str | None, held_shape: str | None, hold_streak: int, announced_shape: str | None
) -> tuple[str | None, int, str | None, str | None]:
    """One debounce step for the held-shape -> reaction bridge (see
    _GESTURE_REACTION_FRAMES above). Pure so the edge-trigger logic is
    testable without a camera.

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


def _is_click_duration(hold_duration: float) -> bool:
    """True if a left pinch held for `hold_duration` seconds (engage to
    release) is "click-shaped" rather than a real drag -- see
    _CLICK_DURATION_S. Pure so it's testable without a camera."""
    return hold_duration <= _CLICK_DURATION_S


def _pinch_active(prev_active: bool, dist: float, hand_scale: float) -> bool:
    """Schmitt-trigger pinch detection: a tight _PINCH_ENGAGE_RATIO to START
    counting as pinched, a looser _PINCH_RELEASE_RATIO to STOP once already
    pinched. Without this gap, a fingertip distance hovering right at a
    single fixed threshold flickers the pinch on/off every other frame from
    ordinary hand tremor, which reads as an unreliable click/drag. Pure so
    tests can drive it without a camera."""
    ratio = _PINCH_RELEASE_RATIO if prev_active else _PINCH_ENGAGE_RATIO
    return dist < hand_scale * ratio


def _pinch_reading(prev_active: bool, dist: float, hand_scale: float, may_engage: bool) -> bool:
    """_pinch_active, plus conditions that only gate STARTING a pinch
    (finger disambiguation, the fist guard). Once a pinch is on, only the
    hysteresis decides when it ends, so a drag isn't dropped because a
    neighbouring finger drifted mid-hold. Pure."""
    return _pinch_active(prev_active, dist, hand_scale) and (prev_active or may_engage)


def _pinch_detection_score(dist: float, hand_scale: float) -> float:
    """0-1 geometric "how pinched is this" score, derived from the same
    dist/hand_scale ratio _pinch_active's Schmitt trigger already uses --
    1.0 at zero distance (fingertips touching), 0.0 at/beyond
    _PINCH_ENGAGE_RATIO (the boundary _pinch_active itself requires to
    START counting as pinched). This is a SCORE, not a gate -- it never
    decides whether a pinch is active (T020.3). Pure."""
    if hand_scale <= 0:
        return 0.0
    return _clamp(1.0 - dist / (hand_scale * _PINCH_ENGAGE_RATIO), 0.0, 1.0)


def _pinch_confidence(dist: float, hand_scale: float, streak_frames: int, velocity: tuple[float, float]) -> float:
    """Blended 0-1 confidence for a pinch-based gesture (click/drag/
    right-click/zoom/scroll), replacing the MediaPipe handedness score
    gestures.py used to report here (T020, see
    docs/hci/hand-gesture-audit.md Finding 3) with three real signals:
    how tightly pinched the fingertips currently are
    (_pinch_detection_score), how long the pinch has been held relative
    to the debounce target (_CONFIDENCE_TARGET_FRAMES), and how still the
    fingertip is (_CONFIDENCE_MAX_VELOCITY). Pure."""
    detection = _pinch_detection_score(dist, hand_scale)
    return gesture_confidence(detection, streak_frames, _CONFIDENCE_TARGET_FRAMES, velocity, _CONFIDENCE_MAX_VELOCITY)


def _shape_confidence(detection: float, hold_streak: int, velocity: tuple[float, float]) -> float:
    """Blended 0-1 confidence for a held-shape reaction (fist/point).
    Unlike pinch gestures there's no pinch-distance geometry to derive a
    detection score from (vision_games.classify_hand() returns only a
    shape label, no soft score) -- `detection` here is MediaPipe's own
    handedness classification score instead: a legitimate "how confident
    is this a real, correctly-tracked hand" signal on its own. Pure."""
    return gesture_confidence(detection, hold_streak, _GESTURE_REACTION_FRAMES, velocity, _CONFIDENCE_MAX_VELOCITY)


class _Pinch:
    """One pinch gesture's state across frames: `raw` is this frame's
    _pinch_reading, `streak` how many consecutive frames it's been on, and
    `engaged` the debounced version the actions follow -- on after
    _DEBOUNCE_FRAMES pinched frames, off only after _RELEASE_FRAMES open
    ones (see those constants for why it's asymmetric)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.raw = False
        self.engaged = False
        self.streak = 0
        self._open_streak = 0

    def update(self, raw: bool) -> bool:
        self.raw = raw
        if raw:
            self.streak += 1
            self._open_streak = 0
            if self.streak >= _DEBOUNCE_FRAMES:
                self.engaged = True
        else:
            self.streak = 0
            self._open_streak += 1
            if self._open_streak >= _RELEASE_FRAMES:
                self.engaged = False
        return self.engaged


class DragState(str, Enum):
    """Left-pinch interaction lifecycle (T021): IDLE -> CANDIDATE (a left
    pinch is engaged and building its debounce streak, not yet confirmed)
    -> DRAGGING (mouseDown is active) -> COOLDOWN (just released, inside
    _CLICK_COOLDOWN) -> IDLE.

    Deliberately NOT the shared gesture_state.GestureState (IDLE/TRACKING/
    TARGETING/READY/ACTION/COOLDOWN): that machine models ACTION as a
    single momentary step (see its own docstring -- confidence crossing
    EXECUTE fires ACTION for exactly one step, then COOLDOWN), which fits
    a discrete click/right-click well but not a HELD gesture like drag,
    which stays "active" for an arbitrary number of frames between
    DRAG_START and DRAG_END. See docs/hci/hand-gesture-audit.md T021. This
    is a purely observational readout of the drag/pinch/cooldown state the
    hand logic already tracks -- it never gates when mouseDown/mouseUp fire
    (same T020.3 discipline)."""

    IDLE = "IDLE"
    CANDIDATE = "CANDIDATE"
    DRAGGING = "DRAGGING"
    COOLDOWN = "COOLDOWN"


def _drag_state(
    dragging: bool, left_pinch_active: bool, left_pinch_streak: int, now: float, last_click_time: float
) -> DragState:
    """Pure classification of the current left-pinch lifecycle state -- see
    DragState's docstring. Order matters: DRAGGING takes priority (an
    active drag is unambiguous), then COOLDOWN (the post-release lockout
    _CLICK_COOLDOWN enforces for re-firing), then CANDIDATE (a pinch is
    building toward the debounce threshold), else IDLE."""
    if dragging:
        return DragState.DRAGGING
    if now - last_click_time <= _CLICK_COOLDOWN:
        return DragState.COOLDOWN
    if left_pinch_active and left_pinch_streak > 0:
        return DragState.CANDIDATE
    return DragState.IDLE


def _smooth_delta(
    prev: tuple[float, float] | None, raw: tuple[float, float], alpha: float = 0.55
) -> tuple[float, float]:
    """Exponential moving average of a raw per-frame (x, y) reading. Not
    used by the tracking loop any more (_OneEuroFilter replaced it); kept
    as the documented convention head_motion_history.py's smoothing
    follows. Pure."""
    if prev is None:
        return raw
    return (
        alpha * raw[0] + (1 - alpha) * prev[0],
        alpha * raw[1] + (1 - alpha) * prev[1],
    )


class _OneEuroFilter:
    """Adaptive low-pass filter for pointer / pose data (the '1€ filter',
    Casiez et al. 2012). Adapts its cutoff frequency to signal speed so a
    still signal gets heavy jitter-rejection (low cutoff) while a fast
    move passes through with minimal added latency (high cutoff) -- a
    fixed-alpha EMA can only optimise for one or the other.

    Parameters
    ----------
    freq      : expected sample rate in Hz (default 30) -- used when
                filter() isn't given timestamps.
    min_cutoff: cutoff Hz at zero speed -- lower = more smoothing at rest.
    beta      : speed coefficient -- higher = cutoff rises faster with speed,
                making fast moves more responsive. Tune per signal.
    d_cutoff  : cutoff for the derivative EMA (default 1 Hz is standard).

    Call filter(x) each frame with the raw scalar -- with a timestamp
    (seconds) when frames don't arrive at a steady `freq`, which is the
    norm for a camera loop doing heavy inference. Call reset() when the
    signal is lost and reacquired so stale state doesn't corrupt the first
    good frame's derivative.
    """

    def __init__(
        self,
        freq: float = 30.0,
        min_cutoff: float = 1.0,
        beta: float = 0.007,
        d_cutoff: float = 1.0,
    ) -> None:
        self._freq = freq
        self._min_cutoff = min_cutoff
        self._beta = beta
        self._d_cutoff = d_cutoff
        self._x: float | None = None
        self._dx: float = 0.0
        self._t: float | None = None

    @staticmethod
    def _alpha(cutoff: float, freq: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau * freq)

    def filter(self, x: float, timestamp: float | None = None) -> float:
        """Return the filtered value for the current sample `x`."""
        freq = self._freq
        if timestamp is not None:
            if self._t is not None and timestamp > self._t:
                freq = 1.0 / (timestamp - self._t)
            self._t = timestamp
        if self._x is None:
            self._x = x
            return x
        dx = (x - self._x) * freq
        alpha_d = self._alpha(self._d_cutoff, freq)
        self._dx = alpha_d * dx + (1.0 - alpha_d) * self._dx
        cutoff = self._min_cutoff + self._beta * abs(self._dx)
        alpha = self._alpha(cutoff, freq)
        self._x = alpha * x + (1.0 - alpha) * self._x
        return self._x

    def reset(self) -> None:
        """Discard history -- call when the tracked signal is lost."""
        self._x = None
        self._dx = 0.0
        self._t = None


def _head_angle_speed(angle_deg: float, max_speed: float | None = None) -> float:
    """Signed head offset from center (degrees) -> signed cursor speed in
    px/sec: zero inside _HEAD_DEADZONE_DEG, rising along a power curve
    (_HEAD_CURVE_POWER) to `max_speed` at _HEAD_MAX_DEG, capped beyond.
    Pure, camera-free, testable."""
    if max_speed is None:
        max_speed = _HEAD_MAX_SPEED
    magnitude = abs(angle_deg)
    if magnitude <= _HEAD_DEADZONE_DEG:
        return 0.0
    t = _clamp((magnitude - _HEAD_DEADZONE_DEG) / (_HEAD_MAX_DEG - _HEAD_DEADZONE_DEG), 0.0, 1.0)
    return math.copysign(t ** _HEAD_CURVE_POWER * max_speed, angle_deg)


class _HeadCursorController:
    """Virtual joystick cursor controller driven by head yaw/pitch angles.

    Encapsulates the entire head-steering pipeline in one place, keeping
    the camera loop clean and making the control model independently
    testable without a camera, MediaPipe, or pyautogui.

    Control model
    ─────────────
    Head POSITION (relative to a calibrated center) drives cursor VELOCITY
    -- not raw delta per frame. This is a joystick, not a mouse:

        head centered         → cursor stops (velocity = 0)
        head slightly right   → cursor creeps right
        head further right    → cursor moves faster right
        head fully right      → cursor at max speed right
        head back to center   → cursor stops

    Pipeline (in order)
    ───────────────────
    raw yaw/pitch (degrees)
        ↓ One Euro filter (adaptive low-pass: tight at rest, responsive on turns)
        ↓ center calibration (average of the first frames after (re)acquire)
        ↓ subtract center; while resting inside the deadzone, ease the center
          toward the rest pose (never during a held turn)
        ↓ per-axis deadzone gate (inside → velocity and remainder zeroed)
        ↓ speed curve (_head_angle_speed, px/sec, × precision scale)
        ↓ velocity ramp (time-constant ease toward the target speed)
        ↓ × dt, sub-pixel accumulator (carry fractional px across frames)
        ↓ (move_x, move_y) integers for the cursor

    Usage
    ─────
        ctrl = _HeadCursorController()
        move_x, move_y = ctrl.update(yaw_deg, pitch_deg, now)  # each frame
        ctrl.halt()        # hold the cursor still this frame
        ctrl.recenter()    # current pose becomes center
        ctrl.reset()       # face lost: start over completely
        ctrl.set_precision(True)
    """

    def __init__(self) -> None:
        self._oef_yaw = _OneEuroFilter(_OEF_HEAD_FREQ, _OEF_HEAD_MIN_CUTOFF, _OEF_HEAD_BETA)
        self._oef_pitch = _OneEuroFilter(_OEF_HEAD_FREQ, _OEF_HEAD_MIN_CUTOFF, _OEF_HEAD_BETA)
        self._precision: bool = False
        self.reset()

    # ── Public API ────────────────────────────────────────────────────────

    def set_precision(self, on: bool) -> None:
        """Toggle precision mode: every speed scaled by
        _PRECISION_SPEED_SCALE for small-button work."""
        self._precision = on

    @property
    def precision(self) -> bool:
        return self._precision

    @property
    def offsets(self) -> tuple[float, float] | None:
        """(yaw, pitch) degrees from center as of the last update, or None
        while (re)calibrating."""
        return self._offsets

    def reset(self) -> None:
        """Discard all state, filter history included. Call when the face is
        lost so the next face-acquire starts from a clean calibration."""
        self._oef_yaw.reset()
        self._oef_pitch.reset()
        self._last_t: float | None = None
        self._prev_f: tuple[float, float] | None = None
        self.recenter()

    def recenter(self) -> None:
        """Make the pose of the next few frames the new center, keeping the
        filter history (the head is still being tracked)."""
        self._center_yaw: float | None = None
        self._center_pitch: float | None = None
        self._calib_count: int = 0
        self._calib_yaw_sum: float = 0.0
        self._calib_pitch_sum: float = 0.0
        self._offsets: tuple[float, float] | None = None
        self.halt()

    def halt(self) -> None:
        """Stop dead: zero the velocity and the sub-pixel remainder, so the
        cursor resumes from rest once it's allowed to move again."""
        self._vel_x: float = 0.0
        self._vel_y: float = 0.0
        self._frac_x: float = 0.0
        self._frac_y: float = 0.0

    def update(self, yaw_deg: float, pitch_deg: float, now: float | None = None) -> tuple[int, int]:
        """Process one frame's head angles and return the (move_x, move_y)
        integer pixel delta to apply to the cursor. `now` is the frame's
        timestamp in seconds; without one a steady _NOMINAL_DT is assumed."""
        if now is None or self._last_t is None:
            dt = _NOMINAL_DT
        else:
            dt = _clamp(now - self._last_t, 0.0, _MAX_DT)
        self._last_t = now

        f_yaw = self._oef_yaw.filter(yaw_deg, now)
        f_pitch = self._oef_pitch.filter(pitch_deg, now)
        prev, self._prev_f = self._prev_f, (f_yaw, f_pitch)

        # Multi-frame calibration on (re)acquire, so a single noisy frame
        # or the motion of sitting down doesn't become the center.
        if self._center_yaw is None:
            self._calib_yaw_sum += f_yaw
            self._calib_pitch_sum += f_pitch
            self._calib_count += 1
            if self._calib_count >= _CALIBRATION_FRAMES:
                self._center_yaw = self._calib_yaw_sum / self._calib_count
                self._center_pitch = self._calib_pitch_sum / self._calib_count
            return (0, 0)

        offset_yaw = f_yaw - self._center_yaw
        offset_pitch = f_pitch - self._center_pitch
        self._offsets = (offset_yaw, offset_pitch)

        resting = abs(offset_yaw) <= _HEAD_DEADZONE_DEG and abs(offset_pitch) <= _HEAD_DEADZONE_DEG
        if resting and prev is not None and dt > 0:
            turn_speed = math.hypot(f_yaw - prev[0], f_pitch - prev[1]) / dt
            if turn_speed < _REST_SPEED_DEG_S:
                follow = 1.0 - math.exp(-dt / _RECENTER_TAU_S)
                self._center_yaw += follow * offset_yaw
                self._center_pitch += follow * offset_pitch

        max_speed = _HEAD_MAX_SPEED * (_PRECISION_SPEED_SCALE if self._precision else 1.0)
        ramp = 1.0 - math.exp(-dt / _RAMP_TAU_S)

        # Independent per-axis gating, so a horizontal turn doesn't drag in
        # vertical wobble and vice versa.
        if abs(offset_yaw) <= _HEAD_DEADZONE_DEG:
            self._vel_x = self._frac_x = 0.0
        else:
            self._vel_x += ramp * (_head_angle_speed(offset_yaw, max_speed) * _YAW_SIGN - self._vel_x)
        if abs(offset_pitch) <= _HEAD_DEADZONE_DEG:
            self._vel_y = self._frac_y = 0.0
        else:
            self._vel_y += ramp * (_head_angle_speed(offset_pitch, max_speed) * _PITCH_SIGN - self._vel_y)

        self._frac_x += self._vel_x * dt
        self._frac_y += self._vel_y * dt
        move_x = int(self._frac_x)
        move_y = int(self._frac_y)
        self._frac_x -= move_x
        self._frac_y -= move_y
        return (move_x, move_y)


class GestureController:
    def __init__(self, mouse=None, state=None) -> None:
        self.state = state
        self._head_coordinator = HeadGestureCoordinator()
        # Your smile, from the same FaceMesh landmarks (face_expression.py).
        self._expressions = face_expression.ExpressionTracker()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.bus: "EventBus | None" = None
        self._frame_lock = threading.Lock()
        self._last_frame = None  # cv2 BGR ndarray, or None -- see latest_frame()
        self._mouse = mouse if mouse is not None else _OsMouse()
        self._head_controller = _HeadCursorController()
        self._recenter_requested = threading.Event()
        self._gaze_smoother = GazeSmoother()
        self._gaze_state_machine = GazeStateMachine()
        self._gaze_calibration = load_calibration()  # saved by a previous calibration (M5)
        self._calibration_session: CalibrationSession | None = None
        self._gaze_memory = GazeMemory()  # M7: steady gaze + dwells, for fusion
        # M8: the user's saved cursor speed / still zone.
        a11y = getattr(state, 'accessibility', None)
        self._large_target = bool(getattr(a11y, 'large_target', False)) if a11y is not None else False
        self._tuning = GestureTuning()
        apply_tuning(self._tuning.speed_factor, self._tuning.deadzone_deg)
        # M8: multiple-people guard (see _crowd_step) and live stats for the
        # debug HUD.
        self._crowded = False
        self._multi_streak = 0
        self._single_streak = 0
        self.stats = {"fps": 0.0, "step_ms": 0.0, "faces": 0}
        self._virtual_gaze_cursor = VirtualGazeCursor(_SCREEN_W, _SCREEN_H)
        self._gaze_dwell_detector = GazeDwellDetector()
        # Camera-based AirCursor hands-free interactions
        self.aircursor_settings = AirCursorSettings()
        self._wink_blink_detector = WinkBlinkDetector(self.aircursor_settings)
        self._cursor_dwell_controller = CursorDwellController(self.aircursor_settings)
        self._tilt_scroll_controller = HeadTiltScrollController(self.aircursor_settings)
        self._mouth_detector = MouthGestureDetector(self.aircursor_settings)
        self._tracking_paused_by_gesture = False
        self._sim_cursor_pos: tuple[int, int] = (_SCREEN_W // 2, _SCREEN_H // 2)
        self._reset_tracking()

    def attach_state(self, state) -> None:
        self.state = state
        a11y = getattr(state, "accessibility", None)
        if a11y is not None:
            self.set_large_target(bool(getattr(a11y, "large_target", False)))

    def _reset_tracking(self) -> None:
        """Fresh per-run hand/cursor state -- a previous run's pinch, drag
        or cooldown must not leak into a new start(). The T021 lifecycle
        fields (_drag_state/_right_click_machine) are simple attribute
        writes, same as self.bus/self._thread -- purely observational,
        never read back to decide anything."""
        self._head_controller.reset()
        self._head_coordinator.reset()
        self._expressions.reset()
        self._wink_blink_detector.reset()
        self._cursor_dwell_controller.reset()
        self._tilt_scroll_controller.reset()
        self._mouth_detector.reset()
        self._tracking_paused_by_gesture = False
        self._recenter_requested.clear()
        self._gaze_smoother.reset()
        self._gaze_state_machine.reset()
        self._gaze_dwell_detector.reset()
        self._latest_gaze = None
        self._frame_count = 0
        self._no_hand_streak = 0
        self._no_face_streak = 0
        self._last_hand_time: float | None = None
        self._prev_index: tuple[float, float] | None = None
        self._left, self._right, self._zoom, self._scroll = _Pinch(), _Pinch(), _Pinch(), _Pinch()
        self._paused = False
        self._pause_streak = 0
        self._held_shape: str | None = None
        self._hold_streak = 0
        self._announced_shape: str | None = None
        self._dragging = False
        self._drag_start_time = 0.0
        self._drag_confidence = 0.0
        self._last_click_time = float("-inf")
        self._right_fired = False
        self._ctrl_held = False
        self._scroll_anchor: float | None = None
        self._scroll_accum = 0.0
        self._zoom_anchor: float | None = None
        self._zoom_accum = 0.0
        self._freeze_until = 0.0
        self._hand_debug: tuple[str | None, dict[str, float]] = (None, {})
        self._drag_state = DragState.IDLE
        self._right_click_machine = GestureStateMachine()

    @property
    def precision(self) -> bool:
        """Whether precision cursor mode is currently active (reduced speed)."""
        return self._head_controller.precision

    def set_precision(self, on: bool) -> None:
        """Toggle precision cursor mode."""
        self._head_controller.set_precision(on)

    @property
    def large_target(self) -> bool:
        return self._large_target

    def set_large_target(self, on: bool) -> None:
        """Scale cursor speed slightly steadier when Large-Target Mode is on."""
        self._large_target = bool(on)
        scale = 0.75 if self._large_target else 1.0
        apply_tuning(self._tuning.speed_factor * scale, self._tuning.deadzone_deg)

    def tune(self, change: str) -> str:
        """M8: one sensitivity step ("faster", "slower", "steadier",
        "more_sensitive", "reset"), applied now and saved. Returns the line
        to say about it."""
        line = self._tuning.adjust(change)
        apply_tuning(self._tuning.speed_factor * (0.75 if self._large_target else 1.0), self._tuning.deadzone_deg)
        return line

    def recenter(self) -> None:
        """Make wherever the head is facing now the joystick's center -- for
        when posture has drifted and the cursor creeps. Safe from any
        thread; applied on the camera thread's next frame."""
        self._recenter_requested.set()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def drag_state(self) -> DragState:
        """The left-pinch/drag lifecycle's current state (see DragState) --
        IDLE outside of gesture control running or when no hand is tracked."""
        return self._drag_state

    @property
    def right_click_state(self) -> GestureState:
        """The right-pinch lifecycle's current state, via the shared
        gesture_state.GestureStateMachine (a discrete, edge-triggered
        gesture fits that model directly, unlike drag -- see DragState's
        docstring)."""
        return self._right_click_machine.state

    @property
    def telemetry(self) -> dict:
        """What the per-frame logic currently sees -- for the diagnostics
        overlay (scripts/gesture_diagnostics.py), never for decisions.
        pinch_ratios are fingertip distance / hand size, to compare against
        _PINCH_ENGAGE_RATIO/_PINCH_RELEASE_RATIO."""
        shape, ratios = self._hand_debug
        return {
            "head_offsets": self._head_controller.offsets,
            "face_tracked": self._no_face_streak == 0,
            "large_target": self._large_target,
            "shape": shape,
            "pinch_ratios": ratios,
            "engaged": {
                "left": self._left.engaged,
                "right": self._right.engaged,
                "zoom": self._zoom.engaged,
                "scroll": self._scroll.engaged,
            },
            "paused": self._paused,
            "dragging": self._dragging,
            "precision": self.precision,
            "aircursor": {
                "hands_free": self.aircursor_settings.hands_free_enabled,
                "dwell_enabled": self.aircursor_settings.dwell_click_enabled,
                "dwell_progress": getattr(self._cursor_dwell_controller, "_last_progress", 0.0),
                "tracking_paused": self._tracking_paused_by_gesture,
                "drag_active": getattr(self._wink_blink_detector, "_drag_active", False),
            },
        }

    def latest_frame(self):
        """The most recent camera frame this loop processed (flipped BGR,
        same orientation _run itself works in), or None if not running / no
        frame captured yet. Lets other opt-in camera consumers (see
        presence.py's opportunistic reuse) borrow a frame instead of opening
        a second cv2.VideoCapture on the same device -- most webcam drivers
        don't support two concurrent readers cleanly. Refreshed every few
        frames (see _FRAME_CACHE_EVERY), not every single one, since the
        only consumer today (a 60s presence scan) doesn't need frame-perfect
        freshness and a copy() on every frame would add needless overhead to
        the cursor-tracking hot path."""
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

    def _publish_gesture_event(
        self,
        gesture: str,
        confidence: float = 0.0,
        position: tuple[float, float] | None = None,
        hand: str | None = None,
    ) -> None:
        """Always logs (see debug_log.py -- cheap ring-buffer append, plus
        data/debug.log when NIKKI_DEBUG=true), independent of whether a bus
        is attached: this is developer-facing tracing of what Nikki thought
        happened, not something that should depend on a UI being wired up.
        Bus publishing is additive on top, same reasoning as
        _publish_hand_frame -- never a requirement for the underlying
        pyautogui action to work.

        Called only when a gesture actually fires (drag start/end, click,
        right-click, a scroll/zoom step, pause/resume, a reaction), never
        once per frame just for being tracked -- logging every frame of a
        ~30fps loop is the exact "30 logs/sec" anti-pattern debug_log.py's
        FPS logging already avoids (see _FPS_LOG_INTERVAL_S)."""
        debug_log.log("gesture", source=SOURCE_HAND, gesture=gesture, confidence=round(confidence, 2), hand=hand)
        if self.bus is None:
            return
        self.bus.publish(
            GESTURE_EVENT,
            event=GestureEvent(
                source=SOURCE_HAND,
                gesture=gesture,
                timestamp=time.monotonic(),
                confidence=confidence,
                position=position,
                hand=hand,
            ),
        )

    def _publish_stopped(self, reason: str) -> None:
        debug_log.log("gestures", action="stopped", reason=reason)
        if self.bus is not None:
            self.bus.publish(GESTURE_CONTROL_STOPPED_EVENT, reason=reason)

    # ── Per-frame logic (camera-free) ─────────────────────────────────────

    def _update_hand(self, lm, handedness: str | None, score: float, aspect: float, now: float) -> None:
        """One frame of hand inference. lm is MediaPipe's 21 landmarks on
        the mirrored frame (normalized 0-1), or None when no hand was
        found; handedness/score are MediaPipe's classification; aspect is
        the frame's height/width (see _isotropic)."""
        if lm is None:
            self._hand_lost(now)
            return
        self._no_hand_streak = 0
        dt = 0.0 if self._last_hand_time is None else _clamp(now - self._last_hand_time, 0.0, _MAX_HAND_DT)
        self._last_hand_time = now

        g = _isotropic(lm, aspect)  # geometry; positions/velocity stay in MediaPipe's own units
        index = lm[_INDEX_TIP]
        position = (index.x, index.y)
        velocity = (0.0, 0.0)
        if self._prev_index is not None:
            velocity = (index.x - self._prev_index[0], index.y - self._prev_index[1])
        self._prev_index = position
        shape = vision_games.classify_hand(g)

        # This frame's raw pinch readings, highest priority first -- once a
        # higher-priority pinch is on, the lower ones are forced off, or one
        # fist-closing motion could fire a click AND a right-click AND a
        # scroll at once.
        scale = _hand_scale(g)
        thumb = g[_THUMB_TIP]
        left_dist = _dist(thumb, g[_INDEX_TIP])
        right_dist = _dist(thumb, g[_MIDDLE_TIP])
        zoom_dist = _dist(thumb, g[_PINKY_TIP])
        scroll_dist = _dist(g[_INDEX_TIP], g[_MIDDLE_TIP])
        left = _pinch_reading(
            self._left.raw, left_dist, scale,
            # thumb meets the index (not a curled middle finger), index reaching out (not a fist)
            left_dist <= right_dist * 1.25 and _reaching(g, _INDEX_TIP, _INDEX_MCP),
        )
        right = not (left or self._left.engaged) and _pinch_reading(
            self._right.raw, right_dist, scale,
            left_dist > scale * _PINCH_ENGAGE_RATIO * 0.85 and _reaching(g, _MIDDLE_TIP, _MIDDLE_MCP),
        )
        busy = left or right or self._left.engaged or self._right.engaged
        zoom = not busy and _pinch_reading(
            self._zoom.raw, zoom_dist, scale,
            # the other three fingers stay up -- which also rules out a fist,
            # or the thumb resting on a curled pinky while scrolling
            all(_reaching(g, tip, mcp) for tip, mcp in ((_INDEX_TIP, _INDEX_MCP), (_MIDDLE_TIP, _MIDDLE_MCP), (_RING_TIP, _RING_MCP))),
        )
        # Scroll: two raised fingers held together. Unlike the pinches, the
        # shape is required throughout, not just to start -- index and
        # middle tips sit close together in most hand shapes (a relaxed
        # hand, a fist), so the distance alone would never let a scroll end.
        scroll = (
            not (busy or zoom or self._zoom.engaged)
            and shape == "scissors"
            and _pinch_active(self._scroll.raw, scroll_dist, scale)
        )
        pinching = left or right or zoom or scroll
        self._hand_debug = (
            shape,
            {"left": left_dist / scale, "right": right_dist / scale, "zoom": zoom_dist / scale, "scroll": scroll_dist / scale},
        )

        # Pause: entered by holding an open palm with no pinch in it (a
        # pinch made with the other fingers still up is also "paper", and
        # mid-drag it must not turn into a pause), then held for as long as
        # the palm stays open -- even if the thumb brushes a fingertip,
        # which is exactly the misfire pausing is for.
        was_paused = self._paused
        if shape != "paper" or (pinching and not self._paused):
            self._pause_streak = 0
        else:
            self._pause_streak += 1
        self._paused = self._pause_streak >= _PAUSE_DEBOUNCE_FRAMES
        if self._paused != was_paused:
            _click_beep(300, 50) if self._paused else _click_beep(500, 50)
            self._publish_gesture_event(GESTURE_PAUSE if self._paused else GESTURE_RESUME)
            if self._paused:
                self._release_all(now, position, handedness)

        # Held-shape reactions -- not while a pinch is closing or dragging,
        # where the other fingers curling can look like a fist.
        self._held_shape, self._hold_streak, self._announced_shape, gesture_event = _shape_hold_event(
            None if pinching or self._dragging else shape, self._held_shape, self._hold_streak, self._announced_shape
        )
        if gesture_event is not None and self.bus is not None:
            self.bus.publish(gesture_event)
        mapped_reaction = _GESTURE_REACTION_TO_GESTURE_EVENT.get(gesture_event)
        if mapped_reaction is not None:
            reaction_confidence = _shape_confidence(score, self._hold_streak, velocity)
            self._publish_gesture_event(mapped_reaction, reaction_confidence, position, handedness)

        self._publish_hand_frame(
            present=True,
            landmarks=lm,
            handedness=handedness,
            shape=shape,
            confidence=score,
            position=position,
            velocity=velocity,
        )

        if self._paused:
            self._drag_state = _drag_state(False, False, 0, now, self._last_click_time)
            self._right_click_machine.step(present=False, confidence=0.0)
            return

        self._left.update(left)
        self._right.update(right)
        self._zoom.update(zoom)
        self._scroll.update(scroll)

        # Left pinch: mouseDown on engage, mouseUp on release -- a quick
        # pinch is a click, a held one a drag (the head moves the cursor
        # meanwhile). A pinch held through the cooldown presses once it ends.
        if self._left.engaged:
            if not self._dragging and now - self._last_click_time > _CLICK_COOLDOWN:
                self._redirect_pinch_to_gaze(now)
                self._mouse.press()
                self._dragging = True
                self._drag_start_time = now
                self._freeze_until = now + _PRESS_SETTLE_S
                # Captured at engage time, not release time -- by the
                # release frame the streak has already reset to 0 (see
                # docs/hci/hand-gesture-audit.md T020.1), which would score
                # a solid drag's END as maximally unstable.
                self._drag_confidence = _pinch_confidence(left_dist, scale, self._left.streak, velocity)
                _click_beep(880, 40)
                self._publish_gesture_event(GESTURE_DRAG_START, self._drag_confidence, position, handedness)
        elif self._dragging:
            self._end_drag(now, position, handedness)

        # Right pinch: one right-click per pinch, however long it's held.
        if not self._right.engaged:
            self._right_fired = False
        elif not self._right_fired and not self._dragging and now - self._last_click_time > _CLICK_COOLDOWN:
            self._mouse.right_click()
            self._right_fired = True
            self._last_click_time = now
            self._freeze_until = now + _PRESS_SETTLE_S
            right_click_confidence = _pinch_confidence(right_dist, scale, self._right.streak, velocity)
            _click_beep(600, 60)
            self._publish_gesture_event(GESTURE_RIGHT_CLICK, right_click_confidence, position, handedness)

        # T021 lifecycle exposure, computed AFTER the drag/right-click
        # decisions above so both reflect this frame's real outcome (e.g.
        # DragState.DRAGGING on the exact frame the press happened).
        self._drag_state = _drag_state(self._dragging, self._left.raw, self._left.streak, now, self._last_click_time)
        self._right_click_machine.step(
            present=self._right.raw, confidence=min(self._right.streak / _CONFIDENCE_TARGET_FRAMES, 1.0)
        )

        # Zoom: Ctrl+scroll, the same OS-level gesture a real Ctrl+wheel
        # zoom uses. Ctrl goes down/up once on the engage/release edge (not
        # every frame), and every exit path (_release_all) lets it go, so a
        # dropped hand mid-zoom can never leave Ctrl stuck down.
        if self._zoom.engaged:
            if not self._ctrl_held:
                self._mouse.hold_ctrl(True)
                self._ctrl_held = True
                self._zoom_anchor, self._zoom_accum = lm[_WRIST].y, 0.0
            self._zoom_accum += _joystick_rate(self._zoom_anchor - lm[_WRIST].y, _ZOOM_MAX_UNITS_S) * dt
            notches = int(self._zoom_accum / _WHEEL_NOTCH)
            if notches:
                self._zoom_accum -= notches * _WHEEL_NOTCH
                self._mouse.scroll(notches * _WHEEL_NOTCH)
                # Zoom/scroll are continuous while held (Finding 5), not
                # edge-triggered -- there's no streak to score stability
                # from, so streak_frames is passed as already at target,
                # leaving pinch geometry and fingertip velocity as the
                # real signals.
                zoom_confidence = _pinch_confidence(zoom_dist, scale, _CONFIDENCE_TARGET_FRAMES, velocity)
                self._publish_gesture_event(GESTURE_ZOOM, zoom_confidence, position, handedness)
        elif self._ctrl_held:
            self._mouse.hold_ctrl(False)
            self._ctrl_held = False
            self._zoom_anchor = None

        # Scroll: raised = scroll up (wheel forward), lowered = down.
        if self._scroll.engaged:
            if self._scroll_anchor is None:
                self._scroll_anchor, self._scroll_accum = index.y, 0.0
            self._scroll_accum += _joystick_rate(self._scroll_anchor - index.y, _SCROLL_MAX_UNITS_S) * dt
            units = int(self._scroll_accum)
            if units:
                self._scroll_accum -= units
                self._mouse.scroll(units)
                scroll_confidence = _pinch_confidence(scroll_dist, scale, _CONFIDENCE_TARGET_FRAMES, velocity)
                self._publish_gesture_event(GESTURE_SCROLL, scroll_confidence, position, handedness)
        else:
            self._scroll_anchor = None

    def _hand_lost(self, now: float) -> None:
        self._no_hand_streak += 1
        self._last_hand_time = None
        self._publish_hand_frame(present=False)
        holding = self._dragging or self._ctrl_held or self._scroll.engaged
        if holding and self._no_hand_streak <= _HAND_LOSS_GRACE_FRAMES:
            return  # most likely motion blur mid-gesture -- hold everything as it is
        if self._paused:
            self._paused = False
            self._publish_gesture_event(GESTURE_RESUME)
        self._release_all(now)
        self._pause_streak = 0
        self._held_shape, self._hold_streak, self._announced_shape = None, 0, None
        self._prev_index = None  # next appearance starts a fresh velocity, no jump
        self._hand_debug = (None, {})
        self._drag_state = DragState.IDLE
        self._right_click_machine.step(present=False, confidence=0.0)

    def _end_drag(self, now: float, position: tuple[float, float] | None, hand: str | None) -> None:
        self._mouse.release()
        self._dragging = False
        self._last_click_time = now
        self._freeze_until = now + _PRESS_SETTLE_S
        self._publish_gesture_event(GESTURE_DRAG_END, self._drag_confidence, position, hand)
        if _is_click_duration(now - self._drag_start_time):
            self._publish_gesture_event(GESTURE_CLICK, self._drag_confidence, position, hand)

    def _release_all(self, now: float, position: tuple[float, float] | None = None, hand: str | None = None) -> None:
        """Let go of everything a hand gesture holds (mouse button, Ctrl) and
        forget pinches in progress -- on pause, hand loss, the corner
        fail-safe, and shutdown. Idempotent."""
        if self._dragging:
            self._end_drag(now, position, hand)
        if self._ctrl_held:
            self._mouse.hold_ctrl(False)
            self._ctrl_held = False
        for pinch in (self._left, self._right, self._zoom, self._scroll):
            pinch.reset()
        self._right_fired = False
        self._scroll_anchor = None
        self._zoom_anchor = None

    def _yes_no_thread_waiting(self) -> bool:
        if not self.state:
            return False
        threads = getattr(self.state, "threads", None)
        if not threads:
            return False
        active = threads.active()
        if not active:
            return False
        return active.expects in ("yes_no", "confirm", "done_or_later")

    def _cursor_frozen(self, now: float) -> bool:
        """Hold the cursor still while fingers close for a click (so it
        lands where it was aimed), briefly after each press/release, and
        while scrolling/zooming (which act at the cursor). Also pauses head-
        steered cursor movement while a yes/no thread is open waiting on a
        nod or shake (M4)."""
        return (
            now < self._freeze_until
            or self._tracking_paused_by_gesture
            or self._yes_no_thread_waiting()
            or self._calibration_session is not None
            or (self._left.raw and not self._dragging)
            or (self._right.raw and not self._right_fired)
            or self._scroll.engaged
            or self._zoom.engaged
        )

    def _on_head_gesture(self, event: GestureEvent) -> None:
        if self.bus is not None:
            self.bus.publish(GESTURE_EVENT, event=event)

        # Camera-based AirCursor: Head shake toggles tracking pause / resume
        if self.aircursor_settings.shake_pause_enabled and event.gesture == GESTURE_SHAKE:
            if not self._yes_no_thread_waiting():
                self._tracking_paused_by_gesture = not self._tracking_paused_by_gesture
                if self._tracking_paused_by_gesture:
                    self._head_controller.halt()
                if self.bus is not None:
                    self.bus.publish(
                        "gesture_paused" if self._tracking_paused_by_gesture else "gesture_resumed",
                        reason="head_shake",
                    )

        # The answer runs on BrowserWorker's thread like any spoken one
        # (head_answer -> submit_command): commands.handle must never run on
        # this camera thread -- it speaks (blocking the loop, and the cursor,
        # for the whole reply) and isn't safe alongside a worker job.
        if self.state is not None and self.bus is not None and self._yes_no_thread_waiting():
            active = self.state.threads.active()
            done_or_later = active is not None and active.expects == "done_or_later"
            if event.gesture == GESTURE_NOD:
                self.bus.publish("head_answer", answer="done" if done_or_later else "yes")
            elif event.gesture == GESTURE_SHAKE:
                self.bus.publish("head_answer", answer="later" if done_or_later else "no")

    def _update_gaze(self, landmarks, now: float) -> None:
        """Processes one frame of eye landmarks for gaze estimation, state tracking, and dwell."""
        if landmarks is None:
            state = self._gaze_state_machine.step(present=False, confidence=0.0)
            self._latest_gaze = None
            self._feed_calibration(0.0, 0.0, 0.0, now)  # keeps the session's clock moving
            return

        eyes = compute_eye_state(landmarks, now)

        # Camera-based AirCursor: Process winks, blinks, and eye-closures
        if self.aircursor_settings.hands_free_enabled:
            wink_events = self._wink_blink_detector.update(eyes, now)
            for we in wink_events:
                if self.bus is not None:
                    self.bus.publish("wink_event", event=we)
                if we.action == "left_click":
                    self._mouse.press()
                    self._mouse.release()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_EYE,
                        gesture=GESTURE_WINK_RIGHT,
                        timestamp=now,
                        confidence=we.confidence,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)
                elif we.action == "right_click":
                    self._mouse.right_click()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_EYE,
                        gesture=GESTURE_WINK_LEFT,
                        timestamp=now,
                        confidence=we.confidence,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)
                elif we.action == "double_click":
                    if hasattr(self._mouse, "double_click"):
                        self._mouse.double_click()
                    else:
                        self._mouse.press()
                        self._mouse.release()
                        self._mouse.press()
                        self._mouse.release()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_EYE,
                        gesture=GESTURE_DOUBLE_BLINK,
                        timestamp=now,
                        confidence=we.confidence,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)
                elif we.action == "drag_start":
                    self._mouse.press()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_EYE,
                        gesture=GESTURE_DRAG_START,
                        timestamp=now,
                        confidence=we.confidence,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)
                elif we.action == "drag_end":
                    self._mouse.release()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_EYE,
                        gesture=GESTURE_DRAG_END,
                        timestamp=now,
                        confidence=we.confidence,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)
                elif we.action == "emergency_pause":
                    self._tracking_paused_by_gesture = True
                    self._head_controller.halt()
                    ev = GestureEvent(
                        source=SOURCE_EYE,
                        gesture=GESTURE_PAUSE,
                        timestamp=now,
                        confidence=we.confidence,
                    )
                    if self.bus is not None:
                        self.bus.publish("gesture_paused", reason="emergency_eye_closure")
                        self.bus.publish(GESTURE_EVENT, event=ev)

        iris = compute_iris_features(landmarks)
        raw_estimate = estimate_gaze(iris, eyes, now)

        smoothed = self._gaze_smoother.update(raw_estimate)
        confidence = compute_gaze_confidence(iris, eyes, smoothed.velocity)

        gaze_state = self._gaze_state_machine.step(present=True, confidence=confidence)
        self._feed_calibration(smoothed.x, smoothed.y, confidence, now)
        steady = gaze_state == GazeState.STABLE

        # Map to screen coordinates via calibration
        screen_x, screen_y = self._gaze_calibration.map_to_screen(
            smoothed.x, smoothed.y, _SCREEN_W, _SCREEN_H
        )

        cursor_pos = self._virtual_gaze_cursor.update(
            pixel_x=screen_x,
            pixel_y=screen_y,
            norm_x=smoothed.x,
            norm_y=smoothed.y,
            confidence=confidence,
            timestamp=now,
        )
        self._latest_gaze = cursor_pos
        if steady:
            self._gaze_memory.note_steady(screen_x, screen_y, confidence, now)

        dwell_events = self._gaze_dwell_detector.update(cursor_pos)
        for de in dwell_events:
            if self.bus is not None:
                self.bus.publish(de.event_type, dwell=de)
            if de.event_type == GAZE_DWELL:
                self._gaze_memory.note_dwell(*de.position, confidence, now)  # where the gaze rested
                ev = GestureEvent(
                    source=SOURCE_EYE,
                    gesture=GESTURE_GAZE_DWELL,
                    timestamp=now,
                    confidence=confidence,
                    position=(smoothed.x, smoothed.y),
                    target=(screen_x / _SCREEN_W, screen_y / _SCREEN_H),
                )
                if self.bus is not None:
                    self.bus.publish(GESTURE_EVENT, event=ev)

    # -- multimodal fusion (M7) ---------------------------------------------

    def _cursor_position(self) -> tuple[int, int] | None:
        position = getattr(self._mouse, "position", None)
        if callable(position):
            try:
                return position()
            except Exception:
                pass
        return self._sim_cursor_pos

    def _redirect_pinch_to_gaze(self, now: float) -> None:
        """Look, then pinch: a dwell far from the cursor just before the
        pinch moves the cursor there first (fusion.pinch_target)."""
        if not GAZE_TRACKING:
            return
        target = fusion.pinch_target(
            self._gaze_memory, self._cursor_position(), now, self._gaze_calibration.is_calibrated
        )
        move_to = getattr(self._mouse, "move_to", None)
        if target is None or move_to is None:
            return
        move_to(*target)
        debug_log.log("fusion", action="pinch_at_gaze", x=target[0], y=target[1])

    def gaze_point(self, now: float | None = None) -> tuple[int, int] | None:
        """Where "this"/"here" points in a spoken command right now, or None
        (eye tracking off, not calibrated, no steady recent gaze)."""
        if not GAZE_TRACKING:
            return None
        return fusion.deictic_point(
            self._gaze_memory, time.monotonic() if now is None else now, self._gaze_calibration.is_calibrated
        )

    @property
    def gaze_calibrated(self) -> bool:
        return self._gaze_calibration.is_calibrated

    def move_cursor_to(self, point: tuple[int, int]) -> bool:
        move_to = getattr(self._mouse, "move_to", None)
        if move_to is None:
            return False
        move_to(*point)
        return True

    def click_at(self, point: tuple[int, int]) -> bool:
        if not self.move_cursor_to(point):
            return False
        self._mouse.press()
        self._mouse.release()
        return True

    # -- gaze calibration (M5) --------------------------------------------

    def start_gaze_calibration(self) -> None:
        """Begins the 5-dot calibration; the overlay (ui_gaze_calibration.py)
        follows the gaze_calibration_target events. The cursor holds still
        until it's over (_cursor_frozen)."""
        self._calibration_session = CalibrationSession()
        self._publish_calibration_target()

    def cancel_gaze_calibration(self) -> None:
        if self._calibration_session is not None:
            self._calibration_session = None
            if self.bus is not None:
                self.bus.publish("gaze_calibration_done", ok=False, reason="cancelled")

    def _publish_calibration_target(self) -> None:
        session = self._calibration_session
        if session is None or session.current is None or self.bus is None:
            return
        _name, x, y = session.current
        self.bus.publish("gaze_calibration_target", index=session.index, total=len(session.targets), x=x, y=y)

    def _feed_calibration(self, gaze_x: float, gaze_y: float, confidence: float, now: float) -> None:
        session = self._calibration_session
        if session is None:
            return
        outcome = session.add_sample(gaze_x, gaze_y, confidence, now)
        if outcome in ("next", "retry"):
            self._publish_calibration_target()
        elif outcome in ("done", "failed"):
            self._calibration_session = None
            result = session.result()
            if result is not None:
                self._gaze_calibration = result
                save_calibration(result)
            if self.bus is not None:
                self.bus.publish("gaze_calibration_done", ok=result is not None, reason=session.failed)

    @property
    def gaze_cursor(self):
        return self._latest_gaze

    @property
    def gaze_state(self) -> GazeState:
        return self._gaze_state_machine.state

    def update_head_pose(self, yaw: float, pitch: float, roll: float, now: float) -> list[GestureEvent]:
        """Feed head pose angles directly to the coordinator (used in live step and tests)."""
        events = self._head_coordinator.update(yaw, pitch, roll, now)
        for event in events:
            self._on_head_gesture(event)
        return events

    def _update_cursor(self, angles: tuple[float, float] | None, now: float) -> None:
        """One frame of head steering. angles is head_pose.steering_angles()
        for this frame, or None when no face was found."""
        if self._recenter_requested.is_set():
            self._recenter_requested.clear()
            self._head_controller.recenter()
        if angles is None:
            self._no_face_streak += 1
            if self._no_face_streak > _FACE_LOSS_GRACE_FRAMES:
                self._head_controller.reset()  # gone for real -- recalibrate on return
            else:
                self._head_controller.halt()  # a dropped frame or two -- keep the center
            return
        self._no_face_streak = 0
        if self._tracking_paused_by_gesture:
            self._head_controller.halt()
            return
        move_x, move_y = self._head_controller.update(angles[0], angles[1], now)
        if self._cursor_frozen(now):
            self._head_controller.halt()
            return
        if move_x or move_y:
            self._mouse.move_by(move_x, move_y)
            self._sim_cursor_pos = (
                _clamp(self._sim_cursor_pos[0] + move_x, 0, _SCREEN_W),
                _clamp(self._sim_cursor_pos[1] + move_y, 0, _SCREEN_H),
            )

        # Dwell click check on head-controlled cursor
        cur_pos = self._cursor_position()
        if cur_pos is not None:
            dwell_ev = self._cursor_dwell_controller.update(cur_pos, now)
            if dwell_ev is not None:
                if self.bus is not None:
                    self.bus.publish("cursor_dwell", event=dwell_ev)
                if dwell_ev.event_type == "click":
                    self._mouse.press()
                    self._mouse.release()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_HEAD,
                        gesture=GESTURE_CLICK,
                        timestamp=now,
                        confidence=1.0,
                        position=angles,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)

        # Continuous head tilt scrolling check
        if self.aircursor_settings.tilt_scroll_enabled:
            scroll_ev = self._tilt_scroll_controller.update(angles[1], now)
            if scroll_ev is not None:
                self._mouse.scroll(scroll_ev.units)
                if self.bus is not None:
                    self.bus.publish("tilt_scroll", units=scroll_ev.units, pitch=angles[1])

    # ── Camera loop ───────────────────────────────────────────────────────

    def _step(self, frame, hands, face_mesh, now: float):
        """One mirrored BGR camera frame through Hands (skipped on alternate
        frames while no hand has been seen for a while) and FaceMesh (every
        frame -- it steers the cursor), then the per-frame logic above.
        Hands first, so a pinch closing this frame freezes the cursor this
        frame. Returns (hand landmarks or None, face landmarks or None) for
        callers that draw them (the diagnostics overlay)."""
        height, width = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self._frame_count += 1

        # FaceMesh first (M8): whether someone else is in view decides
        # whether this frame's hand and head input count at all.
        face_result = face_mesh.process(rgb)
        faces = face_result.multi_face_landmarks or []
        self.stats["faces"] = len(faces)
        self._update_crowd(len(faces), now)
        if self._crowded:
            self._update_hand(None, None, 0.0, height / width, now)  # lets go of any held pinch
            self._update_cursor(None, now)
            return None, None

        hand_lm = None
        if self._no_hand_streak < _IDLE_HAND_FRAMES or self._frame_count % _IDLE_SKIP_EVERY == 0:
            hand_result = hands.process(rgb)
            handedness, score = None, 0.0
            if hand_result.multi_hand_landmarks:
                hand_lm = hand_result.multi_hand_landmarks[0].landmark
                if hand_result.multi_handedness:
                    classification = hand_result.multi_handedness[0].classification[0]
                    handedness, score = classification.label, classification.score
            self._update_hand(hand_lm, handedness, score, height / width, now)

        face_lm = None
        angles = None
        # Exactly one face, or the head counts for nothing this frame: two
        # faces not (yet) long enough to pause still mustn't let the
        # bystander's head steer or nod for even a frame.
        if len(faces) == 1:
            face_lm = faces[0].landmark
            angles = _head_pose_mod.steering_angles(face_lm, width, height)
            pose = _head_pose_mod.extract_head_pose(face_lm, width, height)
            if pose is not None:
                yaw, pitch, roll = pose
                head_events = self._head_coordinator.update(yaw, pitch, roll, now)
                for event in head_events:
                    self._on_head_gesture(event)
            if GAZE_TRACKING or self._calibration_session is not None or self.aircursor_settings.hands_free_enabled:
                self._update_gaze(face_lm, now)

            # Optional mouth opening gesture
            if self.aircursor_settings.mouth_click_enabled:
                mouth_ev = self._mouth_detector.update(face_lm, now)
                if mouth_ev is not None:
                    self._mouse.press()
                    self._mouse.release()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_FACE,
                        gesture=GESTURE_MOUTH_OPEN,
                        timestamp=now,
                        confidence=mouth_ev.confidence,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)

            for expression in self._expressions.update(face_lm, now):
                if self.bus is not None:
                    self.bus.publish(expression)
                if expression == "user_smiled" and self.aircursor_settings.smile_click_enabled:
                    self._mouse.press()
                    self._mouse.release()
                    if self.aircursor_settings.sound_feedback:
                        _click_beep(_CLICK_HZ, _CLICK_MS)
                    ev = GestureEvent(
                        source=SOURCE_FACE,
                        gesture=GESTURE_SMILE,
                        timestamp=now,
                        confidence=1.0,
                    )
                    if self.bus is not None:
                        self.bus.publish(GESTURE_EVENT, event=ev)
        elif GAZE_TRACKING or self._calibration_session is not None or self.aircursor_settings.hands_free_enabled:
            self._update_gaze(None, now)
        self._update_cursor(angles, now)
        return hand_lm, face_lm

    def _update_crowd(self, faces: int, now: float) -> None:
        was = self._crowded
        self._crowded, self._multi_streak, self._single_streak = _crowd_step(
            self._crowded, self._multi_streak, self._single_streak, faces
        )
        if self._crowded != was:
            if self._crowded:
                self._release_all(now)
            debug_log.log("gestures", action="crowd", crowded=self._crowded)
            if self.bus is not None:
                self.bus.publish("gesture_paused" if self._crowded else "gesture_resumed", reason="multiple_people")

    @property
    def paused_for_others(self) -> bool:
        return self._crowded

    def _recover_camera(self, deadline: float):
        """M8: the camera stopped delivering frames -- keep trying to reopen
        it until `deadline` (monotonic). Returns the reopened camera, or None
        (out of time, or stopped meanwhile). The deadline spans the whole
        outage: a camera that reopens but still delivers nothing doesn't
        restart the clock."""
        while time.monotonic() < deadline:
            if self._stop_event.wait(_RECOVERY_RETRY_S):
                return None
            cam = open_camera()
            if cam is not None:
                return cam
        return None

    def _open_camera(self):
        """open_camera(), retried briefly -- see _CAMERA_OPEN_ATTEMPTS."""
        for attempt in range(_CAMERA_OPEN_ATTEMPTS):
            cam = open_camera()
            if cam is not None:
                return cam
            if attempt + 1 < _CAMERA_OPEN_ATTEMPTS and self._stop_event.wait(_CAMERA_RETRY_S):
                break  # stopped while waiting
        return None

    def _run(self) -> None:
        with power.full_speed():
            self._run_camera()

    def _run_camera(self) -> None:
        if not mediapipe_installed():
            self._publish_hand_frame(present=False)
            self._publish_stopped("no_mediapipe")
            return
        hands = _make_hands()
        face_mesh = _make_face_mesh()
        cam = self._open_camera()
        if cam is None:
            # No working camera -- publish an absent hand frame so any UI
            # depending on this thread isn't stuck waiting, then stop
            # instead of spinning cam.read() forever on an invalid handle.
            self._publish_hand_frame(present=False)
            hands.close()
            face_mesh.close()
            self._publish_stopped("no_camera")
            return

        self._reset_tracking()
        stop_reason = "stopped"
        read_failures = 0
        outage_since: float | None = None  # M8: when frames stopped, until they flow again
        fps_window_start = time.monotonic()
        fps_window_frames = 0

        try:
            while not self._stop_event.is_set():
                try:
                    ok, frame = cam.read()
                    if not ok:
                        read_failures += 1
                        if read_failures >= _MAX_READ_FAILURES:
                            self._release_all(time.monotonic())
                            cam.release()
                            if outage_since is None:
                                outage_since = time.monotonic()
                                print("Gesture control: the camera stopped delivering frames -- trying to reconnect.")
                                if self.bus is not None:
                                    self.bus.publish("camera_lost")
                            cam = self._recover_camera(outage_since + _RECOVERY_WINDOW_S)
                            if cam is None:
                                stop_reason = "stopped" if self._stop_event.is_set() else "camera_lost"
                                break
                            read_failures = 0
                            self._reset_tracking()
                            continue
                        time.sleep(_READ_RETRY_S)  # don't spin a CPU core on a dead camera
                        continue
                    read_failures = 0
                    if outage_since is not None:  # frames are really flowing again
                        outage_since = None
                        debug_log.log("gestures", action="camera_recovered")
                        if self.bus is not None:
                            self.bus.publish("camera_recovered")
                    frame = cv2.flip(frame, 1)

                    step_started = time.monotonic()
                    self._step(frame, hands, face_mesh, step_started)
                    step_ms = (time.monotonic() - step_started) * 1000.0
                    self.stats["step_ms"] = round(0.9 * self.stats["step_ms"] + 0.1 * step_ms, 1)

                    if self._frame_count % _FRAME_CACHE_EVERY == 0:
                        with self._frame_lock:
                            self._last_frame = frame.copy()

                    fps_window_frames += 1
                    fps_elapsed = time.monotonic() - fps_window_start
                    if fps_elapsed >= _FPS_LOG_INTERVAL_S:
                        self.stats["fps"] = round(fps_window_frames / fps_elapsed, 1)
                        debug_log.log(
                            "gestures",
                            action="fps",
                            inference_fps=self.stats["fps"],
                            step_ms=self.stats["step_ms"],
                            idle=self._no_hand_streak >= _IDLE_HAND_FRAMES,
                        )
                        fps_window_start = time.monotonic()
                        fps_window_frames = 0
                except pyautogui.FailSafeException:
                    # The cursor genuinely reached a real screen corner --
                    # pyautogui treats that as "user wants to abort", but an
                    # unhandled exception here used to kill this whole
                    # background thread silently (state.gestures.running
                    # would just go False with no feedback). Let go of
                    # everything (fail-safe-proof, see _without_failsafe)
                    # and keep running.
                    print("Gesture control: cursor hit a screen corner (fail-safe) -- recovering, still running.")
                    self._release_all(time.monotonic())
                    self._head_controller.reset()  # discard state after a corner hit
                    time.sleep(0.2)  # let the physical mouse settle before resuming
        finally:
            self._release_all(time.monotonic())
            if cam is not None:
                cam.release()
            hands.close()
            face_mesh.close()
            self._drag_state = DragState.IDLE
            self._right_click_machine.step(present=False, confidence=0.0)
            with self._frame_lock:
                self._last_frame = None  # stopped -- latest_frame() must not hand out a stale frame
            self._publish_stopped(stop_reason)


def _make_hands():
    # min_tracking_confidence 0.6 rather than 0.7: below it MediaPipe drops
    # the track and re-runs palm detection, which mid-gesture reads as the
    # hand vanishing for a frame (hand_play.py settled on the same value).
    return _mediapipe().solutions.hands.Hands(max_num_hands=1, min_detection_confidence=0.7, min_tracking_confidence=0.6)


def _make_face_mesh():
    # refine_landmarks=True (G002, see docs/hci/facemesh-audit.md): adds the
    # 10 iris landmarks (indices 468-477) eye/iris perception
    # (nikki/perception/eyes/) needs, at near-zero extra cost since this
    # FaceMesh session already runs every frame for head steering. Purely
    # additive -- the 468 base-topology indices head_pose.py reads are
    # unrenumbered and unaffected; still exactly one FaceMesh session, never
    # a second one for eyes.
    return _mediapipe().solutions.face_mesh.FaceMesh(
        # 2 faces (M8): only so a second person can be noticed -- control
        # pauses rather than following whichever face MediaPipe lists first.
        max_num_faces=2, refine_landmarks=True, min_detection_confidence=0.6, min_tracking_confidence=0.6
    )
