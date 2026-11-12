"""P4.4: decisions and lessons as first-class memory kinds."""
from nikki.ai import reflection
from nikki.ai.semantic_memory import SemanticMemoryStore, extract_passive_facts, parse_remember_command


def test_explicit_remember_gets_decision_and_lesson_kinds():
    assert parse_remember_command("remember that I decided to use sqlite because it works offline") == (
        "decision", "use sqlite because it works offline")
    assert parse_remember_command("remember that I chose postgres for the planner")[0] == "decision"
    assert parse_remember_command("remember that I learned that the build needs the dll reinstalled") == (
        "lesson", "the build needs the dll reinstalled")
    assert parse_remember_command("remember that I like pizza") == ("likes", "pizza")  # old verbs unaffected


def test_passive_patterns_keep_the_reason():
    assert extract_passive_facts("I decided to use sqlite because it works offline.") == [
        ("decision", "use sqlite because it works offline")]
    assert ("decision", "the local model, cheaper that way") in extract_passive_facts(
        "ok I'll go with the local model, cheaper that way")
    assert ("lesson", "restarting the server clears the stale lock") in extract_passive_facts(
        "I learned that restarting the server clears the stale lock.")


def test_passive_patterns_do_not_fire_on_plain_chat():
    assert extract_passive_facts("I decided nothing today") == []
    assert extract_passive_facts("we learn every day") == []


def test_reflection_accepts_long_decisions_and_lessons():
    reply = ('{"facts": [{"kind": "decision", "value": "' + "use sqlite because it works offline " * 3 + '"},'
             '{"kind": "lesson", "value": "reinstalling fixed the missing dll"},'
             '{"kind": "interest", "value": "' + "x" * 200 + '"}], "topic": ""}')
    facts, _ = reflection.parse_reflection(reply)
    kinds = {k: v for k, v in facts}
    assert len(kinds["decision"]) > 80 and len(kinds["decision"]) <= 160
    assert kinds["lesson"] == "reinstalling fixed the missing dll"
    assert len(kinds["interest"]) == 80
    assert "decision" in reflection._PROMPT and "lesson" in reflection._PROMPT


def test_decisions_are_recallable(tmp_path):
    from types import SimpleNamespace

    from nikki.mind import recall

    memory = SemanticMemoryStore(tmp_path / "f.json")
    memory.remember("decision", "use sqlite because it works offline")
    found = recall.recall(SimpleNamespace(semantic_memory=memory), "sqlite")
    assert [r.text for r in found] == ["decision: use sqlite because it works offline"]
