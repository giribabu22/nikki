"""Tests for nikki/perception/window_avoid.py -- window rect overlap logic."""
from nikki.perception import window_avoid


def test_available_false_when_not_windows(monkeypatch):
    monkeypatch.setattr(window_avoid.os, "name", "posix")
    assert window_avoid.available() is False


def test_avoid_overlap_no_rects_is_free(monkeypatch):
    monkeypatch.setattr(window_avoid, "blocked_rects", lambda *a, **k: [])
    assert window_avoid.avoid_overlap(100, 100, 96, 104) is True


def test_avoid_overlap_hits_and_misses():
    rects = [(100, 100, 400, 300)]
    assert window_avoid.avoid_overlap(150, 150, 96, 104, rects=rects) is False
    assert window_avoid.avoid_overlap(600, 600, 96, 104, rects=rects) is True
    assert window_avoid.avoid_overlap(406, 100, 96, 104, rects=rects) is True
    assert window_avoid.avoid_overlap(404, 100, 96, 104, rects=rects) is False


def test_avoid_overlap_margin_respected():
    rects = [(100, 100, 200, 200)]
    assert window_avoid.avoid_overlap(206, 100, 96, 104, rects=rects) is True
    assert window_avoid.avoid_overlap(205, 100, 96, 104, rects=rects) is False


def test_window_rects_returns_list():
    result = window_avoid._window_rects()
    assert isinstance(result, list)
