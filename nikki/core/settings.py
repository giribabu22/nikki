"""The registry of every NIKKI_* setting: name, type, default, what it does,
and whether turning it on watches you or sends something off this machine.

Modules still read the environment themselves; this table is the single place
that says what exists. tests/test_settings.py fails when code reads a setting
that is not listed here, so the list cannot drift. New code should read
through get_bool/get_int/get_float/get_str so defaults live in one place.

`default=None` means the owning module computes the default (a model name, a
port); the summary says where.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Setting:
    name: str
    kind: str
    default: object
    group: str
    summary: str
    privacy: str = ""


def _s(name, kind, default, group, summary, privacy=""):
    return Setting(name, kind, default, group, summary, privacy)


_TABLE = [
    _s("NIKKI_LLM_BACKEND", "str", "cloud", "Brain", "cloud, local (on-device first) or hybrid (cloud first, on-device when it fails)", "cloud"),
    _s("NIKKI_SMOLLM", "bool", True, "Brain", "SmolLM through Ollama answers first (after Gemma when NIKKI_LLM_BACKEND=local); installs Ollama and the model when missing; unset is off under ~6 GB RAM"),
    _s("NIKKI_SMOLLM_MODEL", "str", None, "Brain", "Ollama tag for the default brain (default smollm2:360m-instruct-q8_0 in ai/smol_brain.py)"),
    _s("NIKKI_LOW_MEMORY", "bool", None, "Brain", "Run Ollama with one model loaded and a small tools model; default: on when the PC has under 12 GB of RAM"),
    _s("NIKKI_TOOLS_MODEL", "str", None, "Brain", "Ollama model for tool calls and web tasks; default: the best installed one that can call tools"),
    _s("NIKKI_AGENT_CLOUD_ESCALATE", "bool", False, "Brain", "Let a long or failing task move to the cloud brain (off: tasks stay on this PC)"),
    _s("NIKKI_LLM_BASE_URL", "str", None, "Brain", "Chat endpoint; https or localhost only (default in ai/llm.py)", "cloud"),
    _s("NIKKI_LLM_MODEL", "str", None, "Brain", "Model name, or a comma list tried in order (default in ai/llm.py)", "cloud"),
    _s("NIKKI_LLM_API_KEY", "str", "", "Brain", "API key; moved into the encrypted store at startup", "cloud"),
    _s("NIKKI_LLM_ALLOW_HTTP", "bool", False, "Brain", "Allow a non-local http:// endpoint (sends the key unencrypted)"),
    _s("NIKKI_VISION_MODEL", "str", "", "Brain", "Model(s) for 'look at my screen'; else the chat models", "cloud"),
    _s("NIKKI_AI_TOOLS", "bool", True, "Brain", "Let the model call Nikki's tools (reminders, notes, apps)"),
    _s("NIKKI_AI_FIRST", "bool", True, "Brain", "A local model decides every request before the keyword commands; off: keywords first, as before"),
    _s("NIKKI_ROUTER_MODEL", "str", None, "Brain", "Ollama model that decides requests; default: qwen2.5:7b-instruct when the GPU has room; off disables"),
    _s("NIKKI_ROUTER_NUM_CTX", "int", None, "Brain", "Ollama context window tokens for the request router (min 1024; empty uses execution profile default)"),
    _s("NIKKI_ROUTER_KEEP_ALIVE", "str", "", "Brain", "Ollama keep_alive duration for the request router (empty uses execution profile default)"),
    _s("NIKKI_LLM_TURN_DEADLINE_S", "float", None, "Brain", "Overall deadline in seconds for one local LLM turn (empty uses timeout or 25.0s default in ai/llm.py)"),
    _s("NIKKI_ROUTER_SHORTLIST", "bool", True, "Brain", "Deterministically shortlist candidate tools before sending them to the request router"),
    _s("NIKKI_ROUTER_SHORTLIST_LIMIT", "int", 12, "Brain", "Maximum tools kept by the request router shortlist (min 4)"),
    _s("NIKKI_PLANNER_SHORTLIST", "bool", True, "Brain", "Deterministically shortlist candidate tools before sending them to the planner"),
    _s("NIKKI_PLANNER_SHORTLIST_LIMIT", "int", 16, "Brain", "Maximum tools kept by the planner shortlist (min 6)"),
    _s("NIKKI_AI_FIRST_SMALL", "bool", False, "Brain", "Without GPU room, let qwen2.5:3b decide requests (less accurate)"),
    _s("NIKKI_ACTION_CHECKS", "bool", True, "Brain", "After an action, check it really happened (window opened, music playing, reminder saved), retry once, then say so"),
    _s("NIKKI_RESPONSE_LENGTH", "str", "short", "Brain", "short keeps spoken answers to 1-2 brief sentences by default; detailed allows longer replies"),
    _s("NIKKI_LOCAL_LLM_MODEL", "str", None, "Brain", "On-device model file (default in ai/local_llm_server.py)"),
    _s("NIKKI_LOCAL_LLM_DEVICE", "str", None, "Brain", "On-device model device (default in ai/local_llm_server.py)"),
    _s("NIKKI_LOCAL_LLM_PORT", "int", None, "Brain", "On-device server port (default in ai/local_llm_server.py)"),
    _s("NIKKI_EMBED_RECALL", "bool", False, "Brain", "Fuzzy memory recall (uses the embedding model when cached, else the offline matcher)"),
    _s("NIKKI_EMBED_MODEL", "str", "auto", "Brain", "auto uses the cached embedding model (scripts/fetch_embed_model.py); off never loads it; unset is off on a low-memory PC"),
    _s("NIKKI_DIALOGUE_CLASSIFIER", "str", "off", "Brain", "off (default) or shadow: logs CPU dialogue-act classifier predictions without changing Nikki's behavior"),
    _s("NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT", "str", "", "Brain", "Optional directory containing a SHA-256-pinned dialogue-act classifier artifact for shadow logging"),
    _s("NIKKI_THINKING_SOUNDS", "bool", True, "Brain", "Short filler sound while a reply is being prepared"),
    _s("NIKKI_STT_BACKEND", "str", "google", "Voice", "Speech recognition backend", "senses"),
    _s("NIKKI_STT_GOOGLE_LOCALE", "str", "", "Voice", "Language Google listens for (empty: en-IN when Hindi or Telugu is also listened for, otherwise Google's default)", "senses"),
    _s("NIKKI_STT_MODEL", "str", "base.en", "Voice",
       "Whisper model size (default base.en on the CPU, tiny.en on a low-memory PC, small.en on the GPU; "
       "with other languages: small; large-v3-turbo writes Telugu best when it is the only language listed)", "senses"),
    _s("NIKKI_STT_DEVICE", "str", "cpu", "Voice",
       "Where Whisper runs: cpu or cuda (NVIDIA GPU; finds cuBLAS in the CUDA toolkit, NVIDIA's pip wheels or Ollama; "
       "falls back to cpu)", "senses"),
    _s("NIKKI_STT_CPU_THREADS", "int", None, "Voice",
       "Bounded CPU thread count for local Whisper inference (1-16; empty uses profile-aware cap)"),
    _s("NIKKI_STT_IDLE_UNLOAD_S", "float", None, "Voice",
       "Idle seconds before unloading the local Whisper model; 0 = never (default by performance profile)"),
    _s("NIKKI_STT_LANGUAGE", "str", "en", "Voice",
       "Languages she listens for: en, one code (te), several (en,te,hi: the first wins when unsure) or auto", "senses"),
    _s("NIKKI_STT_PROMPT", "str", "", "Voice", "Names and words that help speech recognition hear you right", "senses"),
    _s("NIKKI_MIC", "str", "", "Voice", "Microphone name or index", "senses"),
    _s("NIKKI_SPEAKER", "str", "", "Voice", "Speaker name or index for her voice; empty uses the Windows default"),
    _s("NIKKI_TTS_BACKEND", "str", "", "Voice",
       "kokoro (small CPU voice, the default), omnivoice (GPU, designed voices, heavy) or light (Windows built-in voice)"),
    _s("NIKKI_KOKORO_MODEL", "str", "fp32", "Voice",
       "Kokoro model file: fp32 (faster on CPU, ~0.5 GB RAM) or int8 (smaller download, slower)"),
    _s("NIKKI_VOICE_UNLOAD_MINUTES", "float", None, "Voice",
       "Idle minutes before the voice model is unloaded; 0 = never (default by performance profile)"),
    _s("NIKKI_TTS_CPU_THREADS", "int", None, "Voice",
       "Bounded intra-op CPU thread count for Kokoro ONNX Runtime sessions (1-16; empty uses profile-aware cap)"),
    _s("NIKKI_TTS_IDLE_UNLOAD_S", "float", None, "Voice",
       "Idle seconds before unloading the voice model; 0 = never (overrides NIKKI_VOICE_UNLOAD_MINUTES)"),
    _s("NIKKI_SILENT_MODE", "bool", False, "Voice",
       "Silent mode: she still hears and does what you ask, but replies in text only and never speaks"),
    _s("NIKKI_VOICE_INTERRUPT", "bool", True, "Voice", "Speak over her to interrupt (listens while she talks)", "senses"),
    _s("NIKKI_DUCK_WHILE_LISTENING", "bool", True, "Voice", "Lower other apps' volume while she listens"),
    _s("NIKKI_CONVERSATION_MODE", "bool", True, "Voice", "Keep listening for a follow-up after she answers", "senses"),
    _s("NIKKI_WAKE_WORD", "str", "false", "Voice", "Continuously listen for an opt-in wake phrase (false, true, or comma-separated phrases)", "microphone"),
    _s("NIKKI_TALK_HOTKEY", "str", "ctrl+alt+n", "Voice", "Global talk hotkey, or off"),
    _s("NIKKI_STOP_HOTKEY", "str", "ctrl+alt+shift+x", "Voice", "Global hotkey that stops every task and cancels waiting approvals, or off"),
    _s("NIKKI_TRANSLATE_TARGET", "str", "en", "Voice", "Default translation language code"),
    _s("NIKKI_PROACTIVE_VISION", "bool", False, "Sensing", "Look at your screen unprompted and comment", "cloud"),
    _s("NIKKI_APP_AWARENESS", "bool", False, "Sensing", "Notice which app is in front", "senses"),
    _s("NIKKI_PRESENCE_SCAN", "bool", False, "Sensing", "Use the camera to notice you are there", "senses"),
    _s("NIKKI_GAZE_TRACKING", "bool", False, "Sensing", "Eye gaze control", "senses"),
    _s("NIKKI_NOTIFICATIONS", "bool", False, "Sensing", "React to Windows notifications", "senses"),
    _s("NIKKI_DOWNLOAD_WATCH", "bool", False, "Sensing", "Notice new files in Downloads", "senses"),
    _s("NIKKI_PASSIVE_MEMORY", "bool", False, "Sensing", "Learn facts from what you say, unprompted", "senses"),
    _s("NIKKI_ACTIVITY_INSIGHTS", "bool", False, "Sensing", "Summarise what you worked on (app names only)", "senses"),
    _s("NIKKI_UI_AUTOMATION", "bool", False, "Sensing", "Read and use controls in allowed apps", "senses"),
    _s("NIKKI_UI_APPS", "str", "notepad,explorer,code,calculatorapp", "Sensing", "Apps UI automation may touch"),
    _s("NIKKI_CAMERA_INDEX", "int", 0, "Camera", "Which camera"),
    _s("NIKKI_CAMERA_BACKEND", "str", "", "Camera", "OpenCV capture backend"),
    _s("NIKKI_CAMERA_WIDTH", "int", 640, "Camera", "Capture width"),
    _s("NIKKI_CAMERA_HEIGHT", "int", 480, "Camera", "Capture height"),
    _s("NIKKI_CAMERA_FPS", "int", 30, "Camera", "Capture frame rate"),
    _s("NIKKI_CAMERA_FULL_SPEED", "bool", True, "Camera", "Run the camera at full speed while gestures are on"),
    _s("NIKKI_AUTH_REQUIRED", "bool", False, "Security", "Require face or passphrase to use Nikki"),
    _s("NIKKI_FALLBACK_PASSPHRASE", "str", None, "Security", "Spoken fallback when the face does not match"),
    _s("NIKKI_FACE_THRESHOLD", "float", 70.0, "Security", "LBPH match distance (lower is stricter)"),
    _s("NIKKI_GESTURE_CURSOR_SPEED", "float", 1.0, "Gestures", "Hand-cursor speed"),
    _s("NIKKI_GESTURE_DEADZONE_DEG", "float", 2.5, "Gestures", "Head-motion dead zone"),
    _s("NIKKI_GAZE_DWELL_SECONDS", "float", 1.5, "Gestures", "Gaze dwell time to click"),
    _s("NIKKI_EYE_OPEN_THRESHOLD", "float", 0.2, "Gestures", "Eye-open ratio"),
    _s("NIKKI_HEAD_AMBIGUITY_MARGIN", "float", 0.05, "Gestures", "Nod/shake ambiguity margin"),
    _s("NIKKI_HEAD_NOD_CONFIDENCE", "float", 0.8, "Gestures", "Nod confidence"),
    _s("NIKKI_HEAD_NOD_COOLDOWN_STEPS", "int", 24, "Gestures", "Nod cooldown (frames)"),
    _s("NIKKI_HEAD_SHAKE_CONFIDENCE", "float", 0.8, "Gestures", "Shake confidence"),
    _s("NIKKI_HEAD_SHAKE_COOLDOWN_STEPS", "int", 24, "Gestures", "Shake cooldown (frames)"),
    _s("NIKKI_ACCESSIBILITY_MODE", "str", "", "Accessibility", "Force accessibility mode on or off"),
    _s("NIKKI_LARGE_TARGET_MODE", "str", "", "Accessibility", "Force large click targets on or off"),
    _s("NIKKI_OWNER_NAME", "str", "Boss", "Companion", "What she calls you"),
    _s("NIKKI_BIRTHDAY", "str", "", "Companion", "Your birthday (MM-DD)"),
    _s("NIKKI_HOME_LOCATION", "str", "", "Companion", "City for weather and gold rates"),
    _s("NIKKI_PERSONALITY_PRESET", "str", "", "Companion", "Personality preset name"),
    _s("NIKKI_SKIN", "str", "nikki", "Companion", "2D skin when no 3D model is chosen"),
    _s("NIKKI_SUGGESTIONS", "bool", True, "Companion", "Proactive suggestions"),
    _s("NIKKI_BREAK_INTERVAL_MIN", "int", 90, "Companion", "Minutes between break nudges"),
    _s("NIKKI_LONG_SESSION_HOURS", "int", 5, "Companion", "Hours before a long-session nudge"),
    _s("NIKKI_IDLE_MINUTES", "int", 5, "Companion", "Idle minutes before she settles"),
    _s("NIKKI_AMBIENT_SPEECH_GAP_S", "int", 150, "Companion", "Minimum seconds between unprompted lines"),
    _s("NIKKI_INTENT_CONFIRM_TIMEOUT_S", "float", 120.0, "Companion", "How long a confirm question waits"),
    _s("NIKKI_HABIT_WINDOW_DAYS", "int", None, "Companion", "Days of habit history (default in companion/daily.py)"),
    _s("NIKKI_WEATHER_POLL_MINUTES", "int", None, "Companion", "Weather check interval (default in companion/weather_watch.py)"),
    _s("NIKKI_DEFAULT_MEET_LINK", "str", "", "Companion", "Meet link used by 'join my meeting'"),
    _s("NIKKI_BROWSER_CHANNEL", "str", "", "Companion",
       "Browser she drives: empty follows your default browser (Edge if that's Firefox/Safari); or msedge, chrome, a browser .exe path, chromium"),
    _s("NIKKI_CALENDAR_ICS", "str", "", "Companion", "Path or URL of a calendar .ics", "cloud"),
    _s("NIKKI_BUILD_STATUS_FILE", "str", "", "Companion", "File a build writes its result to"),
    _s("NIKKI_PROJECTS_DIR", "str", None, "Companion", "Folder containing your projects"),
    _s("NIKKI_WORKSPACE_ROOT", "str", None, "Agent", "Workspace root exposed to agent file tools; empty uses Nikki's project root"),
    _s("NIKKI_DOWNLOADS_DIR", "str", "", "Companion", "Downloads folder to watch"),
    _s("NIKKI_THEME", "str", "", "System", "light (the default), dark, or system to follow Windows"),
    _s("NIKKI_DATA_DIR", "str", None, "System", "Where all state is stored"),
    _s("NIKKI_DEBUG", "bool", False, "System", "Write data/debug.log"),
    _s("NIKKI_HEALTH_NOTIFICATIONS", "bool", True, "System", "Show brief toast notes when background components fail or recover"),
    _s("NIKKI_RESOURCE_MONITOR_INTERVAL_S", "float", 10.0, "System", "Live CPU and RAM sampling interval in seconds (1-300; default 10)"),
    _s("NIKKI_FAKE_HOUR", "int", None, "System", "Pretend it is this hour (testing)"),
    _s("NIKKI_CRASH_REPORTS", "str", "", "System", "true or false; empty uses the menu choice"),
    _s("NIKKI_CRASH_REPORT_URL", "str", "", "System", "Where opted-in crash reports are sent", "cloud"),
    _s("NIKKI_AUTO_RESTART", "bool", True, "System", "Start Nikki again after a crash (core/supervisor.py)"),
    _s("NIKKI_UPDATE_BACKUPS_KEEP", "int", 3, "System", "How many pre-update copies of your data to keep in data/backups"),
    _s("NIKKI_SUPERVISED_BY", "str", "", "System", "Set by the supervisor for its child; not a user setting"),
    _s("NIKKI_RESTART_COUNT", "int", 0, "System", "Set by the supervisor: restarts so far; not a user setting"),
    _s("NIKKI_QUIT_MARKER", "str", "", "System", "Set by the supervisor: file the child writes when it quits; not a user setting"),
    _s("NIKKI_UPDATE_URL", "str", "", "System", "Update feed URL", "cloud"),
    _s("NIKKI_UPDATE_PUBLIC_KEY", "str", "", "System", "Optional base64 Ed25519 public key to verify update installer signatures"),
    _s("NIKKI_AIRCURSOR_DWELL_RADIUS", "int", 24, "Sensing", "Dwell click radius in pixels"),
    _s("NIKKI_AIRCURSOR_DWELL_SECONDS", "float", 1.2, "Sensing", "Dwell click hold duration in seconds"),
    _s("NIKKI_AIRCURSOR_SENSITIVITY", "float", 1.0, "Sensing", "Air cursor motion sensitivity multiplier"),
    _s("NIKKI_HYBRID_LOCAL_FIRST", "bool", False, "Brain", "Prefer local brain before cloud in hybrid mode"),
    _s("NIKKI_WRITABLE_ROOT", "str", "", "System", "Override writable directory for downloaded models and packages"),
    _s("NIKKI_OPEN_APP", "bool", True, "System", "Open Nikki Hub when Nikki starts"),
    _s("NIKKI_CLOSE_TO_TRAY", "bool", True, "System", "Closing the Hub keeps Nikki running in the background"),
    _s("NIKKI_CURSOR_FOLLOW", "bool", True, "Companion", "She sometimes walks toward the mouse"),
    _s("NIKKI_WINDOW_SIT", "bool", True, "Companion", "She may sit on the title bar of the window in front"),
    _s("NIKKI_DEV_TOOLS", "bool", False, "System", "Enable developer tools MCP server (git, pytest, terminal diagnostics)"),
    _s("NIKKI_COMMS_ENABLED", "bool", False, "System", "Enable opt-in email and calendar MCP tools (off by default)", "cloud"),
    _s("NIKKI_LOCAL_API", "bool", True, "System", "Enable the loopback HTTP/WebSocket API server on 127.0.0.1"),
    _s("NIKKI_LOCAL_API_PORT", "int", 8765, "System", "Port for the loopback HTTP/WebSocket API server (default 8765)"),
    _s("NIKKI_MEMORY_SQLITE", "bool", True, "System", "Use SQLite-backed memory stores in data/nikki.db"),
    _s("NIKKI_OCR_ALLOW_PYTEST", "bool", False, "System", "Allow live WinRT PowerShell OCR calls during pytest runs"),
    _s("NIKKI_LIVE_E2E", "bool", False, "System", "Opt-in gate (1/true) for live non-mocked end-to-end integration tests"),
    _s("NIKKI_BROWSER_MCP_EXTERNAL", "bool", False, "System", "Run the browser-tabs tool server as a separate process instead of inside Nikki"),
    _s("NIKKI_MCP_IDLE_S", "int", 300, "System", "Stop a tool server after this many seconds unused; it starts again on its next call (0 keeps them running)"),
    _s("NIKKI_GOLD_FEATURES", "bool", False, "Companion", "Enable experimental regional gold-rate alerts and calculator"),
    _s("NIKKI_PERFORMANCE_PROFILE", "str", "", "System",
       "low, balanced or high; empty picks from installed RAM (core/resources.py)"),
    _s("NIKKI_AGENT_BROWSER_CHANNEL", "str", "", "Agent",
       "Browser the task agent drives: empty or default follows your default browser; or msedge, chrome, a browser .exe path, chromium"),
    _s("NIKKI_AGENT_HEADLESS", "bool", False, "Agent", "Hide the agent's browser window (testing only)"),
    _s("NIKKI_AGENT_BROWSER", "str", "local", "Agent",
       "Where the agent's browser runs: local (on this PC) or docker (isolated container, see infrastructure/docker)"),
    _s("NIKKI_AGENT_SANDBOX", "str", "local", "Agent",
       "Where agent shell commands run: local (on this PC) or docker (isolated nikki-sandbox container)"),
    _s("NIKKI_SANDBOX_IMAGE", "str", "", "Agent",
       "Docker image for the agent execution sandbox; empty uses the default nikki-sandbox image"),
    _s("NIKKI_AGENT_DOCKER_PROXY", "str", "", "Agent",
       "Optional http(s) egress proxy URL for the Docker browser container; empty uses Nikki's built-in proxy"),
    _s("NIKKI_USER_BROWSER", "str", "off", "Agent",
       "extension: let tasks that name 'my browser' work in the tab you share through the Playwright extension (needs Node 20)"),
    _s("NIKKI_USER_BROWSER_MCP", "str", "", "Agent", "npm package for the extension bridge; empty is the pinned @playwright/mcp version"),
    _s("NIKKI_DOCKER_COMPOSE", "str", "", "Agent", "Path to Nikki's docker-compose.yml; empty uses infrastructure/docker next to her"),
    _s("NIKKI_AGENT_BROWSER_WS", "str", "", "Agent", "Isolated browser address, ws:// on this PC only; empty is ws://127.0.0.1:3100/"),
    _s("NIKKI_AGENT_MAX_TABS", "int", 5, "Agent", "Most tabs the agent's browser keeps open"),
    _s("NIKKI_AGENT_PROFILE_DIR", "str", "", "Agent", "Agent browser profile; empty is .browser_profile-agent"),
    _s("NIKKI_AGENT_STORAGE_STATE", "str", "", "Agent", "Agent browser saved login/session state file; empty is data/agent_browser_state.json"),
    _s("NIKKI_AGENT_DOWNLOADS_DIR", "str", "", "Agent", "Where agent downloads land; empty is Downloads/NikkiDownloads"),
    _s("NIKKI_AGENT_UPLOAD_ROOTS", "str", "", "Agent",
       "Folders the agent may upload from, separated by ;  empty is NikkiDownloads, Documents and Desktop"),
    _s("NIKKI_AGENT_SEARCH_URL", "str", "", "Agent", "Search page with {q}; empty is DuckDuckGo HTML", "cloud"),
    _s("NIKKI_AGENT_MAX_STEPS", "int", None, "Agent", "Most model-chosen steps per web task; empty is 8 on-device, 30 cloud"),
    _s("NIKKI_AGENT_TIME_CAP_S", "int", 600, "Agent", "Longest a web task may run, in seconds (pauses don't count)"),
    _s("NIKKI_AGENT_RESEARCH_PAGES", "int", 3, "Agent", "Pages a research task reads"),
    _s("NIKKI_AGENT_IDLE_CLOSE_MIN", "int", 10, "Agent",
       "Close the agent's browser this many minutes after a task if nobody used it; 0 keeps it open"),
    _s("NIKKI_AGENT_CURSOR_SPEED", "str", "normal", "Agent",
       "Agent cursor movement speed: slow, normal, fast, or numeric multiplier"),
    _s("NIKKI_AGENT_MOUSE_OVERRIDE_PAUSE_S", "float", 4.0, "Agent",
       "Seconds the agent pauses when the user moves the physical mouse during cursor motion"),
    _s("NIKKI_YOLO_CONTROLS", "bool", False, "Agent",
       "Use optional local GUI-trained YOLO weights when UI Automation and OCR cannot see controls"),
    _s("NIKKI_YOLO_MODEL", "str", "", "Agent",
       "Local path to GUI-control YOLO weights; Nikki never downloads this model"),
    _s("NIKKI_YOLO_CONFIDENCE", "float", 0.45, "Agent",
       "Minimum confidence for optional YOLO control detections"),
    _s("NIKKI_YOLO_MAX_DETECTIONS", "int", 20, "Agent",
       "Maximum optional YOLO control detections kept per desktop frame"),
    _s("NIKKI_SENSITIVE_WINDOW_PREFLIGHT", "bool", True, "Agent",
       "Inspect the foreground window for sensitive or protected apps before desktop actions"),
    _s("NIKKI_COMPUTER_BACKEND", "str", "python", "Agent",
       "Desktop-control backend on Windows: python (default) or native (opt-in Rust nikki-ctl sidecar)"),
    _s("NIKKI_CTL_PATH", "str", "", "Agent",
       "Optional explicit path to the nikki-ctl.exe sidecar binary when NIKKI_COMPUTER_BACKEND=native"),
    _s("NIKKI_OVERLAY_ENABLED", "bool", True, "Agent",
       "Show transparent click-through coaching and text overlays on screen during tasks"),
    _s("NIKKI_OVERLAY_TEXT_COLOR", "str", "#FFFFFF", "Agent",
       "Default text color (hex) for coaching and text overlays"),
    _s("NIKKI_OVERLAY_BG_COLOR", "str", "#0F172AD9", "Agent",
       "Default background color (hex/hexa) for coaching and text overlays"),
    _s("NIKKI_DOUBLE_ESC_KILL", "bool", True, "Voice",
       "Double-tap Escape anywhere to immediately stop all running tasks and overlays"),
    _s("NIKKI_HUD_PINNED", "bool", False, "Agent",
       "Keep the floating Live Control HUD pill pinned on screen between tasks"),
    _s("NIKKI_STREAM_CLAUSES", "bool", True, "Voice",
       "Process spoken multi-clause commands incrementally so step 1 starts before speech ends"),
]

SETTINGS: dict[str, Setting] = {s.name: s for s in _TABLE}
assert len(SETTINGS) == len(_TABLE), "duplicate setting name"

_TRUE = {"1", "true", "yes", "on"}
_MISSING = object()


def _raw(name: str) -> str | None:
    return os.environ.get(name)


def get_bool(name: str, default: Any = _MISSING) -> bool:
    if name not in SETTINGS:
        if default is _MISSING:
            raise KeyError(name)
        raw = _raw(name)
        if raw is None or not raw.strip():
            return bool(default)
        return raw.strip().lower() in _TRUE
    spec = SETTINGS[name]
    raw = _raw(name)
    if raw is None or not raw.strip():
        fb = spec.default if (spec.default is not None or default is _MISSING) else default
        return bool(fb)
    return raw.strip().lower() in _TRUE


def get_str(name: str, default: Any = _MISSING) -> str:
    if name not in SETTINGS:
        if default is _MISSING:
            raise KeyError(name)
        raw = _raw(name)
        if raw is None or not raw.strip():
            return "" if default is None else str(default)
        return raw.strip()
    spec = SETTINGS[name]
    raw = _raw(name)
    if raw is None or not raw.strip():
        fb = spec.default if (spec.default is not None or default is _MISSING) else default
        return "" if fb is None else str(fb)
    return raw.strip()


def get_int(name: str, default: Any = _MISSING) -> int | None:
    if name not in SETTINGS:
        if default is _MISSING:
            raise KeyError(name)
        raw = _raw(name)
        if raw is None or not raw.strip():
            return None if default is None else int(default)
        try:
            return int(float(raw.strip()))
        except ValueError:
            return None if default is None else int(default)
    spec = SETTINGS[name]
    try:
        return int(float(get_str(name)))
    except ValueError:
        fb = spec.default if (spec.default is not None or default is _MISSING) else default
        return None if fb is None else int(fb)


def get_float(name: str, default: Any = _MISSING) -> float | None:
    if name not in SETTINGS:
        if default is _MISSING:
            raise KeyError(name)
        raw = _raw(name)
        if raw is None or not raw.strip():
            return None if default is None else float(default)
        try:
            return float(raw.strip())
        except ValueError:
            return None if default is None else float(default)
    spec = SETTINGS[name]
    try:
        return float(get_str(name))
    except ValueError:
        fb = spec.default if (spec.default is not None or default is _MISSING) else default
        return None if fb is None else float(fb)


def save(name: str, value: object) -> bool:
    text = ("true" if value else "false") if isinstance(value, bool) else str(value).strip()
    if text:
        os.environ[name] = text
    else:
        os.environ.pop(name, None)
    from nikki.core import keystore
    from nikki.core.env_file import update_env

    try:
        update_env(keystore.ENV_PATH, {name: text})
    except OSError:
        return False
    return True


def privacy_report() -> list[str]:
    """Plain-language lines for what is switched on that senses you or sends
    data off this machine. Only booleans that are on, plus configured cloud
    endpoints; nothing here reads a secret value."""
    lines = []
    for s in _TABLE:
        if not s.privacy:
            continue
        if s.kind == "bool":
            on = get_bool(s.name)
        else:
            on = bool(get_str(s.name)) and s.name not in ("NIKKI_LLM_API_KEY",)
        if on:
            where = "sends data off this PC" if s.privacy == "cloud" else "uses mic, camera or screen"
            lines.append(f"{s.name}: {s.summary} ({where})")
    return lines
