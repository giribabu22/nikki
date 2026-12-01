"""Tests for the state-machine priority gate wired into
ReactionsMixin._apply_status (nikki/ui/ui_reactions.py) and the new
_on_llm_emotion subscriber that ties an LLM reply's emotion tag to mood --
see nikki/core/state_machine.py and the "Nikki: State Machine + Priority System"
plan.

Same "construct via __new__, don't instantiate real Qt widgets" approach as
tests/test_ui_game_reactions.py -- with one addition: _apply_status also
calls _make_dot_icon (real QPixmap/QPainter calls), which needs a live
QApplication this test suite doesn't create (no conftest.py sets one up),
so that's monkeypatched out to a no-op wherever _apply_status is exercised
directly; only the priority-gating logic is under test here, not the tray
icon repaint."""
from types import SimpleNamespace

from nikki.ui import bubble as ui, ui_reactions


def _bare_bubble(status="idle", mood="happy"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = status
    b.mood = mood
    b._drag_offset = None
    b._bounce_start = None
    b.tray = SimpleNamespace(setIcon=lambda *_a, **_k: None)
    b.worker = SimpleNamespace(state=SimpleNamespace(mood=mood))
    b.update = lambda: None  # real QWidget.update() also needs a live QApplication
    b.isVisible = lambda: False  # no listening/thinking balloon without a live window
    b._speech = SimpleNamespace(_is_thinking=False, _is_listening=False, hide=lambda: None)
    return b


def test_apply_status_allows_higher_or_equal_tier(monkeypatch):
    monkeypatch.setattr(ui_reactions, "_make_dot_icon", lambda *_a: None)
    b = _bare_bubble(status="idle")
    b._apply_status("listening")
    assert b.status == "listening"


def test_apply_status_drops_lower_tier_request_mid_reacting(monkeypatch):
    monkeypatch.setattr(ui_reactions, "_make_dot_icon", lambda *_a: None)
    b = _bare_bubble(status="reacting")
    b._apply_status("speaking")  # speaking (CONVERSATION) < reacting (REACTING)
    assert b.status == "reacting"  # the lower-tier request was silently dropped


def test_apply_status_idle_always_succeeds_as_an_exit(monkeypatch):
    monkeypatch.setattr(ui_reactions, "_make_dot_icon", lambda *_a: None)
    b = _bare_bubble(status="reacting")
    b._apply_status("idle")
    assert b.status == "idle"


def test_apply_status_happy_bounce_still_fires_leaving_thinking(monkeypatch):
    monkeypatch.setattr(ui_reactions, "_make_dot_icon", lambda *_a: None)
    b = _bare_bubble(status="thinking")
    b._apply_status("idle")
    assert b._bounce_start is not None


def test_on_llm_emotion_sets_mood_and_bounces_for_high_energy_tag():
    b = _bare_bubble(mood="content")
    b._on_llm_emotion(emotion="excited")
    assert b.mood == "excited"
    assert b.worker.state.mood == "excited"
    assert b._bounce_start is not None


def test_on_llm_emotion_sets_mood_without_bounce_for_calm_tag():
    b = _bare_bubble(mood="content")
    b._on_llm_emotion(emotion="curious")
    assert b.mood == "curious"
    assert b._bounce_start is None


def test_on_llm_emotion_none_is_a_noop():
    b = _bare_bubble(mood="content")
    b._on_llm_emotion(emotion=None)
    assert b.mood == "content"
    assert b._bounce_start is None


def test_on_llm_emotion_invalid_tag_is_a_noop():
    b = _bare_bubble(mood="content")
    b._on_llm_emotion(emotion="furious")  # not in moods.MOODS
    assert b.mood == "content"
