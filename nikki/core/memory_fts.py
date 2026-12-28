"""Optional derived indexes. Source transactions enqueue rowids even if FTS is offline.

Search drains committed changes before reading. Only live source rows supply text.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterable, Optional

_log = logging.getLogger(__name__)

COMPONENT = "memory_fts"
VERSION = 2
QUEUE = "memory_fts_queue"
TOKENIZE = "unicode61 remove_diacritics 2 categories 'L* N* Co M*'"

MAX_QUERY_CHARS = 512
MAX_TERMS = 16
MAX_PHRASES = 4
DEFAULT_LIMIT = 200

_READY = "ready"
_OFF = "off"
_PHRASE_RE = re.compile(r'"([^"]*)"')


@dataclass(frozen=True)
class Index:
    source: str
    fts: str
    tag: str
    columns: tuple[str, ...]
    weights: tuple[float, ...]
    select: str


INDEXES: tuple[Index, ...] = (
    Index(
        "memories", "memories_fts", "m", ("predicate", "value", "content"), (1.0, 2.0, 0.5),
        "s.id, s.kind, s.subject, s.predicate, s.value, s.content, s.status, s.importance, "
        "s.created_at, s.last_used_at, s.superseded_by, s.expires_at, s.superseded_at, "
        "s.change_reason, s.conflicts_with, newer.value AS replaced_by, older.value AS conflict_value",
    ),
    Index(
        "episodic_memories", "episodic_fts", "e", ("kind", "content"), (0.5, 1.0),
        "s.id, s.kind, s.content, s.importance, s.created_at, s.last_used_at",
    ),
)
_BY_SOURCE = {i.source: i for i in INDEXES}


@dataclass(frozen=True)
class Query:
    expression: str
    terms: tuple[str, ...]
    phrases: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Hit:
    table: str
    id: str
    text: str
    bm25: float
    coverage: float
    relevance: float
    row: dict = field(default_factory=dict, compare=False, hash=False)


def _fold(token: str) -> str:
    out, latin = [], False
    for ch in unicodedata.normalize("NFKD", token.lower()):
        if unicodedata.combining(ch):
            if not latin:
                out.append(ch)
            continue
        latin = ch.isascii() and ch.isalpha()
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def tokens(text: str) -> list[str]:
    out, buf = [], []
    for ch in text or "":
        cat = unicodedata.category(ch)
        if cat[0] in "LNM" or cat == "Co":
            buf.append(ch)
        elif buf:
            out.append(_fold("".join(buf)))
            buf = []
    if buf:
        out.append(_fold("".join(buf)))
    return [t for t in out if t]


def _term(token: str, stopwords: frozenset[str]) -> Optional[str]:
    if token in stopwords:
        return None
    if token.isascii():
        if len(token) < 3:
            return None
        if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        return None if token in stopwords else token
    return token if len(token) >= 2 else None


def build_query(query: str, stopwords: Iterable[str] = ()) -> Optional[Query]:
    if not isinstance(query, str):
        return None
    text = query[:MAX_QUERY_CHARS]
    stop = frozenset(stopwords)
    phrases: list[tuple[str, ...]] = []
    for raw in _PHRASE_RE.findall(text):
        words = tuple(tokens(raw))
        if words and words not in phrases:
            phrases.append(words)
    phrases = phrases[:MAX_PHRASES]
    terms: list[str] = []
    for token in tokens(_PHRASE_RE.sub(" ", text)):
        term = _term(token, stop)
        if term and term not in terms:
            terms.append(term)
    terms = terms[:MAX_TERMS]
    if phrases:
        expression = " AND ".join('"' + " ".join(p) + '"' for p in phrases)
    elif terms:
        expression = " OR ".join(f'"{t}"*' for t in terms)
    else:
        return None
    return Query(expression, tuple(terms), tuple(phrases))


def _has_phrase(words: list[str], phrase: tuple[str, ...]) -> bool:
    n = len(phrase)
    return any(tuple(words[i:i + n]) == phrase for i in range(len(words) - n + 1))


def matches_phrases(q: Query, text: str) -> bool:
    words = tokens(text)
    return all(_has_phrase(words, phrase) for phrase in q.phrases)


def coverage(q: Query, text: str) -> float:
    words = tokens(text)
    if not words:
        return 0.0
    found = sum(1 for t in q.terms if any(w.startswith(t) for w in words))
    if not all(_has_phrase(words, p) for p in q.phrases):
        return 0.0
    found += len(q.phrases)
    total = len(q.terms) + len(q.phrases)
    return found / total if total else 0.0


def visible_text(table: str, row: dict) -> str:
    if table == "memories" and row.get("kind", "fact") == "fact" and row.get("predicate"):
        return f"{str(row['predicate']).replace('_', ' ')}: {row.get('value', '')}"
    return str(row.get("content") or "")


def fts5_available(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.memory_fts_probe USING fts5(x)")
        conn.execute("DROP TABLE IF EXISTS temp.memory_fts_probe")
        return True
    except sqlite3.Error:
        return False


def _triggers(idx: Index) -> list[tuple[str, str]]:
    watched = ", ".join((*idx.columns, "rowid"))
    enqueue = f"INSERT INTO {QUEUE}(tbl, rid) VALUES ('{idx.tag}', "
    return [
        (f"{idx.fts}_q_ins", f"AFTER INSERT ON {idx.source} BEGIN {enqueue}new.rowid); END"),
        (f"{idx.fts}_q_del", f"AFTER DELETE ON {idx.source} BEGIN {enqueue}old.rowid); END"),
        (
            f"{idx.fts}_q_upd",
            f"AFTER UPDATE OF {watched} ON {idx.source} BEGIN {enqueue}old.rowid); "
            f"INSERT INTO {QUEUE}(tbl, rid) SELECT '{idx.tag}', new.rowid WHERE new.rowid != old.rowid; END",
        ),
    ]


def _create_fts(conn: sqlite3.Connection, idx: Index) -> None:
    cols = ", ".join(idx.columns)
    options = f'tokenize="{TOKENIZE}"'
    try:
        conn.execute("SAVEPOINT memory_fts_create")
        conn.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {idx.fts} USING fts5({cols}, content='', contentless_delete=1, {options})"
        )
        conn.execute("RELEASE memory_fts_create")
    except sqlite3.Error:
        conn.execute("ROLLBACK TO memory_fts_create")
        conn.execute("RELEASE memory_fts_create")
        # Older FTS5 needs the previous text to delete an external posting.
        # Rebuild from source on sync instead of retaining deleted text in the queue.
        conn.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {idx.fts} USING fts5({cols}, content='{idx.source}', {options})"
        )
    try:
        conn.execute(f"INSERT INTO {idx.fts}({idx.fts}, rank) VALUES ('secure-delete', 1)")
    except sqlite3.Error:
        pass


def _state(db) -> Optional[str]:
    return getattr(db, "_memory_fts_state", None)


def _set_state(db, value: Optional[str]) -> None:
    try:
        setattr(db, "_memory_fts_state", value)
    except AttributeError:
        pass


def ensure(db) -> bool:
    state = _state(db)
    if state is not None:
        return state == _READY
    with db.lock:
        state = _state(db)
        if state is not None:
            return state == _READY
        try:
            if not fts5_available(db.conn):
                disable(db)
                return False
            _setup(db)
            ok = True
        except Exception as exc:
            _log.warning("Memory search index unavailable (%s), using plain recall", type(exc).__name__)
            ok = False
        _set_state(db, _READY if ok else _OFF)
        return ok


def _create_queue(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS {QUEUE} (seq INTEGER PRIMARY KEY, tbl TEXT NOT NULL, rid INTEGER NOT NULL)"
    )


def _install(conn: sqlite3.Connection) -> None:
    _create_queue(conn)
    for idx in INDEXES:
        _create_fts(conn, idx)
        for name, body in _triggers(idx):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS {name} {body}")


def _installed(conn: sqlite3.Connection) -> bool:
    names = {QUEUE}
    for idx in INDEXES:
        names.add(idx.fts)
        names.update(name for name, _ in _triggers(idx))
    rows = conn.execute("SELECT name FROM sqlite_master WHERE name LIKE '%fts%'")
    return names.issubset(row[0] for row in rows)


def _setup(db) -> None:
    version = db.version(COMPONENT)
    if version > VERSION:
        raise sqlite3.OperationalError("newer memory search schema")
    if version < VERSION or not _installed(db.conn):
        rebuild(db)
        return
    try:
        sync(db)
        if healthy(db):
            return
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        pass
    rebuild(db)


def _external(conn, idx: Index) -> bool:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (idx.fts,)).fetchone()
    if row is None:
        raise sqlite3.OperationalError("missing memory search table")
    return "contentless_delete" not in row[0]


def healthy(db) -> bool:
    try:
        with db.lock:
            for idx in INDEXES:
                if _external(db.conn, idx):
                    db.conn.execute(f"INSERT INTO {idx.fts}({idx.fts}, rank) VALUES ('integrity-check', 1)")
                else:
                    db.conn.execute(f"INSERT INTO {idx.fts}({idx.fts}) VALUES ('integrity-check')")
                    src = db.conn.execute(f"SELECT count(*), max(rowid) FROM {idx.source}").fetchone()
                    got = db.conn.execute(f"SELECT count(*), max(rowid) FROM {idx.fts}").fetchone()
                    if tuple(src) != tuple(got):
                        return False
            return True
    except sqlite3.Error:
        return False


def _drop(conn: sqlite3.Connection, *, offline: bool = False) -> None:
    for idx in INDEXES:
        for name, _ in _triggers(idx):
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
        try:
            conn.execute(f"DROP TABLE IF EXISTS {idx.fts}")
        except sqlite3.OperationalError as exc:
            # An engine without FTS5 cannot drop a virtual table. Never edit
            # shadow tables by hand. Version zero forces reindex on return.
            if not offline or "no such module" not in str(exc):
                raise
    conn.execute(f"DROP TABLE IF EXISTS {QUEUE}")


def rebuild(db) -> None:
    with db.transaction() as conn:
        if db.version(COMPONENT) > VERSION:
            raise sqlite3.OperationalError("newer memory search schema")
        _drop(conn)
        _install(conn)
        for idx in INDEXES:
            cols = ", ".join(idx.columns)
            conn.execute(f"INSERT INTO {idx.fts}(rowid, {cols}) SELECT rowid, {cols} FROM {idx.source}")
        db.set_version(COMPONENT, VERSION)


def sync(db) -> int:
    with db.lock:
        if not db.conn.execute(f"SELECT 1 FROM {QUEUE} LIMIT 1").fetchone():
            return 0
        with db.transaction() as conn:
            for idx in INDEXES:
                queued = f"SELECT rid FROM {QUEUE} WHERE tbl = '{idx.tag}'"
                if not conn.execute(f"{queued} LIMIT 1").fetchone():
                    continue
                if _external(conn, idx):
                    conn.execute(f"INSERT INTO {idx.fts}({idx.fts}) VALUES ('rebuild')")
                    continue
                cols = ", ".join(idx.columns)
                conn.execute(f"DELETE FROM {idx.fts} WHERE rowid IN ({queued})")
                conn.execute(
                    f"INSERT INTO {idx.fts}(rowid, {cols}) SELECT rowid, {cols} FROM {idx.source} "
                    f"WHERE rowid IN ({queued})"
                )
            return conn.execute(f"DELETE FROM {QUEUE}").rowcount


@contextmanager
def memory_transaction(db):
    """Commit the source and its queue first. Never roll back a save or forget
    operation just because the optional index is damaged or busy.
    """
    with db.transaction() as conn:
        # A missing queue leaves triggers pointing at a nonexistent table.
        # Recreate it before writing. Mark both indexes for a full refresh
        # because we cannot know which queued changes were lost.
        if _state(db) == _READY and not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (QUEUE,)
        ).fetchone():
            _create_queue(conn)
            db.set_version(COMPONENT, 0)
        yield conn
    if _state(db) == _READY:
        try:
            sync(db)
        except sqlite3.Error as exc:
            _log.warning("Deferring memory index sync (%s)", type(exc).__name__)


def purge_deleted(db) -> bool:
    """Merge every index so tokens of deleted rows leave the segment data."""
    if _state(db) != _READY:
        return False
    try:
        sync(db)
        with db.lock:
            for idx in INDEXES:
                db.conn.execute(f"INSERT INTO {idx.fts}({idx.fts}) VALUES ('optimize')")
        return True
    except sqlite3.Error as exc:
        _log.warning("Memory index purge skipped (%s)", type(exc).__name__)
        return False


def disable(db) -> None:
    with db.transaction() as conn:
        if db.version(COMPONENT) > VERSION:
            return
        _drop(conn, offline=True)
        db.set_version(COMPONENT, 0)
    _set_state(db, _OFF)


def _run(db, idx: Index, q: Query, limit: int, now: float | None, history: bool) -> list[sqlite3.Row]:
    weights = ", ".join(str(w) for w in idx.weights)
    joins = filters = ""
    params = [q.expression]
    if idx.source == "memories":
        filters = " AND s.subject = 'user'"
        joins = (
            " LEFT JOIN memories newer ON newer.id = s.superseded_by AND newer.subject = s.subject AND newer.kind = 'fact'"
            " LEFT JOIN memories older ON older.id = s.conflicts_with AND older.subject = s.subject AND older.kind = 'fact'"
            " AND older.superseded_by IS NULL AND (older.expires_at IS NULL OR older.expires_at > ?)"
        )
        now = time.time() if now is None else now
        params.insert(0, now)
        if history:
            filters += " AND s.kind = 'fact'"
        else:
            filters += " AND s.superseded_by IS NULL AND s.status != 'proposed' AND (s.expires_at IS NULL OR s.expires_at > ?)"
            params.append(now)
        timestamp = "coalesce(s.last_used_at, s.created_at)"
    else:
        if now is not None:
            filters = " AND s.created_at >= ?"
            params.append(now - 90 * 86400)
        timestamp = "s.created_at"
    return db.conn.execute(
        f"SELECT {idx.select}, bm25({idx.fts}, {weights}) AS score "
        f"FROM {idx.fts} JOIN {idx.source} s ON s.rowid = {idx.fts}.rowid{joins} "
        f"WHERE {idx.fts} MATCH ?{filters} ORDER BY score, {timestamp} DESC, s.importance DESC, s.rowid LIMIT ?",
        (*params, limit),
    ).fetchall()


def search(
    db,
    query: str,
    *,
    tables: Iterable[str] = ("memories", "episodic_memories"),
    stopwords: Iterable[str] = (),
    limit: int = DEFAULT_LIMIT,
    now: float | None = None,
    history: bool = False,
) -> Optional[list[Hit]]:
    """Return ranked candidates, or None when the caller should use its normal scan.

    Only the semantic store path can request history for labelled rendering.
    """
    q = build_query(query, stopwords)
    if q is None or limit <= 0:
        return []
    if db is None or not hasattr(db, "conn") or not hasattr(db, "lock") or not ensure(db):
        return None
    wanted = [_BY_SOURCE[t] for t in dict.fromkeys(tables) if t in _BY_SOURCE]
    for attempt in (1, 2):
        try:
            with db.lock:
                if db.conn.in_transaction:
                    return None
                if db.version(COMPONENT) < VERSION or not _installed(db.conn):
                    rebuild(db)
                sync(db)
                # Pin one WAL snapshot for both indexes. If a writer committed
                # in the gap after sync, let the caller read the source directly.
                db.conn.execute("BEGIN")
                try:
                    if db.conn.execute(f"SELECT 1 FROM {QUEUE} LIMIT 1").fetchone():
                        return None
                    raw = [(idx, dict(r)) for idx in wanted for r in _run(db, idx, q, limit, now, history)]
                finally:
                    if db.conn.in_transaction:
                        db.conn.execute("ROLLBACK")
            break
        except sqlite3.Error as exc:
            if attempt == 2 or isinstance(exc, sqlite3.OperationalError):
                _log.warning("Memory search failed (%s), using plain recall", type(exc).__name__)
                return None
            try:
                rebuild(db)
            except sqlite3.Error:
                _set_state(db, _OFF)
                return None
    best = min((r["score"] for _, r in raw), default=0.0)
    hits: list[Hit] = []
    seen: set[tuple[str, str]] = set()
    for idx, row in raw:
        key = (idx.source, str(row.get("id")))
        if key in seen:
            continue
        seen.add(key)
        text = visible_text(idx.source, row)
        cov = coverage(q, text)
        if cov <= 0.0:
            continue
        score = float(row.pop("score"))
        strength = score / best if best < 0 else 1.0
        hits.append(Hit(idx.source, key[1], text, score, cov, round(cov * (0.8 + 0.2 * strength), 4), row))
    hits.sort(key=lambda h: (-h.relevance, h.bm25))
    return hits[:limit]
