from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

_log = logging.getLogger(__name__)

_BOOT = """
CREATE TABLE IF NOT EXISTS schema_versions (
  component TEXT PRIMARY KEY, version INTEGER NOT NULL, updated_at REAL NOT NULL);
"""

MEMORY_COMPONENT = "memory"
WORKFLOWS_COMPONENT = "workflows"
REMINDERS_COMPONENT = "reminders"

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
    """
    ALTER TABLE memories ADD COLUMN slot TEXT;
    ALTER TABLE memories ADD COLUMN scope TEXT NOT NULL DEFAULT '';
    ALTER TABLE memories ADD COLUMN superseded_by TEXT;
    ALTER TABLE memories ADD COLUMN superseded_at REAL;
    ALTER TABLE memories ADD COLUMN change_reason TEXT;
    ALTER TABLE memories ADD COLUMN conflicts_with TEXT;
    CREATE INDEX IF NOT EXISTS ix_memories_active ON memories(kind, subject) WHERE superseded_by IS NULL;
    CREATE INDEX IF NOT EXISTS ix_memories_slot ON memories(kind, subject, slot);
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

REMINDER_MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS reminders (
      id TEXT PRIMARY KEY,
      what TEXT NOT NULL CHECK (length(trim(what)) > 0),
      kind TEXT NOT NULL DEFAULT 'once' CHECK (kind IN ('once', 'recurring', 'app')),
      status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'due', 'delivered', 'acknowledged', 'snoozed', 'cancelled', 'missed')),
      due_at REAL,
      original_due_at REAL,
      local_due TEXT,
      tz_offset_s INTEGER,
      repeat_seconds REAL CHECK (repeat_seconds IS NULL OR repeat_seconds > 0),
      app_trigger TEXT,
      parent_id TEXT REFERENCES reminders(id) ON DELETE SET NULL,
      dedupe_key TEXT NOT NULL,
      source TEXT NOT NULL DEFAULT 'user',
      session_id TEXT,
      created_at REAL NOT NULL,
      updated_at REAL NOT NULL,
      due_marked_at REAL,
      delivered_at REAL,
      acknowledged_at REAL,
      snoozed_at REAL,
      snooze_count INTEGER NOT NULL DEFAULT 0 CHECK (snooze_count >= 0),
      cancelled_at REAL,
      missed_at REAL,
      attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
      last_attempt_at REAL,
      last_error TEXT,
      CHECK (kind = 'app' OR due_at IS NOT NULL),
      CHECK (kind != 'app' OR length(trim(coalesce(app_trigger, ''))) > 0),
      CHECK (kind != 'recurring' OR repeat_seconds IS NOT NULL),
      CHECK (kind != 'recurring' OR status IN ('pending', 'cancelled'))
    );
    CREATE INDEX IF NOT EXISTS ix_reminders_status_due ON reminders(status, due_at);
    CREATE INDEX IF NOT EXISTS ix_reminders_parent ON reminders(parent_id);
    CREATE UNIQUE INDEX IF NOT EXISTS ux_reminders_active_dedupe ON reminders(dedupe_key)
      WHERE status IN ('pending', 'due', 'snoozed', 'missed');

    CREATE TABLE IF NOT EXISTS reminder_questions (
      id TEXT PRIMARY KEY,
      kind TEXT NOT NULL,
      question_type TEXT NOT NULL,
      question TEXT NOT NULL,
      what TEXT NOT NULL DEFAULT '',
      requested_day TEXT,
      suggested_at TEXT,
      reminder_ids TEXT NOT NULL DEFAULT '[]',
      context TEXT NOT NULL DEFAULT '{}',
      session_id TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'answered', 'cancelled', 'expired', 'superseded', 'dismissed')),
      outcome TEXT,
      created_at REAL NOT NULL,
      expires_at REAL NOT NULL,
      closed_at REAL,
      CHECK (expires_at > created_at)
    );
    CREATE INDEX IF NOT EXISTS ix_reminder_questions_open ON reminder_questions(status, kind, expires_at);

    CREATE TABLE IF NOT EXISTS reminder_migrations (
      source TEXT NOT NULL,
      digest TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('verified', 'unverified', 'unreadable')),
      total INTEGER NOT NULL DEFAULT 0,
      imported INTEGER NOT NULL DEFAULT 0,
      already_present INTEGER NOT NULL DEFAULT 0,
      rejected INTEGER NOT NULL DEFAULT 0,
      backup_path TEXT,
      detail TEXT,
      created_at REAL NOT NULL,
      updated_at REAL NOT NULL,
      PRIMARY KEY (source, digest)
    );

    CREATE TABLE IF NOT EXISTS reminder_import_issues (
      digest TEXT NOT NULL,
      position INTEGER NOT NULL,
      record TEXT NOT NULL,
      reason TEXT NOT NULL,
      created_at REAL NOT NULL,
      PRIMARY KEY (digest, position)
    );
    """,
    """
    CREATE TABLE reminder_delivery_attempts (
      id TEXT PRIMARY KEY NOT NULL,
      reminder_id TEXT NOT NULL REFERENCES reminders(id),
      generation INTEGER NOT NULL DEFAULT 0 CHECK (generation >= 0),
      delivery_type TEXT NOT NULL CHECK (delivery_type IN ('normal', 'missed')),
      status TEXT NOT NULL CHECK (status IN
        ('claimed', 'playing', 'succeeded', 'failed', 'uncertain', 'cancelled')),
      owner_id TEXT NOT NULL CHECK (length(trim(owner_id)) > 0),
      claimed_at REAL NOT NULL,
      lease_expires_at REAL NOT NULL CHECK (lease_expires_at > claimed_at),
      started_at REAL,
      finished_at REAL,
      error_code TEXT
    );
    CREATE UNIQUE INDEX ux_reminder_delivery_guard
      ON reminder_delivery_attempts(reminder_id, generation, delivery_type)
      WHERE status IN ('claimed', 'playing', 'succeeded', 'uncertain');
    CREATE INDEX ix_reminder_delivery_lease ON reminder_delivery_attempts(lease_expires_at)
      WHERE status IN ('claimed', 'playing');
    """,
    """
    CREATE TABLE reminder_requests (
      request_id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(request_id)) > 0),
      fingerprint TEXT NOT NULL,
      reminder_id TEXT NOT NULL REFERENCES reminders(id)
    );
    CREATE INDEX ix_reminder_requests_target ON reminder_requests(reminder_id);
    CREATE INDEX ix_reminder_original_slot ON reminders(parent_id, original_due_at)
      WHERE parent_id IS NOT NULL;
    """,
    """
    -- v4. Legacy deadlines stay fixed because their original intent is unknown.
    ALTER TABLE reminders ADD COLUMN calendar_wall TEXT;
    ALTER TABLE reminders ADD COLUMN calendar_days INTEGER;
    ALTER TABLE reminders ADD COLUMN elapsed INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE reminders ADD COLUMN triggered_at REAL;
    ALTER TABLE reminders ADD COLUMN grace_shift REAL NOT NULL DEFAULT 0;
    ALTER TABLE reminders ADD COLUMN retry_anchor REAL;
    ALTER TABLE reminder_delivery_attempts ADD COLUMN lease_shift REAL NOT NULL DEFAULT 0;
    UPDATE reminders SET triggered_at = due_marked_at, due_at = due_marked_at,
      original_due_at = due_marked_at
      WHERE kind = 'app' AND status = 'due' AND snooze_count = 0 AND due_marked_at IS NOT NULL;
    CREATE TABLE reminder_clock (
      singleton INTEGER PRIMARY KEY CHECK(singleton = 1), runtime TEXT NOT NULL, origin REAL NOT NULL
    );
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
        try:
            self._initialize()
        except BaseException:
            self.conn.close()
            raise

    def _initialize(self) -> None:
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA busy_timeout = 10000")
        try:
            self.conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError as exc:
            _log.warning("SQLite WAL unavailable (%s), retaining current journal mode", type(exc).__name__)
        self.conn.executescript(_BOOT)
        ensure_memory_schema(self)
        ensure_workflow_schema(self)
        ensure_reminder_schema(self)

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
                self.conn.execute("COMMIT")
            except BaseException:
                try:
                    if self.conn.in_transaction:
                        self.conn.execute("ROLLBACK")
                except sqlite3.Error:
                    _log.error("SQLite rollback failed, closing unsafe connection")
                    self.conn.close()
                raise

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
                    # A second connection may have migrated while we waited for the write lock.
                    if self.version(component) >= target:
                        continue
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
    version = db.ensure_schema(MEMORY_COMPONENT, MEMORY_MIGRATIONS)
    try:
        from nikki.core import memory_fts

        memory_fts.ensure(db)
    except Exception as exc:
        _log.warning("Memory search index setup skipped (%s)", type(exc).__name__)
    return version


def ensure_workflow_schema(db: Database) -> int:
    return db.ensure_schema(WORKFLOWS_COMPONENT, WORKFLOW_MIGRATIONS)


def ensure_reminder_schema(db: Database) -> int:
    return db.ensure_schema(REMINDERS_COMPONENT, REMINDER_MIGRATIONS)


def sqlite_memory_enabled() -> bool:
    """True when SQLite-backed memory stores are enabled (default ON)."""
    return os.getenv("NIKKI_MEMORY_SQLITE", "true").strip().lower() != "false"


def resolve_store_db(
    db: Optional[Database], use_default_db: bool, *, require_sqlite_if_enabled: bool = False
) -> Optional[Database]:
    """An explicit opt-out always works. Reminder stores must not silently switch backends."""
    if db is not None:
        return db
    if not use_default_db or not sqlite_memory_enabled():
        return None
    try:
        return shared()
    except Exception as exc:
        if require_sqlite_if_enabled:
            _log.error("Reminder SQLite initialization failed (%s), fallback disabled", type(exc).__name__)
            raise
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
