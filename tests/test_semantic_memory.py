"""Tests for nikki/ai/semantic_memory.py -- Phase 6 (Character 2.0 plan)
semantic memory (facts)."""
import pytest

from nikki.ai.semantic_memory import SemanticMemoryStore, extract_passive_facts, parse_remember_command, passive_memory_enabled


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


def test_forget_last_removes_the_most_recently_added_fact(store):
    store.remember("likes", "pizza")
    store.remember("works_with", "react")
    removed = store.forget_last()
    assert removed == "works_with react"
    assert store.facts_for("works_with") == []
    assert store.facts_for("likes") == ["pizza"]  # the earlier fact is untouched


def test_forget_last_empty_store_returns_none(store):
    assert store.forget_last() is None


def test_forget_last_is_scoped_to_subject(store):
    store.remember("likes", "pizza", subject="user")
    store.remember("likes", "napping", subject="nikki")
    removed = store.forget_last(subject="nikki")
    assert removed == "likes napping"
    assert store.facts_for("likes", subject="user") == ["pizza"]  # a different subject's fact is untouched


def test_persists_across_instances(tmp_path):
    path = tmp_path / "semantic.json"
    a = SemanticMemoryStore(path=path)
    a.remember("likes", "pizza")
    b = SemanticMemoryStore(path=path)
    assert b.facts_for("likes") == ["pizza"]


def test_remember_new_fact_appends_a_single_line_without_rewriting_the_file(tmp_path):
    # The DSA fix: a genuinely new fact appends one JSON line rather than
    # rewriting the whole file.
    path = tmp_path / "semantic.json"
    store = SemanticMemoryStore(path=path)
    store.remember("likes", "pizza")
    assert len(path.read_text(encoding="utf-8").strip().splitlines()) == 1
    store.remember("likes", "reading")
    assert len(path.read_text(encoding="utf-8").strip().splitlines()) == 2


def test_remember_duplicate_uses_the_index_not_a_linear_scan(tmp_path):
    # The O(1) dedup index: a duplicate remember() must still be detected
    # (and touched, not re-added) even after many other facts exist --
    # this doesn't measure complexity directly, but pins the *behavior*
    # the index must preserve exactly (dedup keyed by subject/predicate/
    # value, case-insensitive) so a future change can't silently break it
    # while "optimizing".
    store = SemanticMemoryStore(path=tmp_path / "semantic.json")
    for i in range(50):
        store.remember("note", f"fact number {i}")
    assert store.remember("note", "fact number 25") is False  # duplicate, case-sensitive match
    assert store.remember("NOTE".lower(), "Fact Number 25".upper()) is False  # case-insensitive on value
    assert len(store.facts()) == 50


def test_loads_a_legacy_json_array_file(tmp_path):
    # Backward compat: an existing install's semantic_memory.json from
    # before the JSONL switch is a single JSON array.
    import json

    path = tmp_path / "semantic.json"
    legacy = [{"subject": "user", "predicate": "likes", "value": "pizza", "created_at": 100.0}]
    path.write_text(json.dumps(legacy), encoding="utf-8")
    store = SemanticMemoryStore(path=path)
    assert store.facts_for("likes") == ["pizza"]
    # And the dedup index built from the legacy load must actually work.
    assert store.remember("likes", "pizza") is False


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


# -- passive_memory_enabled ------------------------------------------------


def test_passive_memory_disabled_by_default(monkeypatch):
    monkeypatch.delenv("NIKKI_PASSIVE_MEMORY", raising=False)
    assert passive_memory_enabled() is False


def test_passive_memory_enabled_when_flag_set(monkeypatch):
    monkeypatch.setenv("NIKKI_PASSIVE_MEMORY", "true")
    assert passive_memory_enabled() is True


# -- extract_passive_facts -------------------------------------------------


def test_extract_passive_facts_name():
    assert extract_passive_facts("hey, my name is Alex, nice to meet you") == [("name", "Alex")]


def test_extract_passive_facts_works_at():
    assert extract_passive_facts("I work at Google these days") == [("works_at", "Google these days")]


def test_extract_passive_facts_job():
    assert extract_passive_facts("I work as a teacher") == [("job", "teacher")]


def test_extract_passive_facts_lives_in():
    assert extract_passive_facts("I live in Austin and I love it here") == [("lives_in", "Austin")]


def test_extract_passive_facts_pet_name():
    assert extract_passive_facts("my dog's name is Max") == [("pet_name", "Max")]


def test_extract_passive_facts_clause_boundary_trims_run_on_sentences():
    facts = extract_passive_facts("I work at Acme but I'm looking for something new")
    assert facts == [("works_at", "Acme")]


def test_extract_passive_facts_no_match_returns_empty():
    assert extract_passive_facts("what's the weather like today") == []


def test_extract_passive_facts_mood_statement_is_not_captured():
    # "I'm tired" must never be stored as a fact -- no "I'm X" pattern exists
    # precisely because it's dominated by transient mood statements.
    assert extract_passive_facts("I'm so tired today") == []


def test_extract_passive_facts_skips_explicit_remember_phrasing():
    # The explicit "remember that..." command already handles this
    # utterance (parse_remember_command); passive extraction stays out of
    # its way rather than double-storing under a different predicate.
    assert extract_passive_facts("remember that I work at Acme") == []
