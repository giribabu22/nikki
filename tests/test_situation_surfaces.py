"""P3.4/P3.5: the situation reaches the command and the model's context with
observed / inferred / confirmed kept apart."""
from types import SimpleNamespace

from nikki.ai import llm
from nikki.ai.session_journal import SessionJournal
from nikki.automation import commands
from nikki.interaction import tts
from nikki.mind import beliefs, situation
from nikki.mind.beliefs import BeliefStore

import time


def _seed(tmp_path, minutes):
    journal = SessionJournal(directory=tmp_path / "j")
    journal.record("context", "focused vs code", {"app": "vs code", "project": "nikki"}, now=time.time() - minutes * 60)
    return journal


def test_model_context_labels_each_kind(tmp_path):
    store = BeliefStore(tmp_path / "b.jsonl")
    journal = _seed(tmp_path, 30)
    s = situation.assess(journal.recent(10), time.time(), beliefs=store)
    store.confirm(s.guess.id)
    s = situation.assess(journal.recent(10), time.time(), beliefs=store)
    text = llm._format_context({"situation": situation.model_lines(s)})
    assert "observed right now: vs code on nikki" in text
    assert "the user confirmed: working on nikki" in text
    assert "inferred (may be wrong" in text


def test_context_without_situation_is_unchanged():
    assert llm._format_context({"situation": situation.model_lines(None)}) == "no particular context"


def test_context_payload_carries_no_titles_or_files(tmp_path):
    journal = _seed(tmp_path, 30)
    s = situation.assess(journal.recent(10), time.time())
    blob = repr(situation.model_lines(s))
    assert set(situation.model_lines(s)) == {"observed", "guess", "confirmed", "focus_state"}
    assert "nikki" in blob and ".py" not in blob


def _ask(tmp_path, monkeypatch, enabled, minutes=30):
    monkeypatch.setenv("NIKKI_APP_AWARENESS", "true")
    monkeypatch.setenv("NIKKI_ACTIVITY_INSIGHTS", "true" if enabled else "false")
    lines = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: lines.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state = SimpleNamespace(muted=False, bus=None, journal=_seed(tmp_path, minutes), beliefs=BeliefStore(tmp_path / "b.jsonl"))
    commands.handle("what do you think I'm working on", None, state)
    return lines[-1]


def test_command_splits_seen_from_guessed(tmp_path, monkeypatch):
    said = _ask(tmp_path, monkeypatch, enabled=True)
    assert said.startswith("I can see vs code on nikki") and "that's a guess" in said


def test_command_explains_when_insights_are_off(tmp_path, monkeypatch):
    assert "turn on app awareness" in _ask(tmp_path, monkeypatch, enabled=False)
