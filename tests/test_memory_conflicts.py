from __future__ import annotations

import sqlite3
import threading
import time
from types import SimpleNamespace

import pytest

from nikki.ai import llm, memory_reconcile
from nikki.ai.semantic_memory import SemanticMemoryStore, fact_line
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core.db import MEMORY_MIGRATIONS, Database
from nikki.interaction import tts
from nikki.mind import recall


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "nikki.db")
    yield d
    d.close()


@pytest.fixture(params=["sqlite", "json"])
def store(request, tmp_path):
    if request.param == "sqlite":
        d = Database(tmp_path / "nikki.db")
        yield SemanticMemoryStore(path=tmp_path / "semantic.json", db=d)
        d.close()
    else:
        yield SemanticMemoryStore(path=tmp_path / "semantic.json")


def _history(store, predicate=None):
    return [(h["value"], h["replaced_by"], h["change_reason"]) for h in store.history(predicate=predicate)]


def _said(monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: lines.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: lines.append(text))
    return lines


def _state(memory):
    return SimpleNamespace(muted=False, bus=None, semantic_memory=memory, threads=ThreadStore())


def test_single_valued_contradiction_keeps_the_newer_told_value(store):
    store.remember("lives_in", "Hyderabad", now=100.0)
    resolution = store.learn("lives_in", "Bangalore", now=200.0)
    assert resolution.outcome == "updated"
    assert resolution.previous == ("Hyderabad",)
    assert store.facts_for("lives_in") == ["Bangalore"]
    assert _history(store) == [("Hyderabad", "Bangalore", "newer")]


def test_like_then_dislike_is_a_contradiction(store):
    store.remember("likes", "coffee")
    resolution = store.learn("dislikes", "coffee")
    assert resolution.outcome == "updated"
    assert store.facts_for("likes") == []
    assert store.facts_for("dislikes") == ["coffee"]
    assert _history(store) == [("coffee", "coffee", "contradicted")]


def test_explicit_correction_replaces_without_asking(store):
    store.remember("prefers", "PostgreSQL")
    resolution = store.correct("prefers", "MySQL")
    assert resolution.outcome == "updated"
    assert resolution.reason == "correction"
    assert store.facts_for("prefers") == ["MySQL"]
    assert _history(store) == [("PostgreSQL", "MySQL", "correction")]


def test_actually_in_a_remember_command_is_a_correction(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer PostgreSQL", None, state)
    commands.handle("remember that actually I prefer MySQL", None, state)
    assert store.facts_for("prefers") == ["MySQL"]
    assert said[-1] == "Got it, I've corrected PostgreSQL to MySQL."
    assert state.threads.active() is None


def test_thats_wrong_with_a_statement_corrects_that_fact_not_the_last_one(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    store.remember("prefers", "PostgreSQL")
    store.remember("likes", "jazz")
    commands.handle("that's wrong, I prefer MySQL", None, state)
    assert said[-1] == "Fixed. I had prefers PostgreSQL; now it's MySQL."
    assert store.facts_for("prefers") == ["MySQL"]
    assert store.facts_for("likes") == ["jazz"]


def test_correct_last_keeps_the_wrong_value_as_history(store):
    store.remember("lives_in", "Pune")
    assert store.correct_last("Hyderabad") == ("lives_in", "Pune")
    assert store.facts_for("lives_in") == ["Hyderabad"]
    assert _history(store) == [("Pune", "Hyderabad", "correction")]


def test_stated_change_replaces_a_preference(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer Firefox", None, state)
    commands.handle("remember that I prefer Chrome now", None, state)
    assert store.facts_for("prefers") == ["Chrome"]
    assert said[-1] == "Got it, Chrome from now on. I'll keep Firefox as history."
    assert _history(store) == [("Firefox", "Chrome", "replaced")]


def test_switched_from_names_the_old_value(store):
    from nikki.ai.semantic_memory import parse_remember_command

    store.remember("prefers", "Chrome")
    predicate, value = parse_remember_command("remember that I switched from Chrome to Firefox")
    resolution = store.learn(predicate, value, said="remember that I switched from Chrome to Firefox")
    assert resolution.outcome == "updated"
    assert store.facts_for("prefers") == ["Firefox"]


def test_instead_of_retires_only_the_named_value(store):
    store.remember("works_with", "VS Code")
    store.remember("works_with", "PyCharm")
    resolution = store.learn("works_with", "Neovim instead of VS Code", said="remember that I use Neovim instead of VS Code")
    assert resolution.previous == ("VS Code",)
    assert store.facts_for("works_with") == ["PyCharm", "Neovim"]


def test_inferred_fact_does_not_override_a_told_one(store):
    store.remember("lives_in", "Hyderabad")
    resolution = store.learn("lives_in", "Paris", source="inferred", confidence=0.7)
    assert resolution.outcome == "kept_existing"
    assert store.facts_for("lives_in") == ["Hyderabad"]
    assert _history(store) == [("Paris", "Hyderabad", "less_reliable")]


def test_inferred_change_keeps_the_told_value_until_the_user_confirms(store):
    store.remember("lives_in", "Hyderabad")
    resolution = store.learn("lives_in", "Bangalore now", source="inferred", confidence=0.7)
    assert resolution.outcome == "ambiguous"
    assert store.facts_for("lives_in") == ["Hyderabad", "Bangalore"]
    assert store.current("lives_in") == "Hyderabad"
    assert store.describe() == (
        "Here's what I remember: you live in Hyderabad. "
        "I've also picked up, but you haven't confirmed: you live in Bangalore (or is it still Hyderabad?)."
    )
    store.learn("lives_in", "Bangalore")
    assert store.facts_for("lives_in") == ["Bangalore"]
    assert _history(store) == [("Hyderabad", "Bangalore", "user_confirmed_change")]


def test_inferred_restatement_never_retires_a_told_value(store):
    store.remember("lives_in", "Hyderabad")
    store.learn("lives_in", "Bangalore now", source="inferred", confidence=0.7)
    store.learn("lives_in", "Bangalore now", source="inferred", confidence=0.7)
    assert store.facts_for("lives_in") == ["Hyderabad", "Bangalore"]
    assert store.history() == []


def test_told_fact_replaces_an_inferred_one_and_inferred_facts_are_proposed(store):
    store.remember("lives_in", "Paris", source="inferred", confidence=0.7)
    assert store.facts()[0]["status"] == "proposed"
    store.remember("lives_in", "Hyderabad")
    assert store.facts_for("lives_in") == ["Hyderabad"]
    assert store.facts()[0]["status"] == "confirmed"


def test_history_keeps_previous_value_reason_time_source_and_status(store):
    store.remember("prefers", "Firefox", now=100.0)
    store.learn("prefers", "Chrome now", said="remember that I prefer Chrome now", now=200.0)
    old = next(f for f in store.all_facts() if f["value"] == "Firefox")
    new = next(f for f in store.all_facts() if f["value"] == "Chrome")
    assert old["active"] is False and new["active"] is True
    assert old["superseded_by"] == new["id"]
    assert old["superseded_at"] == 200.0
    assert old["change_reason"] == "replaced"
    assert new["source"] == "voice"
    entry = store.history()[0]
    assert (entry["value"], entry["replaced_by"], entry["ended_at"]) == ("Firefox", "Chrome", 200.0)


def test_said_text_is_kept_as_evidence(db, tmp_path):
    store = SemanticMemoryStore(path=tmp_path / "s.json", db=db)
    store.learn("prefers", "Chrome", said="remember that I prefer Chrome")
    assert db.one("SELECT evidence FROM memories")["evidence"] == "remember that I prefer Chrome"


def test_pruning_keeps_history_whose_newer_value_exists(store):
    store.remember("prefers", "Firefox", importance=0.3, now=0.0)
    store.learn("prefers", "Chrome now", importance=0.9, now=1.0)
    assert store.prune_stale(max_unused_s=10.0, now=1_000_000.0) == 0
    assert _history(store) == [("Firefox", "Chrome", "replaced")]


def test_temporary_preference_does_not_replace_the_usual_one(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer Firefox", None, state)
    commands.handle("remember that I prefer Edge for now", None, state)
    assert said[-1].startswith("Got it, Edge until today ")
    assert store.facts_for("prefers") == ["Firefox", "Edge"]
    assert store.current("prefers", "browser") == "Edge"
    assert store.history() == []
    edge = next(f for f in store.facts() if f["value"] == "Edge")
    assert "temporary, until today" in fact_line(edge)


def test_expired_temporary_preference_drops_out_and_the_usual_one_returns(store):
    store.remember("prefers", "Firefox")
    store.learn("prefers", "Edge today", now=time.time() - 3 * 86400)
    assert store.facts_for("prefers") == ["Firefox"]
    assert store.current("prefers", "browser") == "Firefox"
    assert [h["value"] for h in store.history()] == ["Edge"]


def test_temporary_durations_set_an_expiry():
    now = 1_000_000.0
    assert memory_reconcile.analyze("prefers", "Edge for 2 hours", now=now).expires_at == now + 7200
    assert memory_reconcile.analyze("works_with", "Edge today", now=now).expires_at > now
    assert memory_reconcile.analyze("decision", "ship it today", now=now).expires_at is None
    assert memory_reconcile.analyze("lives_in", "Pune for now", now=now).expires_at is None


def test_project_specific_preferences_coexist(store):
    store.remember("prefers", "PostgreSQL")
    resolution = store.learn("prefers", "MySQL for AccessHub")
    assert resolution.outcome == "added"
    assert store.facts_for("prefers") == ["PostgreSQL", "MySQL for AccessHub"]
    assert store.current("prefers", "database") == "PostgreSQL"
    assert store.current("prefers", "database", scope="AccessHub") == "MySQL for AccessHub"
    assert store.current("prefers", "database", scope="Nikki") == "PostgreSQL"


def test_project_specific_change_stays_inside_its_project(store):
    store.remember("decision", "use PostgreSQL for AccessHub")
    store.remember("decision", "use SQLite for Nikki")
    store.learn("decision", "use MySQL for AccessHub instead", said="remember that we decided to use MySQL for AccessHub instead")
    assert store.facts_for("decision") == ["use SQLite for Nikki", "use MySQL for AccessHub"]


def test_context_for_one_project_leaves_out_other_projects(store):
    store.remember("prefers", "PostgreSQL")
    store.remember("prefers", "MySQL for AccessHub")
    store.remember("prefers", "SQLite for Nikki")
    state = SimpleNamespace(semantic_memory=store)
    lines = llm.build_context(state, query="which database for accesshub?")["semantic_facts"]
    assert "prefers (database): MySQL for AccessHub" in lines
    assert "prefers (database): PostgreSQL" in lines
    assert not any("SQLite" in line for line in lines)


def test_ambiguous_preference_keeps_both_and_asks(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer PostgreSQL", None, state)
    commands.handle("remember that I prefer MySQL", None, state)
    assert said[-1] == "Earlier you told me you prefer PostgreSQL. Is it MySQL now, or both?"
    assert store.facts_for("prefers") == ["PostgreSQL", "MySQL"]
    assert state.threads.active().kind == "memory_conflict"
    mysql = next(f for f in store.facts() if f["value"] == "MySQL")
    assert mysql["status"] == "disputed"
    by_id = {f["id"]: f for f in store.facts()}
    assert fact_line(mysql, by_id) == "prefers (database): MySQL (not settled, they also said PostgreSQL)"
    assert store.current("prefers", "database") == "PostgreSQL"


@pytest.mark.parametrize(
    "answer, kept, line",
    [
        ("just MySQL", ["MySQL"], "Got it, MySQL from now on. I'll keep PostgreSQL as history."),
        ("both", ["PostgreSQL", "MySQL"], "Okay, I'll keep both PostgreSQL and MySQL."),
        ("no, still PostgreSQL", ["PostgreSQL"], "Okay, I'll stick with PostgreSQL."),
    ],
)
def test_answer_to_the_conflict_question_settles_it(store, monkeypatch, answer, kept, line):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer PostgreSQL", None, state)
    commands.handle("remember that I prefer MySQL", None, state)
    commands.handle(answer, None, state)
    assert said[-1] == line
    assert store.facts_for("prefers") == kept
    assert all(f["status"] == "confirmed" for f in store.facts())


def test_restating_the_older_value_settles_an_open_dispute(store):
    store.remember("prefers", "PostgreSQL")
    store.remember("prefers", "MySQL")
    resolution = store.learn("prefers", "PostgreSQL")
    assert resolution.outcome == "reaffirmed"
    assert store.facts_for("prefers") == ["PostgreSQL"]
    assert _history(store) == [("MySQL", "PostgreSQL", "user_kept_older")]


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("both", "both"), ("keep both", "both"), ("MySQL", "new"), ("just mysql now", "new"),
        ("yes", "new"), ("postgres", "old"), ("no", "old"), ("MySQL, not PostgreSQL", "new"),
        ("PostgreSQL not MySQL", "old"), ("what time is it", None),
    ],
)
def test_parse_conflict_answer(answer, expected):
    assert memory_reconcile.parse_conflict_answer(answer, "postgresql", "mysql") == expected


def test_additional_information_is_not_a_conflict(store):
    assert store.learn("likes", "pizza").outcome == "added"
    assert store.learn("likes", "pasta").outcome == "added"
    assert store.learn("works_with", "Python").outcome == "added"
    assert store.learn("works_with", "Rust").outcome == "added"
    assert store.learn("note", "has a dog").outcome == "added"
    assert store.learn("note", "has a cat").outcome == "added"
    assert store.facts_for("likes") == ["pizza", "pasta"]
    assert store.facts_for("works_with") == ["Python", "Rust"]
    assert store.history() == []


@pytest.mark.parametrize(
    "first, second",
    [("PostgreSQL", "postgresql"), ("PostgreSQL", "  PostgreSQL. "), ("PostgreSQL", "Postgres"), ("MySQL", "MySQL now")],
)
def test_duplicates_are_not_stored_twice(store, first, second):
    store.remember("prefers", first)
    assert store.learn("prefers", second).outcome == "duplicate"
    assert len(store.all_facts()) == 1


def test_restating_an_inferred_fact_confirms_it(store):
    store.remember("lives_in", "Pune", source="inferred", confidence=0.7)
    assert store.learn("lives_in", "Pune").outcome == "duplicate"
    assert store.facts()[0]["status"] == "confirmed"


def test_changing_back_adds_a_new_version_instead_of_a_duplicate(store):
    store.remember("prefers", "PostgreSQL", now=1.0)
    store.learn("prefers", "MySQL now", now=2.0)
    store.learn("prefers", "PostgreSQL again", now=3.0)
    assert store.facts_for("prefers") == ["PostgreSQL"]
    assert [h["value"] for h in store.history()] == ["PostgreSQL", "MySQL"]
    assert len([f for f in store.all_facts() if f["active"]]) == 1


def test_retraction_retires_the_old_value(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    store.remember("works_with", "VS Code")
    commands.handle("remember that I no longer use VS Code", None, state)
    assert said[-1] == "Got it, you no longer use VS Code. I'll keep the old one as history."
    assert store.facts_for("works_with") == []
    assert store.facts_for("no_longer") == ["use VS Code"]
    store.learn("works_with", "VS Code again")
    assert store.facts_for("works_with") == ["VS Code"]
    assert store.facts_for("no_longer") == []


def test_retrieval_after_resolution_shows_only_the_current_value(store):
    store.remember("prefers", "Firefox")
    store.learn("prefers", "Chrome now")
    state = SimpleNamespace(semantic_memory=store)
    lines = llm.build_context(state, query="which browser should I open")["semantic_facts"]
    assert "prefers (browser): Chrome" in lines
    assert not any("Firefox" in line for line in lines)
    assert "Firefox" not in store.describe()
    found = [r.text for r in recall.recall(state, "chrome browser", stores=("fact",))]
    assert found[0] == "prefers: Chrome"
    assert all("earlier" in text for text in found[1:])


def test_historical_questions_get_the_old_value(store):
    store.remember("prefers", "Firefox")
    store.learn("prefers", "Chrome now")
    state = SimpleNamespace(semantic_memory=store)
    lines = llm.build_context(state, query="which browser did I use before?")["semantic_facts"]
    assert "prefers (browser): Chrome" in lines
    assert any(line.startswith("prefers (browser): Firefox (earlier, changed to Chrome") for line in lines)
    found = recall.recall(state, "firefox")
    assert found and found[0].text.startswith("prefers: Firefox (earlier, changed to Chrome")


def test_stale_value_never_comes_back_as_current(store):
    store.remember("name", "Alex")
    store.learn("name", "Sam")
    store.remember("lives_in", "Pune")
    store.correct_last("Hyderabad")
    state = SimpleNamespace(semantic_memory=store)
    context = llm.build_context(state)
    assert context["user_name"] == "Sam"
    assert "lives in: Hyderabad" in context["semantic_facts"]
    assert not any("Pune" in line or "Alex" in line for line in context["semantic_facts"])
    assert commands._user_name(state) == "Sam"
    pune = [r.text for r in recall.recall(state, "pune", stores=("fact",))]
    assert pune == ["lives in: Pune (wrong, corrected to Hyderabad today)"]
    db = getattr(store, "_db", None)
    if db is not None:
        assert [r.text for r in recall.search_vectors(db, "pune hyderabad", kind="fact")] == ["lives in: Hyderabad"]


def test_legacy_rows_with_a_change_word_are_reconciled(db, tmp_path):
    db.execute(
        "INSERT INTO memories (id, kind, subject, predicate, value, value_norm, content, created_at, updated_at) "
        "VALUES ('old1', 'fact', 'user', 'prefers', 'PostgreSQL', 'postgresql', 'user prefers PostgreSQL', 1, 1), "
        "('old2', 'fact', 'user', 'prefers', 'MySQL now', 'mysql now', 'user prefers MySQL now', 2, 2)"
    )
    store = SemanticMemoryStore(path=tmp_path / "s.json", db=db)
    assert store.facts_for("prefers") == ["PostgreSQL", "MySQL now"]
    assert {r["slot"] for r in db.query("SELECT slot FROM memories")} == {"prefers:database@"}
    store.learn("prefers", "SQLite now")
    assert store.facts_for("prefers") == ["SQLite"]


def test_forget_this_after_a_change_brings_the_old_value_back(store):
    store.remember("prefers", "Firefox")
    store.learn("prefers", "Chrome now")
    assert store.forget_last() == "prefers Chrome"
    assert store.facts_for("prefers") == ["Firefox"]
    assert store.history() == []


def test_forget_this_after_a_correction_forgets_the_wrong_value_too(store):
    store.remember("lives_in", "Pune")
    store.correct_last("Hyderabad")
    assert store.forget_last() == "lives_in Hyderabad"
    assert store.all_facts() == []


def test_forget_about_a_middle_version_keeps_the_chain_linked(store):
    store.remember("lives_in", "Pune", now=1.0)
    store.learn("lives_in", "Mumbai", now=2.0)
    store.learn("lives_in", "Hyderabad", now=3.0)
    assert store.forget_matching("Mumbai") == 1
    assert store.facts_for("lives_in") == ["Hyderabad"]
    assert _history(store) == [("Pune", "Hyderabad", "newer")]


def test_forgetting_the_older_value_clears_a_dispute(store):
    store.remember("prefers", "PostgreSQL")
    store.remember("prefers", "MySQL")
    store.forget("prefers", "PostgreSQL")
    assert [(f["value"], f["status"]) for f in store.facts()] == [("MySQL", "confirmed")]


def _check_invariants(rows):
    ids = {r["id"] for r in rows}
    live = [r for r in rows if not r["superseded_by"]]
    assert all(r["superseded_by"] in ids for r in rows if r["superseded_by"])
    assert len([r for r in live if r["predicate"] == "lives_in"]) == 1
    values = [(r["predicate"], r["value"].lower()) for r in live]
    assert len(values) == len(set(values))


def test_concurrent_updates_on_one_store_stay_consistent(db, tmp_path):
    store = SemanticMemoryStore(path=tmp_path / "s.json", db=db)
    errors: list[BaseException] = []

    def worker(n):
        try:
            for i in range(15):
                store.learn("lives_in", f"City {(n + i) % 4}")
                store.learn("likes", f"song {i % 5}")
                store.learn("prefers", "Chrome now" if i % 2 else "Firefox now")
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    rows = db.query("SELECT * FROM memories")
    _check_invariants(rows)
    assert len([r for r in rows if not r["superseded_by"] and r["predicate"] == "prefers"]) == 1
    assert len([r for r in rows if not r["superseded_by"] and r["predicate"] == "likes"]) == 5


def test_concurrent_updates_from_two_connections_stay_consistent(tmp_path):
    path = tmp_path / "shared.db"
    first, second = Database(path), Database(path)
    try:
        stores = [SemanticMemoryStore(path=tmp_path / "a.json", db=first), SemanticMemoryStore(path=tmp_path / "b.json", db=second)]
        errors: list[BaseException] = []

        def worker(store, n):
            try:
                for i in range(20):
                    store.learn("lives_in", f"Town {(n * 7 + i) % 5}")
                    store.learn("works_with", "Rust" if i % 3 else "Go")
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(stores[n % 2], n)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        _check_invariants(first.query("SELECT * FROM memories"))
    finally:
        first.close()
        second.close()


def test_concurrent_updates_on_the_json_fallback_stay_consistent(tmp_path):
    store = SemanticMemoryStore(path=tmp_path / "s.json")

    def worker(n):
        for i in range(15):
            store.learn("lives_in", f"City {(n + i) % 3}")
            store.learn("likes", f"tea {i % 3}")

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    reopened = SemanticMemoryStore(path=tmp_path / "s.json")
    _check_invariants(reopened.all_facts())
    assert len(reopened.facts_for("likes")) == 3


def test_json_history_survives_the_move_to_sqlite(tmp_path):
    legacy = tmp_path / "semantic.json"
    fallback = SemanticMemoryStore(path=legacy)
    fallback.remember("prefers", "PostgreSQL", now=1.0)
    fallback.learn("prefers", "MySQL now", now=2.0)
    fallback.learn("prefers", "PostgreSQL again", now=3.0)
    d = Database(tmp_path / "nikki.db")
    try:
        moved = SemanticMemoryStore(path=legacy, db=d)
        assert moved.facts_for("prefers") == ["PostgreSQL"]
        assert [(h["value"], h["replaced_by"]) for h in moved.history()] == [("PostgreSQL", "MySQL"), ("MySQL", "PostgreSQL")]
        assert len(d.query("SELECT * FROM memories")) == 3
    finally:
        d.close()


def test_remember_reply_reports_the_more_specific_update(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that my name is Alex", None, state)
    commands.handle("remember that my name is Sam", None, state)
    assert said[-1] == "Got it, Sam from now on. I'll keep Alex as history."
    assert store.facts_for("name") == ["Sam"]
    assert store.facts_for("note") == ["my name is Sam"]
    assert "Alex" not in store.describe()


def test_correcting_a_name_also_retires_the_old_name_note(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that my name is Alex", None, state)
    commands.handle("that's wrong, my name is Sam", None, state)
    assert said[-1] == "Fixed. I had name Alex; now it's Sam."
    assert store.facts_for("name") == ["Sam"]
    assert store.facts_for("note") == []
    assert "Alex" not in " ".join(llm.build_context(SimpleNamespace(semantic_memory=store))["semantic_facts"])


def test_passive_extraction_leaves_corrections_to_the_correction_command():
    from nikki.ai.semantic_memory import extract_passive_facts

    assert extract_passive_facts("that's wrong, my name is Sam") == []
    assert extract_passive_facts("correction: I live in Pune") == []
    assert extract_passive_facts("my name is Sam") == [("name", "Sam")]


def test_favorite_and_identity_notes_are_single_valued(store):
    store.remember("note", "my favorite color is blue")
    assert store.learn("note", "my favorite color is green").outcome == "updated"
    store.remember("note", "live in Pune")
    store.remember("note", "has two cats")
    assert store.learn("note", "live in Hyderabad").outcome == "updated"
    assert store.facts_for("note") == ["my favorite color is green", "has two cats", "live in Hyderabad"]


def test_memory_schema_upgrades_in_place_and_keeps_rows(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE schema_versions (component TEXT PRIMARY KEY, version INTEGER NOT NULL, updated_at REAL NOT NULL);"
        + MEMORY_MIGRATIONS[0]
        + "INSERT INTO schema_versions VALUES ('memory', 1, 0);"
        "INSERT INTO memories (id, kind, subject, predicate, value, value_norm, content, created_at, updated_at) "
        "VALUES ('a', 'fact', 'user', 'lives_in', 'Pune', 'pune', 'user lives_in Pune', 1, 1);"
    )
    conn.commit()
    conn.close()
    upgraded = Database(path)
    try:
        assert upgraded.version("memory") == len(MEMORY_MIGRATIONS)
        columns = {r["name"] for r in upgraded.query("PRAGMA table_info(memories)")}
        assert {"slot", "scope", "superseded_by", "superseded_at", "change_reason", "conflicts_with"} <= columns
        store = SemanticMemoryStore(path=tmp_path / "s.json", db=upgraded)
        assert store.facts_for("lives_in") == ["Pune"]
        store.learn("lives_in", "Hyderabad")
        assert _history(store) == [("Pune", "Hyderabad", "newer")]
    finally:
        upgraded.close()


def test_preferred_browser_contradiction_and_use_vs_prefer_ambiguity(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that my preferred browser is Chrome", None, state)
    commands.handle("remember that my preferred browser is Firefox", None, state)
    assert "Earlier you told me you prefer Chrome. Is it Firefox now, or both?" == said[-1]
    assert state.threads.active().kind == "memory_conflict"
    assert store.facts_for("prefers") == ["Chrome", "Firefox"]

    store2 = SemanticMemoryStore(path=store._path.with_name("s2.json"), db=getattr(store, "_db", None))
    store2.forget_all()
    state2 = _state(store2)
    commands.handle("remember that I use Chrome", None, state2)
    commands.handle("remember that I prefer Firefox", None, state2)
    assert state2.threads.active().kind == "memory_conflict"
    assert "Chrome" in said[-1] and "Firefox" in said[-1]


def test_default_preference_change_strips_default_cue(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I use Chrome by default", None, state)
    commands.handle("remember that from now on, use Firefox", None, state)
    assert store.facts_for("works_with") == ["Firefox"]
    assert said[-1] == "Got it, Firefox from now on. I'll keep Chrome as history."


def test_temporary_task_instruction_does_not_overwrite_default(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I prefer Chrome by default", None, state)
    commands.handle("remember that for this particular task, use Firefox", None, state)
    assert "After that I'll go back to what you usually use." in said[-1]
    assert store.current("prefers", "browser") == "Firefox"
    assert store.current("prefers", "browser", include_temporary=False) == "Chrome"
    assert store.history() == []


def test_additive_also_information_stores_both_without_conflict(store, monkeypatch):
    _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I use Windows", None, state)
    commands.handle("remember that I also use Ubuntu for server deployments", None, state)
    assert store.facts_for("works_with") == ["Windows", "Ubuntu for server deployments"]
    assert store.history() == []
    assert state.threads.active() is None


def test_explicit_correction_phrases_for_project_db_and_platform(store, monkeypatch):
    _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that my project uses MongoDB", None, state)
    commands.handle("remember that I like pizza", None, state)
    commands.handle("Correction: We are using PostgreSQL, not MongoDB", None, state)
    assert "PostgreSQL" in store.facts_for("works_with")
    assert all("MongoDB" not in v for v in store.facts_for("note"))
    assert "pizza" in store.facts_for("likes")

    commands.handle("remember that the Nikki application runs on Linux", None, state)
    commands.handle("remember that I like chess", None, state)
    commands.handle("Correction: Nikki desktop runs on Windows", None, state)
    active_notes = store.facts_for("note")
    assert "Nikki desktop runs on Windows" in active_notes
    assert "the Nikki application runs on Linux" not in active_notes
    assert "chess" in store.facts_for("likes")


def test_version_upgrade_and_historical_question_retrieval(store, monkeypatch):
    _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that the project uses version 1", None, state)
    commands.handle("remember that we upgraded the project to version 2", None, state)
    hist = store.history()
    assert len(hist) == 1
    assert "version 1" in hist[0]["value"].lower()
    assert hist[0]["replaced_by"] == "version 2"
    ctx_lines = llm.build_context(state, query="What version did we use before?")["semantic_facts"]
    assert any("version 1" in line.lower() and "earlier" in line.lower() for line in ctx_lines)
    recalled = recall.recall(state, "What version did we use before?", stores=("fact",))
    assert recalled and "version 1" in recalled[0].text.lower()


def test_historical_database_question_returns_previous_database(store):
    store.remember("works_with", "MongoDB for my project", now=10.0)
    store.correct("works_with", "PostgreSQL for my project", said="Correction: We are using PostgreSQL, not MongoDB")
    state = SimpleNamespace(semantic_memory=store)
    ctx_lines = llm.build_context(state, query="What database did we use before PostgreSQL?")["semantic_facts"]
    assert any("MongoDB" in line and "wrong, corrected to PostgreSQL" in line for line in ctx_lines)
    recalled = recall.recall(state, "What database did we use before PostgreSQL?", stores=("fact",))
    assert recalled and "MongoDB" in recalled[0].text


def test_project_scoped_notes_coexist_independently(store):
    store.remember("note", "Nikki uses PostgreSQL")
    store.remember("note", "AccessHub uses MongoDB")
    assert store.facts_for("note") == ["Nikki uses PostgreSQL", "AccessHub uses MongoDB"]
    state = SimpleNamespace(semantic_memory=store)
    lines = llm.build_context(state, query="which database does AccessHub use?")["semantic_facts"]
    assert any("MongoDB" in line for line in lines)
    assert not any("Nikki uses PostgreSQL" in line for line in lines)


def test_history_preserves_statuses_conflict_id_and_classification(store):
    store.remember("prefers", "Chrome", now=10.0)
    res = store.learn("prefers", "Firefox", now=20.0)
    assert res.outcome == "ambiguous"
    assert res.conflict_id is not None
    store.resolve_conflict(res.fact_id, "new")
    hist = store.history()
    assert len(hist) == 1
    entry = hist[0]
    assert entry["value"] == "Chrome"
    assert entry["replaced_by"] == "Firefox"
    assert entry["status"] == "confirmed"
    assert entry["new_status"] == "confirmed"
    assert entry["conflict_id"] == res.fact_id
    assert entry["category"] == "deprecated" or entry["category"] == "historical"
    active = store.facts()[0]
    assert active["category"] == "long_term_preference"
    assert "updated_at" in active and "evidence" in active


def test_confidence_tie_breaking_for_proposed_memories(store):
    store.learn("lives_in", "Hyderabad", source="inferred", confidence=0.9)
    res = store.learn("lives_in", "Paris", source="inferred", confidence=0.4)
    assert res.outcome == "kept_existing"
    assert store.facts_for("lives_in") == ["Hyderabad"]


def test_recall_marks_disputed_and_proposed_and_deduplicates(store):
    store.remember("prefers", "Chrome")
    store.learn("prefers", "Firefox")
    store.learn("likes", "espresso", source="inferred", confidence=0.7)
    state = SimpleNamespace(semantic_memory=store)
    found_fx = [r.text for r in recall.recall(state, "firefox", stores=("fact",))]
    assert found_fx == ["prefers: Firefox (not settled, also Chrome)"]
    found_esp = [r.text for r in recall.recall(state, "espresso", stores=("fact",))]
    assert found_esp == ["likes: espresso (inferred, not confirmed)"]
    assert commands._user_name(SimpleNamespace(semantic_memory=store))


def test_failed_sqlite_update_rolls_back_without_losing_data(db, tmp_path, monkeypatch):
    import nikki.ai.semantic_memory as sm

    store = SemanticMemoryStore(path=tmp_path / "s.json", db=db)
    store.remember("lives_in", "Hyderabad")

    def boom(*_a, **_k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(sm, "_apply_db", boom)
    with pytest.raises(RuntimeError, match="disk full"):
        store.learn("lives_in", "Pune")
    assert store.facts_for("lives_in") == ["Hyderabad"]
    assert store.history() == []


def test_failed_json_update_preserves_in_memory_and_disk_state(tmp_path, monkeypatch):
    import nikki.ai.semantic_memory as sm

    path = tmp_path / "s.json"
    store = SemanticMemoryStore(path=path)
    store.remember("lives_in", "Hyderabad")

    def fail_save(*_a, **_k):
        raise OSError("read-only filesystem")

    monkeypatch.setattr(sm, "save_jsonl_atomic", fail_save)
    with pytest.raises(OSError, match="read-only filesystem"):
        store.learn("lives_in", "Pune")
    assert store.facts_for("lives_in") == ["Hyderabad"]
    reopened = SemanticMemoryStore(path=path)
    assert reopened.facts_for("lives_in") == ["Hyderabad"]


def test_honest_failure_and_permission_enforcement_on_remember(store, monkeypatch):
    from nikki.core import permissions
    from nikki.core.intents import REGISTRY

    said = _said(monkeypatch)
    state = _state(store)
    monkeypatch.setattr(permissions, "is_granted", lambda key: key != "personal_info")
    commands.handle("remember that I prefer Chrome", None, state)
    assert "don't have permission" in said[-1]
    assert store.facts() == []
    intent, _ = REGISTRY.match("remember that I prefer Chrome")
    res = intent.handler(state, "remember that I prefer Chrome")
    assert res.ok is False

    monkeypatch.setattr(permissions, "is_granted", lambda _key: True)
    commands.handle("remember that actually", None, state)
    assert "Remember what, exactly?" in said[-1]

    def fail_learn(*_a, **_k):
        raise OSError("db locked")

    monkeypatch.setattr(store, "learn", fail_learn)
    commands.handle("remember that I prefer Firefox", None, state)
    assert "couldn't save" in said[-1]
    res2 = intent.handler(state, "remember that I prefer Firefox")
    assert res2.ok is False


def test_unrelated_notes_about_the_same_kind_of_thing_coexist(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I had coffee with John", None, state)
    commands.handle("remember that the coffee machine at work is broken", None, state)
    assert said[-1] == "Got it, I'll remember that."
    assert store.facts_for("note") == ["had coffee with John", "the coffee machine at work is broken"]
    assert store.history() == []


def test_another_tool_on_the_same_project_asks_instead_of_replacing(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that AccessHub uses MySQL", None, state)
    commands.handle("remember that AccessHub uses Redis for caching", None, state)
    assert said[-1] == "Earlier you told me AccessHub uses MySQL. Is it Redis for caching now, or both?"
    assert store.facts_for("note") == ["AccessHub uses MySQL", "AccessHub uses Redis for caching"]
    assert store.history() == []
    commands.handle("both", None, state)
    assert store.facts_for("note") == ["AccessHub uses MySQL", "AccessHub uses Redis for caching"]


def test_migrating_a_project_replaces_its_old_tool(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that AccessHub uses MySQL", None, state)
    commands.handle("remember that we migrated AccessHub to PostgreSQL", None, state)
    assert said[-1] == "Got it, PostgreSQL from now on. I'll keep MySQL as history."
    assert store.facts_for("note") == ["we migrated AccessHub to PostgreSQL"]
    assert _history(store) == [("AccessHub uses MySQL", "we migrated AccessHub to PostgreSQL", "replaced")]


def test_conflict_question_repeats_what_the_user_actually_said(store, monkeypatch):
    said = _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I use Chrome", None, state)
    commands.handle("remember that I prefer Firefox", None, state)
    assert said[-1] == "Earlier you told me you work with Chrome. Is it Firefox now, or both?"


def test_instead_of_leaves_free_notes_that_mention_the_old_value(store, monkeypatch):
    _said(monkeypatch)
    state = _state(store)
    commands.handle("remember that I use VS Code", None, state)
    commands.handle("remember that VS Code crashed yesterday", None, state)
    commands.handle("remember that I use Neovim instead of VS Code", None, state)
    assert store.facts_for("note") == ["VS Code crashed yesterday"]
    assert _history(store) == [("VS Code", "Neovim", "replaced")]
