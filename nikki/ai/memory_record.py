"""Shared memory-record safeguards (Phase 6 of the Character 2.0 plan):
"every memory should have source, confidence, created_at, last_used_at,
importance, expiration/retention policy. Avoid storing every event
forever." One small dataclass + retention helpers, reused by
semantic_memory.py and episodic_memory.py so both stores enforce the same
safeguards instead of each reinventing them.

Deliberately not a rewrite of nikki/ai/memory.py (habit memory, already built
and tested) or nikki/ai/relationship_memory.py (milestones, Phase 5) -- those
already are two of the plan's four memory categories in everything but
name. This module plus semantic_memory.py/episodic_memory.py fill in the
other two (facts, specific events).
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field


@dataclass
class MemoryRecord:
    content: str  # human-readable text -- what's actually remembered
    source: str  # "voice" | "bus_event" | ... -- where this came from
    confidence: float = 1.0  # 0-1, how sure this is correct/still true
    importance: float = 0.5  # 0-1, weighed against age when pruning
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)

    def touch(self, now: float | None = None) -> None:
        """Marks this record as just-referenced -- recently-used memories
        should survive pruning longer than ones nobody's asked about."""
        self.last_used_at = time.time() if now is None else now

    def age_s(self, now: float | None = None) -> float:
        now = time.time() if now is None else now
        return max(0.0, now - self.created_at)

    def unused_s(self, now: float | None = None) -> float:
        now = time.time() if now is None else now
        return max(0.0, now - self.last_used_at)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "MemoryRecord":
        return cls(
            content=str(data.get("content", "")),
            source=str(data.get("source", "unknown")),
            confidence=float(data.get("confidence", 1.0)),
            importance=float(data.get("importance", 0.5)),
            created_at=float(data.get("created_at", time.time())),
            last_used_at=float(data.get("last_used_at", time.time())),
        )


def is_stale(record: MemoryRecord, max_unused_s: float, min_importance_to_keep: float = 0.8, now: float | None = None) -> bool:
    """A record is stale (eligible for pruning) once it's gone unused for
    `max_unused_s` -- unless it's important enough (>= min_importance_to_keep)
    to keep regardless, so a high-value fact/episode doesn't quietly age out
    just because nobody's asked about it recently."""
    if record.importance >= min_importance_to_keep:
        return False
    return record.unused_s(now) >= max_unused_s
