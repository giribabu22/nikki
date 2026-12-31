from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from typing import Any, Optional

from nikki.core.db import Database, shared
from nikki.core.redact import is_secret_name, redact_sensitive, redact_text

_log = logging.getLogger(__name__)

COMPONENT = "audit"
_KEY_NAME = "audit_hmac_key"
_GENESIS = "0" * 64
_SECRET_KEYS = re.compile(r"pass(word)?|secret|token|otp|pin|cvv|card|api[_-]?key|auth|cookie", re.I)

MIGRATIONS = [
    """
    CREATE TABLE IF NOT EXISTS audit_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      ts REAL NOT NULL,
      actor TEXT NOT NULL,
      kind TEXT NOT NULL,
      name TEXT NOT NULL,
      risk TEXT,
      args TEXT,
      outcome TEXT,
      detail TEXT,
      task_id TEXT,
      prev_mac TEXT NOT NULL,
      mac TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
    CREATE INDEX IF NOT EXISTS idx_audit_task ON audit_log(task_id);
    """,
]

_FIELDS = ("ts", "actor", "kind", "name", "risk", "args", "outcome", "detail", "task_id")
_REDACTABLE = ("name", "args", "outcome", "detail")
FORGOTTEN = "[forgotten]"
_IDENTIFIER = re.compile(r"[\w.:-]+")


def load_key() -> bytes:
    try:
        from nikki.core import keystore

        existing = keystore.get_secret(_KEY_NAME)
        if existing:
            return bytes.fromhex(existing)
        fresh = secrets.token_hex(32)
        if keystore.set_secret(_KEY_NAME, fresh):
            return bytes.fromhex(fresh)
    except Exception as exc:
        _log.error("Audit HMAC key could not be loaded from keystore (%s); using ephemeral key for this session", type(exc).__name__)
    else:
        _log.error("Audit HMAC key could not be persisted in keystore; using ephemeral key for this session")
    return secrets.token_bytes(32)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[redacted]" if (_SECRET_KEYS.search(str(k)) or is_secret_name(str(k))) else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, tuple):
        return tuple(redact(v) for v in value)
    if isinstance(value, str):
        return redact_sensitive(redact_text(value))
    if isinstance(value, BaseException):
        return redact_sensitive(redact_text(str(value)))
    return value


def _clip(text: Optional[str], n: int) -> Optional[str]:
    if text is None:
        return None
    t = str(text)
    return t if len(t) <= n else t[: n - 1] + "…"


def _canonical(row: dict) -> str:
    return json.dumps({f: row.get(f) for f in _FIELDS}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _seal(key: bytes, prev_mac: str, row: dict) -> str:
    return hmac.new(key, (prev_mac + "|" + _canonical(row)).encode("utf-8"), hashlib.sha256).hexdigest()


class AuditLog:
    def __init__(self, db: Optional[Database] = None, key: Optional[bytes] = None) -> None:
        self.db = db or shared()
        self.key = key or load_key()
        self._lock = threading.Lock()
        self.db.ensure_schema(COMPONENT, MIGRATIONS)

    def record(
        self,
        kind: str,
        name: str,
        *,
        actor: str = "nikki",
        risk: Optional[str] = None,
        args: Any = None,
        outcome: Optional[str] = None,
        detail: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> int:
        row = {
            "ts": round(time.time(), 3),
            "actor": actor,
            "kind": kind,
            "name": _clip(redact(name), 200),
            "risk": risk,
            "args": _clip(json.dumps(redact(args), ensure_ascii=False, default=str), 2000) if args is not None else None,
            "outcome": _clip(redact(outcome), 200) if outcome is not None else None,
            "detail": _clip(redact(detail), 1000) if detail is not None else None,
            "task_id": task_id,
        }
        with self._lock, self.db.transaction() as conn:
            last = conn.execute("SELECT mac FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
            prev_mac = last["mac"] if last else _GENESIS
            mac = _seal(self.key, prev_mac, row)
            cur = conn.execute(
                "INSERT INTO audit_log (ts, actor, kind, name, risk, args, outcome, detail, task_id, prev_mac, mac) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*(row[f] for f in _FIELDS), prev_mac, mac),
            )
            return int(cur.lastrowid)

    def recent(self, limit: int = 50, task_id: Optional[str] = None) -> list[dict]:
        if task_id:
            return self.db.query(
                "SELECT * FROM audit_log WHERE task_id = ? ORDER BY id DESC LIMIT ?", (task_id, int(limit))
            )
        return self.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (int(limit),))

    def count(self) -> int:
        row = self.db.one("SELECT COUNT(*) AS n FROM audit_log")
        return int(row["n"]) if row else 0

    def redact_term(self, term: str, replacement: str = FORGOTTEN) -> list[int]:
        needle = str(term or "").strip()
        if len(needle) < 2:
            return []
        pattern = re.compile(re.escape(needle), re.IGNORECASE)
        return self._redact(
            lambda _row, _field, value: pattern.sub(replacement, value) if pattern.search(value) else value
        )

    def redact_all_text(self, since: Optional[float] = None) -> list[int]:
        def clean(row: dict, field: str, value: str) -> str:
            if field == "outcome" or (since is not None and float(row["ts"] or 0.0) < since):
                return value
            if field == "name" and row["kind"] not in ("approval", "task") and _IDENTIFIER.fullmatch(value):
                return value
            return json.dumps(FORGOTTEN) if field == "args" else FORGOTTEN

        return self._redact(clean)

    def _redact(self, clean) -> list[int]:
        changed: list[int] = []
        chain_ok, _bad = self.verify()
        with self._lock, self.db.transaction() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()]
            prev_mac = _GENESIS
            resealing = False
            for row in rows:
                edited = False
                for f in _REDACTABLE:
                    value = row.get(f)
                    if isinstance(value, str) and (cleaned := clean(row, f, value)) != value:
                        row[f] = cleaned
                        edited = True
                if edited:
                    changed.append(int(row["id"]))
                    resealing = chain_ok
                    if not chain_ok:
                        conn.execute(
                            "UPDATE audit_log SET name = ?, args = ?, outcome = ?, detail = ? WHERE id = ?",
                            (row["name"], row["args"], row["outcome"], row["detail"], row["id"]),
                        )
                        continue
                if resealing:
                    mac = _seal(self.key, prev_mac, row)
                    conn.execute(
                        "UPDATE audit_log SET name = ?, args = ?, outcome = ?, detail = ?, prev_mac = ?, mac = ? WHERE id = ?",
                        (row["name"], row["args"], row["outcome"], row["detail"], prev_mac, mac, row["id"]),
                    )
                    prev_mac = mac
                else:
                    prev_mac = row["mac"]
        if changed:
            self.record(
                "privacy", "forget_redaction", actor="user", risk="low", outcome="redacted",
                detail=f"{len(changed)} earlier audit entr{'y' if len(changed) == 1 else 'ies'} redacted on request",
            )
        return changed

    def verify(self) -> tuple[bool, Optional[int]]:
        prev_mac = _GENESIS
        for row in self.db.query("SELECT * FROM audit_log ORDER BY id"):
            if row["prev_mac"] != prev_mac or not hmac.compare_digest(row["mac"], _seal(self.key, prev_mac, row)):
                return False, int(row["id"])
            prev_mac = row["mac"]
        return True, None


_shared_log: Optional[AuditLog] = None
_shared_lock = threading.Lock()


def log() -> AuditLog:
    global _shared_log
    with _shared_lock:
        if _shared_log is None:
            _shared_log = AuditLog()
        return _shared_log


def record(kind: str, name: str, **fields: Any) -> Optional[int]:
    try:
        return log().record(kind, name, **fields)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.audit:233", _nikki_exc)
        return None


def reset_shared_for_tests(audit: Optional[AuditLog] = None) -> None:
    global _shared_log
    with _shared_lock:
        _shared_log = audit
