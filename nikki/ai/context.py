"""Unified desktop context (Phase 4 of the living-companion roadmap).

Stops the pet's sensors from being silos Bubble polls individually. One
object -- DesktopContext -- owns references to the *existing* monitors
(MusicMonitor, PresenceMonitor, NotificationMonitor, BatteryMonitor; it
never reimplements their polling) plus the new AppFocusSensor, and
republishes their state *changes* as deduplicated bus events from a single
poll cadence, so ui.py reads and reacts through worker.context instead of
touching each sensor across five _check_* methods.

Events (all change-only, except notifications which are arrival-driven):
  - "music_state"      {"playing": bool}     from MusicMonitor.playing
  - "presence_state"   {"present": bool}     from PresenceMonitor.present
  - "notification"     {"text": str}         from NotificationMonitor.pop_one()
  - "battery_low"      {"low": bool}         from BatteryMonitor._low_warned
  - "app_focused"      {"app": str|None}     from AppFocusSensor.current_app
  - "fullscreen_state" {"fullscreen": bool}  from AppFocusSensor.current_fullscreen

The new foreground-app sensor follows the exact shape of the others:
background thread, an opt-in env gate (NIKKI_APP_AWARENESS=true), an
available() check, and a plain property read. It only reads the active
window's title/process via win32gui (already a dependency, used by
window_avoid.py) -- no keystrokes, no screenshots, nothing stored. A seeded
declarative APP_REACTIONS table proves the pipe end to end; Phase 9 grows
it into a full reaction registry.

DesktopContext.focus_mode (see classify_focus below) is the coarse activity
bucket bubble.py's Bubble uses to decide whether to wander normally, settle into
a quiet sit (music actually playing, via the always-on MusicMonitor -- no
app-awareness opt-in needed for that part -- or a recognized video site in
focus), go fully silent (an exclusive-fullscreen game/video), or just stay
off the active window (coding). "video"/"coding"/"fullscreen" all require
NIKKI_APP_AWARENESS=true; without it focus_mode only ever reports "music" or
"normal".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import os
import random
import re
import threading
import time

from nikki.core import config
from nikki.core.save import load_json
from nikki.perception import dpi, win32_windows

_APP_AWARENESS_ENV = "NIKKI_APP_AWARENESS"

_APP_POLL_S = 2.0


def app_awareness_enabled() -> bool:
    """Opt-in gate for the foreground-app sensor (same env pattern as
    presence/notifications)."""
    return os.getenv(_APP_AWARENESS_ENV, "false").strip().lower() == "true"


def _win32():
    """(win32gui, win32process) or (None, None) when unavailable, so the
    module imports cleanly on non-Windows machines."""
    try:
        import win32gui
        import win32process

        return win32gui, win32process
    except ImportError:
        return None, None


APP_REACTIONS = [
    (("vs code",), ["Coding time!", "Ooh, writing some code?", "Back to the code, huh?"]),
    (
        ("chrome", "edge", "firefox", "opera", "brave"),
        ["Browsing, huh?", "What are we looking up?", "Searching for something?"],
    ),
    (("spotify",), ["Picking some music?", "Ooh, what are we listening to?"]),
    (
        ("slack", "teams", "discord", "whatsapp", "telegram"),
        ["Catching up on messages?", "Anyone interesting?"],
    ),
]

_CODING_LINES = ["Coding time!", "Back to the code, huh?"]

_APP_FALLBACK_LINES = ["Oh, {app}!", "Working in {app} now?"]

_DISPLAY_NAMES = {
    "vs code": "VS Code", "chrome": "Chrome", "edge": "Edge", "firefox": "Firefox",
    "opera": "Opera", "brave": "Brave", "spotify": "Spotify", "notepad": "Notepad",
    "windowsterminal": "the terminal", "cursor": "Cursor", "pycharm64": "PyCharm",
    "antigravity": "Antigravity", "slack": "Slack", "teams": "Teams", "ms-teams": "Teams",
    "discord": "Discord", "whatsapp": "WhatsApp", "telegram": "Telegram", "zoom": "Zoom",
    "outlook": "Outlook", "olk": "Outlook", "winword": "Word", "excel": "Excel",
    "powerpnt": "PowerPoint", "obsidian": "Obsidian", "notion": "Notion", "figma": "Figma",
    "postman": "Postman", "vlc": "VLC",
}


def display_name(app: str | None) -> str | None:
    """The friendly name for an app key ("windowsterminal" -> "the
    terminal"), or None when she doesn't know one."""
    if not app:
        return None
    return _DISPLAY_NAMES.get(app.strip().lower())


def reaction_for(app: str | None, state: Any = None) -> str | None:
    """A reaction line for the focused app. Uses dynamic LLM generation via
    intelligence.evaluate_proactive_opportunity when available; falls back
    to declarative APP_REACTIONS / CODING_LINES when offline or uninitialized."""
    if not app:
        return None

    try:
        from nikki.ai import intelligence
        if hasattr(intelligence, "evaluate_proactive_opportunity"):
            clear_fn = getattr(intelligence, "_clear_proactive_outcome", None)
            if callable(clear_fn):
                clear_fn()
            opp = intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": app})
            if opp is None:
                outcome_fn = getattr(intelligence, "_last_proactive_outcome", None)
                if callable(outcome_fn) and outcome_fn() == "llm_silent":
                    return None
            else:
                should_speak = (
                    opp.get("should_speak", True) if isinstance(opp, dict) else getattr(opp, "should_speak", True)
                )
                if not should_speak:
                    return None
                speech = (
                    opp.get("speech") if isinstance(opp, dict) else getattr(opp, "speech", None)
                )
                if speech and str(speech).strip():
                    return str(speech).strip()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.context:140", _nikki_exc)

    app_l = app.lower()
    for keywords, lines in APP_REACTIONS:
        if any(keyword in app_l for keyword in keywords):
            return random.choice(lines)
    if is_coding_app(app_l):
        return random.choice(_CODING_LINES)
    name = display_name(app_l)
    if name is None:
        return None
    return random.choice(_APP_FALLBACK_LINES).format(app=name)


_VIDEO_TITLE_KEYWORDS = ("youtube", "netflix", "prime video", "twitch", "hulu", "disney+")


CODING_APPS = (
    "vs code", "vscode", "code", "cursor", "pycharm", "intellij",
    "sublime", "vim", "neovim", "nvim", "emacs", "terminal",
    "powershell", "cmd", "bash", "git bash", "iterm", "alacritty",
    "warp", "xcode", "android studio", "clion", "webstorm", "rider", "eclipse",
    "antigravity", "windsurf",
)


def is_coding_app(app: str | None) -> bool:
    """One list for "this app is development work", shared by the focus
    classifier and the day summary so they never disagree."""
    app_l = (app or "").lower()
    return bool(app_l) and any(c in app_l for c in CODING_APPS)


def classify_focus(app: str | None, title: str | None, fullscreen: bool, music_playing: bool) -> str:
    """One of "fullscreen"/"music"/"video"/"coding"/"normal" -- the coarse
    activity bucket ui.py uses to decide whether to wander, sit quietly, or
    go fully silent. fullscreen wins outright (a maximized game or a
    fullscreen video are both "don't move, don't talk"); music_playing (the
    pycaw-based sensor) is trusted over title-guessing; video is a title
    keyword match; coding reuses the same app key app_name_for already
    produces for VS Code/terminals."""
    if fullscreen:
        return "fullscreen"
    if music_playing:
        return "music"
    title_l = (title or "").lower()
    if any(keyword in title_l for keyword in _VIDEO_TITLE_KEYWORDS):
        return "video"
    if is_coding_app(app):
        return "coding"
    return "normal"


_ACTIVITY_INSIGHTS_ENV = "NIKKI_ACTIVITY_INSIGHTS"
_ROOTS_TTL_S = 60.0
_roots_cache: tuple[float, tuple[str, ...]] = (0.0, ())
_TITLE_SPLIT_RE = re.compile(r"\s+[-–—|]\s+")


def activity_insights_enabled() -> bool:
    """Opt-in gate for project keys, segments and digests (P2.6). Needs
    foreground-app awareness too, since that is what feeds it."""
    on = os.getenv(_ACTIVITY_INSIGHTS_ENV, "false").strip().lower() == "true"
    return on and app_awareness_enabled()


def project_roots() -> tuple[str, ...]:
    """Names of the projects the user has put under their consent: folders
    directly inside PROJECTS_DIR plus names in data/projects.json. Cached
    for a minute -- the foreground poll runs every 2 s."""
    global _roots_cache
    now = time.monotonic()
    if _roots_cache[1] and now - _roots_cache[0] < _ROOTS_TTL_S:
        return _roots_cache[1]
    names: set[str] = set()
    try:
        folders = [p for p in config.PROJECTS_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")]
    except OSError:
        folders = []
    repos = []
    for p in folders:
        try:
            if (p / ".git").exists():
                repos.append(p)
        except OSError:
            continue
    names.update(p.name for p in (repos or folders))
    saved = load_json(config.PROJECTS_FILE, [])
    if isinstance(saved, list):
        for entry in saved:
            name = entry.get("name") if isinstance(entry, dict) else entry
            if isinstance(name, str) and name.strip():
                names.add(name.strip())
    _roots_cache = (now, tuple(sorted(names)))
    return _roots_cache[1]


def project_key_for(title: str | None, roots) -> str | None:
    """Which consented project a window title belongs to, or None. Only the
    project NAME ever leaves this function -- never the title -- and only
    when a title segment equals a root's name ("util.py - nikki - Visual
    Studio Code") or contains it as a whole word. Longest name wins."""
    if not title or not roots:
        return None
    lowered = title.lower()
    segments = {s.strip() for s in _TITLE_SPLIT_RE.split(lowered)}
    best: str | None = None
    for name in roots:
        key = name.lower()
        if len(key) < 3:
            continue
        if key in segments or re.search(rf"(?<![\w]){re.escape(key)}(?![\w])", lowered):
            if best is None or len(name) > len(best):
                best = name
    return best


def app_name_for(process_name: str, window_title: str) -> str | None:
    """Map (process name, window title) to a friendly app key for the
    reaction table, or None when the foreground window isn't meaningful
    (shell/desktop/system). Pure so tests can drive it directly."""
    proc = (process_name or "").lower()
    title = (window_title or "").lower()
    if not proc:
        return None
    if proc in ("explorer.exe", "dwm.exe", "applicationframehost.exe"):
        return None
    if "code" in proc:
        return "vs code"
    if "chrome" in proc:
        return "chrome"
    if "msedge" in proc or "edge" in proc:
        return "edge"
    if "firefox" in proc:
        return "firefox"
    if not title:
        return None
    return proc[:-4] if proc.endswith(".exe") else proc


_TRANSIENT_PROCESSES = frozenset({
    "lockapp.exe", "logonui.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    "searchhost.exe", "searchapp.exe", "searchui.exe", "textinputhost.exe",
    "credentialuibroker.exe", "consent.exe",
})


def keeps_previous_app(process_name: str, pid: int, own_pid: int, parent_pid: int | None = None) -> bool:
    """True when this foreground window shouldn't count as a new app: one
    of Nikki's own windows (clicking or dragging her) or a transient
    Windows surface. The sensor then keeps whatever it last reported."""
    if pid and (pid == own_pid or parent_pid == own_pid):
        return True
    return (process_name or "").lower() in _TRANSIENT_PROCESSES


_KEEP = object()


class AppFocusSensor:
    """Foreground-window sensor (opt-in via NIKKI_APP_AWARENESS=true).

    Background thread polls the active top-level window via win32gui and
    exposes `current_app` as a normalized app key (see app_name_for), or
    None for desktop/shell windows. Only the window title and owning process
    are read. Same shape as MusicMonitor/PresenceMonitor: available() gates
    platform+dependency+opt-in, start()/stop() own the thread, the pet reads
    a plain property.
    """

    def __init__(self) -> None:
        self._app: str | None = None
        self._rect: tuple[int, int, int, int] | None = None
        self._title: str | None = None
        self._fullscreen = False
        self._hwnd: int | None = None
        self._polled_hwnd: int | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def available() -> bool:
        if not app_awareness_enabled():
            return False
        return _win32()[0] is not None

    @property
    def current_app(self) -> str | None:
        with self._lock:
            return self._app

    @property
    def current_hwnd(self) -> int | None:
        """The focused window's handle (set on the same poll as current_app),
        so something can stay with THAT window when focus moves on."""
        with self._lock:
            return self._hwnd

    @property
    def current_rect(self) -> tuple[int, int, int, int] | None:
        """(left, top, right, bottom) of the currently-focused window, in
        the same global screen coordinates as everything else (win32
        GetWindowRect), or None when there's no meaningful foreground
        window. Read alongside current_app on the same poll so the two
        never disagree about which window they describe -- used for
        window-sitting/peek wander targets, not just the reaction line."""
        with self._lock:
            return self._rect

    @property
    def current_title(self) -> str | None:
        with self._lock:
            return self._title

    @property
    def current_project(self) -> str | None:
        """The consented project the focused window belongs to (see
        project_key_for), or None -- always None while activity insights
        are off. Derived from the title on read; the title itself is never
        stored beyond the sensor."""
        if not activity_insights_enabled():
            return None
        return project_key_for(self.current_title, project_roots())

    @property
    def current_fullscreen(self) -> bool:
        """Whether the focused window's rect exactly covers its monitor --
        the exclusive-fullscreen shape a game or a fullscreen video player
        uses, distinct from just being maximized (which still leaves the
        taskbar showing on most setups)."""
        with self._lock:
            return self._fullscreen

    def start(self) -> None:
        if self._thread is not None or not self.available():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(_APP_POLL_S):
            self._polled_hwnd = None
            reading = self._poll_once()
            if reading is _KEEP:
                continue
            self._set_current(*reading)
            with self._lock:
                self._hwnd = self._polled_hwnd

    def _set_current(
        self,
        app: str | None,
        rect: tuple[int, int, int, int] | None,
        title: str | None = None,
        fullscreen: bool = False,
    ) -> None:
        with self._lock:
            self._app = app
            self._rect = rect
            self._title = title
            self._fullscreen = fullscreen

    def _poll_once(self):
        """One foreground-window read: (app, rect, title, fullscreen), _KEEP
        for Nikki's own window or a transient Windows surface (see
        keeps_previous_app), or (None, None, None, False) on any problem (a
        spurious None is harmless -- reaction_for(None) is silent, and a
        missing rect just means no window-sit/peek target this cycle)."""
        try:
            gui, process = _win32()
            if gui is None:
                return None, None, None, False
            hwnd = gui.GetForegroundWindow()
            if not hwnd or gui.IsIconic(hwnd):
                return None, None, None, False
            _, pid = process.GetWindowThreadProcessId(hwnd)
            title = gui.GetWindowText(hwnd)
            raw_rect = gui.GetWindowRect(hwnd)
            rect = win32_windows.visible_rect(hwnd) or raw_rect
            name = ""
            parent_pid = None
            try:
                import psutil

                proc = psutil.Process(pid)
                name = proc.name()
                parent_pid = proc.ppid()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ai.context:436", _nikki_exc)
            if keeps_previous_app(name, pid, os.getpid(), parent_pid):
                return _KEEP
            self._polled_hwnd = hwnd
            return app_name_for(name, title), rect, title, self._is_fullscreen(hwnd, raw_rect)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ai.context:442", _nikki_exc)
            return None, None, None, False

    @staticmethod
    def _is_fullscreen(hwnd, rect: tuple[int, int, int, int]) -> bool:
        """True when the window's rect exactly matches the full bounds of
        the monitor it's on (not just maximized, which still leaves room
        for the taskbar on most setups)."""
        try:
            import win32api

            monitor = win32api.MonitorFromWindow(hwnd)
            monitor_rect = win32api.GetMonitorInfo(monitor)["Monitor"]
            return tuple(rect) == tuple(monitor_rect)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ai.context:456", _nikki_exc)
            return False


class DesktopContext:
    """One aggregation point for the pet's sensors (Phase 4).

    Owns references to the *existing* monitors -- MusicMonitor,
    PresenceMonitor, NotificationMonitor, BatteryMonitor -- and the new
    AppFocusSensor; it never reimplements their polling. poll() republishes
    their state *changes* as deduplicated bus events on the Qt-side cadence
    (~3s); poll_battery() does the same for the low-battery state on the
    worker's 60s tick (where the unchanged BatteryMonitor.check() must run).
    States are pre-seeded at construction, so only real changes publish.
    """

    def __init__(
        self,
        bus,
        music=None,
        notifications=None,
        battery=None,
        presence=None,
        app=None,
    ) -> None:
        self._bus = bus
        self.music = music
        self.notifications = notifications
        self.battery = battery
        self.presence = presence
        self._app = app if app is not None else AppFocusSensor()
        self._last = {
            "music": self.music_playing,
            "presence": self.presence_present,
            "battery_low": self._battery_low(),
            "app": self._app.current_app,
            "fullscreen": self.fullscreen,
        }

    def start(self) -> None:
        self._app.start()

    def stop(self) -> None:
        self._app.stop()

    def attach_presence(self, monitor) -> None:
        """Hands the opt-in presence monitor (created by Bubble) to the
        context and re-seeds its state so attaching never fires an event."""
        self.presence = monitor
        self._last["presence"] = self.presence_present

    @property
    def music_playing(self) -> bool:
        return bool(self.music and getattr(self.music, "playing", False))

    @property
    def presence_present(self) -> bool:
        return bool(self.presence and getattr(self.presence, "present", False))

    @property
    def current_app(self) -> str | None:
        """The focused app's key (see app_name_for), or None."""
        return getattr(self._app, "current_app", None)

    @property
    def current_window_rect(self) -> tuple[int, int, int, int] | None:
        """The focused window's visible frame in Qt's logical coordinates
        (the sensor reads physical pixels; at 125% display scaling a window
        at x=1000 is at x=800 to a Qt widget -- see perception/dpi.py) --
        None whenever app awareness is off/unavailable or there's no
        meaningful foreground window."""
        rect = getattr(self._app, "current_rect", None)
        return dpi.rect_to_logical(rect) if rect is not None else None

    @property
    def current_hwnd(self) -> int | None:
        """Passthrough to the sensor's current_hwnd (None without one)."""
        return getattr(self._app, "current_hwnd", None)

    @property
    def fullscreen(self) -> bool:
        """Passthrough to the app-focus sensor's current_fullscreen -- False
        whenever app awareness is off/unavailable."""
        return bool(getattr(self._app, "current_fullscreen", False))

    @property
    def focus_mode(self) -> str:
        """Coarse activity bucket (see classify_focus) ui.py uses to decide
        whether to wander, sit quietly, or go silent."""
        return classify_focus(
            self._app.current_app,
            getattr(self._app, "current_title", None),
            self.fullscreen,
            self.music_playing,
        )

    def _battery_low(self) -> bool:
        return bool(self.battery and getattr(self.battery, "_low_warned", False))

    def _changed(self, key: str, value) -> bool:
        if self._last.get(key) == value:
            return False
        self._last[key] = value
        return True

    def poll(self) -> None:
        """Qt-thread cadence (~3s): republish sensor state changes."""
        self._poll_music()
        self._poll_presence()
        self._poll_notifications()
        self._poll_app()
        self._poll_fullscreen()

    def poll_battery(self) -> None:
        """Worker-thread cadence (60s tick): run the unchanged monitor and
        republish the low-battery state change."""
        if self.battery is None:
            return
        self.battery.check()
        low = self._battery_low()
        if self._changed("battery_low", low):
            self._bus.publish("battery_low", low=low)

    def _poll_music(self) -> None:
        if self._changed("music", self.music_playing):
            self._bus.publish("music_state", playing=self.music_playing)

    def _poll_presence(self) -> None:
        if self._changed("presence", self.presence_present):
            self._bus.publish("presence_state", present=self.presence_present)

    def _poll_notifications(self) -> None:
        if self.notifications is None:
            return
        text = self.notifications.pop_one()
        if text is not None:
            self._bus.publish("notification", text=text)

    def _poll_app(self) -> None:
        app = self._app.current_app
        project = getattr(self._app, "current_project", None)
        if self._changed("app", app):
            self._last["project"] = project
            self._bus.publish("app_focused", app=app, **({"project": project} if project else {}))
        elif self._changed("project", project) and app:
            self._bus.publish("project_focused", app=app, project=project)

    def _poll_fullscreen(self) -> None:
        if self._changed("fullscreen", self.fullscreen):
            self._bus.publish("fullscreen_state", fullscreen=self.fullscreen)

    def snapshot(self, state: Any = None) -> ContextSnapshot:
        return snapshot(state=state, context=self)


@dataclass
class ContextSnapshot:
    """One object every consumer reads (agenda, brain, intent engine, planner)."""
    focus_mode: str = "normal"
    current_app: str | None = None
    music_playing: bool = False
    presence_present: bool = True
    fullscreen: bool = False
    battery_low: bool = False
    in_meeting: bool = False
    availability: str = "free"
    current_goal: str | None = None
    active_thread: Any = None
    recent_journal: list[dict[str, Any]] = field(default_factory=list)
    mood: str | None = None


def snapshot(state: Any = None, context: DesktopContext | None = None) -> ContextSnapshot:
    """Single read API over desktop sensors, agenda availability, open threads,
    and the session journal."""
    ctx = context
    if ctx is None and state is not None:
        ctx = getattr(state, "context", None)

    focus_mode = ctx.focus_mode if ctx else "normal"
    current_app = getattr(getattr(ctx, "_app", None), "current_app", None) if ctx else None
    music_playing = ctx.music_playing if ctx else False
    presence_present = ctx.presence_present if ctx else True
    fullscreen = ctx.fullscreen if ctx else False
    battery_low = ctx._battery_low() if ctx else False

    in_meeting = False
    availability = "free"
    current_goal = None
    active_thread = None
    recent_journal: list[dict[str, Any]] = []
    mood = None

    if state is not None:
        mood = getattr(state, "mood", None)
        avail_obj = getattr(state, "availability", None)
        in_meeting = bool(getattr(state, "meeting", None) or getattr(state, "in_meeting", False))
        if in_meeting:
            availability = "in_meeting"
        elif avail_obj is not None:
            if getattr(avail_obj, "away", False):
                availability = "away"
            elif getattr(avail_obj, "idle", False):
                availability = "idle"
            else:
                availability = "free"
        elif hasattr(state, "agenda") and state.agenda is not None and hasattr(state.agenda, "availability"):
            try:
                avail = state.agenda.availability()
                availability = avail.value if hasattr(avail, "value") else str(avail)
                in_meeting = "meeting" in availability.lower()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ai.context:667", _nikki_exc)
        if hasattr(state, "threads") and state.threads is not None:
            try:
                active_thread = state.threads.active()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ai.context:672", _nikki_exc)
        if hasattr(state, "journal") and state.journal is not None:
            try:
                if hasattr(state.journal, "recent"):
                    recent_entries = state.journal.recent(5)
                    recent_journal = [
                        e.to_dict() if hasattr(e, "to_dict") else e for e in recent_entries
                    ]
                elif hasattr(state.journal, "tail"):
                    recent_journal = state.journal.tail(limit=5)
                elif hasattr(state.journal, "entries"):
                    recent_journal = state.journal.entries[-5:]
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ai.context:685", _nikki_exc)
        current_goal = getattr(state, "current_goal", None) or getattr(
            getattr(state, "daily_life", None), "current_goal", None
        )

    return ContextSnapshot(
        focus_mode=focus_mode,
        current_app=current_app,
        music_playing=music_playing,
        presence_present=presence_present,
        fullscreen=fullscreen,
        battery_low=battery_low,
        in_meeting=in_meeting,
        availability=availability,
        current_goal=current_goal,
        active_thread=active_thread,
        recent_journal=recent_journal,
        mood=mood,
    )
