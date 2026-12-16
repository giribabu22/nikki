"""Agent tasks, their action events and approvals, kept in data/nikki.db.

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

from nikki.core import audit
from nikki.core.db import Database
from nikki.core.db import shared as shared_database
from nikki.core.redact import redact_text

SCHEMA_VERSION = 1
COMPONENT = "agent"
_KEY_NAME = "agent_hmac_key"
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


def legacy_path() -> Path:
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
        database: Optional[Database] = None,
    ) -> None:
        if database is not None:
            self.database, self._owns_db = database, False
        elif path is not None:
            self.database, self._owns_db = Database(Path(path)), True
        else:
            self.database, self._owns_db = shared_database(), False
        self.path = self.database.path
        self._key = key if key is not None else load_hmac_key()
        self._clock = clock
        self._lock = self.database.lock
        self._db = self.database.conn
        self._migrate()
        if database is None and path is None:
            import_legacy(self, legacy_path())

    def close(self) -> None:
        if self._owns_db:
            self.database.close()

    def _migrate(self) -> None:
        with self._lock:
            if self.database.version(COMPONENT) == 0 and self._db.execute("PRAGMA user_version").fetchone()[0] >= 1:
                self.database.set_version(COMPONENT, 1)
            self.database.ensure_schema(COMPONENT, [_SCHEMA_V1])

    @property
    def schema_version(self) -> int:
        return self.database.version(COMPONENT)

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
        audit.record("task", _clip(user_request, 200), actor="user", args={"type": task_type}, outcome="started", task_id=task_id)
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
                vals.append(_clip(redact_text(str(value)) if value is not None else value, 2000))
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
        if fields.get("status") in ("completed", "failed", "cancelled"):
            audit.record(
                "task",
                fields.get("task_type") or "task",
                actor="agent",
                outcome=fields["status"],
                detail=_clip(fields.get("result_summary"), 300),
                task_id=task_id,
            )

    def get_task(self, task_id: str) -> Optional[dict]:
        row = self._db.execute("SELECT * FROM agent_tasks WHERE id = ?", (task_id,)).fetchone()
        return dict(row) if row else None

    def load_plan(self, task_id: str) -> Optional[dict]:
        row = self._db.execute("SELECT plan_json FROM agent_tasks WHERE id = ?", (task_id,)).fetchone()
        if not row or not row["plan_json"]:
            return None
        try:
            data = json.loads(row["plan_json"])
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def get_resumable_task(self, task_id: Optional[str] = None) -> Optional[dict]:
        if task_id:
            row = self.get_task(task_id)
            if row is None or row.get("status") == "completed":
                return None
        else:
            r = self._db.execute(
                "SELECT * FROM agent_tasks WHERE status IN ('paused', 'waiting_approval', 'running', 'planning', 'created')"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
            row = dict(r) if r else None
        if row is None:
            return None
        row["plan"] = self.load_plan(row["id"])
        return row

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

    def reserve_event(self, event_id: str, guarded: bool) -> list[str]:
        """Claim before invoking a tool. Interrupted executions remain reserved on restart."""
        with self.database.transaction() as conn:
            row = conn.execute("SELECT * FROM agent_action_events WHERE id = ?", (event_id,)).fetchone()
            if not row or row["status"] != "started":
                raise ValueError("Action event is missing or already claimed")
            prior = [item["id"] for item in conn.execute(
                "SELECT id FROM agent_action_events WHERE task_id=? AND adapter=? AND arguments_hash=? "
                "AND id != ? AND status IN ('executing','done','failed','requires_verification',"
                "'partially_succeeded','timed_out') ORDER BY seq",
                (row["task_id"], row["adapter"], row["arguments_hash"], event_id),
            )]
            if not guarded or not prior:
                conn.execute("UPDATE agent_action_events SET status='executing' WHERE id=?", (event_id,))
            return prior

    def finish_event(
        self,
        event_id: str,
        status: str,
        verdict: Optional[str] = None,
        result_summary: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        safe_summary = redact_text(result_summary) if result_summary is not None else None
        safe_error = redact_text(error) if error is not None else None
        with self._lock:
            self._db.execute(
                "UPDATE agent_action_events SET status = ?, verdict = ?, result_summary = ?, error_message = ?,"
                " completed_at = ? WHERE id = ?",
                (status, verdict, _clip(safe_summary), _clip(safe_error), self._now(), event_id),
            )
            row = self._db.execute(
                "SELECT task_id, adapter, tool_name, arguments_hash, action_class FROM agent_action_events WHERE id = ?",
                (event_id,),
            ).fetchone()
        if row is not None:
            audit.record(
                "tool",
                row["tool_name"],
                actor="agent",
                risk=row["action_class"],
                args={"adapter": row["adapter"], "args_hash": row["arguments_hash"][:16]},
                outcome=verdict or status,
                detail=_clip(safe_error, 300),
                task_id=row["task_id"],
            )

    def events(self, task_id: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM agent_action_events WHERE task_id = ? ORDER BY seq", (task_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def approvals(self, task_id: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM action_approvals WHERE task_id = ? ORDER BY created_at", (task_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def pending_approvals(self) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM action_approvals WHERE decision = 'pending' AND expires_at > ? ORDER BY created_at",
            (self._now(),),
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
            decided = cur.rowcount == 1
            row = self._db.execute(
                "SELECT task_id, summary FROM action_approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        if decided and row is not None:
            audit.record(
                "approval",
                row["summary"],
                actor="user",
                args={"via": via},
                outcome="approved" if approved else "rejected",
                task_id=row["task_id"],
            )
        return decided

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


def import_legacy(store: AgentStore, old: Path) -> int:
    if not old.exists() or old.resolve() == Path(store.path).resolve():
        return 0
    moved = 0
    try:
        with store._lock:
            store._db.execute("ATTACH DATABASE ? AS legacy", (str(old),))
            try:
                for table in ("agent_tasks", "agent_action_events", "action_approvals"):
                    cur = store._db.execute(f"INSERT OR IGNORE INTO main.{table} SELECT * FROM legacy.{table}")
                    moved += max(cur.rowcount, 0)
            finally:
                store._db.execute("DETACH DATABASE legacy")
        old.rename(old.with_name(old.name + ".migrated"))
    except (sqlite3.DatabaseError, OSError):
        pass
    return moved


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
