"""Real-time 3D avatar view for Nikki using QtQuick3D and QQuickWidget.

Renders fully animated 3D human female character models in real time with skeletal limb movements
(dance, pose, stride), lighting, reactive auras, and transparent desktop background.
"""
from __future__ import annotations

import logging
import math
import random
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtQuickWidgets import QQuickWidget

from nikki.avatar import expressions
from nikki.core import resources
from nikki.core.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

SCENE_DIR = PROJECT_ROOT / "nikki" / "assets" / "3d"
NIKKI_SCENE_FILE = SCENE_DIR / "mira" / "NikkiDesktopScene.qml"
CLONEX_SCENE_FILE = SCENE_DIR / "clonex" / "ClonexDesktopScene.qml"
MICHELLE_SCENE_FILE = SCENE_DIR / "michelle" / "MichelleDesktopScene.qml"
ROBOT_SCENE_FILE = SCENE_DIR / "robot" / "RobotDesktopScene.qml"


# The 3D models the desktop pet can wear, as the right-click Avatar menu lists them.
MODELS = (
    ("michelle", "Michelle (3D)"),
    ("human", "CloneX (3D)"),
    ("girl", "Anime Nikki (3D)"),
    ("robot", "Robot (3D)"),
)
DEFAULT_MODEL = "michelle"

# Pet action (ui_animation.py's _action names, plus "talk" for the start of a
# spoken line) -> the model's own action name. A looping pet action (idle,
# walk, the mood poses...) only ever maps onto a looping model action or onto
# one in that model's _SELF_ENDING set: anything else would repeat a gesture
# for as long as the mood lasts. Unlisted actions play the model's "idle".
_ACTIONS = {
    "michelle": {
        # walk: learned with physics in ../nikki-sim (balanced, 100% of tries) and
        # imported by scripts/import_sim_clip.py -- see animations/sim_clips.json
        "idle": "idle", "walk": "sim_walk", "run": "sim_run", "sim_run": "sim_run", "dance": "sim_dance", "sim_dance": "sim_dance",
        # Seated clips built from her own skeleton (scripts/make_michelle_sit.py);
        # "pose" is her sad, head-down standing clip.
        "sit": "sit", "sit_down": "sit", "sitting": "sit", "chair": "sit", "sleepy": "sit_sleep", "stand_up": "idle",
        "phone": "idle", "check_phone": "idle", "ball": "happy", "play_ball": "happy",
        "sad": "pose", "apology": "apology", "grumpy": "sulk", "dead": "pose",
        "bow": "bow", "thank_you": "thank_you", "talk": "talk",
        "cheer": "cheer", "stretch": "stretch", "wave": "wave", "tease": "tilt_head", "shocked": "surprise", "happy": "happy", "proud": "proud", "listen": "listen", "agree": "agree", "disagree": "headShake",
        "nod": "agree", "headShake": "headShake", "shake_head": "headShake", "jump": "sim_jump", "bounce": "sim_jump", "celebrate": "celebrate", "sulk": "sulk", "shrug": "shrug", "tilt_head": "tilt_head", "thoughtful": "thoughtful",
        # E4 transitions and physical reactions from ../nikki-sim
        "walk_start": "walk_start", "walk_stop": "walk_stop",
        "balance": "sim_balance", "sim_balance": "sim_balance",
        "jump": "sim_jump", "sim_jump": "sim_jump",
        "land": "sim_land_soft", "landing": "sim_land_soft", "land_soft": "sim_land_soft", "land_hard": "sim_land_hard",
        "sim_land_soft": "sim_land_soft", "sim_land_hard": "sim_land_hard",
        "stumble": "sim_stumble_back", "stumble_back": "sim_stumble_back", "stumble_side": "sim_stumble_side", "slide": "sim_stumble_side",
        "sim_stumble_back": "sim_stumble_back", "sim_stumble_side": "sim_stumble_side",
        "turn_left": "sim_turn_left", "sim_turn_left": "sim_turn_left",
    },
    "human": {
        "idle": "idle", "walk": "walk", "run": "run", "dance": "dance",
        "sit": "sit", "sit_down": "sit", "sitting": "sit", "chair": "sit", "stand_up": "stand", "sleepy": "sit",
        "phone": "idle", "check_phone": "idle", "ball": "jump", "play_ball": "jump",
        "turn_left": "turn", "turn_right": "turn", "strafe_left": "idle", "strafe_right": "idle", "walk_back": "idle", "run_back": "idle",
        "cheer": "cheer", "stretch": "cheer", "wave": "wave", "thank_you": "wave", "bow": "turn", "talk": "happy", "happy": "happy", "proud": "cheer", "sad": "turn", "apology": "turn", "grumpy": "turn", "shocked": "surprise", "tease": "shy", "listen": "listen",
        "nod": "happy", "agree": "happy", "disagree": "turn", "headShake": "turn", "shake_head": "turn", "jump": "jump", "bounce": "jump", "celebrate": "cheer", "sulk": "turn", "shrug": "turn", "tilt_head": "shy", "thoughtful": "turn",
        "land": "jump", "landing": "jump", "land_soft": "jump", "land_hard": "jump", "stumble": "turn", "stumble_back": "turn", "stumble_side": "turn", "slide": "turn",
        "balance": "turn", "sim_balance": "turn", "sim_jump": "jump", "sim_land_soft": "jump", "sim_land_hard": "jump", "sim_stumble_back": "turn", "sim_stumble_side": "turn",
    },
    "girl": {
        "idle": "Idle", "walk": "Walk", "run": "Run", "dance": "Cheer",
        "sit": "SitIdle", "chair": "SitIdle", "phone": "Idle", "ball": "Cheer",
        "sleepy": "SitIdle", "sit_down": "SitDown", "sitting": "SitIdle", "stand_up": "StandUp",
        "bow": "Expression_happy", "thank_you": "Expression_happy", "talk": "Expression_happy",
        "cheer": "Cheer", "stretch": "Cheer", "wave": "Wave", "tease": "Expression_shy",
        "sad": "Expression_sad", "apology": "Expression_sad", "grumpy": "Expression_angry",
        "shocked": "Expression_surprised", "dead": "SitIdle", "happy": "Expression_happy", "proud": "Cheer",
        "nod": "Expression_happy", "agree": "Expression_happy", "disagree": "Expression_sad", "headShake": "Expression_sad", "shake_head": "Expression_sad", "jump": "Cheer", "bounce": "Cheer", "celebrate": "Cheer", "sulk": "Expression_sad", "shrug": "Expression_shy", "tilt_head": "Expression_shy", "thoughtful": "SitIdle",
        "land": "Cheer", "landing": "Cheer", "land_soft": "Cheer", "land_hard": "Cheer", "stumble": "Expression_shy", "stumble_back": "Expression_shy", "stumble_side": "Expression_shy", "slide": "Expression_shy",
        "balance": "Expression_shy", "sim_balance": "Expression_shy", "sim_jump": "Cheer", "sim_land_soft": "Cheer", "sim_land_hard": "Cheer", "sim_stumble_back": "Expression_shy", "sim_stumble_side": "Expression_shy",
    },
    "robot": {
        "idle": "Idle", "walk": "Walking", "run": "Running", "dance": "Dance",
        "sit": "Sitting", "chair": "Sitting", "phone": "Idle", "ball": "Jump",
        "sleepy": "Sitting", "sit_down": "Sitting", "sitting": "Sitting", "stand_up": "Standing",
        "bow": "Yes", "thank_you": "Yes", "cheer": "Jump", "stretch": "Jump", "wave": "Wave",
        "tease": "No", "sad": "No", "apology": "No", "dead": "Death", "happy": "Yes", "proud": "ThumbsUp", "shocked": "Jump",
        "nod": "Yes", "agree": "Yes", "disagree": "No", "headShake": "No", "shake_head": "No", "jump": "Jump", "bounce": "Jump", "celebrate": "Jump", "sulk": "No", "shrug": "No", "tilt_head": "No", "thoughtful": "Sitting", "thumbs_up": "ThumbsUp", "punch": "Punch",
        "land": "Jump", "landing": "Jump", "land_soft": "Jump", "land_hard": "Jump", "stumble": "No", "stumble_back": "No", "stumble_side": "No", "slide": "No",
        "balance": "Sitting", "sim_balance": "Sitting", "sim_jump": "Jump", "sim_land_soft": "Jump", "sim_land_hard": "Jump", "sim_stumble_back": "No", "sim_stumble_side": "No",
    },
}

# Sitting on a ledge (a window's top edge): a model with a perch pose plays it
# instead of its ground sit, and PERCH_DANGLE is the share of her height below
# the seat line -- her dangling legs -- so the pet window can be placed with
# the legs overlapping the window and the seat on its top edge (motion.
# perch_position). Models without one sit on the edge as they do anywhere.
PERCH_ACTION = {"michelle": "perch"}
PERCH_DANGLE = {"michelle": 0.22}  # calibrated for 220x300 window so legs dangle over ledge

# Model actions that hand back to idle by themselves when their clip ends (the
# model QML's onFinished). The others loop until told otherwise.
_SELF_ENDING = {
    "michelle": {
        "wave", "cheer", "happy", "shy", "surprise", "agree", "headShake", "bow", "thank_you", "stretch", "shrug",
        "tilt_head", "tease", "celebrate", "talk", "apology", "jump", "bounce", "walk_start", "walk_stop",
        "sim_jump", "sim_land_soft", "sim_land_hard", "sim_stumble_back", "sim_stumble_side", "sim_balance",
    },
    # (CloneX and the robot: once-only since scripts/blend_3d_models.py's ENDINGS.)
    "human": {"jump", "cheer", "dance", "turn", "wave", "happy", "shy", "surprise"},
    "girl": {"Cheer", "Wave", "SitDown", "StandUp", "Expression_happy", "Expression_shy", "Expression_sad",
             "Expression_angry", "Expression_surprised"},
    "robot": {"Standing", "Jump", "Yes", "No", "Wave", "Punch", "ThumbsUp", "WalkJump"},
}

_ALIASES = {
    "roubit": "robot",
    "clonex": "human", "realistic": "human", "human_realistic": "human",
    "dance": "michelle", "michelle_dance": "michelle",
    "mira": "girl", "nikki": "girl", "anime": "girl", "human_anime": "girl",
}


def canonical_model(name: str | None) -> str:
    """One of MODELS' keys for any name set_model accepts; DEFAULT_MODEL otherwise."""
    key = (name or "").strip().lower()
    key = _ALIASES.get(key, key)
    return key if key in _ACTIONS else DEFAULT_MODEL


# How far each scene turns her body toward her facing side at rest (its
# targetYRotation), and walking (side-on).
_BODY_YAW = {"michelle": 25.0, "human": 25.0, "girl": 18.0, "robot": 30.0}
_TRAVEL_YAW = 75.0

# -- body language ---------------------------------------------------------------
# Where she looks (the Behavior Director's mode picks one, director.py):
#   "user"         eye contact -- out of the screen, at you
#   "cursor"       follows your pointer
#   "near_cursor"  follows it while it's near her, otherwise lets the clip lead
#   "ahead"        lets the clip lead (walking, focus)
#   "down"         head lowered (asleep)
LOOK_DEPTH_PX = 700.0  # how far "in front of" the screen the pointer counts as, for angles
NEAR_CURSOR_PX = 450.0
HEAD_YAW_LIMIT = 65.0
EYE_CONTACT_PITCH = 4.0  # she sits low on the screen: you're a little above her
THINK_AWAY = (24.0, 14.0)  # (yaw, pitch) of the look up-and-aside while she thinks
GAZE_BREAK_EVERY_S = (4.0, 9.0)  # holding eye contact, she glances aside now and then...
GAZE_BREAK_S = 0.7  # ...briefly -- unbroken staring reads as uncanny
GAZE_BREAK_ANGLE = (16.0, -6.0)
TALK_BOB = 3.5  # head lift per open-mouth syllable, degrees
LISTEN_LOUD = 0.2  # mic level that counts as you speaking (audio_level.py: 0-1)
LISTEN_PAUSE_S = 0.5  # you went quiet this long after talking...
LISTEN_MIN_TALK_S = 0.8  # ...having talked at least this long...
LISTEN_NOD_GAP_S = 2.2  # ...and she hasn't nodded this recently: a nod

# Mood -> (head pitch, head tilt, clip pace): how a feeling shows in her body.
MOOD_POSTURE: dict[str, tuple[float, float, float]] = {
    "happy": (3.0, 4.0, 1.05),
    "excited": (5.0, 0.0, 1.25),
    "playful": (2.0, 7.0, 1.15),
    "silly": (0.0, 10.0, 1.15),
    "curious": (2.0, 11.0, 1.0),
    "proud": (7.0, 0.0, 0.95),
    "grateful": (-2.0, 5.0, 0.95),
    "content": (0.0, 3.0, 0.9),
    "sleepy": (-11.0, 6.0, 0.75),
    "grumpy": (-8.0, 0.0, 0.85),
    "nervous": (-4.0, 0.0, 1.15),
    "shocked": (6.0, 0.0, 1.1),
    "thoughtful": (1.0, 8.0, 0.95),
    "empathetic": (-1.0, 5.0, 0.95),
    "surprised": (5.0, 0.0, 1.1),
    "confused": (2.0, 9.0, 1.0),
    "neutral": (0.0, 0.0, 1.0),
}


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


class AvatarDriver:
    """The desktop pet's state -> scene properties, once per animation tick.

    Pure bookkeeping (no Qt), so it is unit-testable: frame() returns only the
    properties that changed since the last call, for Avatar3DView.apply()."""

    def __init__(self, model: str, rng: random.Random | None = None) -> None:
        self.model = canonical_model(model)
        self._actions = _ACTIONS[self.model]
        self._self_ending = _SELF_ENDING[self.model]
        self.idle = self._actions["idle"]
        self._sent: dict[str, object] = {}
        self._voice_was_live = False
        self._rng = rng or random.Random()
        self._next_gaze_break = 0.0
        self._gaze_break_until = 0.0
        self._gaze_break_side = 1.0
        self._heard_from = None  # when you started talking (listening), or None
        self._heard_at = 0.0
        self._last_nod = float("-inf")
        self._nods = 0

    def _look(self, look: str, status: str, cursor: tuple[float, float], body_yaw: float, facing: int, now: float) -> tuple[float, float]:
        """(head yaw, pitch) relative to her body, for where she's looking."""
        if status == "thinking":
            # People look up and away while they think, then back to you.
            return -body_yaw - facing * THINK_AWAY[0], THINK_AWAY[1]
        dx, dy = cursor
        if look == "near_cursor":
            look = "cursor" if math.hypot(dx, dy) <= NEAR_CURSOR_PX else "ahead"
        if look == "user":
            if now >= self._next_gaze_break:
                self._gaze_break_until = now + GAZE_BREAK_S
                self._gaze_break_side = self._rng.choice((-1.0, 1.0))
                self._next_gaze_break = now + self._rng.uniform(*GAZE_BREAK_EVERY_S)
            if now < self._gaze_break_until:
                return -body_yaw + self._gaze_break_side * GAZE_BREAK_ANGLE[0], GAZE_BREAK_ANGLE[1]
            return -body_yaw, EYE_CONTACT_PITCH
        if look == "cursor":
            yaw = math.degrees(math.atan2(dx, LOOK_DEPTH_PX)) - body_yaw
            pitch = math.degrees(math.atan2(-dy, LOOK_DEPTH_PX))
            return _clamp(yaw, -HEAD_YAW_LIMIT, HEAD_YAW_LIMIT), _clamp(pitch, -25.0, 30.0)
        if look == "down":
            return 0.0, -14.0
        return 0.0, 0.0

    def nod(self, now: float) -> None:
        """One nod, on request (a seated acknowledgement, ui_director.py)."""
        self._nods += 1
        self._last_nod = now

    def _listening_nod(self, status: str, mic_level: float, now: float) -> None:
        """While she listens: you talk, then pause -- she nods."""
        if status != "listening":
            self._heard_from = None
            return
        if mic_level >= LISTEN_LOUD:
            if self._heard_from is None:
                self._heard_from = now
            self._heard_at = now
        elif (
            self._heard_from is not None
            and now - self._heard_at >= LISTEN_PAUSE_S
            and self._heard_at - self._heard_from >= LISTEN_MIN_TALK_S
            and now - self._last_nod >= LISTEN_NOD_GAP_S
        ):
            self._nods += 1
            self._last_nod = now
            self._heard_from = None

    def action_for(self, pet_action: str) -> str:
        return self._actions.get(pet_action, self.idle)

    def frame(
        self,
        *,
        action: str,
        status: str,
        facing: int,
        tilt: float,
        hop: float,
        voice_live: bool,
        mouth_open: bool,
        playing: str | None,
        look: str = "ahead",
        cursor: tuple[float, float] = (0.0, 0.0),
        mood: str = "",
        mic_level: float = 0.0,
        now: float = 0.0,
        expression: str | None = None,
        perched: bool = False,
        mouth_level: float | None = None,
    ) -> dict[str, object]:
        """`playing` is the scene's current action, read back each tick: a
        self-ending one-shot (a 2s wave) outlasts the pet's sprite timing for
        the same gesture, so it is let finish rather than cut back to idle.
        `look` is where her mode says to look, `cursor` the pointer's offset
        from her head in screen pixels (+x right, +y down). `expression` is
        the feeling her face shows when it differs from `mood` -- the
        transient emotion of the line she is speaking (expressions.py).
        `perched` is true while she sits on a window's edge: a seated action
        then plays the model's perch pose, when it has one. `mouth_level`
        (0-1) is how loud her voice is right now (performance.mouth_level);
        with it the glow and the head lift follow the real audio."""
        target = self.action_for(action)
        if perched and action in ("sitting", "sit_down") and self.model in PERCH_ACTION:
            target = PERCH_ACTION[self.model]
        # Her voice starting on an otherwise idle body: a small nod into the line.
        if voice_live and not self._voice_was_live and target == self.idle:
            target = (self._actions.get(expression) if expression else None) or self._actions.get("talk", target)
        elif status == "listening" and target == self.idle and "listen" in self._actions:
            target = self._actions["listen"]
        self._voice_was_live = voice_live
        sent = self._sent.get("action")
        if target == sent or (target == self.idle and sent in self._self_ending and playing == sent):
            target = sent
        # The 2D "turn" clip is a look over her shoulder; in 3D she turns her
        # body that way while it plays (the scene eases the rotation).
        body_facing = (1 if facing >= 0 else -1) * (-1 if action == "turn" else 1)
        travelling = action in ("walk", "run", "walk_start", "walk_stop")
        body_yaw = body_facing * (_TRAVEL_YAW if travelling else _BODY_YAW[self.model])
        yaw, pitch = self._look(look, status, cursor, body_yaw, body_facing, now)
        self._listening_nod(status, mic_level, now)
        mood_pitch, mood_tilt, tempo = MOOD_POSTURE.get(mood, (0.0, 0.0, 1.0))
        if voice_live and mouth_level is not None:
            # Quantized to tenths so a steady voice doesn't resend the scene
            # every tick (the QML eases between values anyway).
            level = round(min(max(float(mouth_level), 0.0), 1.0), 1)
            voice_level = round(0.25 + 0.75 * level, 2)
            talk_bob = round(TALK_BOB * level, 2)
        else:
            voice_level = 1.0 if mouth_open else (0.4 if voice_live else 0.0)
            talk_bob = TALK_BOB if mouth_open else 0.0
        has_phone = action in ("phone", "check_phone")
        has_ball = action in ("ball", "play_ball")
        has_chair = (
            action in ("sit", "sitting", "chair", "sit_chair", "sit_sleep")
            or (perched and self.model not in PERCH_ACTION)
        )
        wanted = {
            "compact": True,  # the pet's tight framing: feet on the window's bottom edge
            "action": target,
            "hasPhone": has_phone,
            "hasBall": has_ball,
            "hasChair": has_chair,
            "propPhone": has_phone,
            "propBall": has_ball,
            "propChair": has_chair,
            # Speaking is not a scene status: her voice pulses the glow through
            # voiceLevel instead (see test_only_listening_and_thinking_reach_the_scene_glow).
            "avatarStatus": status if status in ("listening", "thinking") else "idle",
            "facing": body_facing,
            "travelling": travelling,
            "tiltAngle": round(float(tilt), 2),
            "hop": round(float(hop), 3),
            "voiceLevel": voice_level,
            "lookYaw": round(yaw, 1),
            "lookPitch": round(pitch + mood_pitch, 1),
            "lookRoll": round(mood_tilt * body_facing, 1),  # tilts toward the side she's facing
            "talkBob": talk_bob,
            "nodCount": self._nods,
            "tempo": tempo,
            "mood": mood,
        }
        if self.model in expressions.EXPRESSION_MODELS:
            # Her face: the model's morph targets follow the feeling, on top
            # of whatever the playing clip keyframes into them.
            wanted.update(expressions.scene_properties(expression or mood))
        changed = {k: v for k, v in wanted.items() if self._sent.get(k, object()) != v}
        self._sent.update(changed)
        return changed


# Each model's desktop scene, and the blended model it loads
# (scripts/blend_3d_models.py). Some models are kept out of the public repo
# for licensing (see THIRD_PARTY_NOTICES.md), so what's installed varies.
_SCENES = {
    "michelle": MICHELLE_SCENE_FILE,
    "human": MICHELLE_SCENE_FILE,  # High-fidelity realistic human 3D fallback
    "girl": NIKKI_SCENE_FILE,
    "robot": ROBOT_SCENE_FILE,
}
_BLENDED = {
    "michelle": SCENE_DIR / "michelle" / "MichelleBlend.qml",
    "human": SCENE_DIR / "michelle" / "MichelleBlend.qml",
    "girl": SCENE_DIR / "mira" / "MiraBlend.qml",
    "robot": SCENE_DIR / "robot" / "RobotExpressiveBlend.qml",
}


def installed_models() -> list[str]:
    """MODELS keys whose scene and blended model are present, in menu order."""
    return [key for key, _label in MODELS if _SCENES[key].is_file() and _BLENDED[key].is_file()]


class Avatar3DView(QQuickWidget):
    """Transparent 3D viewport that runs as a separate top-level window and
    tracks the Bubble companion widget.

    On Windows, a QQuickWidget (OpenGL) embedded as a child of a
    WA_TranslucentBackground parent is invisible: Qt's compositor clips the
    child's GL surface against the parent's transparent window.  Running the
    3D view as its own frameless transparent top-level window, kept in sync
    with the Bubble via sync_to_companion(), solves this completely.
    Qt.WindowTransparentForInput lets all mouse events fall through to the
    Bubble underneath, so dragging and tapping still work.
    """

    def __init__(self, companion, model_type: str = DEFAULT_MODEL, on_ready=None) -> None:
        # Top-level window — NOT a Qt child of Bubble
        super().__init__(parent=None)
        self._companion = companion

        # Frameless, transparent, always-on-top, no taskbar entry.
        # Mouse events are captured by this view and forwarded directly
        # to the companion Bubble via mousePressEvent/mouseReleaseEvent below.
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setClearColor(QColor(0, 0, 0, 0))
        self.setResizeMode(QQuickWidget.SizeRootObjectToView)

        # Smooth high-performance rendering format: 4x MSAA (none on a low-memory
        # machine, see core/resources.py), 24-bit depth, 8-bit alpha, VSync
        fmt = self.format()
        fmt.setAlphaBufferSize(8)
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)
        fmt.setSamples(resources.pick(low=0, balanced=4))
        fmt.setSwapInterval(1)
        self.setFormat(fmt)

        self.model_type = DEFAULT_MODEL
        self._on_ready = on_ready
        self._last_props: dict[str, object] = {}
        self._last_action: str | None = None
        self._last_status: str | None = None
        self._last_facing: int = 1
        self._last_tilt: float = 0.0
        self._ready_signaled = False
        self._frame_swapped_connected = False

        self.statusChanged.connect(self._on_status_changed)
        # quickWindow() is None until QML loads; frameSwapped is connected
        # later in _connect_frame_swapped() once the scene is Ready.
        self.set_model(model_type)

    # ------------------------------------------------------------------
    # Geometry sync — called by Bubble on move / resize / show
    # ------------------------------------------------------------------

    def sync_to_companion(self) -> None:
        """Move and resize this window to exactly overlay the Bubble."""
        c = self._companion
        if c is None:
            return
        from PySide6.QtCore import QPoint
        if hasattr(c, "mapToGlobal") and c.isVisible():
            pos = c.mapToGlobal(QPoint(0, 0))
            if not getattr(self, "_synced_visible", False):
                self._synced_visible = True
                print(f"Nikki 3D: Viewport overlaid at screen ({pos.x()}, {pos.y()}) [size {c.width()}x{c.height()}]", flush=True)
        else:
            pos = c.pos()
        self.setGeometry(pos.x(), pos.y(), c.width(), c.height())

    # ------------------------------------------------------------------
    # QML readiness
    # ------------------------------------------------------------------

    def _connect_frame_swapped(self) -> None:
        """Connect QQuickWindow.frameSwapped once the scene is loaded.
        quickWindow() is None before the first successful setSource."""
        if getattr(self, "_frame_swapped_connected", False):
            return
        qw = self.quickWindow()
        if qw is not None:
            qw.frameSwapped.connect(self._on_frame_swapped)
            self._frame_swapped_connected = True

    def _on_status_changed(self, status: QQuickWidget.Status) -> None:
        if status == QQuickWidget.Ready:
            if not getattr(self, "_ready_logged", False):
                self._ready_logged = True
                print(f"Nikki 3D: Scene '{self.model_type}' compiled & Ready for rendering", flush=True)
            root = self._root()
            if root is not None:
                for name, value in self._last_props.items():
                    root.setProperty(name, value)
                if self._last_action:
                    root.setProperty("action", self._last_action)
                if self._last_status:
                    root.setProperty("avatarStatus", self._last_status)
                root.setProperty("facing", 1 if self._last_facing >= 0 else -1)
                if self._last_tilt:
                    root.setProperty("tiltAngle", self._last_tilt)
                # compact=True tells the scene to frame her with feet at the
                # window's bottom edge (the desktop-pet tight framing).
                root.setProperty("compact", True)
                root.setProperty("lowPower", resources.is_low())
            self._connect_frame_swapped()
            if not self._ready_signaled:
                self._ready_signaled = True
                if callable(self._on_ready):
                    self._on_ready()
        elif status == QQuickWidget.Error:
            errs = [e.toString() for e in self.errors()]
            print(f"Nikki 3D: Scene error: {errs}", flush=True)

    def _on_frame_swapped(self) -> None:
        if not getattr(self, "_rendered_first_frame", False):
            self._rendered_first_frame = True
            print(f"Nikki 3D: First frame rendered to display! 3D avatar is active and visible.", flush=True)
        if not self._ready_signaled:
            self._ready_signaled = True
            if callable(self._on_ready):
                self._on_ready()

    # ------------------------------------------------------------------
    # Model switching
    # ------------------------------------------------------------------

    def set_model(self, model_type: str) -> bool:
        """Switch to one of the installed models (installed_models()). A model
        that isn't installed is refused rather than swapped for another: the
        driver's action names belong to one model's skeleton."""
        self.model_type = canonical_model(model_type)
        if self.model_type not in installed_models():
            logger.warning("3D model %r isn't installed", self.model_type)
            return False
        self._ready_signaled = False
        self._frame_swapped_connected = False
        target = _SCENES[self.model_type]
        print(f"Nikki 3D: Loading model '{self.model_type}' from {target.name}...", flush=True)
        self.setSource(QUrl.fromLocalFile(str(target)))
        if self.status() == QQuickWidget.Error:
            logger.warning("3D scene %s failed to load: %s", target.name, [e.toString() for e in self.errors()])
            return False
        if self.status() == QQuickWidget.Ready:
            self._on_status_changed(QQuickWidget.Ready)
        return True

    # ------------------------------------------------------------------
    # Property bridge
    # ------------------------------------------------------------------

    def _root(self):
        try:
            return self.rootObject()
        except Exception:
            return None

    def apply(self, props: dict[str, object]) -> bool:
        """Push AvatarDriver.frame()'s changed properties into the scene."""
        self._last_props.update(props)
        root = self._root()
        if root is not None:
            for name, value in props.items():
                root.setProperty(name, value)
            return True
        return False

    def playing_action(self) -> str | None:
        root = self._root()
        return root.property("action") if root is not None else None

    def set_action(self, action: str) -> None:
        if action != self._last_action:
            print(f"Nikki 3D: Avatar action changed -> '{action}'", flush=True)
        self._last_action = action
        root = self._root()
        if root is not None:
            root.setProperty("action", action)

    def set_status(self, status: str) -> None:
        self._last_status = status
        root = self._root()
        if root is not None:
            root.setProperty("avatarStatus", status)

    def set_facing(self, facing: int) -> None:
        self._last_facing = 1 if facing >= 0 else -1
        root = self._root()
        if root is not None:
            root.setProperty("facing", self._last_facing)

    def set_tilt(self, tilt_angle: float) -> None:
        self._last_tilt = tilt_angle
        root = self._root()
        if root is not None:
            root.setProperty("tiltAngle", tilt_angle)

    # This window takes its own mouse input (it is not click-through), so every
    # event is handed to the companion Bubble, which owns tap/drag/menu.
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        c = self._companion
        if c is not None:
            c.mousePressEvent(event)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        c = self._companion
        if c is not None:
            c.mouseMoveEvent(event)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        c = self._companion
        if c is not None:
            c.mouseReleaseEvent(event)
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        c = self._companion
        if c is not None:
            c.mouseDoubleClickEvent(event)
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        c = self._companion
        if c is not None:
            c.contextMenuEvent(event)
        else:
            super().contextMenuEvent(event)
