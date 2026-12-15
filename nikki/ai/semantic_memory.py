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
from nikki.ai.memory_record import MemoryRecord, is_stale
from nikki.core.save import append_jsonl, load_jsonl, save_jsonl_atomic

SEMANTIC_MEMORY_FILE = DATA_DIR / "semantic_memory.json"

_PASSIVE_MEMORY_ENV = "NIKKI_PASSIVE_MEMORY"

_DEFAULT_MAX_UNUSED_S = 180 * 86400

_VERB_PREDICATES = (
    (("decided to", "decided on", "chose", "went with", "picked", "settled on"), "decision"),
    (("learned that", "learned", "found out that"), "lesson"),
    (("dislike", "hate", "can't stand", "don't like"), "dislikes"),
    (("like", "love", "enjoy"), "likes"),
    (("work with", "work on", "use", "working with", "working on"), "works_with"),
    (("prefer",), "prefers"),
)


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
    rest_l = rest.lower()
    for keywords, predicate in _VERB_PREDICATES:
        for kw in keywords:
            if rest_l.startswith(kw + " "):
                return predicate, rest[len(kw) + 1 :].strip()
    return "note", rest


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
    if "remember that" in text.lower():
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


def _dedup_key(subject: str, predicate: str, value: str) -> tuple[str, str, str]:
    return (subject, predicate, value.lower())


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
    except Exception:
        pass


def _row_to_fact(row: dict, *, include_id: bool = False) -> dict:
    fact = {
        "subject": row["subject"],
        "predicate": row["predicate"],
        "value": row["value"],
        "content": row["content"],
        "source": row["source"],
        "confidence": float(row["confidence"]),
        "importance": float(row["importance"]),
        "created_at": float(row["created_at"]),
        "last_used_at": float(row["last_used_at"]) if row["last_used_at"] is not None else float(row["created_at"]),
    }
    if include_id:
        fact["id"] = row["id"]
    return fact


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
            self._index: dict[tuple[str, str, str], int] = {}
        else:
            self._facts = self._load()
            self._index = self._build_index()

    def _ensure_imported_locked(self) -> None:
        if self._db is None or self._imported_legacy:
            return
        self._imported_legacy = True
        if not self._path.exists():
            return
        entries = self._load()
        if entries:
            with self._db.transaction() as conn:
                for entry in entries:
                    subject = str(entry["subject"])
                    predicate = str(entry["predicate"])
                    value = str(entry["value"]).strip()
                    if not value:
                        continue
                    value_norm = value.lower()
                    existing = conn.execute(
                        "SELECT id FROM memories WHERE kind = 'fact' AND subject = ? AND predicate = ? AND value_norm = ?",
                        (subject, predicate, value_norm),
                    ).fetchone()
                    if existing is not None:
                        continue
                    record = MemoryRecord.from_dict(
                        {**entry, "content": entry.get("content") or f"{subject} {predicate} {value}"}
                    )
                    mem_id = uuid.uuid4().hex
                    conn.execute(
                        "INSERT INTO memories "
                        "(id, kind, subject, predicate, value, value_norm, content, status, confidence, "
                        "importance, source, evidence, created_at, updated_at, last_used_at) "
                        "VALUES (?, 'fact', ?, ?, ?, ?, ?, 'confirmed', ?, ?, ?, NULL, ?, ?, ?)",
                        (
                            mem_id,
                            subject,
                            predicate,
                            value,
                            value_norm,
                            record.content,
                            record.confidence,
                            record.importance,
                            record.source,
                            record.created_at,
                            record.last_used_at or record.created_at,
                            record.last_used_at,
                        ),
                    )
                    _upsert_vector(
                        conn,
                        mem_id,
                        _fact_vector_text(predicate, value),
                        float(record.last_used_at or record.created_at),
                    )
        mark_migrated(self._path)

    def _build_index(self) -> dict[tuple[str, str, str], int]:
        return {
            _dedup_key(f["subject"], f["predicate"], f["value"]): i
            for i, f in enumerate(self._facts)
        }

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

    def _save(self) -> None:
        """Full rewrite -- only for operations that touch/remove existing
        facts (duplicate-touch, forget*). A genuinely new fact appends
        instead; see remember()."""
        save_jsonl_atomic(self._path, self._facts)

    def remember(
        self,
        predicate: str,
        value: str,
        subject: str = "user",
        source: str = "voice",
        confidence: float = 1.0,
        importance: float = 0.6,
        now: float | None = None,
    ) -> bool:
        """Adds a new fact, or refreshes (touches) an identical existing one
        instead of duplicating it. Returns True for a genuinely new fact."""
        value = value.strip()
        if not value:
            return False
        ts = now if now is not None else time.time()
        if self._db is not None:
            with self._lock:
                self._ensure_imported_locked()
                value_norm = value.lower()
                with self._db.transaction() as conn:
                    existing = conn.execute(
                        "SELECT id FROM memories WHERE kind = 'fact' AND subject = ? AND predicate = ? AND value_norm = ?",
                        (subject, predicate, value_norm),
                    ).fetchone()
                    if existing is not None:
                        conn.execute(
                            "UPDATE memories SET last_used_at = ?, updated_at = ? WHERE id = ?",
                            (ts, ts, existing["id"]),
                        )
                        return False
                    mem_id = uuid.uuid4().hex
                    content = f"{subject} {predicate} {value}"
                    conn.execute(
                        "INSERT INTO memories "
                        "(id, kind, subject, predicate, value, value_norm, content, status, confidence, "
                        "importance, source, evidence, created_at, updated_at, last_used_at) "
                        "VALUES (?, 'fact', ?, ?, ?, ?, ?, 'confirmed', ?, ?, ?, NULL, ?, ?, ?)",
                        (
                            mem_id,
                            subject,
                            predicate,
                            value,
                            value_norm,
                            content,
                            confidence,
                            importance,
                            source,
                            ts,
                            ts,
                            ts,
                        ),
                    )
                    _upsert_vector(conn, mem_id, _fact_vector_text(predicate, value), ts)
            debug_log.log("memory", action="semantic_remember", subject=subject, predicate=predicate, value=value)
            return True
        with self._lock:
            key = _dedup_key(subject, predicate, value)
            idx = self._index.get(key)
            if idx is not None:
                entry = self._facts[idx]
                record = MemoryRecord.from_dict(entry)
                record.touch(now)
                entry.update(record.to_dict())
                self._save()
                return False
            record = MemoryRecord(
                content=f"{subject} {predicate} {value}",
                source=source,
                confidence=confidence,
                importance=importance,
                created_at=ts,
                last_used_at=ts,
            )
            entry = {"subject": subject, "predicate": predicate, "value": value, **record.to_dict()}
            self._index[key] = len(self._facts)
            self._facts.append(entry)
            append_jsonl(self._path, entry)
        debug_log.log("memory", action="semantic_remember", subject=subject, predicate=predicate, value=value)
        return True

    def facts(self, subject: str = "user") -> list[dict]:
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                rows = self._db.query(
                    "SELECT id, subject, predicate, value, content, source, confidence, importance, "
                    "created_at, last_used_at FROM memories WHERE kind = 'fact' AND subject = ? ORDER BY rowid ASC",
                    (subject,),
                )
                return [_row_to_fact(r) for r in rows]
            return [dict(f) for f in self._facts if f["subject"] == subject]

    def all_facts(self) -> list[dict]:
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                rows = self._db.query(
                    "SELECT id, subject, predicate, value, content, source, confidence, importance, "
                    "created_at, last_used_at FROM memories WHERE kind = 'fact' ORDER BY rowid ASC"
                )
                return [_row_to_fact(r, include_id=True) for r in rows]
            return [dict(f) for f in self._facts]

    def facts_for(self, predicate: str, subject: str = "user") -> list[str]:
        return [f["value"] for f in self.facts(subject) if f["predicate"] == predicate]

    def forget(self, predicate: str, value: str | None = None, subject: str = "user") -> int:
        """Removes matching fact(s); `value=None` clears every fact under
        `predicate`. Returns how many were removed."""
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                with self._db.transaction() as conn:
                    if value is None:
                        cur = conn.execute(
                            "DELETE FROM memories WHERE kind = 'fact' AND subject = ? AND predicate = ?",
                            (subject, predicate),
                        )
                    else:
                        cur = conn.execute(
                            "DELETE FROM memories WHERE kind = 'fact' AND subject = ? AND predicate = ? AND value_norm = ?",
                            (subject, predicate, value.lower()),
                        )
                    return int(cur.rowcount)
            before = len(self._facts)
            self._facts = [
                f
                for f in self._facts
                if not (
                    f["subject"] == subject
                    and f["predicate"] == predicate
                    and (value is None or f["value"].lower() == value.lower())
                )
            ]
            removed = before - len(self._facts)
            if removed:
                self._index = self._build_index()
                self._save()
        return removed

    def forget_all(self, subject: str = "user") -> int:
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                with self._db.transaction() as conn:
                    cur = conn.execute(
                        "DELETE FROM memories WHERE kind = 'fact' AND subject = ?",
                        (subject,),
                    )
                    return int(cur.rowcount)
            before = len(self._facts)
            self._facts = [f for f in self._facts if f["subject"] != subject]
            removed = before - len(self._facts)
            if removed:
                self._index = self._build_index()
                self._save()
        return removed

    def correct_last(self, new_value: str, subject: str = "user") -> tuple[str, str] | None:
        """Replace the value of the most recently added fact ("that's wrong,
        it's X"), keeping its predicate. Returns (predicate, old value)."""
        new_value = new_value.strip()
        if not new_value:
            return None
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                with self._db.transaction() as conn:
                    row = conn.execute(
                        "SELECT id, predicate, value FROM memories "
                        "WHERE kind = 'fact' AND subject = ? ORDER BY rowid DESC LIMIT 1",
                        (subject,),
                    ).fetchone()
                    if row is None:
                        return None
                    old = row["value"]
                    predicate = row["predicate"]
                    now = time.time()
                    conn.execute(
                        "UPDATE memories SET value = ?, value_norm = ?, content = ?, last_used_at = ?, updated_at = ? "
                        "WHERE id = ?",
                        (new_value, new_value.lower(), f"{subject} {predicate} {new_value}", now, now, row["id"]),
                    )
                    _upsert_vector(conn, row["id"], _fact_vector_text(predicate, new_value), now)
                    return predicate, old
            for i in range(len(self._facts) - 1, -1, -1):
                fact = self._facts[i]
                if fact["subject"] == subject:
                    old = fact["value"]
                    fact["value"] = new_value
                    fact["content"] = f"{subject} {fact['predicate']} {new_value}"
                    fact["last_used_at"] = time.time()
                    self._index = self._build_index()
                    self._save()
                    return fact["predicate"], old
        return None

    def forget_matching(self, term: str, subject: str = "user") -> int:
        """Removes every fact whose predicate or value mentions `term`
        (case-insensitive) -- "forget everything about X"."""
        needle = term.strip().lower()
        if not needle:
            return 0
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                rows = self._db.query(
                    "SELECT id, predicate, value FROM memories WHERE kind = 'fact' AND subject = ?",
                    (subject,),
                )
                ids = [
                    r["id"]
                    for r in rows
                    if r["id"].lower() == needle or needle in f"{r['predicate']} {r['value']}".lower()
                ]
                if ids:
                    with self._db.transaction() as conn:
                        conn.executemany("DELETE FROM memories WHERE id = ?", [(i,) for i in ids])
                return len(ids)
            before = len(self._facts)
            self._facts = [
                f for f in self._facts
                if not (f["subject"] == subject and needle in f"{f['predicate']} {f['value']}".lower())
            ]
            removed = before - len(self._facts)
            if removed:
                self._index = self._build_index()
                self._save()
        return removed

    def forget_last(self, subject: str = "user") -> str | None:
        """Removes the most recently added fact for `subject` -- "forget
        this" (Section 21 of the plan): a quick undo right after telling
        Nikki something (or after passive extraction picked something up)
        without needing to name the exact predicate/value. Facts are
        append-only in remember(), so the last matching entry in list order
        is the most recently added one. Returns a short "predicate value"
        description of what was removed, or None if there was nothing to
        forget."""
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                with self._db.transaction() as conn:
                    row = conn.execute(
                        "SELECT id, predicate, value FROM memories "
                        "WHERE kind = 'fact' AND subject = ? ORDER BY rowid DESC LIMIT 1",
                        (subject,),
                    ).fetchone()
                    if row is None:
                        return None
                    conn.execute("DELETE FROM memories WHERE id = ?", (row["id"],))
                    return f"{row['predicate']} {row['value']}"
            for i in range(len(self._facts) - 1, -1, -1):
                if self._facts[i]["subject"] == subject:
                    removed = self._facts.pop(i)
                    self._index = self._build_index()
                    self._save()
                    return f"{removed['predicate']} {removed['value']}"
        return None

    def prune_stale(self, max_unused_s: float = _DEFAULT_MAX_UNUSED_S, now: float | None = None) -> int:
        """Retention policy: drops low-importance facts nobody's referenced
        in `max_unused_s` -- "avoid storing every event forever" without
        losing anything the user actually cares about (importance stays
        high for most directly-told facts; see is_stale())."""
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                rows = self._db.query(
                    "SELECT id, content, source, confidence, importance, created_at, last_used_at "
                    "FROM memories WHERE kind = 'fact'"
                )
                stale_ids = [
                    r["id"]
                    for r in rows
                    if is_stale(MemoryRecord.from_dict(r), max_unused_s, now=now)
                ]
                if stale_ids:
                    with self._db.transaction() as conn:
                        conn.executemany("DELETE FROM memories WHERE id = ?", [(i,) for i in stale_ids])
                return len(stale_ids)
            before = len(self._facts)
            self._facts = [f for f in self._facts if not is_stale(MemoryRecord.from_dict(f), max_unused_s, now=now)]
            removed = before - len(self._facts)
            if removed:
                self._index = self._build_index()
                self._save()
        return removed

    def describe(self, subject: str = "user") -> str:
        """A short spoken summary of known facts, or an honest "nothing yet"
        instead of inventing content -- never fabricates a memory."""
        facts = self.facts(subject)
        if not facts:
            return "I don't have anything remembered about you yet."
        by_predicate: dict[str, list[str]] = {}
        for f in facts:
            by_predicate.setdefault(f["predicate"], []).append(f["value"])
        phrases = []
        for predicate, values in by_predicate.items():
            verb_map = {
                "likes": "like",
                "dislikes": "dislike",
                "works_with": "work with",
                "prefers": "prefer",
                "note": "told me about",
            }
            verb = verb_map.get(predicate, predicate)
            phrases.append(f"you {verb} {', '.join(values)}")
        return "Here's what I remember: " + "; ".join(phrases) + "."
