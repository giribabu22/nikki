"""Cross-platform paths and settings. No dbus, no apt-get, no hardcoded /home/<user>."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from nikki.core import resources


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
        # Portable mode: if portable.txt or .env or data/ exists in exe_dir and is writable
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
load_dotenv(WRITABLE_ROOT / ".env" if is_frozen() else None)

# NIKKI_DATA_DIR relocates all persistent state; tests/conftest.py points it
# at a throwaway folder so a test run never touches the real data/.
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

# Which camera device cv2.VideoCapture() opens, for every feature that uses
# one (face auth, presence scan, gesture control, camera mini-games). Default
# 0 is usually a laptop's built-in camera; an external/USB webcam commonly
# enumerates at a different index (often 1) and is silently never opened if
# left at the default -- set this if face auth/gestures act like the camera
# never turns on despite an external cam being plugged in.
CAMERA_INDEX = int(os.getenv("NIKKI_CAMERA_INDEX", "0"))

# Which microphone speech recognition listens on (stt.py): part of its name
# as Windows shows it (e.g. "Realtek", "Headset") or a device index from
# scripts/mic_check.py. Empty = the Windows default recording device -- which
# is the wrong mic whenever e.g. plugged-in earphones become the default but
# you're talking to the laptop.
MIC_DEVICE = os.getenv("NIKKI_MIC", "").strip()

# Speech recognition runs on this PC (faster-whisper, stt.py) unless set to
# "google", the old Google Web Speech endpoint. NIKKI_STT_MODEL is the local
# model; tiny.en, base.en, small.en and medium.en trade speed for accuracy.
STT_BACKEND = os.getenv("NIKKI_STT_BACKEND", "whisper").strip().lower() or "whisper"
# Where Whisper runs. "cpu" (the default) never touches the GPU or torch:
# using the GPU means importing torch just for its CUDA libraries, ~0.5 GB
# of RAM and ~4.5 GB of mapped DLLs in Nikki's process. "cuda" tries the
# NVIDIA GPU first (needs torch installed) and falls back to the CPU.
STT_DEVICE = os.getenv("NIKKI_STT_DEVICE", "").strip().lower() or "cpu"
# Measured on the CPU (int8, a 4 s sentence): tiny.en ~0.5 s / 240 MB,
# base.en ~0.9 s / 330 MB, small.en ~3.9 s / 600 MB -- too slow to wait for.
# So on the CPU the default is base.en (tiny.en on a low-memory machine);
# on the GPU small.en stays the default.


def default_stt_model(device: str) -> str:
    """The Whisper model to use when NIKKI_STT_MODEL isn't set."""
    if resources.tiny_machine():
        return "tiny.en"
    if device == "cpu":
        return resources.pick(low="tiny.en", balanced="base.en")
    return resources.pick(low="base.en", balanced="small.en")


STT_MODEL = os.getenv("NIKKI_STT_MODEL", "").strip() or default_stt_model(STT_DEVICE)

# Force a specific OpenCV capture backend. Empty = OpenCV's default (usually
# fine). Set to "dshow" on Windows if an external/USB webcam opens (right
# index) but shows a blank/frozen/wrong feed -- some external cams only
# enumerate correctly under DirectShow even when the default backend
# silently grabs a different device at that same index.
CAMERA_BACKEND = os.getenv("NIKKI_CAMERA_BACKEND", "").strip().lower()

# Capture resolution/FPS request, sent to the driver right after opening.
# Without this the camera runs at whatever its driver default happens to be
# -- often fine, but some webcams default to 1080p+, which needlessly
# multiplies MediaPipe's per-frame inference cost in gestures.py/
# vision_games.py for no accuracy benefit (hand-landmark detection doesn't
# need more than a few hundred pixels across). 480p/30fps is plenty for
# both hand tracking and face auth; override via env if a particular camera
# needs something else. cv2 treats these as a *request*, not a guarantee --
# a camera that can't do the exact mode falls back to its closest match.
CAMERA_WIDTH = int(os.getenv("NIKKI_CAMERA_WIDTH", "640"))
CAMERA_HEIGHT = int(os.getenv("NIKKI_CAMERA_HEIGHT", "480"))
# Half the frame rate on a low-memory machine: half the frames to decode and
# run through hand/face tracking, which is where the camera's CPU goes.
CAMERA_FPS = int(os.getenv("NIKKI_CAMERA_FPS", "") or resources.pick(low=15, balanced=30))

# While gesture control or hand play is running, opt out of Windows power
# throttling so MediaPipe runs at full CPU speed (see nikki/core/power.py:
# ~2x faster frames on a hybrid-core laptop). false keeps Windows' default,
# e.g. to save battery at the cost of a laggier cursor.
CAMERA_FULL_SPEED = os.getenv("NIKKI_CAMERA_FULL_SPEED", "true").strip().lower() != "false"

# Feel of gesture control's head-steered cursor (gestures.py). SPEED scales
# its top speed (1.0 = default, 0.5 = half as fast). DEADZONE is how far, in
# degrees, the head can sit off-center before the cursor moves at all --
# raise it if the cursor creeps while you hold still, lower it if small
# head turns feel ignored.
GESTURE_CURSOR_SPEED = float(os.getenv("NIKKI_GESTURE_CURSOR_SPEED", "1.0"))
GESTURE_DEADZONE_DEG = float(os.getenv("NIKKI_GESTURE_DEADZONE_DEG", "2.5"))

# Daily-help features (nikki/companion/daily.py): a home location for the morning
# briefing's weather line (blank = briefing skips weather rather than
# guessing), and how long a continuous work session runs before Nikki
# suggests a break.
HOME_LOCATION = os.getenv("NIKKI_HOME_LOCATION", "").strip()
BREAK_INTERVAL_MIN = float(os.getenv("NIKKI_BREAK_INTERVAL_MIN", "90"))

# How many hours the LAPTOP itself (psutil.boot_time(), not just this app's
# own session) can run before Nikki interrupts with a "you've been at this
# a long time" nudge -- distinct from BREAK_INTERVAL_MIN, which only counts
# time since Nikki started.
LONG_SESSION_HOURS = float(os.getenv("NIKKI_LONG_SESSION_HOURS", "5"))

# Which avatar the pet wears by default (sprites.py). "nikki" is the
# built-in hand-drawn character; "milo"/"coco"/"pip" are procedurally
# generated skins shipped in nikki/assets/skins/ (regenerate or author new
# ones with `python -m nikki.avatar.make_avatar`). Only a startup default -- the
# right-click Appearance > Avatar menu switches at runtime and the choice
# persists in data/appearance.json, so this env var just seeds the first run.
SKIN = os.getenv("NIKKI_SKIN", "nikki").strip().lower()

# Minimum gap (seconds) between consecutive AMBIENT remarks -- proximity/
# presence greetings, drag/petted flourishes, idle quips, app-focus/habit
# comments, weather/build/download ambient lines, and other "flavor" chatter
# that isn't a direct reply to something you said or a time-critical alert.
# Independent per-event cooldowns already exist (see reactions.py), but
# several different UNRELATED events firing within the same minute or two
# used to queue up and get spoken back-to-back with no pause -- this is a
# second, global gate shared across all of them. Reminders, guard alerts,
# focus-mode notices, and daily briefings/recaps are deliberately NOT
# subject to this gate (see ui_speech.py's _say_ambient call sites) -- they're
# either time-critical or already rare enough that throttling them would
# only risk silently dropping something you actually needed to hear.
AMBIENT_SPEECH_GAP_S = float(os.getenv("NIKKI_AMBIENT_SPEECH_GAP_S", "150"))


# -- HCI Central Config (M4.5 / T003) -----------------------------------------
# Head gesture recognition thresholds & debounce steps (coordinator.py / nod.py / shake.py)
HEAD_NOD_CONFIDENCE_THRESHOLD = float(os.getenv("NIKKI_HEAD_NOD_CONFIDENCE", "0.8"))
HEAD_SHAKE_CONFIDENCE_THRESHOLD = float(os.getenv("NIKKI_HEAD_SHAKE_CONFIDENCE", "0.8"))
HEAD_NOD_COOLDOWN_STEPS = int(os.getenv("NIKKI_HEAD_NOD_COOLDOWN_STEPS", "24"))
HEAD_SHAKE_COOLDOWN_STEPS = int(os.getenv("NIKKI_HEAD_SHAKE_COOLDOWN_STEPS", "24"))
HEAD_AMBIGUITY_MARGIN = float(os.getenv("NIKKI_HEAD_AMBIGUITY_MARGIN", "0.05"))

# Eye tracking & gaze thresholds (gaze_estimator.py / dwell)
EYE_OPEN_THRESHOLD = float(os.getenv("NIKKI_EYE_OPEN_THRESHOLD", "0.2"))
GAZE_DWELL_SECONDS = float(os.getenv("NIKKI_GAZE_DWELL_SECONDS", "1.5"))
# Gaze estimation runs on every gesture-control frame when on. Off until a
# feature consumes its dwell events (M7), so it costs nothing meanwhile.
GAZE_TRACKING = os.getenv("NIKKI_GAZE_TRACKING", "false").strip().lower() == "true"

# The AI fallback may act through safe tools (ai/planner.py) when an LLM
# key is set; "false" keeps it to conversation only.
AI_TOOLS = os.getenv("NIKKI_AI_TOOLS", "true").strip().lower() == "true"

# Intent & safety confirmation timeout
INTENT_CONFIRM_TIMEOUT_S = float(os.getenv("NIKKI_INTENT_CONFIRM_TIMEOUT_S", "120.0"))
