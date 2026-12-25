"""Cross-platform paths and settings. No dbus, no apt-get, no hardcoded /home/<user>."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from nikki.core import language, resources


def is_frozen() -> bool:
    """True when running inside a packaged PyInstaller / MSIX bundle."""
    return bool(getattr(sys, "frozen", False))


def bundle_root() -> Path:
    """Read-only root containing bundled assets (supports PyInstaller _MEIPASS)."""
    if is_frozen():
        if hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS)
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "_internal").is_dir():
            return exe_dir / "_internal"
        return exe_dir
    return Path(__file__).resolve().parent.parent.parent


def writable_root() -> Path:
    """User-writable root for data/, .env, and browser state."""
    if is_frozen():
        override = os.getenv("NIKKI_WRITABLE_ROOT")
        if override:
            return Path(override)
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable.txt").is_file() or (exe_dir / ".env").is_file() or (exe_dir / "data").is_dir():
            try:
                test_file = exe_dir / ".perm_test"
                test_file.touch(exist_ok=True)
                test_file.unlink(missing_ok=True)
                return exe_dir
            except (OSError, PermissionError):
                pass
        local_app = os.getenv("LOCALAPPDATA")
        if local_app:
            candidate = Path(local_app) / "Nikki"
            try:
                candidate.mkdir(parents=True, exist_ok=True)
                test_file = candidate / ".perm_test"
                test_file.touch(exist_ok=True)
                test_file.unlink(missing_ok=True)
                return candidate
            except (OSError, PermissionError):
                pass
        if sys.platform == "darwin":
            platform_dir = Path.home() / "Library" / "Application Support" / "Nikki"
        elif sys.platform.startswith("linux"):
            xdg_data = os.getenv("XDG_DATA_HOME")
            platform_dir = (Path(xdg_data) if xdg_data else Path.home() / ".local" / "share") / "Nikki"
        else:
            platform_dir = Path.home() / ".nikki"
        try:
            platform_dir.mkdir(parents=True, exist_ok=True)
            return platform_dir
        except (OSError, PermissionError):
            pass
        home_candidate = Path.home() / ".nikki"
        try:
            home_candidate.mkdir(parents=True, exist_ok=True)
            return home_candidate
        except (OSError, PermissionError):
            pass
        import tempfile
        return Path(tempfile.gettempdir()) / "Nikki"
    return Path(__file__).resolve().parent.parent.parent


PROJECT_ROOT = bundle_root()
WRITABLE_ROOT = writable_root()
_IN_PYTEST = not is_frozen() and ("pytest" in sys.modules or bool(os.getenv("PYTEST_CURRENT_TEST")))
if not _IN_PYTEST:
    load_dotenv(WRITABLE_ROOT / ".env" if is_frozen() else None, encoding="utf-8-sig")

DATA_DIR = Path(os.getenv("NIKKI_DATA_DIR") or WRITABLE_ROOT / "data")
HISTORY_DIR = DATA_DIR / "history"
MEMORY_DIR = DATA_DIR / "memory"
BROWSER_PROFILE_DIR = WRITABLE_ROOT / ".browser_profile"

for _dir in (DATA_DIR, HISTORY_DIR, MEMORY_DIR, BROWSER_PROFILE_DIR):
    try:
        _dir.mkdir(parents=True, exist_ok=True)
    except (OSError, PermissionError):
        pass

MEMORY_EVENTS_FILE = MEMORY_DIR / "events.jsonl"
MEMORY_HABITS_FILE = MEMORY_DIR / "habits.json"

MEETINGS_FILE = DATA_DIR / "meetings.json"
CALENDAR_FILE = DATA_DIR / "calendar.ics"
CALENDAR_ICS_SOURCE = os.getenv("NIKKI_CALENDAR_ICS", "").strip()
NOTES_FILE = DATA_DIR / "notes.json"
MEETING_STATE_FILE = DATA_DIR / "meeting_state.json"
HISTORY_FILE = HISTORY_DIR / "history.txt"
WORD_FREQ_FILE = HISTORY_DIR / "word_frequency.json"

OWNER_NAME = os.getenv("NIKKI_OWNER_NAME", "Boss")
PROJECTS_DIR = Path(os.getenv("NIKKI_PROJECTS_DIR") or Path.home() / "Projects")
PROJECTS_FILE = DATA_DIR / "projects.json"
DEFAULT_MEET_LINK = os.getenv("NIKKI_DEFAULT_MEET_LINK", "")
AUTH_REQUIRED = os.getenv("NIKKI_AUTH_REQUIRED", "false").strip().lower() == "true"

CAMERA_INDEX = int(os.getenv("NIKKI_CAMERA_INDEX", "0"))

MIC_DEVICE = os.getenv("NIKKI_MIC", "").strip()

STT_BACKEND = os.getenv("NIKKI_STT_BACKEND", "google").strip().lower() or "google"
STT_DEVICE = os.getenv("NIKKI_STT_DEVICE", "").strip().lower() or "cpu"
STT_LANGUAGE = os.getenv("NIKKI_STT_LANGUAGE", "").strip().lower() or "en"

_MULTILINGUAL_STT = {
    "distil-small.en": "small", "distil-medium.en": "medium",
    "distil-large-v2": "large-v2", "distil-large-v3": "large-v3", "distil-large-v3.5": "large-v3",
}


def default_stt_model(device: str, stt_language: str = "en") -> str:
    """The Whisper model to use when NIKKI_STT_MODEL isn't set. Listening
    for more than English needs a multilingual model, and Hindi or Telugu
    need at least "small": base writes Hindi in Urdu letters. small also
    tells Telugu from Hindi better than large-v3-turbo, which writes Telugu
    more accurately once told the language but needs ~1 GB more VRAM."""
    if not language.english_only(language.listen_languages(stt_language)):
        return "small"
    if resources.tiny_machine():
        return "tiny.en"
    if device == "cpu":
        return resources.pick(low="tiny.en", balanced="base.en")
    return resources.pick(low="base.en", balanced="small.en")


def stt_model_for(model: str, stt_language: str) -> str:
    """`model`, or its multilingual sibling when it only knows English and
    other languages are wanted; tiny and base become small, as neither can
    follow Hindi or Telugu."""
    if language.english_only(language.listen_languages(stt_language)):
        return model
    if model in _MULTILINGUAL_STT:
        return _MULTILINGUAL_STT[model]
    sibling = model[:-3] if model.endswith(".en") else model
    return "small" if sibling in ("tiny", "base") else sibling


STT_MODEL = stt_model_for(
    os.getenv("NIKKI_STT_MODEL", "").strip() or default_stt_model(STT_DEVICE, STT_LANGUAGE), STT_LANGUAGE
)

CAMERA_BACKEND = os.getenv("NIKKI_CAMERA_BACKEND", "").strip().lower()

CAMERA_WIDTH = int(os.getenv("NIKKI_CAMERA_WIDTH", "640"))
CAMERA_HEIGHT = int(os.getenv("NIKKI_CAMERA_HEIGHT", "480"))
CAMERA_FPS = int(os.getenv("NIKKI_CAMERA_FPS", "") or resources.pick(low=15, balanced=30))

CAMERA_FULL_SPEED = os.getenv("NIKKI_CAMERA_FULL_SPEED", "true").strip().lower() != "false"

GESTURE_CURSOR_SPEED = float(os.getenv("NIKKI_GESTURE_CURSOR_SPEED", "1.0"))
GESTURE_DEADZONE_DEG = float(os.getenv("NIKKI_GESTURE_DEADZONE_DEG", "2.5"))

HOME_LOCATION = os.getenv("NIKKI_HOME_LOCATION", "").strip()
BREAK_INTERVAL_MIN = float(os.getenv("NIKKI_BREAK_INTERVAL_MIN", "90"))

LONG_SESSION_HOURS = float(os.getenv("NIKKI_LONG_SESSION_HOURS", "5"))

SKIN = os.getenv("NIKKI_SKIN", "nikki").strip().lower()

AMBIENT_SPEECH_GAP_S = float(os.getenv("NIKKI_AMBIENT_SPEECH_GAP_S", "150"))


HEAD_NOD_CONFIDENCE_THRESHOLD = float(os.getenv("NIKKI_HEAD_NOD_CONFIDENCE", "0.8"))
HEAD_SHAKE_CONFIDENCE_THRESHOLD = float(os.getenv("NIKKI_HEAD_SHAKE_CONFIDENCE", "0.8"))
HEAD_NOD_COOLDOWN_STEPS = int(os.getenv("NIKKI_HEAD_NOD_COOLDOWN_STEPS", "24"))
HEAD_SHAKE_COOLDOWN_STEPS = int(os.getenv("NIKKI_HEAD_SHAKE_COOLDOWN_STEPS", "24"))
HEAD_AMBIGUITY_MARGIN = float(os.getenv("NIKKI_HEAD_AMBIGUITY_MARGIN", "0.05"))

EYE_OPEN_THRESHOLD = float(os.getenv("NIKKI_EYE_OPEN_THRESHOLD", "0.2"))
GAZE_DWELL_SECONDS = float(os.getenv("NIKKI_GAZE_DWELL_SECONDS", "1.5"))
GAZE_TRACKING = os.getenv("NIKKI_GAZE_TRACKING", "false").strip().lower() == "true"

AI_TOOLS = os.getenv("NIKKI_AI_TOOLS", "true").strip().lower() == "true"

INTENT_CONFIRM_TIMEOUT_S = float(os.getenv("NIKKI_INTENT_CONFIRM_TIMEOUT_S", "120.0"))


def _safe_float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


AGENT_CURSOR_SPEED = os.getenv("NIKKI_AGENT_CURSOR_SPEED", "normal").strip() or "normal"
AGENT_MOUSE_OVERRIDE_PAUSE_S = _safe_float_env("NIKKI_AGENT_MOUSE_OVERRIDE_PAUSE_S", 4.0)
SENSITIVE_WINDOW_PREFLIGHT = os.getenv("NIKKI_SENSITIVE_WINDOW_PREFLIGHT", "true").strip().lower() != "false"
OVERLAY_ENABLED = os.getenv("NIKKI_OVERLAY_ENABLED", "true").strip().lower() != "false"
OVERLAY_TEXT_COLOR = os.getenv("NIKKI_OVERLAY_TEXT_COLOR", "#FFFFFF").strip() or "#FFFFFF"
OVERLAY_BG_COLOR = os.getenv("NIKKI_OVERLAY_BG_COLOR", "#0F172AD9").strip() or "#0F172AD9"
DOUBLE_ESC_KILL = os.getenv("NIKKI_DOUBLE_ESC_KILL", "true").strip().lower() != "false"
HUD_PINNED = os.getenv("NIKKI_HUD_PINNED", "false").strip().lower() == "true"
STREAM_CLAUSES = os.getenv("NIKKI_STREAM_CLAUSES", "true").strip().lower() != "false"

_INITIAL_OWNER_NAME = OWNER_NAME
_INITIAL_HOME_LOCATION = HOME_LOCATION
_INITIAL_MIC_DEVICE = MIC_DEVICE
_INITIAL_BREAK_INTERVAL_MIN = BREAK_INTERVAL_MIN
_INITIAL_AMBIENT_SPEECH_GAP_S = AMBIENT_SPEECH_GAP_S
_INITIAL_AI_TOOLS = AI_TOOLS


def agent_cursor_speed() -> str:
    from nikki.core import settings

    return settings.get_str("NIKKI_AGENT_CURSOR_SPEED")


def agent_mouse_override_pause_s() -> float:
    from nikki.core import settings

    val = settings.get_float("NIKKI_AGENT_MOUSE_OVERRIDE_PAUSE_S")
    return float(val if val is not None else 4.0)


def sensitive_window_preflight() -> bool:
    from nikki.core import settings

    return settings.get_bool("NIKKI_SENSITIVE_WINDOW_PREFLIGHT")


def overlay_enabled() -> bool:
    from nikki.core import settings

    return settings.get_bool("NIKKI_OVERLAY_ENABLED")


def owner_name() -> str:
    if OWNER_NAME != _INITIAL_OWNER_NAME:
        return OWNER_NAME
    from nikki.core import settings

    return settings.get_str("NIKKI_OWNER_NAME")


def home_location() -> str:
    if HOME_LOCATION != _INITIAL_HOME_LOCATION:
        return HOME_LOCATION
    from nikki.core import settings

    return settings.get_str("NIKKI_HOME_LOCATION")


def mic_device() -> str:
    if MIC_DEVICE != _INITIAL_MIC_DEVICE:
        return MIC_DEVICE
    from nikki.core import settings

    return settings.get_str("NIKKI_MIC")


def break_interval_min() -> float:
    if BREAK_INTERVAL_MIN != _INITIAL_BREAK_INTERVAL_MIN:
        return BREAK_INTERVAL_MIN
    from nikki.core import settings

    val = settings.get_int("NIKKI_BREAK_INTERVAL_MIN")
    return float(val if val is not None else 90)


def ambient_speech_gap_s() -> float:
    if AMBIENT_SPEECH_GAP_S != _INITIAL_AMBIENT_SPEECH_GAP_S:
        return AMBIENT_SPEECH_GAP_S
    from nikki.core import settings

    val = settings.get_int("NIKKI_AMBIENT_SPEECH_GAP_S")
    return float(val if val is not None else 150)


def ai_tools() -> bool:
    if AI_TOOLS != _INITIAL_AI_TOOLS:
        return AI_TOOLS
    from nikki.core import settings

    return settings.get_bool("NIKKI_AI_TOOLS")
