"""Regression tests: the Character 2.0 Phase 8 interaction policy
(nikki/social_awareness.py) wired into ui_reactions.py's
_on_habit_detected/_on_routine_transition (now backed off during
WORKING/coding, not just full meetings/fullscreen) and ui_speech.py's
_maybe_quip/_maybe_fidget (replacing their old fixed
("fullscreen", "coding") tuple). Same "construct via __new__" approach as
the other ui_*.py regression tests."""
from types import SimpleNamespace

from nikki.ui import bubble as ui


def _bare_reactions_bubble(focus_mode="normal"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b._drag_offset = None
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode=focus_mode),
        state=SimpleNamespace(affection=SimpleNamespace(unlocked_for=lambda tier: True)),
    )
    spoken = []
    b._say_ambient = lambda text: spoken.append(text) or True
    b._spoken = spoken
    return b


def test_habit_detected_speaks_when_focus_mode_normal():
    b = _bare_reactions_bubble(focus_mode="normal")
    b._on_habit_detected(event="app_focused", value="vs code", hour=9)
    assert b._spoken


def test_habit_detected_suppressed_while_coding():
    b = _bare_reactions_bubble(focus_mode="coding")
    b._on_habit_detected(event="app_focused", value="vs code", hour=9)
    assert b._spoken == []


def test_habit_detected_suppressed_while_fullscreen():
    b = _bare_reactions_bubble(focus_mode="fullscreen")
    b._on_habit_detected(event="app_focused", value="vs code", hour=9)
    assert b._spoken == []


def test_routine_transition_speaks_when_focus_mode_normal():
    b = _bare_reactions_bubble(focus_mode="normal")
    b._on_routine_transition(from_bucket="night", to_bucket="morning")
    assert b._spoken


def test_routine_transition_suppressed_while_coding():
    b = _bare_reactions_bubble(focus_mode="coding")
    b._on_routine_transition(from_bucket="night", to_bucket="morning")
    assert b._spoken == []


def _bare_speech_bubble(focus_mode="normal"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._sitting = False
    b._action = "idle"
    b._focus_mode = focus_mode
    b._dancing_until = 0.0
    b._bounce_start = None
    b._last_micro_behavior = {}
    b._personality = SimpleNamespace(traits=lambda: {}, talkative_quip_interval_factor=lambda: 1.0)
    b._playing_dead = lambda: False
    b._quip_timer = SimpleNamespace(start=lambda *_a: None)
    b._fidget_timer = SimpleNamespace(start=lambda *_a: None)
    b.isVisible = lambda: True
    b.worker = SimpleNamespace(
        context=SimpleNamespace(music_playing=False),
        state=SimpleNamespace(
            user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0, fidget_chance_factor=lambda: 1.0)
        ),
    )
    spoken = []
    b._say_ambient = lambda text: spoken.append(text) or True
    b._spoken = spoken
    b._pick_varied = lambda pool: pool[0]
    b._last_quip_text = None
    return b


def test_maybe_quip_silent_while_coding():
    b = _bare_speech_bubble(focus_mode="coding")
    b._maybe_quip()
    assert b._spoken == []


def test_maybe_quip_speaks_while_normal(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.9)  # skip the joke/activity antic branch
    b = _bare_speech_bubble(focus_mode="normal")
    b._maybe_quip()
    assert b._spoken


def test_maybe_fidget_silent_while_coding(monkeypatch):
    import nikki.avatar.sprites as sprites_mod

    monkeypatch.setattr(sprites_mod, "TURN", ["frame"])
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_speech_bubble(focus_mode="coding")
    b._set_action = lambda *a, **k: b._spoken.append("set_action")
    b._maybe_fidget()
    assert b._spoken == []
