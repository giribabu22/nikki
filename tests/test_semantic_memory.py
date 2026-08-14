"""Tests for nikki/semantic_memory.py -- Phase 6 (Character 2.0 plan)
semantic memory (facts)."""
import pytest

from nikki.semantic_memory import SemanticMemoryStore, parse_remember_command


@pytest.fixture
def store(tmp_path):
    return SemanticMemoryStore(path=tmp_path / "semantic.json")


# -- parse_remember_command ---------------------------------------------


def test_parse_remember_that_i_like():
    assert parse_remember_command("remember that I like pizza") == ("likes", "pizza")


def test_parse_remember_that_i_dislike():
    assert parse_remember_command("remember that I dislike mushrooms") == ("dislikes", "mushrooms")


def test_parse_remember_that_i_work_with():
    assert parse_remember_command("remember that I work with react") == ("works_with", "react")


def test_parse_remember_that_i_prefer():
    assert parse_remember_command("remember that I prefer tea over coffee") == ("prefers", "tea over coffee")


def test_parse_remember_unknown_verb_falls_back_to_note():
    assert parse_remember_command("remember that I was born in Texas") == ("note", "was born in Texas")


def test_parse_remember_without_trigger_phrase_returns_none():
    assert parse_remember_command("what's the weather like") is None


def test_parse_remember_empty_after_trigger_returns_none():
    assert parse_remember_command("remember that i") is None


def test_parse_remember_that_without_i():
    assert parse_remember_command("remember that my favorite color is blue") == ("note", "my favorite color is blue")


# -- SemanticMemoryStore --------------------------------------------------


def test_remember_new_fact_returns_true(store):
    assert store.remember("likes", "pizza") is True
    assert store.facts_for("likes") == ["pizza"]


def test_remember_duplicate_fact_returns_false_and_does_not_duplicate(store):
    store.remember("likes", "pizza")
    assert store.remember("likes", "pizza") is False
    assert store.facts_for("likes") == ["pizza"]


def test_remember_duplicate_is_case_insensitive(store):
    store.remember("likes", "Pizza")
    assert store.remember("likes", "pizza") is False


def test_remember_blank_value_is_rejected(store):
    assert store.remember("likes", "   ") is False
    assert store.facts() == []


def test_facts_scoped_by_subject(store):
    store.remember("likes", "pizza", subject="user")
    store.remember("likes", "quiet", subject="nikki")
    assert store.facts_for("likes", subject="user") == ["pizza"]
    assert store.facts_for("likes", subject="nikki") == ["quiet"]


def test_forget_specific_value(store):
    store.remember("likes", "pizza")
    store.remember("likes", "reading")
    removed = store.forget("likes", "pizza")
    assert removed == 1
    assert store.facts_for("likes") == ["reading"]


def test_forget_entire_predicate(store):
    store.remember("likes", "pizza")
    store.remember("likes", "reading")
    removed = store.forget("likes")
    assert removed == 2
    assert store.facts_for("likes") == []


def test_forget_all(store):
    store.remember("likes", "pizza")
    store.remember("works_with", "react")
    assert store.forget_all() == 2
    assert store.facts() == []


def test_persists_across_instances(tmp_path):
    path = tmp_path / "semantic.json"
    a = SemanticMemoryStore(path=path)
    a.remember("likes", "pizza")
    b = SemanticMemoryStore(path=path)
    assert b.facts_for("likes") == ["pizza"]


def test_prune_stale_removes_low_importance_unused_facts(store):
    store.remember("note", "told me something minor", importance=0.2, now=0.0)
    removed = store.prune_stale(max_unused_s=10.0, now=1_000_000.0)
    assert removed == 1
    assert store.facts() == []


def test_prune_stale_keeps_high_importance_facts(store):
    store.remember("likes", "pizza", importance=0.9, now=0.0)
    removed = store.prune_stale(max_unused_s=10.0, now=1_000_000.0)
    assert removed == 0
    assert store.facts_for("likes") == ["pizza"]


def test_describe_empty_store(store):
    assert "don't have anything" in store.describe()


def test_describe_lists_known_facts(store):
    store.remember("likes", "pizza")
    store.remember("works_with", "react")
    description = store.describe()
    assert "pizza" in description
    assert "react" in description
