from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

_BOOT = """
CREATE TABLE IF NOT EXISTS schema_versions (
  component TEXT PRIMARY KEY, version INTEGER NOT NULL, updated_at REAL NOT NULL);
"""

MEMORY_COMPONENT = "memory"
WORKFLOWS_COMPONENT = "workflows"

MEMORY_MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS memories (
      id TEXT PRIMARY KEY,
      kind TEXT NOT NULL DEFAULT 'fact',
      subject TEXT NOT NULL DEFAULT 'user',
      predicate TEXT NOT NULL DEFAULT '',
      value TEXT NOT NULL DEFAULT '',
      value_norm TEXT NOT NULL DEFAULT '',
      content TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'confirmed',
      confidence REAL NOT NULL DEFAULT 1.0,
      importance REAL NOT NULL DEFAULT 0.6,
      source TEXT NOT NULL DEFAULT 'voice',
      evidence TEXT,
      created_at REAL NOT NULL,
      updated_at REAL NOT NULL,
      last_used_at REAL,
      expires_at REAL
    );
    CREATE INDEX IF NOT EXISTS ix_memories_kind ON memories(kind, updated_at);
    CREATE INDEX IF NOT EXISTS ix_memories_subject_pred
      ON memories(kind, subject, predicate, value_norm);

    CREATE TABLE IF NOT EXISTS memory_vectors (
      memory_id TEXT PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
      model TEXT NOT NULL,
      dim INTEGER NOT NULL,
      vec BLOB NOT NULL,
      updated_at REAL NOT NULL DEFAULT 0.0
    );

    CREATE TABLE IF NOT EXISTS episodic_memories (
      id TEXT PRIMARY KEY,
      kind TEXT NOT NULL,
      content TEXT NOT NULL,
      source TEXT NOT NULL DEFAULT 'bus_event',
      confidence REAL NOT NULL DEFAULT 1.0,
      importance REAL NOT NULL DEFAULT 0.4,
      created_at REAL NOT NULL,
      last_used_at REAL
    );
    CREATE INDEX IF NOT EXISTS ix_episodic_created ON episodic_memories(created_at);
    CREATE INDEX IF NOT EXISTS ix_episodic_kind ON episodic_memories(kind, created_at);

    CREATE TABLE IF NOT EXISTS habits (
      event TEXT NOT NULL,
      value TEXT NOT NULL,
      hour INTEGER NOT NULL,
      occurrences INTEGER NOT NULL,
      distinct_days INTEGER NOT NULL,
      last_seen TEXT NOT NULL,
      days TEXT NOT NULL DEFAULT 'any',
      updated_at REAL NOT NULL,
      PRIMARY KEY (event, value, hour)
    );

    CREATE TABLE IF NOT EXISTS habit_events (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      event TEXT NOT NULL,
      value TEXT NOT NULL,
      ts REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_habit_events_ts ON habit_events(ts);
    """,
)

WORKFLOW_MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS workflows (
      id TEXT PRIMARY KEY,
      name TEXT UNIQUE NOT NULL,
      goal_template TEXT NOT NULL,
      steps_json TEXT NOT NULL,
      trigger_phrase TEXT NOT NULL DEFAULT '',
      tags_json TEXT NOT NULL DEFAULT '[]',
      enabled INTEGER NOT NULL DEFAULT 1,
      success_count INTEGER NOT NULL DEFAULT 0,
      failure_count INTEGER NOT NULL DEFAULT 0,
      last_run_at REAL,
      created_at REAL NOT NULL,
      updated_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_workflows_enabled ON workflows(enabled, updated_at);

    CREATE TABLE IF NOT EXISTS workflow_runs (
      id TEXT PRIMARY KEY,
      workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
      task_id TEXT,
      status TEXT NOT NULL,
      verdict TEXT,
      detail TEXT,
      started_at REAL NOT NULL,
      completed_at REAL
    );
    CREATE INDEX IF NOT EXISTS ix_workflow_runs_wf ON workflow_runs(workflow_id, started_at);
    """,
)


def default_path() -> Path:
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "nikki.db"


class Database:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=10.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA busy_timeout = 10000")
        try:
            self.conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
        self.conn.executescript(_BOOT)
        ensure_memory_schema(self)
        ensure_workflow_schema(self)

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, params)

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: Sequence[Any] = ()) -> Optional[dict]:
        with self.lock:
            row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def version(self, component: str) -> int:
        row = self.one("SELECT version FROM schema_versions WHERE component = ?", (component,))
        return int(row["version"]) if row else 0

    def set_version(self, component: str, version: int) -> None:
        self.execute(
            "INSERT INTO schema_versions (component, version, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(component) DO UPDATE SET version = excluded.version, updated_at = excluded.updated_at",
            (component, int(version), time.time()),
        )

    def ensure_schema(self, component: str, migrations: Sequence[str]) -> int:
        with self.lock:
            current = self.version(component)
            for target in range(current + 1, len(migrations) + 1):
                with self.transaction() as conn:
                    for statement in _statements(migrations[target - 1]):
                        conn.execute(statement)
                    self.set_version(component, target)
            return self.version(component)


def _statements(script: str) -> list[str]:
    out, buf = [], ""
    for piece in script.split(";"):
        buf += piece + ";"
        if sqlite3.complete_statement(buf):
            if buf.strip().strip(";").strip():
                out.append(buf.strip())
            buf = ""
    rest = buf[:-1].strip()
    if rest:
        out.append(rest)
    return out


def ensure_memory_schema(db: Database) -> int:
    return db.ensure_schema(MEMORY_COMPONENT, MEMORY_MIGRATIONS)


def ensure_workflow_schema(db: Database) -> int:
    return db.ensure_schema(WORKFLOWS_COMPONENT, WORKFLOW_MIGRATIONS)


def sqlite_memory_enabled() -> bool:
    """True when SQLite-backed memory stores are enabled (default ON)."""
    return os.getenv("NIKKI_MEMORY_SQLITE", "true").strip().lower() != "false"


def resolve_store_db(db: Optional[Database], use_default_db: bool) -> Optional[Database]:
    """Return `db` when given, else `shared()` when `use_default_db` and enabled."""
    if db is not None:
        return db
    if not use_default_db or not sqlite_memory_enabled():
        return None
    try:
        return shared()
    except Exception:
        return None


def mark_migrated(path: Path) -> None:
    """Best-effort rename of an imported legacy file so it is not re-imported."""
    try:
        if path.exists():
            os.replace(path, path.with_name(path.name + ".migrated"))
    except OSError:
        pass


_shared: Optional[Database] = None
_shared_lock = threading.Lock()


def shared() -> Database:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = Database()
        return _shared


def reset_shared_for_tests(db: Optional[Database] = None) -> None:
    global _shared
    with _shared_lock:
        _shared = db
