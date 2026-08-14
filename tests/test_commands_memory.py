"""Tests for the Character 2.0 Phase 6 memory voice commands added to
commands.py: "remember that I like X", "what do you remember about me",
"forget what you know about me", "what have we done recently". Routed
through the real SemanticMemoryStore/EpisodicMemoryStore but with tts/
history stubbed, same pattern as tests/test_commands_daily.py."""
from types import SimpleNamespace

from nikki import commands, tts
from nikki.episodic_memory import EpisodicMemoryStore
from nikki.semantic_memory import SemanticMemoryStore


class _Recorder:
    def __init__(self):
        self.lines: list[str] = []

    def __call__(self, text):
        self.lines.append(text)


def _state(tmp_path):
    return SimpleNamespace(
        muted=False,
        bus=None,
        semantic_memory=SemanticMemoryStore(path=tmp_path / "semantic.json"),
        episodic_memory=EpisodicMemoryStore(path=tmp_path / "episodic.json"),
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


def test_remember_without_recognized_verb_still_stores_a_note(tmp_path, monkeypatch):
    _patch_common(monkeypatch)
    state = _state(tmp_path)
    commands.handle("remember that I was born in Texas", None, state)
    assert state.semantic_memory.facts_for("note") == ["was born in Texas"]
