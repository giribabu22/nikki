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

logger = logging.getLogger(__name__)

SCENE_DIR = Path(__file__).resolve().parent.parent / "assets" / "3d"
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
        "idle": "idle", "walk": "walk", "run": "run", "dance": "dance",
        # Seated clips built from her own skeleton (scripts/make_michelle_sit.py);
        # "pose" is her sad, head-down standing clip.
        "sit_down": "sit", "sitting": "sit", "sleepy": "sit_sleep", "stand_up": "idle",
        "sad": "pose", "apology": "pose", "grumpy": "pose", "dead": "pose",
        "bow": "happy", "thank_you": "happy", "talk": "happy",
        "cheer": "cheer", "stretch": "cheer", "wave": "wave", "tease": "shy", "shocked": "surprise", "happy": "happy", "proud": "cheer", "listen": "listen", "agree": "agree", "disagree": "headShake",
    },
    "human": {
        "idle": "idle", "walk": "walk", "run": "run", "dance": "dance",
        "cheer": "cheer", "stretch": "cheer", "wave": "wave", "thank_you": "wave", "bow": "turn", "talk": "happy", "happy": "happy", "proud": "cheer", "sad": "turn", "apology": "turn", "grumpy": "turn", "shocked": "surprise", "tease": "shy", "listen": "listen",
    },
    "girl": {
        "idle": "Idle", "walk": "Walk", "run": "Run", "dance": "Cheer",
        "sleepy": "SitIdle", "sit_down": "SitDown", "sitting": "SitIdle", "stand_up": "StandUp",
        "bow": "Expression_happy", "thank_you": "Expression_happy", "talk": "Expression_happy",
        "cheer": "Cheer", "stretch": "Cheer", "wave": "Wave", "tease": "Expression_shy",
        "sad": "Expression_sad", "apology": "Expression_sad", "grumpy": "Expression_angry",
        "shocked": "Expression_surprised", "dead": "SitIdle", "happy": "Expression_happy", "proud": "Cheer",
    },
    "robot": {
        "idle": "Idle", "walk": "Walking", "run": "Running", "dance": "Dance",
        "sleepy": "Sitting", "sit_down": "Sitting", "sitting": "Sitting", "stand_up": "Standing",
        "bow": "Yes", "thank_you": "Yes", "cheer": "Jump", "stretch": "Jump", "wave": "Wave",
        "tease": "No", "sad": "No", "apology": "No", "dead": "Death", "happy": "Yes", "proud": "ThumbsUp", "shocked": "Jump",
    },
}

# Sitting on a ledge (a window's top edge): a model with a perch pose plays it
# instead of its ground sit, and PERCH_DANGLE is the share of her height below
# the seat line -- her dangling legs -- so the pet window can be placed with
# the legs overlapping the window and the seat on its top edge (motion.
# perch_position). Models without one sit on the edge as they do anywhere.
PERCH_ACTION = {"michelle": "perch"}
PERCH_DANGLE = {"michelle": 0.30}  # measured from scripts/render_avatar.py renders against a drawn ledge

# Model actions that hand back to idle by themselves when their clip ends (the
# model QML's onFinished). The others loop until told otherwise.
_SELF_ENDING = {
    "michelle": {"wave", "cheer", "happy", "shy", "surprise", "agree", "headShake"},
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
        travelling = action in ("walk", "run")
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
        wanted = {
            "compact": True,  # the pet's tight framing: feet on the window's bottom edge
            "action": target,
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
    "human": CLONEX_SCENE_FILE,
    "girl": NIKKI_SCENE_FILE,
    "robot": ROBOT_SCENE_FILE,
}
_BLENDED = {
    "michelle": SCENE_DIR / "michelle" / "MichelleBlend.qml",
    "human": SCENE_DIR / "clonex" / "ClonexBlend.qml",
    "girl": SCENE_DIR / "mira" / "MiraBlend.qml",
    "robot": SCENE_DIR / "robot" / "RobotExpressiveBlend.qml",
}


def installed_models() -> list[str]:
    """MODELS keys whose scene and blended model are present, in menu order."""
    return [key for key, _label in MODELS if _SCENES[key].is_file() and _BLENDED[key].is_file()]


class Avatar3DView(QQuickWidget):
    """Transparent 3D viewport embedded inside desktop companion."""

    def __init__(self, parent=None, model_type: str = DEFAULT_MODEL) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_AlwaysStackOnTop, True)
        self.setClearColor(QColor(0, 0, 0, 0))
        # The scenes declare a 340x440 root; fit it to whatever size this
        # widget is (the default does the reverse and crops the model).
        self.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self.model_type = DEFAULT_MODEL
        self.set_model(model_type)

    def set_model(self, model_type: str) -> bool:
        """Switch to one of the installed models (installed_models()). A model
        that isn't installed is refused rather than swapped for another: the
        driver's action names belong to one model's skeleton."""
        self.model_type = canonical_model(model_type)
        if self.model_type not in installed_models():
            logger.warning("3D model %r isn't installed", self.model_type)
            return False
        target = _SCENES[self.model_type]
        self.setSource(QUrl.fromLocalFile(str(target)))
        if self.status() == QQuickWidget.Error:
            logger.warning("3D scene %s failed to load: %s", target.name, [e.toString() for e in self.errors()])
            return False
        return True

    def _root(self):
        try:
            return self.rootObject()
        except Exception:
            return None

    def apply(self, props: dict[str, object]) -> None:
        """Push AvatarDriver.frame()'s changed properties into the scene."""
        root = self._root()
        if root is not None:
            for name, value in props.items():
                root.setProperty(name, value)

    def playing_action(self) -> str | None:
        root = self._root()
        return root.property("action") if root is not None else None

    def set_action(self, action: str) -> None:
        root = self._root()
        if root is not None:
            root.setProperty("action", action)

    def set_status(self, status: str) -> None:
        root = self._root()
        if root is not None:
            root.setProperty("avatarStatus", status)

    def set_facing(self, facing: int) -> None:
        root = self._root()
        if root is not None:
            root.setProperty("facing", 1 if facing >= 0 else -1)

    def set_tilt(self, tilt_angle: float) -> None:
        root = self._root()
        if root is not None:
            root.setProperty("tiltAngle", tilt_angle)

    # Forward mouse events to parent widget for dragging / tap handling
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        parent = self.parentWidget()
        if parent is not None:
            parent.mousePressEvent(event)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        parent = self.parentWidget()
        if parent is not None:
            parent.mouseMoveEvent(event)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        parent = self.parentWidget()
        if parent is not None:
            parent.mouseReleaseEvent(event)
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        parent = self.parentWidget()
        if parent is not None:
            parent.mouseDoubleClickEvent(event)
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        parent = self.parentWidget()
        if parent is not None:
            parent.contextMenuEvent(event)
        else:
            super().contextMenuEvent(event)
