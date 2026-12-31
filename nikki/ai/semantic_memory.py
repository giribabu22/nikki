"""Semantic memory (Phase 6 of the Character 2.0 plan): "facts Nikki has
learned" -- "user likes X", "user works with Y", "user prefers Z" -- kept
distinct from habit memory (nikki/ai/memory.py, repeated *behavior* patterns
like "VS Code around 9am") and relationship memory (nikki/
relationship_memory.py, one-time milestones). A fact is a (subject,
predicate, value) triple plus the shared MemoryRecord safeguards
(nikki/ai/memory_record.py): source, confidence, importance, created_at,
last_used_at.

Facts were originally explicitly told only -- parse_remember_command() is a
small, deterministic keyword parser (not real NLU) for "remember that I
like pizza" -> predicate "likes", value "pizza"; anything that doesn't
match a known verb still gets stored as a generic "note" fact rather than
silently dropped, so "remember" never just fails quietly.

extract_passive_facts() (Character 2.0 Phase 6 gap-fill) widens this to
ordinary conversation -- "my name is Alex", "I work at Google" -- without
an explicit "remember that" prefix. Deliberately narrow and regex-based
(a small, high-precision pattern set, no LLM call) rather than general
NLU: a missed fact is harmless, a false positive (storing "tired" as a
fact from "I'm so tired today") is the failure mode worth avoiding, so
patterns are limited to a handful of stable self-disclosure shapes (name/
job/location/pet), not open-ended "I'm X" mood statements. Gated behind
passive_memory_enabled() (default OFF, same NIKKI_*=true opt-in pattern as
NIKKI_APP_AWARENESS/NIKKI_PRESENCE_SCAN) since silently learning facts the
user never explicitly asked to be remembered is more privacy-sensitive
than the explicit command.
"""
from __future__ import annotations

import os
import re
import threading
import time
import uuid
from pathlib import Path

from nikki.core import debug_log
from nikki.core.config import DATA_DIR
from nikki.core.db import Database, ensure_memory_schema, mark_migrated, resolve_store_db
from nikki.core.memory_fts import memory_transaction
from nikki.ai.memory_record import MemoryRecord, is_stale
from nikki.ai.memory_reconcile import (
    EXPLICIT_SOURCES,
    RETRACT,
    USE_FAMILY,
    Changes,
    Resolution,
    canon,
    classify_memory,
    describe_day,
    describe_when,
    detect_category,
    is_active,
    plan_delete,
    plan_expire,
    plan_learn,
    plan_resolve,
    relevant_predicates,
    shape,
    slot_category,
)
from nikki.core.save import append_jsonl, load_jsonl, save_jsonl_atomic

SEMANTIC_MEMORY_FILE = DATA_DIR / "semantic_memory.json"

_PASSIVE_MEMORY_ENV = "NIKKI_PASSIVE_MEMORY"

_DEFAULT_MAX_UNUSED_S = 180 * 86400

_VERB_PREDICATES = (
    (("decided to", "decided on", "chose", "went with", "picked", "settled on"), "decision"),
    (("learned that", "learned", "found out that"), "lesson"),
    (("dislike", "hate", "can't stand", "don't like"), "dislikes"),
    (("like", "love", "enjoy"), "likes"),
    (("work with", "work on", "use", "using", "working with", "working on"), "works_with"),
    (("prefer",), "prefers"),
)
_LEADING_CUES = re.compile(
    r"^(?:(?:actually|correction|no wait|sorry|now|from now on|these days|nowadays|going forward|instead|also|in addition|besides|always)\b[,:]?\s*)+",
    re.I,
)
_LEAD_TASK_TEMP = re.compile(
    r"^(?P<temp>for (?:this|the) (?:particular |current |one )?(?:task|run)|this time(?: only)?)\b[,:]?\s*",
    re.I,
)
_PREFERRED_RE = re.compile(r"^(?:my\s+)?preferred\s+(?P<cat>[\w ]{1,30}?)\s+(?:is|are)\s+(?P<val>.+)$", re.I)
_SELF_PREFIX = re.compile(r"^(?:i'm|i am|we're|we are)\s+(?=using\b|working with\b|working on\b)", re.I)
_SWITCH = re.compile(
    r"^(?:(?:we|i|they)\s+)?(?:have |'ve )?(?:switched|moved|changed|migrated|upgraded|updated|downgraded)"
    r"(?:\s+(?:over|the\s+\w+|my\s+\w+|our\s+\w+))?(?: from (?P<old>.+?))? to (?P<new>.+)$",
    re.I,
)
_RETRACT_PHRASE = re.compile(
    r"^(?:(?:no longer|stopped|quit)\s+(?P<v1>use|using|like|liking|prefer|preferring|work with|working with|drink|"
    r"drinking|eat|eating|play|playing|watch|watching|listen to|listening to)\s+(?P<w1>.+?)(?:\s+any ?more)?"
    r"|(?:don't|do not)\s+(?P<v2>use|like|prefer|work with|drink|eat|play|watch|listen to)\s+(?P<w2>.+?)\s+any ?more)$",
    re.I,
)
_BASE_VERB = {
    "using": "use", "liking": "like", "preferring": "prefer", "working with": "work with", "drinking": "drink",
    "eating": "eat", "playing": "play", "watching": "watch", "listening to": "listen to",
}
_COLUMNS = (
    "id", "kind", "subject", "predicate", "value", "value_norm", "content", "status", "confidence", "importance",
    "source", "evidence", "created_at", "updated_at", "last_used_at", "expires_at", "slot", "scope",
    "superseded_by", "superseded_at", "change_reason", "conflicts_with",
)
_UPDATABLE = frozenset(_COLUMNS) - {"id", "kind", "subject", "created_at"}
_FACT_COLUMNS = (
    "id, subject, predicate, value, content, source, confidence, importance, evidence, created_at, updated_at, last_used_at, "
    "status, slot, scope, expires_at, conflicts_with"
)
_PLAN_COLUMNS = (
    "id, subject, predicate, value, value_norm, status, confidence, importance, source, evidence, "
    "created_at, updated_at, slot, expires_at, superseded_by, conflicts_with"
)
_VERBS = {
    "likes": "like",
    "dislikes": "dislike",
    "works_with": "work with",
    "prefers": "prefer",
    "note": "told me about",
    "no_longer": "no longer",
    "name": "go by",
    "lives_in": "live in",
    "works_at": "work at",
    "job": "work as",
    "from": "are from",
}
_CORRECTION_LEAD = re.compile(r"^(?:no,? )?(?:that's wrong|that is wrong|correction)\b")
_STANDING = frozenset({"prefers", "dislikes", "works_with", "decision", "likes", "note"})


def parse_remember_command(text: str) -> tuple[str, str] | None:
    """"remember that I like pizza" -> ("likes", "pizza"); returns None only
    when the text isn't shaped like a "remember that I ..." statement at
    all (no trigger phrase found) -- an unrecognized verb still yields a
    ("note", ...) fact rather than None, so a genuine "remember that ..."
    request is never silently discarded just for phrasing Nikki doesn't
    have a specific predicate for."""
    text_l = text.lower()
    marker = "remember that i "
    idx = text_l.find(marker)
    if idx == -1:
        marker = "remember that "
        idx = text_l.find(marker)
    if idx == -1:
        return None
    rest = text[idx + len(marker) :].strip(" .!?")
    if not rest or rest.lower() == "i":
        return None
    rest = _LEADING_CUES.sub("", rest)
    lead_temp = ""
    m_temp = _LEAD_TASK_TEMP.match(rest)
    if m_temp:
        lead_temp = m_temp.group("temp").strip()
        rest = rest[m_temp.end():].strip()
    if rest.lower().startswith("i "):
        rest = rest[2:]
    rest = _SELF_PREFIX.sub("", rest).strip()
    if not rest:
        return None
    retract = _RETRACT_PHRASE.match(rest)
    if retract:
        verb = (retract.group("v1") or retract.group("v2")).lower()
        return RETRACT, f"{_BASE_VERB.get(verb, verb)} {(retract.group('w1') or retract.group('w2')).strip()}"
    switch = _SWITCH.match(rest)
    if switch:
        new = switch.group("new").strip()
        val = f"{new} instead of {switch.group('old').strip()}" if switch.group("old") else new
        return "prefers", f"{val} {lead_temp}".strip() if lead_temp else val
    pref = _PREFERRED_RE.match(rest)
    if pref:
        cat = pref.group("cat").strip().lower()
        val = pref.group("val").strip()
        if detect_category(val) != cat:
            val = f"{val} as my {cat}"
        return "prefers", f"{val} {lead_temp}".strip() if lead_temp else val
    rest_l = rest.lower()
    for keywords, predicate in _VERB_PREDICATES:
        for kw in keywords:
            if rest_l.startswith(kw + " "):
                val = rest[len(kw) + 1 :].strip()
                return predicate, f"{val} {lead_temp}".strip() if lead_temp else val
    return "note", f"{rest} {lead_temp}".strip() if lead_temp else rest


def passive_memory_enabled() -> bool:
    """Opt-in gate for extract_passive_facts (same NIKKI_*=true, default-OFF
    pattern as context.app_awareness_enabled()/presence.scan_enabled()) --
    silently storing facts the user didn't explicitly ask to be remembered
    is more privacy-sensitive than the explicit "remember that..." command,
    so this stays off unless the user turns it on."""
    return os.getenv(_PASSIVE_MEMORY_ENV, "false").strip().lower() == "true"


_PASSIVE_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bmy name is ([a-z][\w' -]{1,40})", re.I), "name"),
    (re.compile(r"\bi'?m called ([a-z][\w' -]{1,40})", re.I), "name"),
    (re.compile(r"\bi work at ([\w' &.-]{1,60})", re.I), "works_at"),
    (re.compile(r"\bi work as (?:an? )?([\w' -]{1,60})", re.I), "job"),
    (re.compile(r"\bmy job is ([\w' -]{1,60})", re.I), "job"),
    (re.compile(r"\bi live in ([\w' -]{1,60})", re.I), "lives_in"),
    (re.compile(r"\bi'?m from ([\w' -]{1,60})", re.I), "from"),
    (re.compile(r"\bmy birthday is ([\w' ,.-]{1,40})", re.I), "birthday"),
    (re.compile(r"\bmy (?:dog|cat|pet)'s name is ([\w' -]{1,40})", re.I), "pet_name"),
    (re.compile(r"\bmy (?:dog|cat|pet) is named ([\w' -]{1,40})", re.I), "pet_name"),
)
_PASSIVE_REASONED: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:i|we)(?:'ve)? decided to ([\w' ,-]{3,140})", re.I), "decision"),
    (re.compile(r"\bi(?:'ll| will) go with ([\w' ,-]{3,140})", re.I), "decision"),
    (re.compile(r"\b(?:i|we) learned (?:that )?([\w' ,-]{3,140})", re.I), "lesson"),
)
_CLAUSE_BREAKS = (" and ", " but ", " so ", " because ", " which ", " who ")


def _clean_value(raw: str) -> str:
    value = raw.strip()
    for ch in ".,;!?":
        idx = value.find(ch)
        if idx != -1:
            value = value[:idx]
    lowered = value.lower()
    for brk in _CLAUSE_BREAKS:
        idx = lowered.find(brk)
        if idx != -1:
            value = value[:idx]
            lowered = value.lower()
    return value.strip()


def extract_passive_facts(text: str) -> list[tuple[str, str]]:
    """Best-effort (predicate, value) pairs found in ordinary conversation
    text, matched against _PASSIVE_PATTERNS. Pure -- callers decide whether
    passive_memory_enabled() and whether/how to store the result. Skips
    text containing the explicit-command trigger phrase ("remember that")
    so "remember that I work at Google" isn't double-counted against the
    passive "i work at" pattern -- a bare "remember" elsewhere in the
    sentence (e.g. "do you remember what I do?") doesn't suppress it."""
    if "remember that" in text.lower() or _CORRECTION_LEAD.match(text.strip().lower()):
        return []
    found: list[tuple[str, str]] = []
    for pattern, predicate in _PASSIVE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        value = _clean_value(match.group(1))
        if value and value.lower() not in ("i", "me", "my"):
            found.append((predicate, value))
    for pattern, predicate in _PASSIVE_REASONED:
        match = pattern.search(text)
        if match:
            value = match.group(1).strip(" ,")
            if value:
                found.append((predicate, value))
    return found


def _embed_model_name() -> str:
    from nikki.mind import embed, embed_model

    if embed._custom is None:
        return "hashed"
    if embed._custom is embed_model.embed_text:
        return "all-MiniLM-L6-v2"
    return "custom"


def _fact_vector_text(predicate: str, value: str) -> str:
    return f"{predicate.replace('_', ' ')}: {value}"


def _upsert_vector(conn, memory_id: str, text: str, ts: float) -> None:
    try:
        import numpy as np
        from nikki.mind import embed

        vec = np.asarray(embed.embed(text), dtype=np.float32)
        if vec.ndim == 1 and vec.size > 0:
            conn.execute(
                "INSERT INTO memory_vectors (memory_id, model, dim, vec, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(memory_id) DO UPDATE SET model=excluded.model, dim=excluded.dim, "
                "vec=excluded.vec, updated_at=excluded.updated_at",
                (memory_id, _embed_model_name(), int(vec.size), vec.tobytes(), ts),
            )
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.semantic_memory:287", _nikki_exc)


def _row_to_fact(row: dict, history: bool = False) -> dict:
    created = float(row.get("created_at") or 0.0)
    fact = {
        "id": row.get("id"),
        "subject": row["subject"],
        "predicate": row["predicate"],
        "value": row["value"],
        "content": row.get("content") or f"{row['subject']} {row['predicate']} {row['value']}",
        "source": row.get("source") or "voice",
        "confidence": float(row["confidence"]) if row.get("confidence") is not None else 1.0,
        "importance": float(row["importance"]) if row.get("importance") is not None else 0.6,
        "evidence": row.get("evidence"),
        "created_at": created,
        "updated_at": float(row["updated_at"]) if row.get("updated_at") is not None else created,
        "last_used_at": float(row["last_used_at"]) if row.get("last_used_at") is not None else created,
        "status": row.get("status") or "confirmed",
        "slot": row.get("slot") or "",
        "scope": row.get("scope") or "",
        "expires_at": float(row["expires_at"]) if row.get("expires_at") is not None else None,
        "conflicts_with": row.get("conflicts_with"),
    }
    if history:
        fact["superseded_by"] = row.get("superseded_by")
        fact["superseded_at"] = float(row["superseded_at"]) if row.get("superseded_at") is not None else None
        fact["change_reason"] = row.get("change_reason")
    fact["category"] = classify_memory({**row, **fact})
    return fact


def _normalized(entry: dict) -> dict:
    row = dict(entry)
    value = str(row.get("value", "")).strip()
    found = shape(str(row["predicate"]), value)
    created = float(row.get("created_at") or time.time())
    row["value"] = value
    row.setdefault("id", uuid.uuid4().hex)
    row.setdefault("kind", "fact")
    row.setdefault("value_norm", value.lower())
    row.setdefault("content", f"{row['subject']} {row['predicate']} {value}")
    row.setdefault("source", "voice")
    row.setdefault("confidence", 1.0)
    row.setdefault("importance", 0.5)
    row.setdefault("created_at", created)
    row.setdefault("last_used_at", created)
    row.setdefault("updated_at", row.get("last_used_at") or created)
    row.setdefault("status", "confirmed")
    row.setdefault("evidence", None)
    row.setdefault("expires_at", None)
    if row.get("slot") is None or (not row["slot"] and found.slot):
        row["slot"] = found.slot
        if not row.get("scope"):
            row["scope"] = found.scope
    if row.get("scope") is None:
        row["scope"] = found.scope
    for key in ("superseded_by", "superseded_at", "change_reason", "conflicts_with"):
        row.setdefault(key, None)
    return row


def _apply_db(conn, changes: Changes) -> None:
    if changes.insert is not None:
        row = changes.insert
        conn.execute(
            f"INSERT INTO memories ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))})",
            tuple(row.get(c) for c in _COLUMNS),
        )
        _upsert_vector(conn, row["id"], _fact_vector_text(row["predicate"], row["value"]), float(row["created_at"]))
    for row_id, fields in changes.updates.items():
        names = [k for k in fields if k in _UPDATABLE]
        if names:
            conn.execute(
                f"UPDATE memories SET {', '.join(f'{k} = ?' for k in names)} WHERE id = ?",
                (*(fields[k] for k in names), row_id),
            )
    if changes.deletes:
        conn.executemany("DELETE FROM memories WHERE id = ?", [(i,) for i in changes.deletes])


def fact_label(fact: dict) -> str:
    label = str(fact["predicate"]).replace("_", " ")
    category = slot_category(fact.get("slot"))
    return f"{label} ({category.replace('_', ' ')})" if category else label


def _guessed(fact: dict) -> bool:
    status = fact.get("status") or "confirmed"
    return status == "proposed" or (status == "disputed" and fact.get("source", "voice") not in EXPLICIT_SOURCES)


def fact_line(fact: dict, by_id: dict | None = None, now: float | None = None) -> str:
    line = f"{fact_label(fact)}: {fact['value']}"
    notes = []
    status = fact.get("status") or "confirmed"
    if _guessed(fact):
        notes.append("inferred, not confirmed")
    if status == "disputed":
        older = (by_id or {}).get(fact.get("conflicts_with"))
        notes.append(f"not settled, they also said {older['value']}" if older else "not settled")
    if fact.get("expires_at"):
        notes.append(f"temporary, until {describe_when(fact['expires_at'], now)}")
    return f"{line} ({'; '.join(notes)})" if notes else line


def history_line(entry: dict, labelled: bool = True) -> str:
    when = describe_day(entry.get("ended_at"))
    reason = entry.get("change_reason") or ""
    newer = entry.get("replaced_by")
    if not entry.get("superseded_by"):
        tail = f"temporary, ended {when}"
    elif reason == "correction":
        tail = f"wrong, corrected to {newer} {when}" if newer else f"wrong, corrected {when}"
    elif reason == "retracted":
        tail = f"no longer true since {when}"
    elif reason in ("user_kept_older", "less_reliable"):
        tail = f"not accepted, kept {newer}" if newer else "not accepted"
    else:
        tail = f"earlier, changed to {newer} {when}" if newer else f"earlier, until {when}"
    label = fact_label(entry) if labelled else str(entry["predicate"]).replace("_", " ")
    return f"{label}: {entry['value']} ({tail})"


def _phrases(facts: list[dict], by_id: dict) -> str:
    groups: dict[str, list[str]] = {}
    for f in facts:
        value = f["value"]
        if f.get("status") == "disputed":
            older = by_id.get(f.get("conflicts_with"))
            value = f"{value} (or is it still {older['value']}?)" if older else value
        if f.get("expires_at"):
            value = f"{value} for now"
        groups.setdefault(f["predicate"], []).append(value)
    return "; ".join(f"you {_VERBS.get(p, p)} {', '.join(values)}" for p, values in groups.items())


class SemanticMemoryStore:
    def __init__(self, path: Path | str | None = None, db: Database | None = None) -> None:
        default_file = Path(SEMANTIC_MEMORY_FILE)
        self._path = Path(path) if path is not None else default_file
        self._lock = threading.Lock()
        self._imported_legacy = False
        use_default_db = path is None or self._path.resolve() == default_file.resolve()
        self._db = resolve_store_db(db, use_default_db)
        if self._db is not None:
            ensure_memory_schema(self._db)
            self._facts: list[dict] = []
        else:
            self._facts = [_normalized(e) for e in self._load()]

    def prepare_recall(self) -> None:
        """Finish lazy migration before searching SQLite without listing the store."""
        with self._lock:
            self._ensure_imported_locked()

    def _ensure_imported_locked(self) -> None:
        if self._db is None or self._imported_legacy:
            return
        if self._path.exists():
            entries = [_normalized(e) for e in self._load()]
            if entries:
                with memory_transaction(self._db) as conn:
                    for entry in entries:
                        if not entry["value"]:
                            continue
                        existing = conn.execute(
                            "SELECT id FROM memories WHERE kind = 'fact' AND (id = ? OR (? AND superseded_by IS NULL "
                            "AND subject = ? AND predicate = ? AND value_norm = ?))",
                            (
                                entry["id"], entry.get("superseded_by") is None, entry["subject"],
                                entry["predicate"], entry["value"].lower(),
                            ),
                        ).fetchone()
                        if existing is not None:
                            continue
                        record = MemoryRecord.from_dict(entry)
                        row = {
                            **entry,
                            "kind": "fact",
                            "value_norm": entry["value"].lower(),
                            "content": record.content,
                            "importance": record.importance,
                            "updated_at": record.last_used_at or record.created_at,
                            "last_used_at": record.last_used_at,
                        }
                        _apply_db(conn, Changes(insert=row))
            mark_migrated(self._path)
        pending = self._db.query(
            "SELECT id, predicate, value, slot FROM memories WHERE kind = 'fact' AND (slot IS NULL OR slot = '')"
        )
        reslotted = []
        for row in pending:
            found = shape(str(row["predicate"]), str(row["value"]))
            if row.get("slot") is None or found.slot:
                reslotted.append((found.slot, found.scope, row["id"]))
        if reslotted:
            with memory_transaction(self._db) as conn:
                conn.executemany("UPDATE memories SET slot = ?, scope = ? WHERE id = ?", reslotted)
        self._imported_legacy = True

    def _load(self) -> list[dict]:
        data = load_jsonl(self._path, [])
        facts = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            if "subject" not in entry or "predicate" not in entry or "value" not in entry:
                continue
            facts.append(entry)
        return facts

    def _save(self, rows: list[dict] | None = None) -> None:
        """Full rewrite -- only for operations that touch/remove existing
        facts. A genuinely new fact appends instead; see remember()."""
        save_jsonl_atomic(self._path, self._facts if rows is None else rows)

    def _apply_json(self, changes: Changes) -> None:
        next_facts = [dict(f) for f in self._facts]
        if changes.deletes:
            next_facts = [f for f in next_facts if f["id"] not in changes.deletes]
        if changes.updates:
            by_id = {f["id"]: f for f in next_facts}
            for row_id, fields in changes.updates.items():
                if row_id in by_id:
                    by_id[row_id].update(fields)
        if changes.insert is not None:
            next_facts.append(dict(changes.insert))
        if changes.rewrites:
            self._save(next_facts)
        elif changes.insert is not None:
            append_jsonl(self._path, changes.insert)
        self._facts = next_facts

    def _db_rows(self, conn, subject: str | None) -> list[dict]:
        if subject is None:
            cursor = conn.execute("SELECT * FROM memories WHERE kind = 'fact' ORDER BY rowid ASC")
        else:
            cursor = conn.execute(
                "SELECT * FROM memories WHERE kind = 'fact' AND subject = ? ORDER BY rowid ASC", (subject,)
            )
        return [dict(r) for r in cursor.fetchall()]

    def _mutate(self, subject: str | None, plan, predicates: frozenset[str] | None = None):
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                with memory_transaction(self._db) as conn:
                    if predicates is None:
                        rows = self._db_rows(conn, subject)
                    else:
                        marks = ", ".join("?" * len(predicates))
                        rows = [
                            dict(r)
                            for r in conn.execute(
                                f"SELECT {_PLAN_COLUMNS} FROM memories WHERE kind = 'fact' AND subject = ? "
                                f"AND superseded_by IS NULL AND predicate IN ({marks}) ORDER BY rowid ASC",
                                (subject, *sorted(predicates)),
                            ).fetchall()
                        ]
                    result, changes = plan(rows)
                    _apply_db(conn, changes)
                return result
            rows = [
                f for f in self._facts
                if (subject is None or f["subject"] == subject)
                and (predicates is None or (f["predicate"] in predicates and not f.get("superseded_by")))
            ]
            result, changes = plan(rows)
            self._apply_json(changes)
            return result

    def _rows(self, subject: str | None) -> list[dict]:
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                if subject is None:
                    return self._db.query("SELECT * FROM memories WHERE kind = 'fact' ORDER BY rowid ASC")
                return self._db.query(
                    "SELECT * FROM memories WHERE kind = 'fact' AND subject = ? ORDER BY rowid ASC", (subject,)
                )
            return [dict(f) for f in self._facts if subject is None or f["subject"] == subject]

    def learn(
        self,
        predicate: str,
        value: str,
        subject: str = "user",
        source: str = "voice",
        confidence: float = 1.0,
        importance: float = 0.6,
        now: float | None = None,
        said: str | None = None,
        correction: bool = False,
    ) -> Resolution:
        from nikki.core.redact import sensitive_kind

        label = str(predicate).replace("_", " ")
        if sensitive_kind(f"{label} is {value}") or sensitive_kind(str(value)) or (said and sensitive_kind(said)):
            debug_log.log("memory", action="semantic_refused_sensitive", subject=subject, predicate=predicate)
            return Resolution("blank", predicate=predicate)
        ts = now if now is not None else time.time()
        resolution = self._mutate(
            subject,
            lambda rows: plan_learn(
                rows, predicate, value, subject=subject, source=source, confidence=confidence,
                importance=importance, said=said, correction=correction, now=ts,
            ),
            relevant_predicates(predicate),
        )
        if resolution.outcome != "blank" and resolution.outcome != "duplicate":
            debug_log.log(
                "memory", action="semantic_remember", subject=subject, predicate=predicate,
                value=resolution.value, outcome=resolution.outcome,
            )
        return resolution

    def remember(
        self,
        predicate: str,
        value: str,
        subject: str = "user",
        source: str = "voice",
        confidence: float = 1.0,
        importance: float = 0.6,
        now: float | None = None,
        said: str | None = None,
    ) -> bool:
        """Adds a new fact, or refreshes (touches) an identical existing one
        instead of duplicating it. Returns True for a genuinely new fact."""
        return self.learn(predicate, value, subject, source, confidence, importance, now, said).stored

    def correct(self, predicate: str, value: str, subject: str = "user", said: str | None = None) -> Resolution:
        return self.learn(predicate, value, subject, source="correction", said=said, correction=True)

    def resolve_conflict(self, fact_id: str, choice: str, subject: str = "user") -> tuple[str, str] | None:
        return self._mutate(subject, lambda rows: plan_resolve(rows, fact_id, choice))

    def end_latest_preference(
        self, subject: str = "user", now: float | None = None, within_s: float = 86400.0
    ) -> tuple[str, tuple[str, ...]] | None:
        ts = time.time() if now is None else now

        def plan(rows):
            standing = [
                r for r in rows
                if r.get("predicate") in _STANDING and is_active(r, ts) and r.get("expires_at") is None
                and (r.get("predicate") != "note" or "@" in str(r.get("slot") or ""))
                and float(r.get("created_at") or 0.0) >= ts - within_s
            ]
            if not standing:
                return None, Changes()
            target = max(standing, key=lambda r: float(r.get("created_at") or 0.0))
            changes = plan_expire(rows, target["id"], ts)
            restored = tuple(
                r["value"] for r in rows if r["id"] in changes.updates and r["id"] != target["id"]
            )
            return (str(target["value"]), restored), changes

        return self._mutate(subject, plan)

    def facts(self, subject: str = "user", predicates: frozenset[str] | None = None) -> list[dict]:
        now = time.time()
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                wanted = sorted(predicates) if predicates is not None else []
                only = f"AND predicate IN ({', '.join('?' * len(wanted))}) " if wanted else ""
                if predicates is not None and not wanted:
                    return []
                rows = self._db.query(
                    f"SELECT {_FACT_COLUMNS} FROM memories WHERE kind = 'fact' AND subject = ? {only}"
                    "AND superseded_by IS NULL AND (expires_at IS NULL OR expires_at > ?) ORDER BY rowid ASC",
                    (subject, *wanted, now),
                )
                return [_row_to_fact(r) for r in rows]
            return [
                {**f, "category": classify_memory(f, now)}
                for f in self._facts
                if f["subject"] == subject and is_active(f, now) and (predicates is None or f["predicate"] in predicates)
            ]

    def all_facts(self) -> list[dict]:
        now = time.time()
        return [{**_row_to_fact(r, history=True), "active": is_active(r, now)} for r in self._rows(None)]

    def history(self, subject: str = "user", predicate: str | None = None) -> list[dict]:
        now = time.time()
        rows = self._rows(subject)
        by_id = {r["id"]: r for r in rows}
        out = []
        for row in rows:
            if is_active(row, now) or (predicate is not None and row["predicate"] != predicate):
                continue
            entry = _row_to_fact(row, history=True)
            newer = by_id.get(row.get("superseded_by"))
            entry["replaced_by"] = newer["value"] if newer else None
            entry["new_status"] = (newer.get("status") or "confirmed") if newer else "expired"
            entry["ended_at"] = entry["superseded_at"] or entry["expires_at"]
            entry["conflict_id"] = entry.get("conflicts_with") or (
                newer["id"]
                if newer and entry.get("change_reason") in ("user_confirmed_change", "user_kept_older", "contradicted")
                else None
            )
            out.append(entry)
        out.sort(key=lambda e: e["ended_at"] or 0.0)
        return out

    def current(
        self, predicate: str, category: str = "", scope: str = "", subject: str = "user", *, include_temporary: bool = True
    ) -> str | None:
        wanted = canon(scope) if scope else ""
        best, best_rank = None, None
        for i, f in enumerate(self.facts(subject)):
            if not include_temporary and f.get("expires_at"):
                continue
            same_pred = f["predicate"] == predicate
            temp_override = (
                include_temporary
                and predicate == "prefers"
                and f["predicate"] in USE_FAMILY
                and bool(f.get("expires_at"))
            )
            if not (same_pred or temp_override):
                continue
            if category and slot_category(f.get("slot")) != category:
                continue
            own = f.get("scope") or ""
            fit = 2 if wanted and own == wanted else (1 if not own else 0)
            if fit == 0:
                continue
            trust = 3 if f.get("expires_at") else {"confirmed": 2, "disputed": 1}.get(f.get("status"), 0)
            rank = (fit, trust, i)
            if best_rank is None or rank > best_rank:
                best, best_rank = f, rank
        return best["value"] if best is not None else None

    def facts_for(self, predicate: str, subject: str = "user") -> list[str]:
        return [f["value"] for f in self.facts(subject) if f["predicate"] == predicate]

    def forget(self, predicate: str, value: str | None = None, subject: str = "user") -> int:
        """Removes matching fact(s), their history included; `value=None`
        clears every fact under `predicate`. Returns how many were removed."""
        wanted = value.lower().strip() if value is not None else None

        def plan(rows):
            ids = [
                r["id"] for r in rows
                if r["predicate"] == predicate and (wanted is None or str(r["value"]).lower().strip() == wanted)
            ]
            changes = plan_delete(rows, ids)
            return len(changes.deletes), changes

        return self._mutate(subject, plan)

    def forget_all(self, subject: str | None = None) -> int:
        def plan(rows):
            return len(rows), Changes(deletes={r["id"] for r in rows})

        return self._mutate(subject, plan)

    def correct_last(self, new_value: str, subject: str = "user") -> tuple[str, str] | None:
        """Replace the value of the most recently added fact ("that's wrong,
        it's X"), keeping its predicate; the wrong value stays as history.
        Returns (predicate, old value)."""
        new_value = new_value.strip()
        if not new_value:
            return None

        def plan(rows):
            now = time.time()
            live = [r for r in rows if is_active(r, now)]
            if not live:
                return None, Changes()
            target = live[-1]
            resolution, changes = plan_learn(
                rows, target["predicate"], new_value, subject=subject, source="voice",
                correction=True, target_id=target["id"], now=now,
            )
            if resolution.outcome == "blank":
                return None, Changes()
            return (target["predicate"], target["value"]), changes

        return self._mutate(subject, plan)

    def forget_matching(self, term: str, subject: str | None = None) -> int:
        """Removes every fact whose predicate or value mentions `term`
        (case-insensitive) -- "forget everything about X"."""
        needle = term.strip().lower()
        if not needle:
            return 0

        def plan(rows):
            ids = [
                r["id"] for r in rows
                if str(r["id"]).lower() == needle
                or needle in f"{'' if r['subject'] == 'user' else r['subject']} {r['predicate']} {r['value']}".lower()
            ]
            changes = plan_delete(rows, ids)
            return len(changes.deletes), changes

        return self._mutate(subject, plan)

    def forget_since(self, cutoff: float, subject: str | None = None) -> int:
        def plan(rows):
            changes = plan_delete(rows, [r["id"] for r in rows if float(r.get("created_at") or 0.0) >= cutoff])
            return len(changes.deletes), changes

        return self._mutate(subject, plan)

    def forget_last(self, subject: str = "user") -> str | None:
        """Removes the most recently added fact for `subject` -- "forget
        this": a quick undo right after telling Nikki something. Returns a
        short "predicate value" description, or None if there was nothing to
        forget."""

        def plan(rows):
            if not rows:
                return None, Changes()
            last = rows[-1]
            return f"{last['predicate']} {last['value']}", plan_delete(rows, [last["id"]])

        return self._mutate(subject, plan)

    def prune_stale(self, max_unused_s: float = _DEFAULT_MAX_UNUSED_S, now: float | None = None) -> int:
        """Retention policy: drops low-importance facts nobody's referenced
        in `max_unused_s` -- "avoid storing every event forever" without
        losing anything the user actually cares about (importance stays
        high for most directly-told facts; see is_stale())."""

        def plan(rows):
            ids = {r["id"] for r in rows}
            stale = {
                r["id"]
                for r in rows
                if (not r.get("superseded_by") or r["superseded_by"] not in ids)
                and is_stale(MemoryRecord.from_dict(r), max_unused_s, now=now)
            }
            changes = Changes(deletes=stale)
            for r in rows:
                if r["id"] not in stale and r.get("conflicts_with") in stale:
                    changes.update(r["id"], conflicts_with=None, status="confirmed")
            return len(stale), changes

        return self._mutate(None, plan)

    def describe(self, subject: str = "user") -> str:
        """A short spoken summary of known facts, or an honest "nothing yet"
        instead of inventing content -- never fabricates a memory."""
        facts = self.facts(subject)
        if not facts:
            return "I don't have anything remembered about you yet."
        by_id = {f["id"]: f for f in facts}
        told = [f for f in facts if not _guessed(f)]
        guessed = [f for f in facts if _guessed(f)]
        parts = []
        if told:
            parts.append("Here's what I remember: " + _phrases(told, by_id) + ".")
        if guessed:
            lead = "I've also picked up, but you haven't confirmed: " if told else "I've picked up, but you haven't confirmed: "
            parts.append(lead + _phrases(guessed, by_id) + ".")
        return " ".join(parts)
