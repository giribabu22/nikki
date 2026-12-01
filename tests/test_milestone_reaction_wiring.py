"""Regression test: nikki/ui/ui_reactions.py's _on_milestone_reached proposes the
matching relationship_memory.milestone_line to the agenda (M2), and the
brain holds it while Nikki is busy rather than dropping it. Same
"construct via __new__" approach as the other ui_reactions.py regression
tests."""
import time
from types import SimpleNamespace

from nikki.ai import relationship_memory
from nikki.ai.agenda import Agenda
from nikki.ai.character_brain import AgentSignals, decide_next
from nikki.ui import bubble as ui


def _bare_bubble(status="idle"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = status
    b._drag_offset = None
    b.worker = SimpleNamespace(state=SimpleNamespace(muted=False, agenda=Agenda()))
    return b


def _proposed(b):
    return [p.text for p in b.worker.state.agenda.pending()]


def _signals(tier_ok):
    return AgentSignals(
        now=time.time(), tier_ok=tier_ok, away=False, idle=False, in_meeting=False,
        focus_mode="normal", since_unprompted_s=10_000.0,
    )


def test_milestone_reached_proposes_the_matching_line():
    b = _bare_bubble()
    b._on_milestone_reached(milestone="first_win")
    assert _proposed(b) == [relationship_memory.milestone_line("first_win")]


def test_milestone_reached_none_is_a_noop():
    b = _bare_bubble()
    b._on_milestone_reached(milestone=None)
    assert _proposed(b) == []


def test_milestone_reached_unknown_milestone_is_silent():
    b = _bare_bubble()
    b._on_milestone_reached(milestone="not_a_real_one")
    assert _proposed(b) == []


def test_milestone_waits_out_a_busy_moment_instead_of_being_dropped():
    b = _bare_bubble(status="reacting")
    b._on_milestone_reached(milestone="first_win")
    pending = b.worker.state.agenda.pending()
    delivery, held = decide_next(_signals(tier_ok=False), pending)
    assert delivery is None and set(held.values()) == {"busy"}
    delivery, _ = decide_next(_signals(tier_ok=True), pending)
    assert delivery.text == relationship_memory.milestone_line("first_win")
