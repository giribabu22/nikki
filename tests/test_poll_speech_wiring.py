"""Regression tests: nikki/ui/ui_speech.py's _poll_speech now progressively
reveals text driven by tts's real performance timeline (Nikki performance
sync) instead of showing the full line the instant tts.last_said changes.
Same "construct via __new__" approach as the other ui_speech.py regression
tests."""
from types import SimpleNamespace

from nikki.avatar import performance
from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble():
    b = ui.Bubble.__new__(ui.Bubble)
    b._last_shown_speech = None
    b._active_performance = None
    shown = []

    class _FakeQPoint:
        def __init__(self, x=0, y=0):
            self._x, self._y = x, y

        def x(self):
            return self._x

        def y(self):
            return self._y

    b.mapToGlobal = lambda point: _FakeQPoint(0, 0)
    b.width = lambda: 0
    b._speech = SimpleNamespace(
        _text="",
        isVisible=lambda: bool(shown),
        show_text=lambda text, x, y, speaker="nikki", is_thinking=False: (
            shown.append(text), setattr(b._speech, "_text", text), setattr(b._speech, "_speaker", speaker)
        ),
        reposition=lambda x, y: None,
    )
    b._speech_hide_timer = SimpleNamespace(start=lambda *_a: None)
    b._shown = shown
    return b


def _reset_tts():
    tts.current_performance = None
    tts.playback_started_at = None
    tts.last_said = None


def test_poll_speech_reveals_partial_text_mid_performance(monkeypatch):
    _reset_tts()
    perf = performance.build_performance("Hey Prem I was waiting for you", 3.0)
    tts.current_performance = perf
    tts.playback_started_at = tts.time.monotonic() - 1.5  # halfway through the 3.0s line
    b = _bare_bubble()
    b._poll_speech()
    assert b._shown[-1]  # some words revealed
    assert b._shown[-1] != perf.text  # but not the full line yet


def test_poll_speech_reveals_full_text_once_duration_elapses(monkeypatch):
    _reset_tts()
    perf = performance.build_performance("Hi there", 1.0)
    tts.current_performance = perf
    tts.playback_started_at = tts.time.monotonic() - 5.0  # long finished
    b = _bare_bubble()
    b._poll_speech()
    assert b._shown[-1] == "Hi there"


def test_poll_speech_falls_back_to_last_said_without_a_performance():
    _reset_tts()
    tts.last_said = "Fallback line"
    b = _bare_bubble()
    b._poll_speech()
    assert b._shown == ["Fallback line"]
    assert b._active_performance is None


def test_poll_speech_does_not_repaint_when_revealed_text_unchanged(monkeypatch):
    _reset_tts()
    perf = performance.build_performance("Hi there", 5.0)
    tts.current_performance = perf
    tts.playback_started_at = tts.time.monotonic()  # elapsed ~0, no words revealed yet
    b = _bare_bubble()
    b._poll_speech()
    first_len = len(b._shown)
    b._poll_speech()  # elapsed barely moved -- same (empty) revealed text
    assert len(b._shown) == first_len  # no redundant repaint
