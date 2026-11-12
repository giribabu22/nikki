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
bucket ui.py's Bubble uses to decide whether to wander normally, settle into
a quiet sit (music actually playing, via the always-on MusicMonitor -- no
app-awareness opt-in needed for that part -- or a recognized video site in
focus), go fully silent (an exclusive-fullscreen game/video), or just stay
off the active window (coding). "video"/"coding"/"fullscreen" all require
NIKKI_APP_AWARENESS=true; without it focus_mode only ever reports "music" or
"normal".
"""
from __future__ import annotations

import os
import random
import re
import threading
import time

from nikki.core import config
from nikki.core.save import load_json

_APP_AWARENESS_ENV = "NIKKI_APP_AWARENESS"

_APP_POLL_S = 2.0  # how often the foreground-window thread reads the screen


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


# -- Declarative app reaction table (seeded; Phase 9 grows this) ------------

# (keywords, lines). The first group whose keyword appears in the normalized
# app key wins; the generic fallback below covers every other named app.
APP_REACTIONS = [
    (("vs code",), ["Coding time!", "Ooh, writing some code?", "Nice, that's some code!"]),
    (("chrome", "edge", "firefox"), ["Browsing, huh?", "What are we looking up?", "Searching for something?"]),
]

_APP_FALLBACK_LINES = ["Oh, {app}!", "Working in {app} now?"]


def reaction_for(app: str | None) -> str | None:
    """A reaction line for the focused app (random pick), or None when the
    foreground window isn't meaningful (desktop, no app). The generic
    fallback covers any named app so the pipe always has something to say."""
    if not app:
        return None
    app_l = app.lower()
    for keywords, lines in APP_REACTIONS:
        if any(keyword in app_l for keyword in keywords):
            return random.choice(lines)
    return random.choice(_APP_FALLBACK_LINES).format(app=app)


# Best-effort title keywords for "the user is watching a video" -- same
# shape as APP_REACTIONS above: a plain substring check, not a real media
# API, so it only ever gates the quiet-sit behavior, never anything
# destructive.
_VIDEO_TITLE_KEYWORDS = ("youtube", "netflix", "prime video", "twitch", "hulu", "disney+")


CODING_APPS = (
    "vs code", "vscode", "code", "cursor", "pycharm", "intellij",
    "sublime", "vim", "neovim", "nvim", "emacs", "terminal",
    "powershell", "cmd", "bash", "git bash", "iterm", "alacritty",
    "warp", "xcode", "android studio", "clion", "webstorm", "rider", "eclipse",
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
        names.update(p.name for p in config.PROJECTS_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        pass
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
    if proc in ("explorer.exe", "dwm.exe", "applicationframehost.exe", "searchapp.exe"):
        return None
    if "code" in proc:  # Code.exe -> VS Code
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
            app, rect, title, fullscreen = self._poll_once()
            self._set_current(app, rect, title, fullscreen)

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

    def _poll_once(self) -> tuple[str | None, tuple[int, int, int, int] | None, str | None, bool]:
        """One foreground-window read; (None, None, None, False) on any
        problem (a spurious None is harmless -- reaction_for(None) is
        silent, and a missing rect just means no window-sit/peek target
        this cycle)."""
        try:
            gui, process = _win32()
            if gui is None:
                return None, None, None, False
            hwnd = gui.GetForegroundWindow()
            if not hwnd or gui.IsIconic(hwnd):
                return None, None, None, False
            _, pid = process.GetWindowThreadProcessId(hwnd)
            title = gui.GetWindowText(hwnd)
            rect = gui.GetWindowRect(hwnd)
            name = ""
            try:
                import psutil

                name = psutil.Process(pid).name()
            except Exception:
                pass
            return app_name_for(name, title), rect, title, self._is_fullscreen(hwnd, rect)
        except Exception:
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
        except Exception:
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
        # Pre-seed with current states so only real changes publish.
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
    def current_window_rect(self) -> tuple[int, int, int, int] | None:
        """Passthrough to the app-focus sensor's current_rect (see there) --
        None whenever app awareness is off/unavailable or there's no
        meaningful foreground window."""
        return getattr(self._app, "current_rect", None)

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
        # Wraps BatteryMonitor without rewriting it (keep-as-is list): its
        # _low_warned flag is True while the battery is at/under the warning
        # threshold.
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
            # Same app, another project (a new VS Code window): not a new
            # habit event, but the journal needs it to cut a segment.
            self._bus.publish("project_focused", app=app, project=project)

    def _poll_fullscreen(self) -> None:
        if self._changed("fullscreen", self.fullscreen):
            self._bus.publish("fullscreen_state", fullscreen=self.fullscreen)

    def snapshot(self, state: Any = None) -> ContextSnapshot:
        return snapshot(state=state, context=self)


# -- Unified Context Snapshot (M4.4) ------------------------------------------
from dataclasses import dataclass, field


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
        if hasattr(state, "agenda") and state.agenda is not None:
            try:
                avail = state.agenda.availability()
                availability = avail.value if hasattr(avail, "value") else str(avail)
                in_meeting = "meeting" in availability.lower()
            except Exception:
                pass
        if hasattr(state, "threads") and state.threads is not None:
            try:
                active_thread = state.threads.active()
            except Exception:
                pass
        if hasattr(state, "journal") and state.journal is not None:
            try:
                if hasattr(state.journal, "tail"):
                    recent_journal = state.journal.tail(limit=5)
                elif hasattr(state.journal, "entries"):
                    recent_journal = state.journal.entries[-5:]
            except Exception:
                pass
        if hasattr(state, "current_goal"):
            current_goal = state.current_goal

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
