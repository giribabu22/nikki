"""Tests for ui_speech.py's _maybe_fidget and ui_director.py's _do_fidget:
the Behavior Director (nikki/avatar/director.py) decides when a fidget is
due and which; the Bubble only checks her body is free and executes it.
Same "construct via __new__, no real Qt widgets" approach as the other
ui_*.py wiring tests."""
from types import SimpleNamespace

from nikki.avatar import director, sprites
from nikki.ui import bubble as ui
from nikki.ui import ui_director


def _bare_bubble(due=None, **overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._sitting = False
    b._facing = 1
    b._action = "idle"
    b._focus_mode = "normal"
    b._dancing_until = 0.0
    b._bounce_start = None
    b._personality = SimpleNamespace(traits=lambda: {})
    b._playing_dead = lambda: False
    b.isVisible = lambda: True
    asked = []

    def fidget_due(mood, now, traits):
        asked.append(mood)
        return due

    b._director = SimpleNamespace(fidget_due=fidget_due)
    b._asked = asked
    faced = []
    b._face_cursor = lambda: faced.append(True)
    b._faced = faced
    set_action_calls = []
    b._set_action = lambda name, clip, on_done=None: set_action_calls.append(name)
    b._set_action_calls = set_action_calls
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


def test_glance_plays_the_turn_clip():
    b = _bare_bubble(director.GLANCE)
    b._maybe_fidget()
    assert b._set_action_calls == ["turn"]


def test_hop_bounces_without_a_clip():
    b = _bare_bubble(director.HOP)
    b._maybe_fidget()
    assert b._bounce_start is not None
    assert b._set_action_calls == []


def test_look_around_chains_two_turns():
    b = _bare_bubble(director.LOOK_AROUND)
    b._maybe_fidget()
    assert b._set_action_calls == ["turn"]  # the second "turn" is chained via on_done


def test_look_at_user_turns_to_the_cursor():
    b = _bare_bubble(director.LOOK_AT_USER)
    b._maybe_fidget()
    assert b._faced == [True]
    assert b._set_action_calls == []


def test_stretch_plays_the_stretch_clip(monkeypatch):
    monkeypatch.setattr(sprites, "STRETCH", ["s1.png"])
    b = _bare_bubble(director.STRETCH)
    b._maybe_fidget()
    assert b._set_action_calls == ["stretch"]


def test_nothing_due_is_a_noop():
    b = _bare_bubble(None)
    b._maybe_fidget()
    assert b._set_action_calls == []
    assert b._bounce_start is None
    assert b._asked == ["content"]  # it did ask, with her mood


def test_seated_glance_turns_her_without_standing_up(monkeypatch):
    timers = []
    monkeypatch.setattr(ui_director.QTimer, "singleShot", staticmethod(lambda ms, fn: timers.append(fn)))
    b = _bare_bubble(director.GLANCE, _sitting=True)
    b._maybe_fidget()
    assert b._set_action_calls == []  # no standing turn clip
    assert b._facing == -1
    timers[0]()  # ...and looks back
    assert b._facing == 1


def test_seated_hop_and_stretch_are_skipped(monkeypatch):
    monkeypatch.setattr(sprites, "STRETCH", ["s1.png"])
    for fidget in (director.HOP, director.STRETCH):
        b = _bare_bubble(fidget, _sitting=True)
        b._maybe_fidget()
        assert b._set_action_calls == [] and b._bounce_start is None


def test_a_busy_body_never_asks():
    for overrides in ({"_is_wandering": True}, {"_drag_offset": object()}, {"status": "listening"}, {"_action": "bow"}):
        b = _bare_bubble(director.HOP, **overrides)
        b._maybe_fidget()
        assert b._asked == [], overrides


def test_without_a_director_nothing_happens():
    b = _bare_bubble(director.HOP, _director=None)
    b._maybe_fidget()
    assert b._bounce_start is None
