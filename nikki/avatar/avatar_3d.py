"""Real-time 3D avatar view for Nikki using QtQuick3D and QQuickWidget.

Renders fully animated 3D human female character models in real time with skeletal limb movements
(dance, pose, stride), lighting, reactive auras, and transparent desktop background.
"""
from __future__ import annotations

import logging
import math
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtQuickWidgets import QQuickWidget

from nikki.avatar import expressions
from nikki.core import resources
from nikki.core.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

SCENE_DIR = PROJECT_ROOT / "nikki" / "assets" / "3d"
ASYNC_LOADER_FILE = SCENE_DIR / "AsyncAvatarLoader.qml"
DEFAULT_SCENE_LOAD_TIMEOUT_S = 60.0
DEFAULT_PREFETCH_TIMEOUT_S = 15.0
DEFAULT_PREFETCH_WORKERS = 8
_PREFETCH_SUFFIXES = frozenset({".qml", ".qad", ".mesh", ".png", ".jpg", ".jpeg"})
NIKKI_SCENE_FILE = SCENE_DIR / "mira" / "NikkiDesktopScene.qml"
CLONEX_SCENE_FILE = SCENE_DIR / "clonex" / "ClonexDesktopScene.qml"
MICHELLE_SCENE_FILE = SCENE_DIR / "michelle" / "MichelleDesktopScene.qml"
ROBOT_SCENE_FILE = SCENE_DIR / "robot" / "RobotDesktopScene.qml"


MODELS = (
    ("robot", "Robot (3D)"),
    ("michelle", "Michelle (3D)"),
    ("human", "CloneX (3D)"),
    ("girl", "Anime Nikki (3D)"),
)
DEFAULT_MODEL = "robot"

_ACTIONS = {
    "michelle": {
        "idle": "idle", "stand": "idle", "walk": "sim_walk", "sim_walk": "sim_walk", "run": "sim_run", "sim_run": "sim_run", "dance": "sim_dance", "sim_dance": "sim_dance",
        "sit": "sit", "sit_down": "sit", "sitting": "sit", "chair": "sit", "sleepy": "sit_sleep", "sleep": "sit_sleep", "stand_up": "idle",
        "phone": "idle", "check_phone": "idle", "ball": "happy", "play_ball": "happy",
        "sad": "pose", "apology": "apology", "grumpy": "sulk", "dead": "pose",
        "bow": "bow", "thank_you": "thank_you", "talk": "talk",
        "cheer": "cheer", "stretch": "stretch", "yawn": "stretch", "wave": "wave", "tease": "tilt_head", "shocked": "surprise", "happy": "happy", "proud": "proud", "listen": "listen", "agree": "agree", "disagree": "headShake",
        "nod": "agree", "headShake": "headShake", "shake_head": "headShake", "bounce": "sim_jump", "celebrate": "celebrate", "sulk": "sulk", "shrug": "shrug", "tilt_head": "tilt_head", "thoughtful": "thoughtful",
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
        "idle": "idle", "stand": "idle", "walk": "walk", "sim_walk": "walk", "run": "run", "sim_run": "run", "dance": "dance", "sim_dance": "dance",
        "sit": "sit", "sit_down": "sit", "sitting": "sit", "chair": "sit", "stand_up": "stand", "sleepy": "sit", "sleep": "sit",
        "phone": "idle", "check_phone": "idle", "ball": "jump", "play_ball": "jump",
        "turn_left": "turn", "sim_turn_left": "turn", "turn_right": "turn", "strafe_left": "idle", "strafe_right": "idle", "walk_back": "idle", "run_back": "idle", "dead": "idle",
        "cheer": "cheer", "stretch": "cheer", "yawn": "cheer", "wave": "wave", "thank_you": "wave", "bow": "turn", "talk": "happy", "happy": "happy", "proud": "cheer", "sad": "turn", "apology": "turn", "grumpy": "turn", "shocked": "surprise", "tease": "shy", "listen": "listen",
        "nod": "happy", "agree": "happy", "disagree": "turn", "headShake": "turn", "shake_head": "turn", "jump": "jump", "bounce": "jump", "celebrate": "cheer", "sulk": "turn", "shrug": "turn", "tilt_head": "shy", "thoughtful": "turn",
        "land": "jump", "landing": "jump", "land_soft": "jump", "land_hard": "jump", "stumble": "turn", "stumble_back": "turn", "stumble_side": "turn", "slide": "turn",
        "balance": "turn", "sim_balance": "turn", "sim_jump": "jump", "sim_land_soft": "jump", "sim_land_hard": "jump", "sim_stumble_back": "turn", "sim_stumble_side": "turn",
    },
    "girl": {
        "idle": "Idle", "stand": "StandUp", "walk": "Walk", "sim_walk": "Walk", "run": "Run", "sim_run": "Run", "dance": "Cheer", "sim_dance": "Cheer",
        "sit": "SitIdle", "chair": "SitIdle", "phone": "Idle", "ball": "Cheer",
        "sleepy": "SitIdle", "sleep": "SitIdle", "sit_down": "SitDown", "sitting": "SitIdle", "stand_up": "StandUp",
        "bow": "Expression_happy", "thank_you": "Expression_happy", "talk": "Expression_happy",
        "cheer": "Cheer", "stretch": "Cheer", "yawn": "Cheer", "wave": "Wave", "tease": "Expression_shy",
        "sad": "Expression_sad", "apology": "Expression_sad", "grumpy": "Expression_angry",
        "shocked": "Expression_surprised", "dead": "SitIdle", "happy": "Expression_happy", "proud": "Cheer",
        "nod": "Expression_happy", "agree": "Expression_happy", "disagree": "Expression_sad", "headShake": "Expression_sad", "shake_head": "Expression_sad", "jump": "Cheer", "bounce": "Cheer", "celebrate": "Cheer", "sulk": "Expression_sad", "shrug": "Expression_shy", "tilt_head": "Expression_shy", "thoughtful": "SitIdle",
        "land": "Cheer", "landing": "Cheer", "land_soft": "Cheer", "land_hard": "Cheer", "stumble": "Expression_shy", "stumble_back": "Expression_shy", "stumble_side": "Expression_shy", "slide": "Expression_shy",
        "balance": "Expression_shy", "sim_balance": "Expression_shy", "sim_jump": "Cheer", "sim_land_soft": "Cheer", "sim_land_hard": "Cheer", "sim_stumble_back": "Expression_shy", "sim_stumble_side": "Expression_shy",
        "turn_left": "Expression_shy", "sim_turn_left": "Expression_shy",
    },
    "robot": {
        "idle": "Idle", "stand": "Standing", "walk": "Walking", "sim_walk": "Walking", "run": "Running", "sim_run": "Running", "dance": "Dance", "sim_dance": "Dance",
        "sit": "Sitting", "chair": "Sitting", "phone": "Idle", "ball": "Jump",
        "sleepy": "Sitting", "sleep": "Sitting", "sit_down": "Sitting", "sitting": "Sitting", "stand_up": "Standing",
        "bow": "Yes", "thank_you": "Yes", "cheer": "Jump", "stretch": "Jump", "yawn": "Jump", "wave": "Wave",
        "tease": "No", "sad": "No", "apology": "No", "dead": "Death", "happy": "Yes", "proud": "ThumbsUp", "shocked": "Jump",
        "nod": "Yes", "agree": "Yes", "disagree": "No", "headShake": "No", "shake_head": "No", "jump": "Jump", "bounce": "Jump", "celebrate": "Jump", "sulk": "No", "shrug": "No", "tilt_head": "No", "thoughtful": "Sitting", "thumbs_up": "ThumbsUp", "punch": "Punch",
        "land": "Jump", "landing": "Jump", "land_soft": "Jump", "land_hard": "Jump", "stumble": "No", "stumble_back": "No", "stumble_side": "No", "slide": "No",
        "balance": "Sitting", "sim_balance": "Sitting", "sim_jump": "Jump", "sim_land_soft": "Jump", "sim_land_hard": "Jump", "sim_stumble_back": "No", "sim_stumble_side": "No",
        "turn_left": "No", "sim_turn_left": "No",
    },
}

PERCH_ACTION = {"michelle": "perch"}
PERCH_DANGLE = {"michelle": 0.22}

_SELF_ENDING = {
    "michelle": {
        "wave", "cheer", "happy", "shy", "surprise", "agree", "headShake", "bow", "thank_you", "stretch", "shrug",
        "tilt_head", "tease", "celebrate", "talk", "apology", "jump", "bounce", "walk_start", "walk_stop",
        "sim_jump", "sim_land_soft", "sim_land_hard", "sim_stumble_back", "sim_stumble_side", "sim_balance",
    },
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


_BODY_YAW = {"michelle": 25.0, "human": 25.0, "girl": 18.0, "robot": 30.0}
_TRAVEL_YAW = 75.0

LOOK_DEPTH_PX = 700.0
NEAR_CURSOR_PX = 450.0
HEAD_YAW_LIMIT = 65.0
EYE_CONTACT_PITCH = 4.0
THINK_AWAY = (24.0, 14.0)
GAZE_BREAK_EVERY_S = (4.0, 9.0)
GAZE_BREAK_S = 0.7
GAZE_BREAK_ANGLE = (16.0, -6.0)
TALK_BOB = 3.5
LISTEN_LOUD = 0.2
LISTEN_PAUSE_S = 0.5
LISTEN_MIN_TALK_S = 0.8
LISTEN_NOD_GAP_S = 2.2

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
        self._heard_from = None
        self._heard_at = 0.0
        self._last_nod = float("-inf")
        self._nods = 0
        self._sent_mouth_level: float | None = None

    def _look(self, look: str, status: str, cursor: tuple[float, float], body_yaw: float, facing: int, now: float) -> tuple[float, float]:
        """(head yaw, pitch) relative to her body, for where she's looking."""
        if status == "thinking":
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
        if voice_live and (
            (not self._voice_was_live and target == self.idle)
            or (self.model == "girl" and (target == self.idle or target.startswith("Expression_")))
        ):
            target = (self._actions.get(expression) if expression else None) or self._actions.get("talk", target)
        elif status == "listening" and target == self.idle and "listen" in self._actions:
            target = self._actions["listen"]
        self._voice_was_live = voice_live
        sent = self._sent.get("action")
        if target == sent or (target == self.idle and sent in self._self_ending and playing == sent):
            target = sent
        body_facing = (1 if facing >= 0 else -1) * (-1 if action == "turn" else 1)
        travelling = action in ("walk", "run", "walk_start", "walk_stop", "sim_walk", "sim_run")
        body_yaw = body_facing * (_TRAVEL_YAW if travelling else _BODY_YAW[self.model])
        yaw, pitch = self._look(look, status, cursor, body_yaw, body_facing, now)
        self._listening_nod(status, mic_level, now)
        mood_pitch, mood_tilt, tempo = MOOD_POSTURE.get(mood, (0.0, 0.0, 1.0))
        if voice_live and mouth_level is not None:
            raw_level = round(min(max(float(mouth_level), 0.0), 1.0), 2)
            prev_level = self._sent_mouth_level
            if prev_level is None or raw_level == 0.0 or abs(raw_level - prev_level) >= 0.05:
                level = raw_level
                self._sent_mouth_level = level
            else:
                level = prev_level
            voice_level = round(0.25 + 0.75 * level, 2)
            talk_bob = round(TALK_BOB * level, 2)
        else:
            self._sent_mouth_level = None
            level = 1.0 if mouth_open else 0.0
            voice_level = 1.0 if mouth_open else (0.4 if voice_live else 0.0)
            talk_bob = TALK_BOB if mouth_open else 0.0
        has_phone = action in ("phone", "check_phone")
        has_ball = action in ("ball", "play_ball")
        has_chair = (
            action in ("sit", "sitting", "chair", "sit_chair", "sit_sleep", "sleep", "sleepy")
            or (perched and self.model not in PERCH_ACTION)
        )
        wanted = {
            "compact": True,
            "action": target,
            "hasPhone": has_phone,
            "hasBall": has_ball,
            "hasChair": has_chair,
            "propPhone": has_phone,
            "propBall": has_ball,
            "propChair": has_chair,
            "avatarStatus": status if status in ("listening", "thinking") else "idle",
            "facing": body_facing,
            "travelling": travelling,
            "tiltAngle": round(float(tilt), 2),
            "hop": round(float(hop), 3),
            "voiceLevel": voice_level,
            "lookYaw": round(yaw, 1),
            "lookPitch": round(pitch + mood_pitch, 1),
            "lookRoll": round(mood_tilt * body_facing, 1),
            "talkBob": talk_bob,
            "nodCount": self._nods,
            "tempo": tempo,
            "mood": mood,
        }
        if self.model in expressions.EXPRESSION_MODELS:
            wanted.update(expressions.scene_properties(expression or mood))
        if self.model in ("human", "girl", "robot") and (
            (voice_live and mouth_level is not None) or "mouthLevel" in self._sent
        ):
            wanted["mouthLevel"] = level if (voice_live and mouth_level is not None) else 0.0
        changed = {k: v for k, v in wanted.items() if self._sent.get(k, object()) != v}
        self._sent.update(changed)
        return changed


# Note: Michelle's Mixamo mesh ships no facial morph targets or jaw bone, so speech
# drives talkBob, breathing modulation, and PointLight glow; CloneX ("human") uses jawbone_X.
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


def prefetch_model_assets(
    model_type: str,
    cancel_event: threading.Event | None = None,
    *,
    max_workers: int = DEFAULT_PREFETCH_WORKERS,
    timeout_s: float = DEFAULT_PREFETCH_TIMEOUT_S,
) -> int:
    """Warm OS file cache / AV scan state for a 3D model's assets off the UI thread.

    Reads each asset file in bounded 64 KiB chunks so memory overhead stays tiny.
    Respects ``cancel_event`` and ``timeout_s``; per-file I/O errors are ignored.
    """
    scene = _SCENES.get(canonical_model(model_type))
    if scene is None:
        return 0
    model_dir = scene.parent
    if not model_dir.is_dir():
        return 0
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    files = [
        p for p in model_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in _PREFETCH_SUFFIXES
    ]
    if not files:
        return 0

    def _warm_file(path) -> int:
        if cancel_event is not None and cancel_event.is_set():
            return 0
        if time.monotonic() >= deadline:
            return 0
        try:
            with open(path, "rb") as fh:
                while fh.read(65536):
                    if (cancel_event is not None and cancel_event.is_set()) or time.monotonic() >= deadline:
                        return 0
            return 1
        except OSError:
            return 0

    workers = max(1, min(int(max_workers), len(files)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return sum(pool.map(_warm_file, files))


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

    _prefetch_done = Signal(int)

    def __init__(
        self,
        companion,
        model_type: str = DEFAULT_MODEL,
        on_ready=None,
        on_error=None,
        *,
        async_load: bool = True,
        load_timeout_s: float = DEFAULT_SCENE_LOAD_TIMEOUT_S,
        prefetch: bool = True,
        prefetch_timeout_s: float = DEFAULT_PREFETCH_TIMEOUT_S,
    ) -> None:
        super().__init__(parent=None)
        self._companion = companion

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

        fmt = self.format()
        fmt.setAlphaBufferSize(8)
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)
        fmt.setSamples(resources.pick(low=0, balanced=4))
        fmt.setSwapInterval(1)
        self.setFormat(fmt)

        self.model_type = DEFAULT_MODEL
        self._on_ready = on_ready
        self._on_error = on_error
        self._async_load = bool(async_load and ASYNC_LOADER_FILE.is_file())
        self._load_timeout_s = max(0.05, float(load_timeout_s))
        self._prefetch = bool(prefetch and self._async_load)
        self._prefetch_timeout_s = max(0.05, float(prefetch_timeout_s))
        self._prefetch_cancel = threading.Event()
        self._prefetch_thread: threading.Thread | None = None
        self._wrapper_loaded = False
        self._wrapper_signals_connected = False
        self._pending_target: QUrl | None = None
        self._pending_model: str | None = None
        self._load_generation = 0
        self._scene_ready = False
        self._load_error: str | None = None
        self._closed = False
        self._last_props: dict[str, object] = {}
        self._last_action: str | None = None
        self._last_status: str | None = None
        self._last_facing: int = 1
        self._ready_signaled = False
        self._ready_logged = False
        self._frame_swapped_connected = False
        self._rendered_first_frame = False

        self._prefetch_done.connect(self._on_prefetch_done, Qt.QueuedConnection)

        self._start_timer = QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.timeout.connect(self._begin_scene_load)

        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.timeout.connect(self._on_load_timeout)

        self.statusChanged.connect(self._on_status_changed)
        self.set_model(model_type)

    @property
    def scene_ready(self) -> bool:
        return bool(self._scene_ready)

    def is_scene_ready(self) -> bool:
        return bool(self._scene_ready)

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def _ensure_wrapper(self) -> bool:
        if self._wrapper_loaded:
            return True
        if not ASYNC_LOADER_FILE.is_file():
            self._async_load = False
            return False
        self.setSource(QUrl.fromLocalFile(str(ASYNC_LOADER_FILE)))
        if self.status() == QQuickWidget.Error:
            errs = [e.toString() for e in self.errors()]
            logger.warning("Async 3D wrapper failed to load: %s", errs)
            self._load_error = "; ".join(errs) or "Async 3D wrapper failed to load"
            return False
        wrap = super().rootObject()
        if wrap is None:
            self._load_error = "Async 3D wrapper root object is missing"
            return False
        if not self._wrapper_signals_connected:
            wrap.sceneReady.connect(self._on_scene_ready)
            wrap.sceneError.connect(self._on_scene_error)
            self._wrapper_signals_connected = True
        self._wrapper_loaded = True
        return True

    def cancel_load(self) -> None:
        """Stop any pending or in-flight asynchronous 3D scene load."""
        self._load_generation += 1
        self._pending_target = None
        self._pending_model = None
        if hasattr(self, "_prefetch_cancel"):
            self._prefetch_cancel.set()
        if hasattr(self, "_start_timer") and self._start_timer.isActive():
            self._start_timer.stop()
        if hasattr(self, "_load_timer") and self._load_timer.isActive():
            self._load_timer.stop()
        if self._async_load and self._wrapper_loaded:
            wrap = super().rootObject()
            if wrap is not None:
                try:
                    wrap.setProperty("sceneSource", QUrl())
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("avatar.avatar_3d:554", _nikki_exc)

    def closeEvent(self, event) -> None:
        self._closed = True
        self.cancel_load()
        if self._frame_swapped_connected:
            qw = self.quickWindow()
            if qw is not None:
                try:
                    qw.frameSwapped.disconnect(self._on_frame_swapped)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("avatar.avatar_3d:565", _nikki_exc)
            self._frame_swapped_connected = False
        super().closeEvent(event)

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

    def _connect_frame_swapped(self) -> None:
        """Connect QQuickWindow.frameSwapped once the scene is loaded.
        quickWindow() is None before the first successful setSource."""
        if getattr(self, "_frame_swapped_connected", False):
            return
        qw = self.quickWindow()
        if qw is not None:
            qw.frameSwapped.connect(self._on_frame_swapped)
            self._frame_swapped_connected = True

    def _replay_scene_state(self) -> None:
        root = self._root()
        if root is None:
            return
        for name, value in self._last_props.items():
            root.setProperty(name, value)
        if self._last_action:
            root.setProperty("action", self._last_action)
        if self._last_status:
            root.setProperty("avatarStatus", self._last_status)
        root.setProperty("facing", 1 if self._last_facing >= 0 else -1)
        root.setProperty("compact", True)
        root.setProperty("lowPower", resources.is_low())

    def _finalize_scene_ready(self) -> None:
        if self._closed or self._scene_ready:
            return
        if self._load_timer.isActive():
            self._load_timer.stop()
        self._scene_ready = True
        self._load_error = None
        if not self._ready_logged:
            self._ready_logged = True
            print(f"Nikki 3D: Scene '{self.model_type}' compiled & Ready for rendering", flush=True)
        self._replay_scene_state()
        self._connect_frame_swapped()
        if not self._ready_signaled:
            self._ready_signaled = True
            if callable(self._on_ready):
                self._on_ready()

    def _on_status_changed(self, status: QQuickWidget.Status) -> None:
        if self._async_load:
            if status == QQuickWidget.Error:
                errs = [e.toString() for e in self.errors()]
                self._on_scene_error("; ".join(errs) or "3D wrapper error")
            return
        if status == QQuickWidget.Ready:
            self._finalize_scene_ready()
        elif status == QQuickWidget.Error:
            errs = [e.toString() for e in self.errors()]
            msg = "; ".join(errs) or "3D scene error"
            print(f"Nikki 3D: Scene error: {errs}", flush=True)
            self._load_error = msg
            if callable(self._on_error):
                self._on_error(msg)

    def _begin_scene_load(self) -> None:
        if self._closed or self._pending_target is None:
            return
        gen = self._load_generation
        model = self._pending_model or self.model_type
        self._load_timer.start(int(self._load_timeout_s * 1000))
        if self._prefetch:
            cancel = threading.Event()
            self._prefetch_cancel = cancel

            def _worker() -> None:
                try:
                    prefetch_model_assets(
                        model,
                        cancel_event=cancel,
                        timeout_s=min(self._prefetch_timeout_s, self._load_timeout_s),
                    )
                except Exception:
                    logger.debug("3D asset prefetch skipped for %s", model, exc_info=True)
                if not cancel.is_set() and not self._closed:
                    try:
                        self._prefetch_done.emit(gen)
                    except RuntimeError:
                        pass

            thread = threading.Thread(target=_worker, name="nikki-3d-prefetch", daemon=True)
            self._prefetch_thread = thread
            thread.start()
            return
        self._apply_scene_source(gen)

    def _on_prefetch_done(self, generation: int) -> None:
        self._apply_scene_source(generation)

    def _apply_scene_source(self, generation: int) -> None:
        if self._closed or generation != self._load_generation or self._pending_target is None:
            return
        target = self._pending_target
        self._pending_target = None
        self._pending_model = None
        wrap = super().rootObject()
        if wrap is None:
            self._on_scene_error("Async 3D wrapper root object is missing")
            return
        if wrap.property("sceneSource") != QUrl():
            wrap.setProperty("sceneSource", QUrl())
        wrap.setProperty("sceneSource", target)

    def _on_scene_ready(self) -> None:
        if self._closed or not self._async_load:
            return
        wrap = super().rootObject()
        if wrap is None or wrap.property("sceneRoot") is None:
            return
        self._finalize_scene_ready()

    def _on_scene_error(self, message: str = "") -> None:
        if self._closed:
            return
        if self._load_timer.isActive():
            self._load_timer.stop()
        self._scene_ready = False
        msg = message or "3D scene failed to load"
        self._load_error = msg
        logger.warning("3D scene '%s' failed to load: %s", self.model_type, msg)
        print(f"Nikki 3D: Scene error: {msg}", flush=True)
        if callable(self._on_error):
            self._on_error(msg)

    def _on_load_timeout(self) -> None:
        if self._closed or self._scene_ready:
            return
        msg = f"3D scene '{self.model_type}' load timed out after {self._load_timeout_s:.1f}s"
        self.cancel_load()
        self._on_scene_error(msg)

    def _on_frame_swapped(self) -> None:
        if self._closed or not self._scene_ready:
            return
        if not getattr(self, "_rendered_first_frame", False):
            self._rendered_first_frame = True
            print("Nikki 3D: First frame rendered to display! 3D avatar is active and visible.", flush=True)
        if not self._ready_signaled:
            self._ready_signaled = True
            if callable(self._on_ready):
                self._on_ready()

    def set_model(self, model_type: str) -> bool:
        """Switch to one of the installed models (installed_models()). A model
        that isn't installed is refused rather than swapped for another: the
        driver's action names belong to one model's skeleton."""
        self.model_type = canonical_model(model_type)
        if self.model_type not in installed_models():
            logger.warning("3D model %r isn't installed", self.model_type)
            return False
        self.cancel_load()
        self._scene_ready = False
        self._load_error = None
        self._ready_signaled = False
        self._ready_logged = False
        self._rendered_first_frame = False
        target = _SCENES[self.model_type]
        print(f"Nikki 3D: Loading model '{self.model_type}' from {target.name}...", flush=True)
        if self._async_load:
            if not self._ensure_wrapper():
                return False
            self._pending_target = QUrl.fromLocalFile(str(target))
            self._pending_model = self.model_type
            self._start_timer.start(0)
            return True
        self._frame_swapped_connected = False
        self.setSource(QUrl.fromLocalFile(str(target)))
        if self.status() == QQuickWidget.Error:
            errs = [e.toString() for e in self.errors()]
            logger.warning("3D scene %s failed to load: %s", target.name, errs)
            self._load_error = "; ".join(errs) or "3D scene failed to load"
            return False
        if self.status() == QQuickWidget.Ready:
            self._finalize_scene_ready()
        return True

    def _root(self):
        try:
            if self._async_load:
                if not self._scene_ready:
                    return None
                wrap = super().rootObject()
                return wrap.property("sceneRoot") if wrap is not None else None
            return self.rootObject()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("avatar.avatar_3d:771", _nikki_exc)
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

    def mousePressEvent(self, event: QMouseEvent) -> None:
        c = self._companion
        if c is not None:
            c.mousePressEvent(event)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        c = self._companion
        if c is not None:
            c.mouseMoveEvent(event)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        c = self._companion
        if c is not None:
            c.mouseReleaseEvent(event)
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        c = self._companion
        if c is not None:
            c.mouseDoubleClickEvent(event)
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        c = self._companion
        if c is not None:
            c.contextMenuEvent(event)
        else:
            super().contextMenuEvent(event)
