"""Tests for the Character 2.0 Phase 6 memory voice commands added to
commands.py: "remember that I like X", "what do you remember about me",
"forget what you know about me", "what have we done recently". Routed
through the real SemanticMemoryStore/EpisodicMemoryStore but with tts/
history stubbed, same pattern as tests/test_commands_daily.py."""
from types import SimpleNamespace

from nikki.automation import commands
from nikki.interaction import tts
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.memory import MemoryStore
from nikki.ai.relationship_memory import RelationshipMemory
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore


class _Recorder:
    def __init__(self):
        self.lines: list[str] = []

    def __call__(self, text, **kwargs):
        self.lines.append(text)


def _state(tmp_path):
    return SimpleNamespace(
        muted=False,
        bus=None,
        threads=ThreadStore(),
        semantic_memory=SemanticMemoryStore(path=tmp_path / "semantic.json"),
        episodic_memory=EpisodicMemoryStore(path=tmp_path / "episodic.json"),
        relationship_memory=RelationshipMemory(path=tmp_path / "relationship_milestones.json"),
        memory=MemoryStore(path=tmp_path / "events.jsonl", habits_path=tmp_path / "habits.json"),
    )


def _patch_common(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = _Recorder()
    monkeypatch.setattr(tts, "say", said)
    return said


def test_remember_that_i_like_stores_a_fact(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("remember that I like pizza", None, state)
    assert state.semantic_memory.facts_for("likes") == ["pizza"]
    assert said.lines


def test_what_do_you_remember_about_me_describes_known_facts(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    state.semantic_memory.remember("likes", "pizza")
    commands.handle("what do you remember about me", None, state)
    assert "pizza" in said.lines[-1]


def test_what_do_you_remember_about_me_empty_store(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("what do you remember about me", None, state)
    assert "don't have anything" in said.lines[-1]


def test_forget_what_you_know_about_me_clears_facts(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    state.semantic_memory.remember("likes", "pizza")
    commands.handle("forget what you know about me", None, state)
    assert state.semantic_memory.facts_for("likes") == ["pizza"]
    commands.handle("yes", None, state)
    assert state.semantic_memory.facts() == []
    assert said.lines


def test_what_have_we_done_recently_reports_episodes(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    state.episodic_memory.record("game_win", "played a game and won")
    commands.handle("what have we done recently", None, state)
    assert said.lines
    assert said.lines[-1] != "Nothing notable happened recently."


def test_what_have_we_done_recently_empty(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("what have we done recently", None, state)
    assert said.lines[-1] == "Nothing notable happened recently."


def test_forget_this_removes_the_last_fact(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    state.semantic_memory.remember("likes", "pizza")
    commands.handle("forget this", None, state)
    assert state.semantic_memory.facts_for("likes") == ["pizza"]
    assert "Only that one fact is removed" in said.lines[-1]
    commands.handle("yes", None, state)
    assert state.semantic_memory.facts() == []
    assert said.lines


def test_forget_this_with_nothing_to_forget(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("forget this", None, state)
    commands.handle("yes", None, state)
    assert "don't have anything" in said.lines[-1]


def test_forget_todays_memories_clears_episodic_entries(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    state.episodic_memory.record("game_win", "played a game and won")
    commands.handle("forget today's memories", None, state)
    assert state.episodic_memory.entries_since(86400)
    assert "cannot be undone" in said.lines[-1]
    commands.handle("yes", None, state)
    assert state.episodic_memory.entries_since(86400) == []
    assert said.lines


def test_clear_relationship_history_clears_milestones(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    state.relationship_memory.mark("first_game")
    commands.handle("clear relationship history", None, state)
    assert state.relationship_memory.all_reached()
    commands.handle("yes", None, state)
    assert state.relationship_memory.all_reached() == {}
    assert said.lines


def test_clear_habit_history_clears_habits(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    from datetime import datetime, timedelta

    for i in range(5):
        ts = (datetime.now() - timedelta(days=i)).replace(hour=10, minute=0, second=0, microsecond=0).timestamp()
        state.memory._append("app_focused", "chrome", ts)
    state.memory.analyze()
    assert state.memory.habits()
    commands.handle("clear habit history", None, state)
    assert state.memory.habits()
    commands.handle("yes", None, state)
    assert state.memory.habits() == []
    assert said.lines


def test_clear_all_nikki_memory_clears_every_store(tmp_path, monkeypatch):
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    state.semantic_memory.remember("likes", "pizza")
    state.episodic_memory.record("game_win", "played a game and won")
    state.relationship_memory.mark("first_game")
    commands.handle("clear all Nikki memory", None, state)
    assert state.semantic_memory.facts() and state.episodic_memory.entries_since(86400)
    assert state.relationship_memory.all_reached()
    commands.handle("yes", None, state)
    assert state.semantic_memory.facts() == []
    assert state.episodic_memory.entries_since(86400) == []
    assert state.relationship_memory.all_reached() == {}
    assert said.lines


def test_clear_all_nikki_memory_also_erases_the_transcript(tmp_path, monkeypatch):
    from nikki.ai import history

    _patch_common(monkeypatch)
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history.txt")
    monkeypatch.setattr(history, "WORD_FREQ_FILE", tmp_path / "word_frequency.json")
    (tmp_path / "history.txt").write_text("something private", encoding="utf-8")
    (tmp_path / "word_frequency.json").write_text('{"private": 1}', encoding="utf-8")

    state = _state(tmp_path)
    commands.handle("clear all Nikki memory", None, state)
    assert (tmp_path / "history.txt").exists()
    assert (tmp_path / "word_frequency.json").exists()
    commands.handle("yes", None, state)

    assert not (tmp_path / "history.txt").exists()
    assert not (tmp_path / "word_frequency.json").exists()


def test_remember_without_recognized_verb_still_stores_a_note(tmp_path, monkeypatch):
    _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("remember that I was born in Texas", None, state)
    assert state.semantic_memory.facts_for("note") == ["was born in Texas"]


def test_passive_memory_off_by_default_does_not_store_facts(tmp_path, monkeypatch):
    monkeypatch.delenv("NIKKI_PASSIVE_MEMORY", raising=False)
    _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("by the way, my name is Alex", None, state)
    assert state.semantic_memory.facts() == []


def test_passive_memory_enabled_stores_an_inferred_fact_from_plain_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_PASSIVE_MEMORY", "true")
    _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("by the way, my name is Alex", None, state)
    facts = state.semantic_memory.facts()
    assert len(facts) == 1
    assert facts[0]["predicate"] == "name"
    assert facts[0]["value"] == "Alex"
    assert facts[0]["source"] == "inferred"


def test_passive_memory_never_speaks_and_never_blocks_normal_dispatch(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_PASSIVE_MEMORY", "true")
    said = _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("what do you remember about me? by the way I work at Acme", None, state)
    assert said.lines
    assert state.semantic_memory.facts_for("works_at") == ["Acme"]
