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
from typing import Any, Callable, Mapping, Optional

from nikki.agent.schemas import DESKTOP_EFFECTS
from nikki.core import audit
from nikki.core.db import Database
from nikki.core.db import shared as shared_database
from nikki.core.redact import redact_text

SCHEMA_VERSION = 4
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

_SCHEMA_V2 = """
ALTER TABLE agent_tasks ADD COLUMN project TEXT;
ALTER TABLE agent_tasks ADD COLUMN session_id TEXT;
ALTER TABLE agent_tasks ADD COLUMN checkpoint_json TEXT;
ALTER TABLE agent_tasks ADD COLUMN interrupted_reason TEXT;
ALTER TABLE agent_tasks ADD COLUMN last_activity_at REAL;
CREATE INDEX ix_tasks_status ON agent_tasks(status, updated_at);
"""

_SCHEMA_V3 = """
ALTER TABLE action_approvals ADD COLUMN tier TEXT;
ALTER TABLE action_approvals ADD COLUMN outcome TEXT;
ALTER TABLE action_approvals ADD COLUMN outcome_at REAL;
CREATE INDEX ix_approvals_open ON action_approvals(decision, consumed_at);
"""

_SCHEMA_V4 = """
CREATE TABLE IF NOT EXISTS app_sessions (
  session_key TEXT PRIMARY KEY,
  app_key TEXT NOT NULL,
  display_name TEXT NOT NULL DEFAULT '',
  process TEXT NOT NULL DEFAULT '',
  hwnd INTEGER NOT NULL DEFAULT 0,
  pid INTEGER NOT NULL DEFAULT 0,
  process_created_at REAL NOT NULL DEFAULT 0.0,
  title TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'background',
  last_task TEXT NOT NULL DEFAULT '',
  last_action TEXT NOT NULL DEFAULT '',
  document_hint TEXT NOT NULL DEFAULT '',
  artifacts_json TEXT NOT NULL DEFAULT '{}',
  steps_json TEXT NOT NULL DEFAULT '[]',
  opened_at REAL NOT NULL DEFAULT 0.0,
  updated_at REAL NOT NULL DEFAULT 0.0
);
CREATE INDEX IF NOT EXISTS ix_app_sessions_app ON app_sessions(app_key, updated_at);
"""

APPROVAL_STATES = (
    "pending", "approved", "denied", "cancelled", "expired", "revoked", "changed", "consumed", "completed", "failed",
)
_DECISION_STATES = {"rejected": "denied", "cancelled": "cancelled", "void": "cancelled", "expired": "expired",
                    "revoked": "revoked", "changed": "changed"}


def approval_state(row: Optional[dict], now: float) -> str:
    if not row:
        return "cancelled"
    decision = row.get("decision")
    if decision == "approved" and row.get("consumed_at") is not None:
        outcome = row.get("outcome")
        return outcome if outcome in ("completed", "failed") else "consumed"
    if decision in ("pending", "approved"):
        return decision if float(row.get("expires_at") or 0.0) > now else "expired"
    return _DECISION_STATES.get(str(decision), "cancelled")

_V1_TASK_COLUMNS = (
    "id, user_request, task_type, plan_json, status, result_summary, verdict, created_at, updated_at, completed_at"
)
_V1_APPROVAL_COLUMNS = (
    "id, task_id, action_id, action_hash, summary, decision, decided_via, expires_at, consumed_at, created_at"
)
_V1_COLUMNS = {"agent_tasks": _V1_TASK_COLUMNS, "action_approvals": _V1_APPROVAL_COLUMNS}
OPEN_STATUSES = (
    "created", "planning", "running", "paused", "waiting_approval", "waiting_user", "verifying",
    "interrupted", "recoverable",
)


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
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.store:114", _nikki_exc)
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
            self.database.ensure_schema(COMPONENT, [_SCHEMA_V1, _SCHEMA_V2, _SCHEMA_V3, _SCHEMA_V4])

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
        safe_request = redact_text(str(user_request)) if user_request is not None else ""
        with self._lock:
            self._db.execute(
                "INSERT INTO agent_tasks (id, user_request, task_type, plan_json, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (task_id, _clip(safe_request, 1000), task_type, canonical(plan) if plan is not None else None, status, now, now),
            )
        audit.record("task", _clip(safe_request, 200), actor="user", args={"type": task_type}, outcome="started", task_id=task_id)
        return task_id

    def update_task(self, task_id: str, **fields: Any) -> None:
        allowed = {"status", "result_summary", "verdict", "plan", "task_type", "project", "session_id",
                   "checkpoint", "interrupted_reason", "last_activity_at"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unknown task fields: {sorted(unknown)}")
        cols, vals = [], []
        for key, value in fields.items():
            if key in ("plan", "checkpoint"):
                cols.append(f"{key}_json = ?")
                vals.append(canonical(value) if key == "plan" or value is not None else None)
            elif key == "interrupted_reason":
                cols.append("interrupted_reason = ?")
                vals.append(_clip(redact_text(str(value)), 300) if value is not None else None)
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

    def load_checkpoint(self, task_id: str) -> dict:
        row = self._db.execute("SELECT checkpoint_json FROM agent_tasks WHERE id = ?", (task_id,)).fetchone()
        if not row or not row["checkpoint_json"]:
            return {}
        try:
            data = json.loads(row["checkpoint_json"])
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def list_open_tasks(self, limit: int = 30, statuses: tuple[str, ...] = OPEN_STATUSES) -> list[dict]:
        marks = ", ".join("?" for _ in statuses)
        rows = self._db.execute(
            f"SELECT * FROM agent_tasks WHERE status IN ({marks}) ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (*statuses, int(limit)),
        ).fetchall()
        return [dict(r) for r in rows]

    def swap_status(self, task_id: str, expected: tuple[str, ...], new: str, **fields: Any) -> bool:
        marks = ", ".join("?" for _ in expected)
        now = self._now()
        cols, vals = ["status = ?", "updated_at = ?"], [new, now]
        if new in ("completed", "failed", "cancelled"):
            cols.append("completed_at = ?")
            vals.append(now)
        for key in ("interrupted_reason", "last_activity_at"):
            if key in fields:
                cols.append(f"{key} = ?")
                value = fields[key]
                vals.append(_clip(redact_text(str(value)), 300) if key == "interrupted_reason" and value is not None else value)
        if "checkpoint" in fields:
            cols.append("checkpoint_json = ?")
            vals.append(canonical(fields["checkpoint"]))
        with self._lock:
            cur = self._db.execute(
                f"UPDATE agent_tasks SET {', '.join(cols)} WHERE id = ? AND status IN ({marks})",
                (*vals, task_id, *expected),
            )
            return cur.rowcount == 1

    def void_open_approvals(self, task_id: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "UPDATE action_approvals SET decision = 'void' WHERE task_id = ? AND consumed_at IS NULL"
                " AND decision IN ('pending', 'approved')",
                (task_id,),
            )
            return cur.rowcount

    def get_resumable_task(self, task_id: Optional[str] = None) -> Optional[dict]:
        if task_id:
            row = self.get_task(task_id)
            if row is None or row.get("status") == "completed":
                return None
        else:
            r = self._db.execute(
                "SELECT * FROM agent_tasks WHERE status IN ('paused', 'waiting_approval', 'waiting_user', 'running',"
                " 'planning', 'created', 'interrupted', 'recoverable')"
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

    def review_event(self, event_id: str, note: str = "") -> bool:
        with self.database.transaction() as conn:
            row = conn.execute("SELECT tool_name, status, result_summary FROM agent_action_events WHERE id = ?",
                               (event_id,)).fetchone()
            if not row or row["tool_name"] not in DESKTOP_EFFECTS or row["status"] not in (
                    "executing", "requires_verification", "partially_succeeded", "timed_out"):
                return False
            summary = _clip(redact_text(f"{row['result_summary'] or ''} {note}".strip()))
            conn.execute("UPDATE agent_action_events SET status = 'reviewed', result_summary = ? WHERE id = ?",
                         (summary, event_id))
        return True

    def reserve_event(self, event_id: str, guarded: bool) -> list[str]:
        """Claim before invoking a tool. Interrupted executions remain reserved on restart."""
        with self.database.transaction() as conn:
            row = conn.execute("SELECT * FROM agent_action_events WHERE id = ?", (event_id,)).fetchone()
            if not row or row["status"] != "started":
                raise ValueError("Action event is missing or already claimed")
            if row["tool_name"] in DESKTOP_EFFECTS:
                unresolved = [item["id"] for item in conn.execute(
                    "SELECT id, tool_name FROM agent_action_events WHERE task_id=? "
                    "AND status IN ('executing','requires_verification','partially_succeeded','timed_out') ORDER BY seq",
                    (row["task_id"],),
                ) if item["tool_name"] in DESKTOP_EFFECTS]
                if unresolved:
                    return unresolved
                if not guarded:
                    conn.execute("UPDATE agent_action_events SET status='executing' WHERE id=?", (event_id,))
                    return []
            earlier = conn.execute(
                "SELECT id, seq FROM agent_action_events WHERE task_id=? AND adapter=? AND arguments_hash=? "
                "AND id != ? AND status IN ('executing','done','failed','requires_verification',"
                "'partially_succeeded','timed_out') ORDER BY seq",
                (row["task_id"], row["adapter"], row["arguments_hash"], event_id),
            ).fetchall()
            prior = [item["id"] for item in earlier]
            if prior and row["tool_name"] in DESKTOP_EFFECTS and any(
                item["tool_name"] in DESKTOP_EFFECTS for item in conn.execute(
                    "SELECT tool_name FROM agent_action_events WHERE task_id=? AND seq>? AND seq<? "
                    "AND status='done' AND arguments_hash != ?",
                    (row["task_id"], earlier[-1]["seq"], row["seq"], row["arguments_hash"]),
                )
            ):
                prior = []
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

    def create_approval(
        self, task_id: str, action_id: str, action_hash: str, summary: str, ttl_s: float, tier: str = ""
    ) -> str:
        approval_id = uuid.uuid4().hex
        now = self._now()
        safe_summary = redact_text(str(summary)) if summary is not None else ""
        with self._lock:
            self._db.execute(
                "INSERT INTO action_approvals (id, task_id, action_id, action_hash, summary, decision, expires_at,"
                " created_at, tier) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
                (approval_id, task_id, action_id, action_hash, _clip(safe_summary, 500), now + float(ttl_s), now,
                 str(tier or "") or None),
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

    def revoke_open_approvals(self, decision: str = "revoked", reason: str = "") -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, task_id, summary FROM action_approvals WHERE consumed_at IS NULL"
                " AND decision IN ('pending', 'approved')"
            ).fetchall()
            voided = []
            for row in rows:
                cur = self._db.execute(
                    "UPDATE action_approvals SET decision = ? WHERE id = ? AND consumed_at IS NULL"
                    " AND decision IN ('pending', 'approved')",
                    (decision, row["id"]),
                )
                if cur.rowcount == 1:
                    voided.append((row["id"], row["task_id"], row["summary"]))
        for approval_id, task_id, summary in voided:
            audit.record("approval", summary, actor="system", args={"reason": _clip(reason, 120) or decision},
                         outcome=decision, task_id=task_id)
        return [v[0] for v in voided]

    def finish_approval(self, approval_id: str, outcome: str) -> bool:
        if outcome not in ("completed", "failed"):
            raise ValueError(f"unknown approval outcome: {outcome!r}")
        with self._lock:
            cur = self._db.execute(
                "UPDATE action_approvals SET outcome = ?, outcome_at = ? WHERE id = ? AND decision = 'approved'"
                " AND consumed_at IS NOT NULL AND outcome IS NULL",
                (outcome, self._now(), approval_id),
            )
            return cur.rowcount == 1

    def approval_state(self, approval_id: str) -> str:
        return approval_state(self.get_approval(approval_id), self._now())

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


    def forget_tasks(self, term: Optional[str] = None, since: Optional[float] = None, keep: str = "") -> int:
        needle = None if term is None else term.strip().lower()
        if needle == "":
            return 0
        live = ("created", "planning", "running", "verifying", "waiting_approval", "waiting_user")
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM agent_tasks").fetchall()]
            gone = []
            for row in rows:
                if row["id"] == keep or (row["task_type"] != "work" and row["status"] in live):
                    continue
                if since is not None and float(row["created_at"] or 0.0) < since:
                    continue
                if needle is not None:
                    parts = [row.get(c) for c in ("user_request", "result_summary", "project", "interrupted_reason")]
                    for column in ("plan_json", "checkpoint_json"):
                        try:
                            parts.append(json.dumps(json.loads(row.get(column) or "null"), ensure_ascii=False))
                        except ValueError:
                            parts.append(row.get(column))
                    parts += [r[0] for r in self._db.execute(
                        "SELECT coalesce(result_summary, '') || ' ' || coalesce(error_message, '')"
                        " FROM agent_action_events WHERE task_id = ?"
                        " UNION ALL SELECT summary FROM action_approvals WHERE task_id = ?", (row["id"], row["id"]))]
                    if needle not in " ".join(str(p) for p in parts if p).lower():
                        continue
                gone.append(row["id"])
            for task_id in gone:
                self._db.execute("DELETE FROM agent_tasks WHERE id = ?", (task_id,))
        return len(gone)

    def upsert_app_session(self, session_key: str, data: Mapping[str, Any]) -> None:
        key = str(session_key or "").strip()
        app_key = str(data.get("app_key") or "").strip()
        if not key or not app_key:
            return
        with self._lock:
            self._db.execute(
                "INSERT INTO app_sessions (session_key, app_key, display_name, process, hwnd, pid,"
                " process_created_at, title, status, last_task, last_action, document_hint,"
                " artifacts_json, steps_json, opened_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(session_key) DO UPDATE SET"
                " app_key=excluded.app_key, display_name=excluded.display_name, process=excluded.process,"
                " hwnd=excluded.hwnd, pid=excluded.pid, process_created_at=excluded.process_created_at,"
                " title=excluded.title, status=excluded.status, last_task=excluded.last_task,"
                " last_action=excluded.last_action, document_hint=excluded.document_hint,"
                " artifacts_json=excluded.artifacts_json, steps_json=excluded.steps_json,"
                " opened_at=excluded.opened_at, updated_at=excluded.updated_at",
                (
                    _clip(key, 120),
                    _clip(app_key, 80),
                    _clip(str(data.get("display_name") or ""), 80),
                    _clip(str(data.get("process") or ""), 120),
                    int(data.get("hwnd") or 0),
                    int(data.get("pid") or 0),
                    float(data.get("process_created_at") or 0.0),
                    _clip(redact_text(str(data.get("title") or "")), 200),
                    _clip(str(data.get("status") or "background"), 32),
                    _clip(redact_text(str(data.get("last_task") or "")), 200),
                    _clip(str(data.get("last_action") or ""), 80),
                    _clip(redact_text(str(data.get("document_hint") or "")), 240),
                    canonical(data.get("artifacts") or {}),
                    canonical(list(data.get("steps") or ())[-12:]),
                    float(data.get("opened_at") or self._now()),
                    float(data.get("updated_at") or self._now()),
                ),
            )

    def list_app_sessions(self, limit: int = 24) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT session_key, app_key, display_name, process, hwnd, pid, process_created_at,"
                " title, status, last_task, last_action, document_hint, artifacts_json, steps_json,"
                " opened_at, updated_at FROM app_sessions ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                artifacts = json.loads(r[12] or "{}")
            except ValueError:
                artifacts = {}
            try:
                steps = json.loads(r[13] or "[]")
            except ValueError:
                steps = []
            out.append({
                "session_key": r[0],
                "app_key": r[1],
                "display_name": r[2],
                "process": r[3],
                "hwnd": int(r[4] or 0),
                "pid": int(r[5] or 0),
                "process_created_at": float(r[6] or 0.0),
                "title": r[7],
                "status": r[8],
                "last_task": r[9],
                "last_action": r[10],
                "document_hint": r[11],
                "artifacts": artifacts if isinstance(artifacts, dict) else {},
                "steps": steps if isinstance(steps, list) else [],
                "opened_at": float(r[14] or 0.0),
                "updated_at": float(r[15] or 0.0),
            })
        return out

    def delete_app_session(self, session_key: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM app_sessions WHERE session_key = ?", (str(session_key or ""),))


def import_legacy(store: AgentStore, old: Path) -> int:
    if not old.exists() or old.resolve() == Path(store.path).resolve():
        return 0
    moved = 0
    try:
        with store._lock:
            store._db.execute("ATTACH DATABASE ? AS legacy", (str(old),))
            try:
                for table in ("agent_tasks", "agent_action_events", "action_approvals"):
                    cols = _V1_COLUMNS.get(table, "*")
                    target = f"main.{table} ({cols})" if table in _V1_COLUMNS else f"main.{table}"
                    cur = store._db.execute(f"INSERT OR IGNORE INTO {target} SELECT {cols} FROM legacy.{table}")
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
