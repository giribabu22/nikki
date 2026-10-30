"""Regression test: nikki/ui_speech.py's _maybe_fidget now picks among
nikki/micro_behaviors.py's registry instead of always playing the same
"turn" glance (Character 2.0 Phase 7). Pins that the existing guard
conditions are unchanged and that each picked behavior dispatches to the
right existing mechanism (bounce for HOP, the turn clip for GLANCE/
LOOK_AROUND).

Same "construct via __new__, no real Qt widgets" approach as the other
ui_speech.py/ui_reactions.py regression tests."""
from types import SimpleNamespace

from nikki.avatar import micro_behaviors, sprites
from nikki.ui import bubble as ui


def _bare_bubble(**overrides):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b._drag_offset = None
    b._is_wandering = False
    b._sitting = False
    b._action = "idle"
    b._focus_mode = "normal"
    b._dancing_until = 0.0
    b._bounce_start = None
    b._last_micro_behavior = {}
    b._personality = SimpleNamespace(traits=lambda: {})
    b._playing_dead = lambda: False
    b._fidget_timer = SimpleNamespace(start=lambda *_a: None)
    b.isVisible = lambda: True
    b.worker = SimpleNamespace(state=SimpleNamespace(user_controls=SimpleNamespace(fidget_chance_factor=lambda: 1.0)))
    set_action_calls = []
    b._set_action = lambda name, clip, on_done=None: set_action_calls.append(name)
    b._set_action_calls = set_action_calls
    for key, value in overrides.items():
        setattr(b, key, value)
    return b


def test_fidget_glance_calls_set_action_turn(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)  # always pass the fidget-chance roll
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: micro_behaviors.behavior_for(micro_behaviors.GLANCE))
    b = _bare_bubble()
    b._maybe_fidget()
    assert b._set_action_calls == ["turn"]


def test_fidget_hop_sets_bounce_start_not_set_action(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: micro_behaviors.behavior_for(micro_behaviors.HOP))
    b = _bare_bubble()
    b._maybe_fidget()
    assert b._bounce_start is not None
    assert b._set_action_calls == []


def test_fidget_look_around_calls_set_action_turn_twice_chained(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: micro_behaviors.behavior_for(micro_behaviors.LOOK_AROUND))
    b = _bare_bubble()
    b._maybe_fidget()
    assert b._set_action_calls == ["turn"]  # the second "turn" is chained via on_done, not called synchronously


def test_fidget_records_cooldown_timestamp(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: micro_behaviors.behavior_for(micro_behaviors.HOP))
    b = _bare_bubble()
    b._maybe_fidget()
    assert micro_behaviors.HOP in b._last_micro_behavior


def test_fidget_none_picked_is_a_noop(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: None)
    b = _bare_bubble()
    b._maybe_fidget()
    assert b._set_action_calls == []
    assert b._bounce_start is None


def test_fidget_skips_while_sitting(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    called = []
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: called.append(True))
    b = _bare_bubble(_sitting=True)
    b._maybe_fidget()
    assert called == []  # guard returned before ever consulting the registry


def test_fidget_skips_above_fidget_chance_roll(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.999)  # fails _FIDGET_CHANCE (0.4)
    called = []
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: called.append(True))
    b = _bare_bubble()
    b._maybe_fidget()
    assert called == []


def test_fidget_skips_without_turn_sprites(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr(sprites, "TURN", [])
    called = []
    monkeypatch.setattr(micro_behaviors, "pick_micro_behavior", lambda *a, **k: called.append(True))
    b = _bare_bubble()
    b._maybe_fidget()
    assert called == []
