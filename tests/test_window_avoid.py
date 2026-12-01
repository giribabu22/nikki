"""Tests for nikki/perception/window_avoid.py -- window rect overlap logic."""
from nikki.perception import window_avoid


def test_available_false_when_not_windows(monkeypatch):
    monkeypatch.setattr(window_avoid.os, "name", "posix")
    assert window_avoid.available() is False


def test_avoid_overlap_no_rects_is_free(monkeypatch):
    monkeypatch.setattr(window_avoid, "blocked_rects", lambda *a, **k: [])
    assert window_avoid.avoid_overlap(100, 100, 96, 104) is True


def test_avoid_overlap_hits_and_misses():
    rects = [(100, 100, 400, 300)]  # a window at 100-400 x 100-300
    # Inside the window -> blocked
    assert window_avoid.avoid_overlap(150, 150, 96, 104, rects=rects) is False
    # Far away -> free
    assert window_avoid.avoid_overlap(600, 600, 96, 104, rects=rects) is True
    # Right edge of the widget is 406 (right of window's 400 + 6 margin) -> free
    assert window_avoid.avoid_overlap(406, 100, 96, 104, rects=rects) is True
    # Widget starting 1px inside the 6px margin band -> blocked
    assert window_avoid.avoid_overlap(404, 100, 96, 104, rects=rects) is False


def test_avoid_overlap_margin_respected():
    rects = [(100, 100, 200, 200)]
    # Widget right edge at 200+6=206 exactly -> free (not less than right+margin)
    assert window_avoid.avoid_overlap(206, 100, 96, 104, rects=rects) is True
    # One pixel into the margin band -> blocked
    assert window_avoid.avoid_overlap(205, 100, 96, 104, rects=rects) is False


def test_window_rects_returns_list():
    # On this Windows box with win32gui present it should be a list (may be
    # empty in headless contexts); on other platforms it must still be a list.
    result = window_avoid._window_rects()
    assert isinstance(result, list)
