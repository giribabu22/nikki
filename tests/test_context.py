"""Tests for nikki/context.py -- the Phase 4 unified desktop context."""
import pytest

from nikki.ai.context import APP_REACTIONS, DesktopContext, app_awareness_enabled, app_name_for, classify_focus, reaction_for


# -- fakes -----------------------------------------------------------------


class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


class _FakeMusic:
    def __init__(self, playing=False):
        self.playing = playing


class _FakePresence:
    def __init__(self, present=False):
        self.present = present


class _FakeNotifications:
    def __init__(self, queue=None):
        self.queue = list(queue or [])

    def pop_one(self):
        return self.queue.pop(0) if self.queue else None


class _FakeBattery:
    def __init__(self, low=False):
        self._low_warned = low
        self.checks = 0

    def check(self):
        self.checks += 1


class _FakeApp:
    def __init__(self, app=None, title=None, fullscreen=False):
        self.app = app
        self.title = title
        self.fullscreen = fullscreen

    @property
    def current_app(self):
        return self.app

    @property
    def current_title(self):
        return self.title

    @property
    def current_fullscreen(self):
        return self.fullscreen


def make_context(bus, music=None, presence=None, notifications=None, battery=None, app=None):
    return DesktopContext(
        bus,
        music=music if music is not None else _FakeMusic(),
        presence=presence,
        notifications=notifications if notifications is not None else _FakeNotifications(),
        battery=battery if battery is not None else _FakeBattery(),
        app=app if app is not None else _FakeApp(),
    )


# -- republishing (dedup, payloads) ----------------------------------------


def test_no_events_when_state_unchanged():
    bus = _FakeBus()
    ctx = make_context(bus)
    ctx.poll()
    ctx.poll_battery()
    assert bus.events == []


def test_music_state_change_published_exactly_once():
    bus = _FakeBus()
    music = _FakeMusic()
    ctx = make_context(bus, music=music)
    music.playing = True
    ctx.poll()
    assert bus.events == [("music_state", {"playing": True})]
    ctx.poll()  # unchanged state -> no duplicate
    assert len(bus.events) == 1
    music.playing = False
    ctx.poll()
    assert bus.events[-1] == ("music_state", {"playing": False})


def test_presence_state_change_published_exactly_once():
    bus = _FakeBus()
    presence = _FakePresence()
    ctx = make_context(bus, presence=presence)
    presence.present = True
    ctx.poll()
    assert bus.events == [("presence_state", {"present": True})]
    ctx.poll()
    assert len(bus.events) == 1


def test_notification_published_on_arrival_then_drained():
    bus = _FakeBus()
    notifications = _FakeNotifications(["chat: hello"])
    ctx = make_context(bus, notifications=notifications)
    ctx.poll()
    assert bus.events == [("notification", {"text": "chat: hello"})]
    ctx.poll()  # queue is drained -> nothing further
    assert len(bus.events) == 1


def test_battery_low_published_exactly_once_on_change():
    bus = _FakeBus()
    battery = _FakeBattery(low=False)
    ctx = make_context(bus, battery=battery)
    battery._low_warned = True
    ctx.poll_battery()
    assert battery.checks == 1
    assert bus.events == [("battery_low", {"low": True})]
    ctx.poll_battery()  # still low -> no duplicate
    assert len(bus.events) == 1
    battery._low_warned = False
    ctx.poll_battery()
    assert bus.events[-1] == ("battery_low", {"low": False})


def test_app_focused_published_exactly_once_on_change():
    bus = _FakeBus()
    app = _FakeApp(app=None)
    ctx = make_context(bus, app=app)
    ctx.poll()
    assert bus.events == []  # initial None is pre-seeded, not an event
    app.app = "chrome"
    ctx.poll()
    assert bus.events == [("app_focused", {"app": "chrome"})]
    ctx.poll()
    assert len(bus.events) == 1


def test_attach_presence_reseeds_state():
    bus = _FakeBus()
    ctx = make_context(bus)  # no presence monitor at construction
    monitor = _FakePresence(present=True)
    ctx.attach_presence(monitor)
    ctx.poll()
    assert bus.events == []  # attaching never fires an event


def test_missing_sensors_are_quiet():
    bus = _FakeBus()
    ctx = DesktopContext(bus)  # no sensors at all
    ctx.poll()
    ctx.poll_battery()
    assert bus.events == []
    assert ctx.music_playing is False
    assert ctx.presence_present is False


# -- app_name_for ----------------------------------------------------------


def test_app_name_for_maps_known_processes():
    assert app_name_for("Code.exe", "main.py - project") == "vs code"
    assert app_name_for("chrome.exe", "new tab") == "chrome"
    assert app_name_for("msedge.exe", "page") == "edge"
    assert app_name_for("firefox.exe", "page") == "firefox"


def test_app_name_for_ignores_shell_windows():
    assert app_name_for("explorer.exe", "This PC") is None
    assert app_name_for("dwm.exe", "") is None
    assert app_name_for("", "whatever") is None


def test_app_name_for_generic_process_requires_title():
    assert app_name_for("spotify.exe", "song") == "spotify"
    assert app_name_for("notepad", "untitled") == "notepad"
    assert app_name_for("some.exe", "") is None


# -- reaction table --------------------------------------------------------


def test_reaction_for_known_apps():
    vs_code_lines = [line for kws, lines in APP_REACTIONS if "vs code" in kws for line in lines]
    browser_lines = [line for kws, lines in APP_REACTIONS if "chrome" in kws for line in lines]
    assert reaction_for("vs code") in vs_code_lines
    assert reaction_for("chrome") in browser_lines
    assert reaction_for("firefox") in browser_lines


def test_reaction_for_named_app_uses_its_friendly_name():
    line = reaction_for("notepad")
    assert line and "Notepad" in line


def test_reaction_for_never_speaks_a_raw_process_name():
    # Today's live log: "Oh, windowsterminal!", "Oh, python!", "Oh, lockapp!".
    assert reaction_for("python") is None
    assert reaction_for("shellexperiencehost") is None
    assert reaction_for("lockapp") is None
    terminal = reaction_for("windowsterminal")
    assert terminal and "windowsterminal" not in terminal.lower()
    opera = reaction_for("opera")
    assert opera and "opera" not in opera.lower()  # a browser line, not "Oh, opera!"


def test_antigravity_counts_as_coding():
    assert classify_focus("antigravity", "x", fullscreen=False, music_playing=False) == "coding"


def test_keeps_previous_app_for_own_window_and_transient_surfaces():
    from nikki.ai.context import keeps_previous_app

    assert keeps_previous_app("python.exe", pid=42, own_pid=42)  # clicking/dragging Nikki
    assert keeps_previous_app("QtWebEngineProcess.exe", pid=43, own_pid=42, parent_pid=42)
    for proc in ("LockApp.exe", "ShellExperienceHost.exe", "SearchHost.exe", "StartMenuExperienceHost.exe"):
        assert keeps_previous_app(proc, pid=7, own_pid=42, parent_pid=1)
    assert not keeps_previous_app("python.exe", pid=7, own_pid=42, parent_pid=1)  # someone else's python
    assert not keeps_previous_app("Code.exe", pid=7, own_pid=42, parent_pid=1)


def test_sensor_keeps_last_reading_when_nikki_herself_is_focused(monkeypatch):
    from nikki.ai import context as ctx_mod

    sensor = ctx_mod.AppFocusSensor()
    sensor._set_current("vs code", (0, 0, 10, 10), "main.py - nikki", False)
    readings = iter([ctx_mod._KEEP])
    monkeypatch.setattr(sensor, "_poll_once", lambda: next(readings))
    waits = iter([False, True])
    monkeypatch.setattr(sensor._stop, "wait", lambda _s: next(waits))
    sensor._run()
    assert sensor.current_app == "vs code"
    assert sensor.current_title == "main.py - nikki"


def test_reaction_for_none_or_empty_is_silent():
    assert reaction_for(None) is None
    assert reaction_for("") is None


def test_reaction_for_matches_case_insensitively():
    vs_code_lines = [line for kws, lines in APP_REACTIONS if "vs code" in kws for line in lines]
    assert reaction_for("VS Code") in vs_code_lines
    assert reaction_for("vs code") in vs_code_lines


# -- opt-in gate -----------------------------------------------------------


# -- classify_focus / DesktopContext.focus_mode ----------------------------


def test_classify_focus_fullscreen_wins_outright():
    assert classify_focus("chrome", "YouTube - some video", fullscreen=True, music_playing=True) == "fullscreen"


def test_classify_focus_music_over_title_guessing():
    assert classify_focus(None, None, fullscreen=False, music_playing=True) == "music"


def test_classify_focus_video_title_keyword():
    assert classify_focus("chrome", "Some Show - Netflix", fullscreen=False, music_playing=False) == "video"
    assert classify_focus("chrome", "new tab", fullscreen=False, music_playing=False) == "normal"


def test_classify_focus_coding():
    assert classify_focus("vs code", "main.py", fullscreen=False, music_playing=False) == "coding"


def test_classify_focus_normal_fallback():
    assert classify_focus("notepad", "untitled", fullscreen=False, music_playing=False) == "normal"


def test_desktop_context_focus_mode_reads_through_app_sensor():
    bus = _FakeBus()
    app = _FakeApp(app="chrome", title="Some Show - Netflix")
    ctx = make_context(bus, app=app)
    assert ctx.focus_mode == "video"
    music = _FakeMusic(playing=True)
    ctx = make_context(bus, app=app, music=music)
    assert ctx.focus_mode == "music"  # trusted over the title guess


def test_fullscreen_state_published_exactly_once_on_change():
    bus = _FakeBus()
    app = _FakeApp(fullscreen=False)
    ctx = make_context(bus, app=app)
    app.fullscreen = True
    ctx.poll()
    assert ("fullscreen_state", {"fullscreen": True}) in bus.events
    events_before = len(bus.events)
    ctx.poll()
    assert len(bus.events) == events_before


def test_app_awareness_opt_in_gate(monkeypatch):
    monkeypatch.setenv("NIKKI_APP_AWARENESS", "false")
    assert app_awareness_enabled() is False
    monkeypatch.setenv("NIKKI_APP_AWARENESS", "true")
    assert app_awareness_enabled() is True
    monkeypatch.delenv("NIKKI_APP_AWARENESS")
    assert app_awareness_enabled() is False


# -- window rectangles reach the pet in Qt's logical coordinates ----------------------


def test_the_focused_window_rect_is_converted_from_physical_pixels(monkeypatch):
    # Windows says the window's top edge is at y=300; at 125% scaling a Qt
    # widget needs 240. (Sitting on a window was 25% off before.)
    from nikki.perception import dpi

    monkeypatch.setattr(dpi, "screen_specs", lambda: [(0.0, 0.0, 1536.0, 864.0, 1.25)])
    app = _FakeApp(app="chrome")
    app.current_rect = (500, 300, 1500, 900)
    app.current_hwnd = 4242
    ctx = make_context(_FakeBus(), app=app)
    assert ctx.current_window_rect == (400, 240, 1200, 720)
    assert ctx.current_hwnd == 4242


def test_no_focused_window_means_no_rect(monkeypatch):
    app = _FakeApp(app=None)
    app.current_rect = None
    assert make_context(_FakeBus(), app=app).current_window_rect is None
