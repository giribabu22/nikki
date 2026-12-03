"""data/agent.db: tasks, their action events and approvals.

Never stores typed values, cookies, page text or screenshots. Arguments
are kept only as an HMAC whose key lives in the DPAPI keystore, so a
short value (a PIN, a name) can't be guessed back from the file."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

SCHEMA_VERSION = 1
_KEY_NAME = "NIKKI_AGENT_HMAC_KEY"
KEEP_TASKS = 200
KEEP_DAYS = 30

_SCHEMA_V1 = """
CREATE TABLE agent_tasks (
  id TEXT PRIMARY KEY, user_request TEXT NOT NULL, task_type TEXT NOT NULL,
  plan_json TEXT, status TEXT NOT NULL, result_summary TEXT, verdict TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, completed_at REAL);
CREATE TABLE agent_action_events (
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES agent_tasks(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, adapter TEXT NOT NULL, tool_name TEXT NOT NULL,
  arguments_hash TEXT NOT NULL, origin TEXT, action_class TEXT NOT NULL,
  status TEXT NOT NULL, verdict TEXT, result_summary TEXT, error_message TEXT,
  created_at REAL NOT NULL, completed_at REAL);
CREATE TABLE action_approvals (
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES agent_tasks(id) ON DELETE CASCADE,
  action_id TEXT NOT NULL, action_hash TEXT NOT NULL, summary TEXT NOT NULL,
  decision TEXT NOT NULL, decided_via TEXT, expires_at REAL NOT NULL,
  consumed_at REAL, created_at REAL NOT NULL);
CREATE INDEX ix_events_task ON agent_action_events(task_id, seq);
CREATE INDEX ix_tasks_created ON agent_tasks(created_at);
"""


def default_path() -> Path:
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "agent.db"


def load_hmac_key() -> bytes:
    try:
        from nikki.core import keystore

        existing = keystore.get_secret(_KEY_NAME)
        if existing:
            return bytes.fromhex(existing)
        fresh = secrets.token_hex(32)
        if keystore.set_secret(_KEY_NAME, fresh):
            return bytes.fromhex(fresh)
    except Exception:
        pass
    return secrets.token_bytes(32)


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _clip(text: Optional[str], n: int = 500) -> Optional[str]:
    if text is None:
        return None
    t = str(text)
    return t if len(t) <= n else t[: n - 1] + "…"


class AgentStore:
    def __init__(
        self,
        path: Optional[Path] = None,
        key: Optional[bytes] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._key = key if key is not None else load_hmac_key()
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        try:
            self._db.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
        self._migrate()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _migrate(self) -> None:
        with self._lock:
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                self._db.executescript("BEGIN;" + _SCHEMA_V1 + f"PRAGMA user_version = {SCHEMA_VERSION};COMMIT;")

    @property
    def schema_version(self) -> int:
        return int(self._db.execute("PRAGMA user_version").fetchone()[0])

    def hash_args(self, value: Any) -> str:
        return hmac.new(self._key, canonical(value).encode("utf-8"), hashlib.sha256).hexdigest()

    def _now(self) -> float:
        return float(self._clock())

    def create_task(self, user_request: str, task_type: str, plan: Any = None, status: str = "created") -> str:
        task_id = uuid.uuid4().hex
        now = self._now()
        with self._lock:
            self._db.execute(
                "INSERT INTO agent_tasks (id, user_request, task_type, plan_json, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (task_id, _clip(user_request, 1000), task_type, canonical(plan) if plan is not None else None, status, now, now),
            )
        return task_id

    def update_task(self, task_id: str, **fields: Any) -> None:
        allowed = {"status", "result_summary", "verdict", "plan", "task_type"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unknown task fields: {sorted(unknown)}")
        cols, vals = [], []
        for key, value in fields.items():
            if key == "plan":
                cols.append("plan_json = ?")
                vals.append(canonical(value))
            elif key == "result_summary":
                cols.append("result_summary = ?")
                vals.append(_clip(value, 2000))
            else:
                cols.append(f"{key} = ?")
                vals.append(value)
        now = self._now()
        cols.append("updated_at = ?")
        vals.append(now)
        if fields.get("status") in ("completed", "failed", "cancelled"):
            cols.append("completed_at = ?")
            vals.append(now)
        with self._lock:
            self._db.execute(f"UPDATE agent_tasks SET {', '.join(cols)} WHERE id = ?", (*vals, task_id))

    def get_task(self, task_id: str) -> Optional[dict]:
        row = self._db.execute("SELECT * FROM agent_tasks WHERE id = ?", (task_id,)).fetchone()
        return dict(row) if row else None

    def list_tasks(self, limit: int = 50) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM agent_tasks ORDER BY created_at DESC, rowid DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(r) for r in rows]

    def add_event(
        self,
        task_id: str,
        adapter: str,
        tool: str,
        args: Any,
        action_class: str,
        status: str = "started",
        origin: str = "",
    ) -> str:
        event_id = uuid.uuid4().hex
        with self._lock:
            seq = self._db.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM agent_action_events WHERE task_id = ?", (task_id,)
            ).fetchone()[0]
            self._db.execute(
                "INSERT INTO agent_action_events (id, task_id, seq, adapter, tool_name, arguments_hash, origin,"
                " action_class, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event_id, task_id, seq, adapter, tool, self.hash_args({"tool": tool, "args": args}), origin,
                 action_class, status, self._now()),
            )
        return event_id

    def finish_event(
        self,
        event_id: str,
        status: str,
        verdict: Optional[str] = None,
        result_summary: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE agent_action_events SET status = ?, verdict = ?, result_summary = ?, error_message = ?,"
                " completed_at = ? WHERE id = ?",
                (status, verdict, _clip(result_summary), _clip(error), self._now(), event_id),
            )

    def events(self, task_id: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM agent_action_events WHERE task_id = ? ORDER BY seq", (task_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def create_approval(self, task_id: str, action_id: str, action_hash: str, summary: str, ttl_s: float) -> str:
        approval_id = uuid.uuid4().hex
        now = self._now()
        with self._lock:
            self._db.execute(
                "INSERT INTO action_approvals (id, task_id, action_id, action_hash, summary, decision, expires_at,"
                " created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)",
                (approval_id, task_id, action_id, action_hash, _clip(summary, 500), now + float(ttl_s), now),
            )
        return approval_id

    def decide_approval(self, approval_id: str, approved: bool, via: str) -> bool:
        with self._lock:
            cur = self._db.execute(
                "UPDATE action_approvals SET decision = ?, decided_via = ? "
                "WHERE id = ? AND decision = 'pending' AND expires_at > ?",
                ("approved" if approved else "rejected", via, approval_id, self._now()),
            )
            return cur.rowcount == 1

    def consume_approval(self, approval_id: str, action_hash: str) -> bool:
        with self._lock:
            cur = self._db.execute(
                "UPDATE action_approvals SET consumed_at = ? WHERE id = ? AND decision = 'approved'"
                " AND consumed_at IS NULL AND expires_at > ? AND action_hash = ?",
                (self._now(), approval_id, self._now(), action_hash),
            )
            return cur.rowcount == 1

    def void_approval(self, approval_id: str, decision: str = "void") -> None:
        with self._lock:
            self._db.execute(
                "UPDATE action_approvals SET decision = ? WHERE id = ? AND consumed_at IS NULL"
                " AND decision IN ('pending', 'approved')",
                (decision, approval_id),
            )

    def was_rejected(self, task_id: str, action_hash: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM action_approvals WHERE task_id = ? AND action_hash = ? AND decision = 'rejected' LIMIT 1",
            (task_id, action_hash),
        ).fetchone()
        return row is not None

    def get_approval(self, approval_id: str) -> Optional[dict]:
        row = self._db.execute("SELECT * FROM action_approvals WHERE id = ?", (approval_id,)).fetchone()
        return dict(row) if row else None

    def prune(self, keep: int = KEEP_TASKS, days: float = KEEP_DAYS) -> int:
        cutoff = self._now() - days * 86400
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM agent_tasks WHERE created_at < ? AND id NOT IN "
                "(SELECT id FROM agent_tasks ORDER BY created_at DESC, rowid DESC LIMIT ?)",
                (cutoff, int(keep)),
            )
            return cur.rowcount


_shared: Optional[AgentStore] = None
_shared_lock = threading.Lock()


def shared() -> AgentStore:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = AgentStore()
            try:
                _shared.prune()
            except sqlite3.DatabaseError:
                pass
        return _shared


def reset_shared_for_tests(store: Optional[AgentStore] = None) -> None:
    global _shared
    with _shared_lock:
        _shared = store
