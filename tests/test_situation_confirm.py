"""P3.3: one yes/no question about a guess; only a yes confirms it."""
from types import SimpleNamespace

from nikki.ai import threads
from nikki.ai.agenda import Agenda, Availability
from nikki.ai.session_journal import JournalEntry
from nikki.automation import commands
from nikki.interaction import tts
from nikki.mind import beliefs, situation
from nikki.mind.beliefs import BeliefStore

NOW = 2_000_000.0


class _Journal:
    def __init__(self, entries):
        self._entries = entries

    def since(self, seconds, now=None, kinds=None):
        return [e for e in self._entries if e.ts >= now - seconds]


def _state(tmp_path, minutes=40, availability=None):
    entry = JournalEntry(NOW - minutes * 60, "context", "focused vs code", {"app": "vs code", "project": "nikki"})
    return SimpleNamespace(
        journal=_Journal([entry]), beliefs=BeliefStore(tmp_path / "b.jsonl"), agenda=Agenda(),
        availability=availability or Availability(), situation=None, muted=False, bus=None,
    )


def test_refresh_proposes_one_question_with_a_thread_then_not_again(tmp_path):
    state = _state(tmp_path, minutes=24)  # past the ask floor, not yet deep
    situation.refresh(state, NOW)
    proposals = state.agenda.pending(now=NOW)
    assert len(proposals) == 1 and proposals[0].source == "situation"
    assert proposals[0].thread[0] == threads.CONFIRM_SITUATION
    assert proposals[0].text.endswith("Is that right?") and "working on nikki" in proposals[0].text
    state.agenda.delivered(proposals)
    situation.refresh(state, NOW + 60)
    assert state.agenda.pending(now=NOW + 60) == []  # asked within a day
    assert state.situation.project == "nikki"


def test_no_question_during_deep_focus_or_when_away(tmp_path):
    deep = _state(tmp_path, minutes=40)
    situation.refresh(deep, NOW)
    assert deep.agenda.pending(now=NOW) == []
    away = Availability()
    away.locked = True
    gone = _state(tmp_path, minutes=24, availability=away)
    situation.refresh(gone, NOW)
    assert gone.agenda.pending(now=NOW) == []


def _answer(state, said, monkeypatch, utterance):
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    candidate = state.beliefs.active()[0]
    thread = threads.OpenThread(threads.CONFIRM_SITUATION, "q", "yes_no", NOW, NOW + 600, {"belief": candidate.id})
    return candidate, commands._answer_confirm_situation(utterance, utterance, thread, state)


def test_yes_confirms_and_no_retires(tmp_path, monkeypatch):
    state = _state(tmp_path, minutes=24)
    situation.refresh(state, NOW)
    said = []
    candidate, outcome = _answer(state, said, monkeypatch, "yes that's right")
    assert outcome == "yes" and state.beliefs.get(candidate.id).status == beliefs.CONFIRMED

    state2 = _state(tmp_path / "x", minutes=24) if (tmp_path / "x").mkdir() is None else None
    situation.refresh(state2, NOW)
    candidate2, outcome2 = _answer(state2, said, monkeypatch, "no")
    assert outcome2 == "no" and state2.beliefs.active() == []
    assert situation.assess(state2.journal.since(7200, now=NOW), NOW, beliefs=state2.beliefs).guess is None


def test_unclear_answer_changes_nothing(tmp_path, monkeypatch):
    state = _state(tmp_path, minutes=24)
    situation.refresh(state, NOW)
    candidate, outcome = _answer(state, [], monkeypatch, "hmm what")
    assert outcome is None and state.beliefs.get(candidate.id).status == beliefs.INFERRED


def test_deep_focus_makes_support_focus_eligible_in_any_app():
    from nikki.ai import goals

    base = dict(hour=10, mood="happy", energy=60.0, sleepiness=10.0, curiosity=50.0, playfulness=50.0,
                affection_level="friend", idle_ticks=0, status="idle", dragging=False)
    chrome = goals.GoalSignals(focus_mode="normal", **base)
    assert goals.goal_for(goals.SUPPORT_FOCUS).eligible(chrome) is False
    deep = goals.GoalSignals(focus_mode="normal", deep_focus=True, **base)
    assert goals.goal_for(goals.SUPPORT_FOCUS).eligible(deep) is True
    assert goals.pick_goal(deep, {}, 0.0).name == goals.SUPPORT_FOCUS
