"""Tests for nikki/session_watch.py -- OS session awareness (lock/unlock,
wake-from-sleep, input-idle time).

Covers the pure classification (is_locked), the watcher's first-poll
seeding (silent, no startup events), locked/unlocked and idle transitions,
the sleep-gap heuristic, and the availability gate."""
from nikki.companion import session_watch
from nikki.companion.session_watch import SessionWatcher, is_locked


# -- pure classification -----------------------------------------------------

def test_is_locked_true_for_lock_processes():
    assert is_locked("LogonUI.exe") is True
    assert is_locked("lockapp.exe") is True


def test_is_locked_false_for_normal_apps():
    assert is_locked("chrome.exe") is False
    assert is_locked(None) is False
    assert is_locked("") is False


# -- watcher seeding / publishing --------------------------------------------

class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


class _Clock:
    def __init__(self, start=0.0):
        self.value = start

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def _watcher(bus, process="explorer.exe", idle_s=0.0, poll_s=2.0, clock=None):
    return SessionWatcher(
        bus,
        poll_s=poll_s,
        process_fn=lambda: process,
        idle_fn=lambda: idle_s,
        clock=clock or _Clock(),
    )


def test_first_poll_seeds_silently():
    bus = _FakeBus()
    watcher = _watcher(bus)
    watcher.check()
    assert bus.events == []


def test_lock_transition_publishes_session_locked():
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, process="explorer.exe", clock=clock)
    watcher.check()  # seed: unlocked
    watcher._process_fn = lambda: "LogonUI.exe"
    clock.advance(2.0)
    watcher.check()
    assert bus.events == []  # not yet: a lock has to last the grace period
    clock.advance(session_watch.LOCK_GRACE_S)
    watcher.check()
    assert ("session_locked", {"locked": True}) in bus.events


def test_brief_lock_and_unlock_publishes_nothing(monkeypatch, tmp_path):
    # Live log: locked 17:36:46, unlocked 17:36:48 -> "you stepped away"
    # then "you came back". A two-second lock is not leaving the desk.
    monkeypatch.setattr(session_watch, "SCREEN_SESSION_FILE", tmp_path / "s.json")
    session_watch.reset_screen_session_for_tests()
    session_watch.record_unlock(ts=1000.0)
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, process="explorer.exe", clock=clock)
    watcher.check()  # seed: unlocked
    watcher._process_fn = lambda: "LockApp.exe"
    clock.advance(2.0)
    watcher.check()
    watcher._process_fn = lambda: "explorer.exe"
    clock.advance(2.0)
    watcher.check()
    assert bus.events == []
    assert session_watch.get_last_unlocked_time() == 1000.0  # the session clock kept running
    session_watch.reset_screen_session_for_tests()


def test_lock_that_spans_a_sleep_is_confirmed_after_wake():
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, process="explorer.exe", clock=clock)
    watcher.check()
    watcher._process_fn = lambda: "LogonUI.exe"
    clock.advance(2.0)
    watcher.check()
    clock.advance(3600.0)  # slept on the lock screen
    watcher.check()
    assert ("session_locked", {"locked": True}) in bus.events


def test_unlock_transition_publishes_session_locked_false():
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, process="LogonUI.exe", clock=clock)
    watcher.check()  # seed: locked
    watcher._process_fn = lambda: "explorer.exe"
    clock.advance(2.0)
    watcher.check()
    assert ("session_locked", {"locked": False}) in bus.events


def test_no_lock_event_when_state_unchanged():
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, process="explorer.exe", clock=clock)
    watcher.check()  # seed
    clock.advance(2.0)
    watcher.check()
    assert bus.events == []


def test_idle_threshold_crossing_publishes_idle_state(monkeypatch):
    monkeypatch.setenv("NIKKI_IDLE_MINUTES", "5")
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, idle_s=10.0, clock=clock)
    watcher.check()  # seed: not idle (10s < 5min)
    watcher._idle_fn = lambda: 301.0  # just over 5 minutes
    clock.advance(2.0)
    watcher.check()
    assert ("idle_state", {"idle": True}) in bus.events


def test_idle_returns_to_active_publishes_idle_state_false(monkeypatch):
    monkeypatch.setenv("NIKKI_IDLE_MINUTES", "5")
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, idle_s=400.0, clock=clock)
    watcher.check()  # seed: idle
    watcher._idle_fn = lambda: 0.5
    clock.advance(2.0)
    watcher.check()
    assert ("idle_state", {"idle": False}) in bus.events


def test_sleep_gap_publishes_session_woke():
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, poll_s=2.0, clock=clock)
    watcher.check()  # seed
    clock.advance(120.0)  # past both poll_s * _SLEEP_GAP_FACTOR and the 60 s floor
    watcher.check()
    assert ("session_woke", {}) in bus.events


def test_a_few_seconds_of_stall_is_not_a_sleep():
    # A busy machine (voice synthesis, a build) can stall the poll thread.
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, poll_s=2.0, clock=clock)
    watcher.check()
    clock.advance(15.0)
    watcher.check()
    assert all(name != "session_woke" for name, _ in bus.events)


def test_normal_poll_gap_does_not_publish_session_woke():
    bus = _FakeBus()
    clock = _Clock()
    watcher = _watcher(bus, poll_s=2.0, clock=clock)
    watcher.check()  # seed
    clock.advance(2.0)
    watcher.check()
    assert all(name != "session_woke" for name, _ in bus.events)


# -- start()/stop() lifecycle -------------------------------------------


def test_stop_resets_thread_so_a_later_start_actually_restarts(monkeypatch):
    # Regression: stop() used to set the shutdown Event but never reset
    # self._thread to None or join it -- a later start() call saw
    # self._thread is not None and silently no-opped.
    monkeypatch.setattr(session_watch, "available", lambda: True)
    watcher = SessionWatcher(poll_s=0.05)
    watcher.start()
    assert watcher._thread is not None
    first_thread = watcher._thread
    watcher.stop()
    assert watcher._thread is None
    assert not first_thread.is_alive()
    watcher.start()
    assert watcher._thread is not None
    assert watcher._thread.is_alive()
    watcher.stop()


# -- availability gate --------------------------------------------------------

def test_available_follows_platform():
    import os

    assert session_watch.available() == (os.name == "nt")


def test_idle_minutes_default_and_override(monkeypatch):
    monkeypatch.delenv("NIKKI_IDLE_MINUTES", raising=False)
    assert session_watch.idle_minutes() == 5.0
    monkeypatch.setenv("NIKKI_IDLE_MINUTES", "8")
    assert session_watch.idle_minutes() == 8.0
