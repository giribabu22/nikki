"""Episodic memory (Phase 6 of the Character 2.0 plan): "specific events" --
"yesterday we played Quick Draw, you won three times" -- kept distinct from
habit memory (nikki/ai/memory.py, *repeated* patterns) and semantic memory
(nikki/ai/semantic_memory.py, facts). An episode is a short, human-readable
summary plus the shared MemoryRecord safeguards (nikki/ai/memory_record.py).

Auto-captured from bus events that already exist (game_win/game_loss,
milestone_reached, interview_ended) -- no new event plumbing needed. Game
episodes name the game when the event carries one (commands.py passes it
since M1); recent_summary() still reports games as counts ("we played 3
games, you won 2") so a busy day stays one short sentence, and lists each
interview individually.

Retention is age-based (not usage-based like semantic_memory.py's facts --
nobody "references" a past episode the way they reference a known
preference): prune_old() drops entries past `max_age_s` unless their
importance clears the floor, so a big milestone-adjacent moment can
outlast an ordinary game result.
"""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from nikki.core import debug_log
from nikki.core.config import DATA_DIR
from nikki.core.db import Database, ensure_memory_schema, mark_migrated, resolve_store_db
from nikki.core.memory_fts import memory_transaction
from nikki.ai.memory_record import MemoryRecord
from nikki.core.save import append_jsonl, load_jsonl, save_jsonl_atomic

EPISODIC_MEMORY_FILE = DATA_DIR / "episodic_memory.json"

_DEFAULT_MAX_AGE_S = 90 * 86400
_MIN_IMPORTANCE_TO_KEEP = 0.8

_KIND_SUMMARIES = {
    "game_win": "played a game and won",
    "game_loss": "played a game",
}


def _row_to_episode(row: dict) -> dict:
    return {
        "kind": row["kind"],
        "content": row["content"],
        "source": row["source"],
        "confidence": float(row["confidence"]),
        "importance": float(row["importance"]),
        "created_at": float(row["created_at"]),
        "last_used_at": float(row["last_used_at"]) if row["last_used_at"] is not None else float(row["created_at"]),
    }


class EpisodicMemoryStore:
    def __init__(self, path: Path | str | None = None, db: Database | None = None) -> None:
        default_file = Path(EPISODIC_MEMORY_FILE)
        self._path = Path(path) if path is not None else default_file
        self._lock = threading.Lock()
        self._imported_legacy = False
        use_default_db = path is None or self._path.resolve() == default_file.resolve()
        self._db = resolve_store_db(db, use_default_db)
        if self._db is not None:
            ensure_memory_schema(self._db)
            self._episodes: list[dict] = []
        else:
            self._episodes = self._load()

    def _refresh_cache_locked(self) -> None:
        if self._db is None:
            return
        rows = self._db.query(
            "SELECT kind, content, source, confidence, importance, created_at, last_used_at "
            "FROM episodic_memories ORDER BY rowid ASC"
        )
        self._episodes = [_row_to_episode(r) for r in rows]

    def prepare_recall(self) -> None:
        """Finish lazy migration before searching SQLite without listing the store."""
        with self._lock:
            self._ensure_imported_locked()

    def _ensure_imported_locked(self) -> None:
        if self._db is None or self._imported_legacy:
            return
        self._imported_legacy = True
        if self._path.exists():
            entries = self._load()
            if entries:
                with memory_transaction(self._db) as conn:
                    for entry in entries:
                        kind = str(entry["kind"])
                        record = MemoryRecord.from_dict(entry)
                        existing = conn.execute(
                            "SELECT 1 FROM episodic_memories WHERE kind = ? AND content = ? AND created_at = ? LIMIT 1",
                            (kind, record.content, record.created_at),
                        ).fetchone()
                        if existing is not None:
                            continue
                        conn.execute(
                            "INSERT INTO episodic_memories "
                            "(id, kind, content, source, confidence, importance, created_at, last_used_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                uuid.uuid4().hex,
                                kind,
                                record.content,
                                record.source,
                                record.confidence,
                                record.importance,
                                record.created_at,
                                record.last_used_at,
                            ),
                        )
            mark_migrated(self._path)
        self._refresh_cache_locked()

    def _load(self) -> list[dict]:
        data = load_jsonl(self._path, [])
        episodes = []
        for entry in data:
            if isinstance(entry, dict) and "kind" in entry and "content" in entry:
                episodes.append(entry)
        return episodes

    def _save(self) -> None:
        """Full rewrite -- only for operations that remove/replace existing
        episodes (prune/forget*). record() appends instead; see _append()."""
        save_jsonl_atomic(self._path, self._episodes)

    def record(
        self,
        kind: str,
        summary: str,
        source: str = "bus_event",
        importance: float = 0.4,
        now: float | None = None,
    ) -> None:
        ts = now if now is not None else time.time()
        record = MemoryRecord(content=summary, source=source, importance=importance, created_at=ts, last_used_at=ts)
        entry = {"kind": kind, **record.to_dict()}
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                with memory_transaction(self._db) as conn:
                    conn.execute(
                        "INSERT INTO episodic_memories "
                        "(id, kind, content, source, confidence, importance, created_at, last_used_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            uuid.uuid4().hex,
                            kind,
                            record.content,
                            record.source,
                            record.confidence,
                            record.importance,
                            record.created_at,
                            record.last_used_at,
                        ),
                    )
                self._episodes.append(entry)
            else:
                self._episodes.append(entry)
                append_jsonl(self._path, entry)
        debug_log.log("memory", action="episodic_record", kind=kind, content=summary)

    def entries_since(self, seconds_ago: float, now: float | None = None) -> list[dict]:
        now = now if now is not None else time.time()
        cutoff = now - seconds_ago
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                rows = self._db.query(
                    "SELECT kind, content, source, confidence, importance, created_at, last_used_at "
                    "FROM episodic_memories WHERE created_at >= ? ORDER BY rowid ASC",
                    (cutoff,),
                )
                return [_row_to_episode(r) for r in rows]
            return [dict(e) for e in self._episodes if e.get("created_at", 0.0) >= cutoff]

    def recent_summary(self, days: float = 1.0, now: float | None = None) -> str:
        """A short spoken summary of the last `days` days -- an honest
        "nothing notable" rather than inventing an episode, and a win/loss
        count for game episodes (see module docstring for why not per-game
        detail)."""
        entries = self.entries_since(days * 86400, now=now)
        if not entries:
            return "Nothing notable happened recently."
        wins = sum(1 for e in entries if e["kind"] == "game_win")
        losses = sum(1 for e in entries if e["kind"] == "game_loss")
        milestones = [e["content"] for e in entries if e["kind"] == "milestone"]
        interviews = [e["content"] for e in entries if e["kind"] == "interview"]
        meetings = [e["content"] for e in entries if e["kind"] == "meeting"]
        conversations = [e["content"] for e in entries if e["kind"] == "conversation"]
        bits = []
        games_played = wins + losses
        if games_played:
            if wins and losses:
                bits.append(f"we played {games_played} games together -- you won {wins} and lost {losses}")
            elif wins:
                bits.append(f"we played {games_played} game{'s' if games_played != 1 else ''} and you won every time")
            else:
                bits.append(f"we played {games_played} game{'s' if games_played != 1 else ''}")
        bits.extend(interviews)
        bits.extend(meetings[-3:])
        bits.extend(milestones)
        if conversations:
            seen_topics: list[str] = []
            for raw in reversed(conversations):
                cleaned = " ".join(str(raw).split()).strip(" .")
                if not cleaned:
                    continue
                if len(cleaned) > 80:
                    cleaned = cleaned[:77].rstrip() + "..."
                if cleaned.lower() not in {t.lower() for t in seen_topics}:
                    seen_topics.append(cleaned)
                if len(seen_topics) >= 3:
                    break
            if seen_topics:
                bits.append(f"we talked about {', '.join(reversed(seen_topics))}")
        if not bits:
            return "Nothing notable happened recently."
        return "Lately, " + "; ".join(bits) + "."

    def _on_game_win(self, game: str | None = None, **_ignored) -> None:
        self.record("game_win", f"played {game} and won" if game else _KIND_SUMMARIES["game_win"])

    def _on_game_loss(self, game: str | None = None, **_ignored) -> None:
        self.record("game_loss", f"played {game}" if game else _KIND_SUMMARIES["game_loss"])

    def _on_interview_ended(self, record: dict | None = None, **_ignored) -> None:
        """An Interview Buddy session finished (companion/interview.py) --
        until M1 its result only ever reached the dashboard window."""
        record = record or {}
        topic = record.get("topic") or "general"
        score = record.get("score")
        summary = f"you practiced a {topic} interview"
        if score is not None:
            summary += f" and scored {score} out of 100"
        self.record("interview", summary, importance=0.6)

    def _on_milestone_reached(self, milestone: str | None = None, **_ignored) -> None:
        if not milestone:
            return
        self.record("milestone", f"reached a relationship milestone: {milestone}", importance=0.9)

    def subscribe_to(self, bus) -> None:
        bus.subscribe("game_win", self._on_game_win)
        bus.subscribe("game_loss", self._on_game_loss)
        bus.subscribe("milestone_reached", self._on_milestone_reached)
        bus.subscribe("interview_ended", self._on_interview_ended)

    def forget_today(self, now: float | None = None) -> int:
        """Removes episodes recorded since local midnight -- "forget
        today's memories" (Section 21 of the plan). A calendar-day
        boundary, deliberately distinct from entries_since's rolling
        `now - seconds_ago` window."""
        now = now if now is not None else time.time()
        today = datetime.fromtimestamp(now).date()
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                rows = self._db.query("SELECT id, created_at FROM episodic_memories")
                ids = [r["id"] for r in rows if datetime.fromtimestamp(float(r["created_at"])).date() == today]
                if ids:
                    with memory_transaction(self._db) as conn:
                        conn.executemany("DELETE FROM episodic_memories WHERE id = ?", [(i,) for i in ids])
                    self._refresh_cache_locked()
                return len(ids)
            before = len(self._episodes)
            self._episodes = [
                e for e in self._episodes if datetime.fromtimestamp(e.get("created_at", 0.0)).date() != today
            ]
            removed = before - len(self._episodes)
            if removed:
                self._save()
        return removed

    def forget_matching(self, term: str) -> int:
        """Removes episodes whose text mentions `term` (case-insensitive)."""
        needle = term.strip().lower()
        if not needle:
            return 0
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                rows = self._db.query("SELECT id, content FROM episodic_memories")
                ids = [r["id"] for r in rows if needle in str(r["content"]).lower()]
                if ids:
                    with memory_transaction(self._db) as conn:
                        conn.executemany("DELETE FROM episodic_memories WHERE id = ?", [(i,) for i in ids])
                    self._refresh_cache_locked()
                return len(ids)
            before = len(self._episodes)
            self._episodes = [e for e in self._episodes if needle not in str(e.get("content", "")).lower()]
            removed = before - len(self._episodes)
            if removed:
                self._save()
        return removed

    def forget_all(self) -> int:
        """Clears every episode -- the episodic-memory half of "clear all
        Nikki memory" (Section 21)."""
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                with memory_transaction(self._db) as conn:
                    cur = conn.execute("DELETE FROM episodic_memories")
                    removed = int(cur.rowcount)
                self._episodes = []
                return removed
            removed = len(self._episodes)
            if removed:
                self._episodes = []
                self._save()
        return removed

    def prune_old(self, max_age_s: float = _DEFAULT_MAX_AGE_S, now: float | None = None) -> int:
        """Retention policy: drops episodes older than `max_age_s` unless
        their importance clears _MIN_IMPORTANCE_TO_KEEP -- "avoid storing
        every event forever" without losing a genuinely significant one."""
        now = now if now is not None else time.time()
        with self._lock:
            if self._db is not None:
                self._ensure_imported_locked()
                cutoff = now - max_age_s
                with memory_transaction(self._db) as conn:
                    cur = conn.execute(
                        "DELETE FROM episodic_memories WHERE importance < ? AND created_at <= ?",
                        (_MIN_IMPORTANCE_TO_KEEP, cutoff),
                    )
                    removed = int(cur.rowcount)
                if removed:
                    self._refresh_cache_locked()
                return removed
            before = len(self._episodes)
            self._episodes = [
                e
                for e in self._episodes
                if e.get("importance", 0.0) >= _MIN_IMPORTANCE_TO_KEEP or (now - e.get("created_at", now)) < max_age_s
            ]
            removed = before - len(self._episodes)
            if removed:
                self._save()
        return removed
