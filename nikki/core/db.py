from __future__ import annotations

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
