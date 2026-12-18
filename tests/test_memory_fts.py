import sqlite3
from types import SimpleNamespace

import pytest

from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.core import memory_fts
from nikki.core.db import Database
from nikki.mind import recall

NOW = 1_800_000_000.0


@pytest.fixture(autouse=True)
def _plain_recall(monkeypatch):
    monkeypatch.delenv("NIKKI_EMBED_RECALL", raising=False)


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "m.db")
    yield d
    d.close()


@pytest.fixture
def stores(db, tmp_path):
    sem = SemanticMemoryStore(tmp_path / "sem.json", db=db)
    epi = EpisodicMemoryStore(tmp_path / "epi.json", db=db)
    return SimpleNamespace(semantic_memory=sem, episodic_memory=epi, db=db)


def _fts_ids(db, table="memories_fts"):
    memory_fts.sync(db)
    return {r[0] for r in db.conn.execute(f"SELECT rowid FROM {table}")}


def _hit_ids(db, query, **kw):
    return [h.id for h in memory_fts.search(db, query, **kw)]


def _vocab(db, table="memories_fts"):
    memory_fts.sync(db)
    db.conn.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS temp.v_{table} USING fts5vocab(main, {table}, 'row')")
    return {r[0] for r in db.conn.execute(f"SELECT term FROM temp.v_{table}")}


def _insert_raw(conn, mid, predicate, value, **extra):
    cols = {
        "id": mid, "kind": "fact", "subject": "user", "predicate": predicate, "value": value,
        "value_norm": value.lower(), "content": f"user {predicate} {value}", "created_at": NOW, "updated_at": NOW,
        "last_used_at": NOW, "slot": "", "scope": "", **extra,
    }
    conn.execute(
        f"INSERT INTO memories ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values())
    )


def test_index_tables_triggers_and_version_are_created(db):
    names = {r["name"] for r in db.query("SELECT name FROM sqlite_master")}
    assert {"memories_fts", "episodic_fts", "memory_fts_queue"} <= names
    assert {
        "memories_fts_q_ins", "memories_fts_q_del", "memories_fts_q_upd",
        "episodic_fts_q_ins", "episodic_fts_q_del", "episodic_fts_q_upd",
    } <= names
    assert db.version(memory_fts.COMPONENT) == memory_fts.VERSION
    assert memory_fts.ensure(db) is True
    assert memory_fts.healthy(db)


def test_the_index_keeps_no_copy_of_memory_text(stores):
    stores.semantic_memory.remember("note", "bank pin hint")
    names = {r["name"] for r in stores.db.query("SELECT name FROM sqlite_master")}
    assert "memories_fts_content" not in names and "episodic_fts_content" not in names
    assert [h.text for h in memory_fts.search(stores.db, "bank")] == ["note: bank pin hint"]


def test_older_sqlite_without_contentless_delete_still_works(stores):
    class OldSqlite:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, *args):
            if "contentless_delete" in sql:
                raise sqlite3.OperationalError("unrecognized option: contentless_delete")
            return self.conn.execute(sql, *args)

    db = stores.db
    with db.transaction() as conn:
        conn.execute("DROP TABLE memories_fts")
        memory_fts._create_fts(OldSqlite(conn), memory_fts.INDEXES[0])
    assert "contentless" not in db.one("SELECT sql FROM sqlite_master WHERE name = 'memories_fts'")["sql"]
    stores.semantic_memory.remember("likes", "badminton")
    assert [h.text for h in memory_fts.search(db, "badminton")] == ["likes: badminton"]
    stores.semantic_memory.forget("likes")
    assert memory_fts.search(db, "badminton") == []
    assert memory_fts.healthy(db)


def test_existing_memories_are_indexed_when_an_old_database_is_opened(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(
        "CREATE TABLE schema_versions (component TEXT PRIMARY KEY, version INTEGER NOT NULL, updated_at REAL NOT NULL);"
        "CREATE TABLE memories (id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'fact', subject TEXT NOT NULL DEFAULT 'user',"
        " predicate TEXT NOT NULL DEFAULT '', value TEXT NOT NULL DEFAULT '', value_norm TEXT NOT NULL DEFAULT '',"
        " content TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'confirmed', confidence REAL NOT NULL DEFAULT 1.0,"
        " importance REAL NOT NULL DEFAULT 0.6, source TEXT NOT NULL DEFAULT 'voice', evidence TEXT,"
        " created_at REAL NOT NULL, updated_at REAL NOT NULL, last_used_at REAL, expires_at REAL);"
        "CREATE TABLE episodic_memories (id TEXT PRIMARY KEY, kind TEXT NOT NULL, content TEXT NOT NULL,"
        " source TEXT NOT NULL DEFAULT 'bus_event', confidence REAL NOT NULL DEFAULT 1.0,"
        " importance REAL NOT NULL DEFAULT 0.4, created_at REAL NOT NULL, last_used_at REAL);"
        "INSERT INTO schema_versions VALUES ('memory', 1, 0);"
        "INSERT INTO memories (id, predicate, value, value_norm, content, created_at, updated_at)"
        " VALUES ('old1', 'works_on', 'the deployment pipeline', 'the deployment pipeline', 'x', 1, 1);"
        "INSERT INTO episodic_memories (id, kind, content, created_at) VALUES ('e1', 'meeting', 'standup with Rahul', 1);"
    )
    raw.commit()
    raw.close()
    d = Database(path)
    try:
        assert d.version("memory") == 2
        assert _hit_ids(d, "deploy") == ["old1"]
        assert _hit_ids(d, "rahul", tables=("episodic_memories",)) == ["e1"]
        row = d.one("SELECT predicate, value, slot FROM memories WHERE id = 'old1'")
        assert row["value"] == "the deployment pipeline"
    finally:
        d.close()


def test_reopening_does_not_rebuild_a_healthy_index(tmp_path, monkeypatch):
    d = Database(tmp_path / "m.db")
    d.close()
    calls = []
    monkeypatch.setattr(memory_fts, "rebuild", lambda db: calls.append(db))
    d = Database(tmp_path / "m.db")
    d.close()
    assert calls == []


def test_insert_update_and_delete_stay_in_step(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("likes", "masala dosa")
    assert [h.text for h in memory_fts.search(db, "dosa")] == ["likes: masala dosa"]
    sem.correct_last("idli")
    texts = {h.text for h in memory_fts.search(db, "idli dosa")}
    assert "likes: idli" in texts
    with db.transaction() as conn:
        conn.execute("UPDATE memories SET value = 'filter coffee', value_norm = 'filter coffee' WHERE value = 'idli'")
    assert _hit_ids(db, "idli") == []
    assert [h.text for h in memory_fts.search(db, "coffee")] == ["likes: filter coffee"]
    assert sem.forget("likes") >= 1
    assert memory_fts.search(db, "dosa coffee idli") == []
    assert _fts_ids(db) == {r[0] for r in db.conn.execute("SELECT rowid FROM memories")}


def test_episode_writes_and_every_forget_path_reach_the_index(stores):
    epi, db = stores.episodic_memory, stores.db
    epi.record("meeting", "design review with Priya", now=NOW)
    epi.record("meeting", "budget review", now=NOW, importance=0.1)
    epi.record("conversation", "talked about guitar lessons", now=NOW)
    assert len(memory_fts.search(db, "review", tables=("episodic_memories",))) == 2
    assert epi.forget_matching("priya") == 1
    assert [h.text for h in memory_fts.search(db, "review", tables=("episodic_memories",))] == ["budget review"]
    assert epi.prune_old(max_age_s=10, now=NOW + 100) == 2
    assert memory_fts.search(db, "review guitar", tables=("episodic_memories",)) == []
    epi.record("conversation", "chess openings", now=NOW)
    epi.forget_all()
    assert _fts_ids(db, "episodic_fts") == set()


def test_forgotten_words_leave_the_index_itself(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("note", "secret project zanzibar")
    assert "zanzibar" in _vocab(db)
    sem.forget_matching("zanzibar")
    assert "zanzibar" not in _vocab(db)


def test_prefix_partial_and_multi_term_queries(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("works_on", "the deployment pipeline")
    sem.remember("likes", "pipelines of jazz")
    sem.remember("uses", "Postgres for the planner")
    assert [h.text for h in memory_fts.search(db, "deploy")] == ["works on: the deployment pipeline"]
    found = [h.text for h in memory_fts.search(db, "deployment pipelines")]
    assert found[0] == "works on: the deployment pipeline"
    assert "likes: pipelines of jazz" in found
    assert [h.text for h in memory_fts.search(db, "POSTGRES")] == ["uses: Postgres for the planner"]


def test_quoted_phrases_must_match_in_order(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("note", "release the build on friday")
    sem.remember("note", "friday build release notes")
    assert [h.text for h in memory_fts.search(db, '"release the build"')] == ["note: release the build on friday"]
    assert len(memory_fts.search(db, "release build")) == 2


def test_ranking_prefers_rows_matching_more_of_the_query(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("note", "docker image size")
    sem.remember("note", "docker compose for the redis cache")
    sem.remember("note", "redis eviction")
    hits = memory_fts.search(db, "docker redis")
    assert hits[0].text == "note: docker compose for the redis cache"
    assert hits[0].coverage == 1.0
    assert all(h.coverage == 0.5 for h in hits[1:])
    assert hits[0].relevance > hits[1].relevance


def test_no_duplicate_hits_or_recollections(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("likes", "chess")
    sem.remember("likes", "chess")
    with db.transaction() as conn:
        conn.execute(f"INSERT INTO {memory_fts.QUEUE}(tbl, rid) SELECT 'm', rowid FROM memories")
        conn.execute(f"INSERT INTO {memory_fts.QUEUE}(tbl, rid) SELECT 'm', rowid FROM memories")
    ids = _hit_ids(db, "chess chess chess")
    assert len(ids) == len(set(ids)) == 1
    found = recall.recall(stores, "chess", now=NOW)
    assert [r.text for r in found] == ["likes: chess"]


@pytest.mark.parametrize(
    "query",
    ["", "   ", None, '"', '""', "*", "AND OR NOT", "NEAR(", 'value:"x"', '")(*^', "-", "the and of",
     "' OR 1=1 --", "x" * 5000, "a b c", "\x00\x01", "🙂🙂", 42],
)
def test_empty_and_malformed_queries_are_safe(stores, query):
    stores.semantic_memory.remember("likes", "pizza")
    hits = memory_fts.search(stores.db, query)
    assert hits == []
    assert recall.recall(stores, query if isinstance(query, str) else "", now=NOW) == []


def test_operator_words_are_searched_as_plain_words(stores):
    stores.semantic_memory.remember("note", "near the office")
    assert [h.text for h in memory_fts.search(stores.db, "NEAR office")] == ["note: near the office"]
    assert memory_fts.build_query("NOT pizza AND chess").expression == '"not"* OR "pizza"* OR "and"* OR "chess"*'


def test_query_size_is_bounded():
    q = memory_fts.build_query(" ".join(f"word{i:03d}" for i in range(200)) + ' "a b" "c d" "e f" "g h" "i j"')
    assert len(q.terms) <= memory_fts.MAX_TERMS
    assert len(q.phrases) <= memory_fts.MAX_PHRASES


def test_missing_index_table_is_recreated_on_next_open(tmp_path):
    d = Database(tmp_path / "m.db")
    SemanticMemoryStore(tmp_path / "s.json", db=d).remember("likes", "biryani")
    d.conn.execute("DROP TABLE memories_fts")
    d.close()
    d = Database(tmp_path / "m.db")
    try:
        assert [h.text for h in memory_fts.search(d, "biryani")] == ["likes: biryani"]
    finally:
        d.close()


def test_missing_index_mid_session_recovers_and_writes_never_fail(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("likes", "biryani")
    db.conn.execute("DROP TABLE memories_fts")
    sem.remember("likes", "haleem")
    assert {h.text for h in memory_fts.search(db, "biryani haleem")} == {"likes: biryani", "likes: haleem"}


def test_lost_queue_and_triggers_are_restored_by_a_search(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("likes", "biryani")
    for name, _ in memory_fts._triggers(memory_fts.INDEXES[0]):
        db.conn.execute(f"DROP TRIGGER {name}")
    db.conn.execute(f"DROP TABLE {memory_fts.QUEUE}")
    assert [h.text for h in memory_fts.search(db, "biryani")] == ["likes: biryani"]
    sem.remember("likes", "haleem")
    assert [h.text for h in memory_fts.search(db, "haleem")] == ["likes: haleem"]


def test_a_transient_setup_error_keeps_the_index_for_the_next_open(tmp_path, monkeypatch):
    d = Database(tmp_path / "m.db")
    SemanticMemoryStore(tmp_path / "s.json", db=d).remember("likes", "chess")
    d.close()

    def locked(db):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(memory_fts, "_setup", locked)
    d = Database(tmp_path / "m.db")
    try:
        assert memory_fts.search(d, "chess") is None
        names = {r["name"] for r in d.query("SELECT name FROM sqlite_master")}
        assert {"memories_fts", memory_fts.QUEUE, "memories_fts_q_ins"} <= names
        SemanticMemoryStore(tmp_path / "s.json", db=d).remember("likes", "carrom")
    finally:
        d.close()
    monkeypatch.undo()
    d = Database(tmp_path / "m.db")
    try:
        assert {h.text for h in memory_fts.search(d, "chess carrom")} == {"likes: chess", "likes: carrom"}
    finally:
        d.close()


def test_out_of_step_index_is_rebuilt_on_open(tmp_path):
    d = Database(tmp_path / "m.db")
    SemanticMemoryStore(tmp_path / "s.json", db=d).remember("likes", "tennis")
    memory_fts.sync(d)
    d.conn.execute("DELETE FROM memories_fts")
    d.close()
    d = Database(tmp_path / "m.db")
    try:
        assert memory_fts.healthy(d)
        assert [h.text for h in memory_fts.search(d, "tennis")] == ["likes: tennis"]
    finally:
        d.close()


def test_corrupted_index_is_rebuilt(tmp_path):
    d = Database(tmp_path / "m.db")
    sem = SemanticMemoryStore(tmp_path / "s.json", db=d)
    for i in range(30):
        sem.remember("note", f"cricket match {i}")
    memory_fts.sync(d)
    d.conn.execute("UPDATE memories_fts_data SET block = zeroblob(length(block)) WHERE id > 10")
    assert not memory_fts.healthy(d)
    d.close()
    d = Database(tmp_path / "m.db")
    try:
        assert memory_fts.healthy(d)
        assert len(memory_fts.search(d, "cricket")) == 30
    finally:
        d.close()


def test_a_failing_search_rebuilds_once_and_retries(stores, monkeypatch):
    sem, db = stores.semantic_memory, stores.db
    for i in range(30):
        sem.remember("note", f"cricket match {i}")
    real, failures, rebuilds = memory_fts._run, [], []
    real_rebuild = memory_fts.rebuild

    def flaky(*args):
        if not failures:
            failures.append(1)
            raise sqlite3.DatabaseError("database disk image is malformed")
        return real(*args)

    monkeypatch.setattr(memory_fts, "_run", flaky)
    monkeypatch.setattr(memory_fts, "rebuild", lambda d: rebuilds.append(1) or real_rebuild(d))
    assert len(memory_fts.search(db, "cricket")) == 30
    assert rebuilds == [1]
    assert memory_fts.healthy(db)


def test_a_search_that_keeps_failing_falls_back_to_the_plain_scan(stores, monkeypatch):
    stores.semantic_memory.remember("likes", "cricket")

    def broken(*args):
        raise sqlite3.DatabaseError("malformed")

    monkeypatch.setattr(memory_fts, "_run", broken)
    assert memory_fts.search(stores.db, "cricket") is None
    assert [r.text for r in recall.recall(stores, "cricket", now=NOW)] == ["likes: cricket"]


def test_stale_index_rows_never_surface_deleted_memories(stores):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("likes", "kabaddi")
    memory_fts.sync(db)
    db.conn.execute("DROP TRIGGER memories_fts_q_del")
    db.conn.execute("DELETE FROM memories")
    assert memory_fts.search(db, "kabaddi") == []
    assert recall.recall(stores, "kabaddi", now=NOW) == []


def test_without_fts5_memory_still_works_with_the_plain_scan(tmp_path, monkeypatch):
    d = Database(tmp_path / "m.db")
    sem = SemanticMemoryStore(tmp_path / "s.json", db=d)
    sem.remember("likes", "chess")
    d.close()
    monkeypatch.setattr(memory_fts, "fts5_available", lambda conn: False)
    d = Database(tmp_path / "m.db")
    try:
        names = {r["name"] for r in d.query("SELECT name FROM sqlite_master")}
        assert not {"memories_fts", "memory_fts_queue", "memories_fts_q_ins"} & names
        sem = SemanticMemoryStore(tmp_path / "s.json", db=d)
        sem.remember("likes", "carrom")
        assert memory_fts.search(d, "chess") is None
        state = SimpleNamespace(semantic_memory=sem)
        assert [r.text for r in recall.recall(state, "chess", now=NOW)] == ["likes: chess"]
        assert recall.recall(state, "carr", now=NOW) == []
    finally:
        d.close()
    monkeypatch.undo()
    d = Database(tmp_path / "m.db")
    try:
        assert {h.text for h in memory_fts.search(d, "chess carrom")} == {"likes: chess", "likes: carrom"}
    finally:
        d.close()


def test_recall_finds_partial_words_through_the_index(stores):
    stores.semantic_memory.remember("works_on", "the deployment pipeline")
    stores.episodic_memory.record("meeting", "deployment retro with the team", now=NOW)
    found = recall.recall(stores, "deploy", now=NOW)
    assert {r.text for r in found} == {"works on: the deployment pipeline", "deployment retro with the team"}
    assert recall.recall(SimpleNamespace(semantic_memory=SemanticMemoryStore(stores.db.path.with_suffix(".json"))), "deploy") == []


def test_recall_handles_telugu_and_hindi(stores):
    stores.semantic_memory.remember("note", "నేను హైదరాబాద్ లో ఉంటాను")
    stores.semantic_memory.remember("note", "मैं पुणे में रहता हूँ")
    assert [r.text for r in recall.recall(stores, "హైదరాబాద్", now=NOW)] == ["note: నేను హైదరాబాద్ లో ఉంటాను"]
    assert [r.text for r in recall.recall(stores, "पुणे", now=NOW)] == ["note: मैं पुणे में रहता हूँ"]


def test_index_never_widens_what_recall_may_show(stores, monkeypatch):
    sem, db = stores.semantic_memory, stores.db
    sem.remember("lives_in", "Pune")
    sem.correct_last("Hyderabad")
    with db.transaction() as conn:
        _insert_raw(conn, "other", "likes", "Pune biryani", subject="guest")
        _insert_raw(conn, "gone", "likes", "Pune metro", expires_at=1.0)
        _insert_raw(conn, "guess", "likes", "Pune rain", status="proposed")
    assert not {"other", "gone", "guess"} & set(_hit_ids(db, "pune"))
    assert "other" not in _hit_ids(db, "pune", history=True)
    with_index = [r.text for r in recall.recall(stores, "pune", now=NOW, stores=("fact",))]
    vectors = [r.text for r in recall.search_vectors(db, "pune hyderabad", kind="fact", now=NOW)]
    assert "lives in: Pune (wrong, corrected to Hyderabad today)" in with_index
    assert not any("biryani" in t for t in with_index)
    assert [t for t in with_index if "metro" in t] == ["likes: Pune metro (temporary, ended Jan 1)"]
    assert "lives in: Hyderabad" in vectors
    monkeypatch.setattr(memory_fts, "search", lambda *a, **k: None)
    assert [r.text for r in recall.recall(stores, "pune", now=NOW, stores=("fact",))] == with_index
    assert [r.text for r in recall.search_vectors(db, "pune hyderabad", kind="fact", now=NOW)] == vectors


def test_disputed_and_history_annotations_survive(stores):
    sem = stores.semantic_memory
    sem.remember("prefers", "Firefox")
    sem.learn("prefers", "Chrome now")
    found = [r.text for r in recall.recall(stores, "firef", stores=("fact",))]
    assert found and found[0].startswith("prefers: Firefox (earlier, changed to Chrome")


def test_recall_skips_the_index_for_stores_it_does_not_cover(stores, monkeypatch):
    calls = []
    monkeypatch.setattr(memory_fts, "search", lambda *a, **k: calls.append(a) or [])
    recall.recall(stores, "rahul", stores=("reminder",))
    assert calls == []
    recall.recall(stores, "rahul", stores=("fact",))
    assert len(calls) == 1


def test_json_backed_stores_are_unchanged(tmp_path):
    sem = SemanticMemoryStore(tmp_path / "facts.json")
    sem.remember("works_on", "the deployment pipeline")
    state = SimpleNamespace(semantic_memory=sem)
    assert recall.recall(state, "deploy") == []
    assert [r.text for r in recall.recall(state, "deployment")] == ["works on: the deployment pipeline"]


def test_store_deletes_remove_postings_without_waiting_for_recall(stores):
    sem, epi = stores.semantic_memory, stores.episodic_memory
    sem.remember("note", "zanzibar")
    epi.record("conversation", "zanzibar")
    for table in ("memories_fts", "episodic_fts"):
        assert stores.db.one(f"SELECT rowid FROM {table} WHERE {table} MATCH 'zanzibar'")
    sem.forget_all()
    epi.forget_all()
    for table in ("memories_fts", "episodic_fts"):
        assert not stores.db.one(f"SELECT rowid FROM {table} WHERE {table} MATCH 'zanzibar'")


def test_first_indexed_read_imports_legacy_stores(tmp_path, db):
    import json
    facts, episodes = tmp_path / "facts.json", tmp_path / "episodes.json"
    facts.write_text(json.dumps([{"subject": "user", "predicate": "likes", "value": "deployment"}]))
    episodes.write_text(json.dumps([{"kind": "meeting", "content": "deployment meeting", "created_at": NOW}]))
    state = SimpleNamespace(
        semantic_memory=SemanticMemoryStore(facts, db=db),
        episodic_memory=EpisodicMemoryStore(episodes, db=db),
    )
    assert {r.text for r in recall.recall(state, "deploy", now=NOW)} == {"likes: deployment", "deployment meeting"}


def test_episode_cutoff_and_store_filters_apply_before_candidate_limit(stores):
    stores.semantic_memory.remember("note", "zanzibar")
    stores.episodic_memory.record("meeting", "zanzibar meeting", now=NOW)
    stores.episodic_memory.record("meeting", "zanzibar old meeting", now=NOW - 91 * 86400)
    found = recall.recall(stores, "zanz", now=NOW, stores=("episode",))
    assert [r.text for r in found] == ["zanzibar meeting"]


def test_last_implementation_task_uses_existing_work_state(stores, monkeypatch):
    from nikki.automation import commands
    from nikki.interaction import tts

    stores.muted, stores.bus = False, None
    stores.agent_store = SimpleNamespace(list_tasks=lambda **kw: [
        {"id": "3", "user_request": "Read a book", "status": "done"},
        {"id": "2", "user_request": "Implement SQLite recall", "status": "paused"},
        {"id": "1", "user_request": "Implement storage", "status": "done"},
    ])
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **kw: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *a, **kw: None)
    commands.handle("What was the last implementation task?", None, stores)
    assert "Implement SQLite recall" in said[-1] and "paused" in said[-1]


def test_empty_database_and_invalid_inputs(db):
    state = SimpleNamespace(db=db)
    for query in (None, 123, "deployment", "  ", '""'):
        assert recall.recall(state, query) == []
        assert recall.search_vectors(db, query) == []
    assert memory_fts.search(db, "deployment") == []


@pytest.mark.parametrize("indexed", [True, False])
def test_phrase_is_required_even_with_keyword_overlap(stores, monkeypatch, indexed):
    stores.semantic_memory.remember("note", "build release notes")
    stores.semantic_memory.remember("note", "release build notes")
    if not indexed:
        monkeypatch.setattr(memory_fts, "search", lambda *a, **kw: None)
    found = recall.recall(stores, '"release build" notes')
    assert [r.text for r in found] == ["note: release build notes"]
    assert recall.recall(stores, '"missing release" notes') == []


def test_database_only_and_vectors_do_not_leak_other_subjects(db):
    with db.transaction() as conn:
        _insert_raw(conn, "other", "likes", "private target", subject="other")
        _insert_raw(conn, "guess", "likes", "private guess", status="proposed")
        _insert_raw(conn, "expired", "likes", "private old", expires_at=1)
    assert recall.recall(SimpleNamespace(db=db), "private") == []
    assert recall.search_vectors(db, "private") == []


def test_interrupted_source_and_index_transactions(db, monkeypatch):
    with pytest.raises(RuntimeError), db.transaction() as conn:
        _insert_raw(conn, "a", "likes", "tennis")
        raise RuntimeError("cancel")
    assert not _hit_ids(db, "tennis")
    _insert_raw(db.conn, "b", "likes", "cricket")
    with monkeypatch.context() as patch:
        def interrupt(*args):
            raise sqlite3.OperationalError("interrupted")

        patch.setattr(memory_fts, "_install", interrupt)
        with pytest.raises(sqlite3.OperationalError):
            memory_fts.rebuild(db)
    assert db.one("SELECT value FROM memories") == {"value": "cricket"}
    assert _hit_ids(db, "cricket") == ["b"]


def test_lost_queue_does_not_block_store_writes(stores):
    stores.semantic_memory.remember("likes", "coffee")
    stores.db.execute("DROP TABLE memory_fts_queue")
    stores.semantic_memory.remember("likes", "cricket")
    assert len(_hit_ids(stores.db, "coffee cricket")) == 2
    assert stores.db.version(memory_fts.COMPONENT) == memory_fts.VERSION


def test_changed_value_with_missing_trigger_recovered(db):
    _insert_raw(db.conn, "a", "likes", "cricket")
    memory_fts.sync(db)
    db.execute("DROP TRIGGER memories_fts_q_upd")
    db.execute("UPDATE memories SET value = 'badminton'")
    assert _hit_ids(db, "badminton") == ["a"]
    assert _hit_ids(db, "cricket") == []


def test_concurrent_connections_read_committed_memories(db):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    writer = Database(db.path)
    ready = Barrier(2)

    def write():
        for i in range(40):
            with writer.transaction() as conn:
                _insert_raw(conn, str(i), "note", f"pending {i}")
                if not i:
                    ready.wait(timeout=10)
                    ready.wait(timeout=10)
                conn.execute("UPDATE memories SET value = ? WHERE id = ?", (f"finished {i}", str(i)))

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(write)
            ready.wait(timeout=10)
            assert not memory_fts.search(db, "pending")
            ready.wait(timeout=10)
            for _ in range(20):
                assert all("finished" in r.text for r in recall.recall(SimpleNamespace(db=db), "finished"))
            future.result()
        assert len(_hit_ids(db, "finished")) == 40
        assert memory_fts.healthy(db)
    finally:
        writer.close()


def test_large_history_selects_candidates_without_full_scan(stores, monkeypatch):
    with stores.db.transaction() as conn:
        conn.executemany(
            "INSERT INTO memories(id, predicate, value, content, slot, created_at, updated_at) "
            "VALUES (?, 'note', ?, 'irrelevant', 'note', ?, ?)",
            ((str(i), f"routine logging {i}", NOW, NOW) for i in range(10000)),
        )
        _insert_raw(conn, "a", "note", "database migration", importance=0.2)
        _insert_raw(conn, "b", "note", "database architecture", importance=0.95)
        _insert_raw(conn, "c", "note", "database architecture", importance=0.4)
    monkeypatch.setattr(recall, "_scan_memory", lambda *a: pytest.fail("scanned all rows"))
    results = recall.recall(stores, "databa", now=NOW)
    assert [r.text for r in results] == ["note: database architecture", "note: database migration"]


@pytest.mark.parametrize(("question", "expected"), [
    ("What did we discuss about the Nikki architecture?", "Nikki architecture"),
    ("Remember the database decision we made.", "database"),
    ("What was the last implementation task?", "implementation"),
    ("What technology did I choose previously?", "SQLite"),
    ("Find the discussion about memory improvements.", "memory improvements"),
    ("What did we decide about Windows automation?", "Windows automation"),
])
def test_spoken_topic_requests(stores, monkeypatch, question, expected):
    from nikki.automation import commands
    from nikki.interaction import tts

    stores.muted = False
    stores.bus = None
    stores.agent_store = SimpleNamespace(list_tasks=lambda **kw: [])
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **kw: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *a, **kw: None)
    stores.semantic_memory.remember("decision", "chose SQLite for the database")
    for text in ("Nikki architecture", "implementation task for search", "memory improvements", "Windows automation"):
        stores.episodic_memory.record("conversation", text)
    commands.handle(question, None, stores)
    assert said and "I have 1 thing" in said[-1] and expected in said[-1].split("thing:")[-1]
    assert len(stores.semantic_memory.facts()) == 1
