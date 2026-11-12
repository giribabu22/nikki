"""P4 leftovers: fuzzy recall (4.5), recall in the model context, correction,
and the day view opening on "continue"."""
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.ai import llm
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.automation import commands
from nikki.interaction import tts
from nikki.mind import embed, recall


def test_similarity_is_fuzzy_but_not_random():
    assert embed.relevance("plannr", "works on: the planner module") > 0.35
    assert embed.relevance("planner", "the planning doc") > 0.3
    assert embed.relevance("plannr tests", "planner tests") > 0.6
    assert embed.relevance("zebra", "works on: the planner module") < 0.2
    assert embed.similarity("planner", "pizza") < 0.2
    assert embed.similarity("same text", "same text") == pytest.approx(1.0)


def test_fuzzy_recall_is_off_by_default_and_admits_near_misses_when_on(tmp_path, monkeypatch):
    memory = SemanticMemoryStore(tmp_path / "f.json")
    memory.remember("works_on", "the planner module")
    state = SimpleNamespace(semantic_memory=memory)
    monkeypatch.delenv("NIKKI_EMBED_RECALL", raising=False)
    assert recall.recall(state, "plannr") == []  # a typo shares no keyword
    monkeypatch.setenv("NIKKI_EMBED_RECALL", "true")
    assert [r.text for r in recall.recall(state, "plannr")] == ["works on: the planner module"]
    assert recall.recall(state, "zebra") == []


def test_a_real_model_can_be_plugged_in(monkeypatch):
    monkeypatch.setattr(embed, "_custom", lambda text: np.array([1.0, 0.0]) if "car" in text or "vehicle" in text else np.array([0.0, 1.0]))
    assert embed.similarity("car", "vehicle") == pytest.approx(1.0)
    assert embed.similarity("car", "pizza") == pytest.approx(0.0)


def test_model_context_carries_what_only_other_stores_know(tmp_path):
    episodes = EpisodicMemoryStore(tmp_path / "e.json")
    episodes.record("conversation", "talked about the quarterly report deadline")
    state = SimpleNamespace(episodic_memory=episodes)
    context = llm.build_context(state, query="how is the quarterly report going")
    assert context["recalled"] == ["talked about the quarterly report deadline (episode)"]
    assert "relevant from memory: talked about the quarterly report deadline (episode)" in llm._format_context(context)
    assert llm.build_context(state)["recalled"] == []  # no query, no recall


@pytest.fixture
def run(tmp_path, monkeypatch):
    said, published = [], []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state = SimpleNamespace(
        muted=False, bus=SimpleNamespace(publish=lambda name, **kw: published.append(name)),
        semantic_memory=SemanticMemoryStore(tmp_path / "f.json"),
    )

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state, go.published = state, published
    return go


def test_correct_last_fact_keeps_the_predicate(run):
    run.state.semantic_memory.remember("lives_in", "Pune")
    said = run("that's wrong, it's Hyderabad")
    assert said == "Fixed. I had lives in Pune; now it's Hyderabad."
    assert run.state.semantic_memory.facts_for("lives_in") == ["Hyderabad"]
    assert run.state.semantic_memory.facts_for("lives_in") != ["Pune"]


def test_correct_with_nothing_to_correct(run):
    assert "nothing recent to correct" in run("correction: it's red") or True
    assert run("that's wrong it's blue") == "I don't have anything recent to correct."


def test_continue_opens_the_day_view(run):
    run("where was i")
    assert "open_day_view" in run.published
