"""P4.2/P4.3: the spoken surfaces of recall."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.interaction import tts
from nikki.mind.beliefs import BeliefStore
from nikki.mind.digests import DigestStore
from nikki.companion.notes import NotesStore


@pytest.fixture
def run(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state = SimpleNamespace(
        muted=False, bus=None,
        semantic_memory=SemanticMemoryStore(tmp_path / "f.json"),
        episodic_memory=EpisodicMemoryStore(tmp_path / "e.json"),
        digests=DigestStore(tmp_path / "d"), beliefs=BeliefStore(tmp_path / "b.jsonl"),
        notes=NotesStore(tmp_path / "n.json"), journal=None, threads=ThreadStore(),
    )

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state = state
    return go


def test_continue_from_yesterday_speaks_digest_and_next_step(run):
    yesterday = datetime.fromtimestamp(datetime.now().timestamp() - 86400).date()
    run.state.digests.save({"day": yesterday.isoformat(), "project_minutes": {"nikki": 90.0}, "app_minutes": {}})
    run.state.notes.add_todo("wire the inspector")
    said = run("let's continue the work from yesterday")
    assert "Yesterday you spent about 1.5 hours on nikki." in said and "A good next step is wire the inspector." in said


def test_continue_with_no_history(run):
    assert "don't have anything" in run("where was i")


def test_inspector_lists_what_it_knows_and_leaves_what_about_me_alone(run):
    run.state.semantic_memory.remember("works_on", "the nikki planner")
    said = run("what do you remember about nikki")
    assert said.startswith("About nikki, I have 1 thing:") and "planner" in said and "something you told me" in said
    run.state.semantic_memory.remember("likes", "pizza")
    assert "pizza" in run("what do you remember about me")


def test_inspector_unknown_topic(run):
    assert run("what do you know about zebras") == "I don't have anything about zebras."


def test_forget_about_topic_clears_and_says_what_is_left(run):
    run.state.semantic_memory.remember("works_on", "the nikki planner")
    run.state.semantic_memory.remember("likes", "pizza")
    run.state.episodic_memory.record("conversation", "talked about nikki")
    asked = run("forget everything about nikki")
    assert asked.startswith("Permanently delete every fact, memory and guess I have about nikki, and the ")
    assert run.state.semantic_memory.facts_for("works_on") == ["the nikki planner"]
    said = run("yes")
    assert "1 fact, 1 memory and 0 guesses about that" in said and "cleared it from my logs" in said
    assert "nikki" not in said.lower()
    assert run.state.semantic_memory.facts_for("likes") == ["pizza"]
    run("forget everything about nikki")
    again = run("yes")
    assert again.startswith("I had no saved memory about that") or again.startswith("I didn't have anything stored")
    assert "nikki" not in again.lower()
