"""P4.1-P4.3: one recall over every store, "continue from yesterday", and the
inspector's forget-by-topic."""
from datetime import datetime, timedelta
from types import SimpleNamespace

from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import SessionJournal
from nikki.companion.notes import NotesStore
from nikki.mind import recall
from nikki.mind.beliefs import BeliefStore
from nikki.mind.digests import DigestStore

NOON = datetime(2026, 11, 12, 12, 0).timestamp()
DAY = NOON - 86400


def _state(tmp_path):
    return SimpleNamespace(
        semantic_memory=SemanticMemoryStore(tmp_path / "facts.json"),
        episodic_memory=EpisodicMemoryStore(tmp_path / "episodes.json"),
        journal=SessionJournal(directory=tmp_path / "journal", now=NOON),
        digests=DigestStore(tmp_path / "digests"),
        beliefs=BeliefStore(tmp_path / "beliefs.jsonl"),
        notes=NotesStore(tmp_path / "notes.json"),
    )


def _seed(state):
    state.semantic_memory.remember("works_on", "the nikki planner", now=NOON - 5 * 86400)
    state.semantic_memory.remember("likes", "pizza", now=NOON - 5 * 86400)
    state.episodic_memory.record("conversation", "talked about the nikki interview prep", now=NOON - 2 * 86400)
    state.journal.record("action", "planner open_app: code", {}, now=NOON - 3600)
    state.digests.save({
        "day": (datetime.fromtimestamp(DAY).date()).isoformat(), "project_minutes": {"nikki": 125.0},
        "app_minutes": {"vs code": 125.0}, "plan": "finish the situation model", "meetings": [], "accomplishments": ["P3"],
    })
    b = state.beliefs.infer("project:nikki", "working on nikki", 0.8)
    state.beliefs.confirm(b.id)
    state.notes.add_todo("write the recall tests")
    state.notes.add_note("buy milk")


def test_recall_searches_every_store_and_names_the_source(tmp_path):
    state = _state(tmp_path)
    _seed(state)
    found = recall.recall(state, "nikki", now=NOON, limit=20)
    assert {r.store for r in found} >= {"fact", "episode", "digest", "belief"}
    assert all("pizza" not in r.text and "milk" not in r.text for r in found)


def test_recall_ranks_recent_and_confirmed_above_old_and_weak(tmp_path):
    state = _state(tmp_path)
    state.semantic_memory.remember("works_on", "alpha rewrite", now=NOON - 200 * 86400, importance=0.3)
    state.semantic_memory.remember("works_on", "alpha launch", now=NOON - 1 * 86400, importance=0.9)
    found = recall.recall(state, "alpha", now=NOON)
    assert [r.text for r in found] == ["works on: alpha launch", "works on: alpha rewrite"]
    assert found[0].score > found[1].score


def test_recall_without_keywords_or_matches_is_empty(tmp_path):
    state = _state(tmp_path)
    _seed(state)
    assert recall.recall(state, "the and of", now=NOON) == []
    assert recall.recall(state, "zebra", now=NOON) == []
    assert recall.recall(state, "nikki", now=NOON, stores=("note",)) == []


def test_continue_from_yesterday_uses_digest_tasks_and_confirmed(tmp_path):
    state = _state(tmp_path)
    _seed(state)
    c = recall.continue_from(state, now=NOON)
    assert c.project == "nikki" and c.open_tasks == ("write the recall tests",)
    text = recall.describe_continuation(c, today=datetime.fromtimestamp(NOON).date())
    assert text.startswith("Yesterday you spent about 2 hours on nikki.")
    assert "You finished P3." in text and "Your plan was: finish the situation model." in text
    assert "You told me working on nikki." in text
    assert "A good next step is write the recall tests." in text


def test_continue_falls_back_to_journal_when_digests_are_empty(tmp_path):
    state = _state(tmp_path)
    when = DAY + 3600
    state.journal.record("context", "focused vs code", {"app": "vs code", "project": "nikki"}, now=when)
    state.journal.record("segment", "screen locked", {}, now=when + 1200)
    c = recall.continue_from(state, now=NOON)
    assert c.project == "nikki" and round(c.minutes) == 20


def test_continue_with_nothing_says_so(tmp_path):
    state = _state(tmp_path)
    text = recall.describe_continuation(recall.continue_from(state, now=NOON))
    assert "don't have anything" in text


def test_continue_looks_back_past_a_quiet_day(tmp_path):
    state = _state(tmp_path)
    two_days = datetime.fromtimestamp(NOON - 2 * 86400).date()
    state.digests.save({"day": two_days.isoformat(), "project_minutes": {"nikki": 30.0}, "app_minutes": {}})
    c = recall.continue_from(state, now=NOON)
    assert c.day == two_days
    assert recall.describe_continuation(c, today=datetime.fromtimestamp(NOON).date()).startswith("On ")


def test_describe_recollections_names_store_and_date(tmp_path):
    state = _state(tmp_path)
    _seed(state)
    text = recall.describe_recollections("nikki", recall.recall(state, "nikki", now=NOON, limit=20), limit=2)
    assert text.startswith("About nikki, I have ") and "more." in text
    assert recall.describe_recollections("zebra", []) == "I don't have anything about zebra."


def test_forget_matching_removes_from_facts_episodes_and_beliefs_only(tmp_path):
    state = _state(tmp_path)
    _seed(state)
    counts = recall.forget_matching(state, "nikki")
    assert counts == {"facts": 1, "memories": 1, "guesses": 1}
    assert state.semantic_memory.facts_for("likes") == ["pizza"]
    assert recall.recall(state, "nikki", now=NOON, stores=("fact", "episode", "belief")) == []
    assert recall.forget_matching(state, "  ") == {"facts": 0, "memories": 0, "guesses": 0}
    assert state.digests.load(datetime.fromtimestamp(DAY).date()) is not None  # digests are left to "forget today/everything"


def test_the_users_own_commands_are_not_recalled_as_memories(tmp_path):
    state = _state(tmp_path)
    state.journal.record("user_said", "track project nexus", {}, now=NOON - 600)
    state.journal.record("action", "planner open_app: nexus", {}, now=NOON - 500)
    found = recall.recall(state, "nexus", now=NOON)
    assert [r.text for r in found] == ["planner open_app: nexus"]
