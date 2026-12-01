"""Regression tests: nikki/ui/ui_drag.py's _on_tapped now interrupts
in-progress speech (Nikki performance sync) instead of only ever requiring
full idle. Same "construct via __new__, no real Qt widgets" approach as
the other ui_*.py regression tests."""
from types import SimpleNamespace

from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble(status="idle"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = status
    b._last_tap_time = 0.0
    published = []
    b.worker = SimpleNamespace(
        bus=SimpleNamespace(publish=lambda name, **payload: published.append(name)),
        state=SimpleNamespace(affection=SimpleNamespace(record=lambda event: None)),
        submit_tap=lambda: published.append("submit_tap"),
    )
    b._published = published
    return b


def test_tap_while_idle_and_not_speaking_proceeds_as_before(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    stop_calls = []
    monkeypatch.setattr(tts, "stop_speaking", lambda: stop_calls.append(True))
    b = _bare_bubble(status="idle")
    b._on_tapped()
    assert stop_calls == []
    assert "submit_tap" in b._published


def test_tap_while_busy_and_not_speaking_is_ignored(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(tts, "stop_speaking", lambda: None)
    b = _bare_bubble(status="thinking")
    b._on_tapped()
    assert b._published == []


def test_tap_while_speaking_stops_audio_and_still_proceeds(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: True)
    stop_calls = []
    monkeypatch.setattr(tts, "stop_speaking", lambda: stop_calls.append(True))
    b = _bare_bubble(status="thinking")  # the real-world case: no distinct "speaking" status
    b._on_tapped()
    assert stop_calls == [True]
    assert "submit_tap" in b._published


def test_tap_while_speaking_registers_click_reaction(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: True)
    monkeypatch.setattr(tts, "stop_speaking", lambda: None)
    b = _bare_bubble(status="speaking")
    b._on_tapped()
    assert "click" in b._published
    assert "tap" in b._published
