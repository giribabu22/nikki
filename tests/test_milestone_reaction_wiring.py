"""Regression test: nikki/ui_reactions.py's _on_milestone_reached speaks the
matching relationship_memory.milestone_line, idle-gated like the other
ambient reactions. Same "construct via __new__" approach as the other
ui_reactions.py regression tests."""
from types import SimpleNamespace

from nikki.ai import relationship_memory
from nikki.ui import bubble as ui


def _bare_bubble(status="idle"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = status
    b._drag_offset = None
    b.worker = SimpleNamespace(state=SimpleNamespace(muted=False))
    spoken = []
    b._say_ambient = lambda text: spoken.append(text) or True
    b._spoken = spoken
    return b


def test_milestone_reached_speaks_the_matching_line():
    b = _bare_bubble()
    b._on_milestone_reached(milestone="first_win")
    assert b._spoken == [relationship_memory.milestone_line("first_win")]


def test_milestone_reached_none_is_a_noop():
    b = _bare_bubble()
    b._on_milestone_reached(milestone=None)
    assert b._spoken == []


def test_milestone_reached_unknown_milestone_is_silent():
    b = _bare_bubble()
    b._on_milestone_reached(milestone="not_a_real_one")
    assert b._spoken == []


def test_milestone_reached_gated_while_not_idle():
    b = _bare_bubble(status="reacting")
    b._on_milestone_reached(milestone="first_win")
    assert b._spoken == []
