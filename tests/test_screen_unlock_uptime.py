import time
import pytest
from nikki.companion import session_watch, daily
from nikki.interaction import system_control
from nikki.interaction import tts


class _FakeBus:
    def __init__(self):
        self.published = []

    def publish(self, event, **payload):
        self.published.append((event, payload))


@pytest.fixture(autouse=True)
def clean_screen_session(monkeypatch, tmp_path):
    # Route session storage to tmp_path during tests
    monkeypatch.setattr(session_watch, "SCREEN_SESSION_FILE", tmp_path / "screen_session.json")
    session_watch.reset_screen_session_for_tests()
    yield
    session_watch.reset_screen_session_for_tests()


def test_record_lock_and_unlock():
    session_watch.record_unlock(ts=1000.0)
    assert session_watch.get_last_unlocked_time() == 1000.0
    assert session_watch.is_screen_locked() is False

    session_watch.record_lock(ts=1500.0)
    assert session_watch.is_screen_locked() is True


def test_session_watcher_tracks_unlock_and_lock_transitions():
    bus = _FakeBus()
    wall_ts = 2000.0
    mono = [0.0]
    watcher = session_watch.SessionWatcher(
        bus=bus,
        process_fn=lambda: "LogonUI.exe",
        wall_clock=lambda: wall_ts,
        clock=lambda: mono[0],
    )
    watcher.check()  # seed: locked
    assert session_watch.is_screen_locked() is True

    # User unlocks screen
    watcher._process_fn = lambda: "explorer.exe"
    wall_ts = 3000.0
    watcher.check()
    assert session_watch.is_screen_locked() is False
    assert session_watch.get_last_unlocked_time() == 3000.0

    # User locks screen again (and stays away past the grace period)
    watcher._process_fn = lambda: "LogonUI.exe"
    wall_ts = 4000.0
    watcher.check()
    assert session_watch.is_screen_locked() is False  # not yet confirmed
    mono[0] += session_watch.LOCK_GRACE_S
    watcher.check()
    assert session_watch.is_screen_locked() is True


def test_say_uptime_speaks_time_since_last_unlock(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text: spoken.append(text))
    now = time.time()

    # User opened laptop 40 hours ago (boot), opened 4 hours back, locked, opened 1 hour back
    boot_time = now - 40 * 3600.0
    monkeypatch.setattr(system_control.psutil, "boot_time", lambda: boot_time)

    # Last unlocked 1 hour ago
    session_watch.record_unlock(ts=now - 3600.0)

    system_control.say_uptime()
    assert len(spoken) == 1
    # Must report 1 hour (from unlock), NOT 40 hours!
    assert "1 hour" in spoken[0].lower()
    assert "40 hour" not in spoken[0].lower()
    assert "since last unlock" in spoken[0].lower()


def test_uptime_watcher_does_not_fire_when_unlocked_for_short_time_despite_old_boot(monkeypatch, tmp_path):
    bus = _FakeBus()
    now = 100000.0
    monkeypatch.setattr(daily.time, "time", lambda: now)

    # Boot was 40 hours ago, but screen was unlocked only 1 hour ago
    session_watch.record_unlock(ts=now - 3600.0)

    watcher = daily.LaptopUptimeWatcher(
        bus=bus,
        path=tmp_path / "long_session.json",
        threshold_hours=5.0,
    )
    watcher.check()
    # Should NOT alert because the user only unlocked 1 hour ago!
    assert bus.published == []


def test_uptime_watcher_fires_when_unlocked_past_threshold(monkeypatch, tmp_path):
    bus = _FakeBus()
    now = 100000.0
    monkeypatch.setattr(daily.time, "time", lambda: now)

    # Screen has been unlocked continuously for 6 hours
    session_watch.record_unlock(ts=now - 6 * 3600.0)

    watcher = daily.LaptopUptimeWatcher(
        bus=bus,
        path=tmp_path / "long_session.json",
        threshold_hours=5.0,
    )
    watcher.check()
    assert len(bus.published) == 1
    assert bus.published[0][0] == "long_session"
    assert bus.published[0][1]["hours"] == pytest.approx(6.0)


def test_uptime_watcher_does_not_fire_while_screen_locked(monkeypatch, tmp_path):
    bus = _FakeBus()
    now = 100000.0
    monkeypatch.setattr(daily.time, "time", lambda: now)

    session_watch.record_lock()

    watcher = daily.LaptopUptimeWatcher(
        bus=bus,
        path=tmp_path / "long_session.json",
        threshold_hours=5.0,
    )
    watcher.check()
    assert bus.published == []


# -- the session clock only counts time Nikki could see ----------------------


class _Wall:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _seeded_watcher(wall, idle=lambda: 0.0, os_time=None, process="explorer.exe"):
    mono = [0.0]
    watcher = session_watch.SessionWatcher(
        bus=_FakeBus(), process_fn=lambda: process, idle_fn=idle, wall_clock=wall, clock=lambda: mono[0],
    )
    watcher._os_fn = lambda: os_time
    return watcher, mono


def test_startup_uses_the_unlock_windows_saw_while_nikki_was_closed():
    # Live log: Nikki saved an unlock at 02:32, the laptop slept, Windows
    # woke it at 15:08, Nikki started at 17:33 -> "your laptop's been on
    # for 15 hours". The last unlock was 15:08, not 02:32.
    now = time.time()
    night = now - 15 * 3600.0
    woke = now - 2.5 * 3600.0
    session_watch.record_unlock(ts=night)
    session_watch.reset_screen_session_for_tests()  # Nikki closed
    watcher, _ = _seeded_watcher(_Wall(now), os_time=woke)
    watcher.check()  # startup seed
    assert session_watch.get_last_unlocked_time() == woke


def test_startup_keeps_nikkis_unlock_when_it_is_the_latest():
    now = time.time()
    unlocked = now - 3600.0
    session_watch.record_unlock(ts=unlocked)
    session_watch.reset_screen_session_for_tests()
    watcher, _ = _seeded_watcher(_Wall(now), os_time=now - 5 * 3600.0)  # an older wake
    watcher.check()
    assert session_watch.get_last_unlocked_time() == unlocked


def test_startup_without_any_windows_record_keeps_the_saved_unlock():
    now = time.time()
    unlocked = now - 3600.0
    session_watch.record_unlock(ts=unlocked)
    session_watch.reset_screen_session_for_tests()
    watcher, _ = _seeded_watcher(_Wall(now), os_time=None)
    watcher.check()
    assert session_watch.get_last_unlocked_time() == unlocked


def test_a_short_lock_still_counts_as_an_unlock():
    # It's too short for a "welcome back", but it is the last unlock.
    now = time.time()
    session_watch.record_unlock(ts=now - 3 * 3600.0)
    wall = _Wall(now)
    bus = _FakeBus()
    mono = [0.0]
    procs = iter(["explorer.exe", "LockApp.exe", "explorer.exe"])
    watcher = session_watch.SessionWatcher(
        bus=bus, process_fn=lambda: next(procs), idle_fn=lambda: 0.0, wall_clock=wall, clock=lambda: mono[0],
    )
    watcher._os_fn = lambda: None
    watcher.check()  # seed: unlocked
    mono[0] += 2.0
    wall.t += 2.0
    watcher.check()  # lock screen up
    mono[0] += 5.0
    wall.t += 5.0
    watcher.check()  # unlocked again after 5 s
    assert session_watch.get_last_unlocked_time() == wall.t
    assert bus.published == []  # no "stepped away" / "welcome back"


def test_going_idle_does_not_reset_the_clock(monkeypatch):
    monkeypatch.setenv("NIKKI_IDLE_MINUTES", "5")
    now = time.time()
    unlocked = now - 3600.0
    session_watch.record_unlock(ts=unlocked)
    wall = _Wall(now)
    idle_s = [0.0]
    watcher, _ = _seeded_watcher(wall, idle=lambda: idle_s[0])
    watcher.check()
    wall.t += 1800.0
    idle_s[0] = 20 * 60.0  # away from the keyboard, screen not locked
    watcher.check()
    wall.t += 2.0
    idle_s[0] = 0.0
    watcher.check()
    assert session_watch.get_last_unlocked_time() == unlocked
