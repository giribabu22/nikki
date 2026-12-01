"""Tests for nikki/perception/window_watch.py -- the Phase 12 window-move watcher.

Covers the pure diff (moved_windows), the watcher's first-poll seeding
(silent), exactly-one-event-per-moved-window, no events on unchanged
state, and the inert/available gates.
"""
from nikki.perception import window_watch
from nikki.perception.window_watch import WindowMoveWatcher, moved_windows


# -- pure diff -------------------------------------------------------------

def test_moved_windows_detects_changed_rect():
    before = {"notepad": (0, 0, 100, 100), "vs code": (200, 200, 400, 400)}
    after = {"notepad": (0, 0, 100, 100), "vs code": (250, 250, 450, 450)}
    assert moved_windows(before, after) == ["vs code"]


def test_moved_windows_ignores_unchanged():
    before = {"notepad": (0, 0, 100, 100)}
    after = {"notepad": (0, 0, 100, 100)}
    assert moved_windows(before, after) == []


def test_moved_windows_reports_new_window():
    before = {"notepad": (0, 0, 100, 100)}
    after = {"notepad": (0, 0, 100, 100), "chrome": (5, 5, 50, 50)}
    assert moved_windows(before, after) == ["chrome"]


def test_moved_windows_ignores_disappeared_window():
    # A window that closed is not a "move" -- only rect changes count.
    before = {"notepad": (0, 0, 100, 100), "gone": (5, 5, 50, 50)}
    after = {"notepad": (0, 0, 100, 100)}
    assert moved_windows(before, after) == []


# -- watcher seeding / publishing ------------------------------------------

class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


class _Snap:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


def test_first_poll_seeds_silently():
    bus = _FakeBus()
    watcher = WindowMoveWatcher(bus, snap_fn=_Snap({"notepad": (0, 0, 100, 100)}))
    watcher.check()
    assert bus.events == []


def test_exactly_one_event_per_moved_window():
    bus = _FakeBus()
    watcher = WindowMoveWatcher(bus, snap_fn=_Snap({"notepad": (0, 0, 100, 100)}))
    watcher.check()  # seed
    watcher._snap_fn = _Snap({"notepad": (10, 10, 110, 110), "vs code": (0, 0, 50, 50)})
    watcher.check()
    titles = [payload["title"] for name, payload in bus.events if name == "window_moved"]
    assert titles == ["notepad", "vs code"]  # exactly one each, in snapshot order


def test_no_events_when_nothing_moved():
    bus = _FakeBus()
    snap = {"notepad": (0, 0, 100, 100)}
    watcher = WindowMoveWatcher(bus, snap_fn=_Snap(snap))
    watcher.check()  # seed
    watcher.check()
    assert bus.events == []


# -- availability gates ----------------------------------------------------

def test_available_follows_platform():
    import os

    assert window_watch.available() == (os.name == "nt")


def test_snapshot_empty_off_windows(monkeypatch):
    monkeypatch.setattr(window_watch, "available", lambda: False)
    assert window_watch._snapshot() == {}


def test_snapshot_empty_without_win32(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def _blocked(name, *args, **kwargs):
        if name == "win32gui":
            raise ImportError
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(window_watch, "available", lambda: True)
    monkeypatch.setattr(builtins, "__import__", _blocked)
    assert window_watch._snapshot() == {}
