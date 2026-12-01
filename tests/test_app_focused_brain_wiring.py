"""Regression test: nikki/ui/ui_reactions.py's _on_app_focused now decides
through character_brain.decide_app_focus instead of its own inline
cooldown/gate logic (Character 2.0 Phase 4). Pins that the externally
visible behavior -- speaks a line, respects the cooldown, checks app
reminders regardless of gate state -- is unchanged by that refactor.

Same "construct via __new__, no real Qt widgets" approach as
tests/test_ui_game_reactions.py / tests/test_ui_state_priority.py."""
import time
from types import SimpleNamespace

from nikki.ai.agenda import Agenda
from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble(focus_mode="coding", curiosity=90.0, last_app_reaction=0.0):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b._drag_offset = None
    b._personality = SimpleNamespace(app_reaction_cooldown_factor=lambda: 1.0)
    b._last_app_reaction = last_app_reaction
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode=focus_mode),
        state=SimpleNamespace(
            affection=SimpleNamespace(level="friend"),
            needs=SimpleNamespace(get=lambda name: curiosity),
            reminders=SimpleNamespace(check_app_trigger=lambda app: []),
            daily_life=SimpleNamespace(current_goal=None),
            agenda=Agenda(),
        ),
    )
    b._say_ambient = lambda text: True
    return b


def test_on_app_focused_speaks_for_a_known_app(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)  # always pass the curiosity-chance gate
    spoken = []
    b = _bare_bubble()
    b._say_ambient = lambda text: spoken.append(text) or True
    b._on_app_focused(app="vs code")
    assert spoken


def test_on_app_focused_updates_cooldown_timestamp(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_bubble()
    before = b._last_app_reaction
    b._on_app_focused(app="vs code")
    assert b._last_app_reaction > before


def test_on_app_focused_respects_cooldown_via_brain(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    spoken = []
    b = _bare_bubble(last_app_reaction=time.monotonic())  # just fired
    b._say_ambient = lambda text: spoken.append(text) or True
    b._on_app_focused(app="vs code")
    assert spoken == []  # still within cooldown


def test_on_app_focused_skips_an_app_you_just_came_back_to(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    spoken = []
    b = _bare_bubble()
    b._say_ambient = lambda text: spoken.append(text) or True
    b._on_app_focused(app="vs code")
    assert len(spoken) == 1
    b._last_app_reaction = 0.0  # even with the cooldown long gone...
    b._on_app_focused(app="chrome")  # ...the first visit to chrome speaks
    b._last_app_reaction = 0.0
    b._on_app_focused(app="vs code")  # ...but returning to vs code does not
    assert len(spoken) == 2


def test_on_app_focused_silent_in_fullscreen(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    spoken = []
    b = _bare_bubble(focus_mode="fullscreen")
    b._say_ambient = lambda text: spoken.append(text) or True
    b._on_app_focused(app="vs code")
    assert spoken == []


def test_on_app_focused_checks_reminders_regardless_of_app(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 1.0)  # fail the curiosity-chance gate
    triggered = []
    b = _bare_bubble()
    b.worker.state.reminders.check_app_trigger = lambda app: triggered.append(app) or ["commit your work"]
    monkeypatch.setattr(tts, "say", lambda *a, **k: None)
    b._on_app_focused(app="vs code")
    assert triggered == ["vs code"]
    # M2: handed to the agenda, which says it when you can hear it.
    assert [p.data["what"] for p in b.worker.state.agenda.pending()] == ["commit your work"]


def test_on_app_focused_none_app_is_a_noop(monkeypatch):
    monkeypatch.setattr("random.random", lambda: 0.0)
    spoken = []
    b = _bare_bubble()
    b._say_ambient = lambda text: spoken.append(text) or True
    b._on_app_focused(app=None)
    assert spoken == []
