"""Cross-platform paths and settings. No dbus, no apt-get, no hardcoded /home/<user>."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
HISTORY_DIR = DATA_DIR / "history"
MEMORY_DIR = DATA_DIR / "memory"
BROWSER_PROFILE_DIR = PROJECT_ROOT / ".browser_profile"

for _dir in (DATA_DIR, HISTORY_DIR, MEMORY_DIR, BROWSER_PROFILE_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

MEMORY_EVENTS_FILE = MEMORY_DIR / "events.jsonl"
MEMORY_HABITS_FILE = MEMORY_DIR / "habits.json"

MEETINGS_FILE = DATA_DIR / "meetings.json"
MEETING_STATE_FILE = DATA_DIR / "meeting_state.json"
HISTORY_FILE = HISTORY_DIR / "history.txt"
WORD_FREQ_FILE = HISTORY_DIR / "word_frequency.json"

OWNER_NAME = os.getenv("NIKKI_OWNER_NAME", "Boss")
PROJECTS_DIR = Path(os.getenv("NIKKI_PROJECTS_DIR") or Path.home() / "Projects")
DEFAULT_MEET_LINK = os.getenv("NIKKI_DEFAULT_MEET_LINK", "")
AUTH_REQUIRED = os.getenv("NIKKI_AUTH_REQUIRED", "false").strip().lower() == "true"

# Which camera device cv2.VideoCapture() opens, for every feature that uses
# one (face auth, presence scan, gesture control, camera mini-games). Default
# 0 is usually a laptop's built-in camera; an external/USB webcam commonly
# enumerates at a different index (often 1) and is silently never opened if
# left at the default -- set this if face auth/gestures act like the camera
# never turns on despite an external cam being plugged in.
CAMERA_INDEX = int(os.getenv("NIKKI_CAMERA_INDEX", "0"))

# Force a specific OpenCV capture backend. Empty = OpenCV's default (usually
# fine). Set to "dshow" on Windows if an external/USB webcam opens (right
# index) but shows a blank/frozen/wrong feed -- some external cams only
# enumerate correctly under DirectShow even when the default backend
# silently grabs a different device at that same index.
CAMERA_BACKEND = os.getenv("NIKKI_CAMERA_BACKEND", "").strip().lower()

# Daily-help features (nikki/daily.py): a home location for the morning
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
# ones with `python -m nikki.make_avatar`). Only a startup default -- the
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
# subject to this gate (see ui.py's _say_ambient call sites) -- they're
# either time-critical or already rare enough that throttling them would
# only risk silently dropping something you actually needed to hear.
AMBIENT_SPEECH_GAP_S = float(os.getenv("NIKKI_AMBIENT_SPEECH_GAP_S", "150"))
