"""Beliefs (P3.1 of docs/NIKKI_INTELLIGENCE_PLAN.md): what Nikki thinks about
what you are doing, labelled by how she knows.

  observed   a sensor or the journal said so (never stored here -- the
             situation model builds these fresh each time)
  inferred   derived from observations; carries a confidence and the
             evidence it rests on; may be wrong
  confirmed  you said yes to it through a question

The one rule the store enforces: nothing becomes `confirmed` except through
confirm(), which only a user's answer calls. Inferences you reject are
retired and never re-guessed, and a belief can't be stored as confirmed
directly.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.save import load_jsonl, save_jsonl_atomic

OBSERVED = "observed"
INFERRED = "inferred"
CONFIRMED = "confirmed"

BELIEFS_FILE = DATA_DIR / "beliefs.jsonl"

# Below this an inference is only ever a hint to other engines, never said
# aloud as "it looks like you're ...".
SPEAK_FLOOR = 0.5
ASK_FLOOR = 0.6
ASK_COOLDOWN_S = 24 * 3600.0


@dataclass
class Belief:
    subject: str  # "project:nikki", "stuck:nikki"
    claim: str  # "working on nikki"
    status: str = INFERRED
    confidence: float = 0.5
    evidence: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    asked_at: float = 0.0
    retired: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw) -> "Belief | None":
        try:
            return cls(
                subject=str(raw["subject"]), claim=str(raw["claim"]),
                status=raw.get("status", INFERRED) if raw.get("status") in (INFERRED, CONFIRMED) else INFERRED,
                confidence=float(raw.get("confidence", 0.5)),
                evidence=[str(e) for e in raw.get("evidence", [])],
                id=str(raw.get("id") or uuid.uuid4().hex[:8]),
                created_at=float(raw.get("created_at", time.time())),
                updated_at=float(raw.get("updated_at", time.time())),
                asked_at=float(raw.get("asked_at", 0.0)),
                retired=bool(raw.get("retired", False)),
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            return None


def sentence_case(text: str) -> str:
    """Upper-case the first letter only. str.capitalize() would lower-case the
    rest and turn a project called Nexus into "nexus"."""
    return text[:1].upper() + text[1:]


def phrase(belief: Belief) -> str:
    """How a belief may be worded aloud: a confirmed one is a fact you told
    her, an inference is always hedged with how sure she is."""
    if belief.status == CONFIRMED:
        return belief.claim
    if belief.confidence >= 0.75:
        return f"it looks like you're {belief.claim}"
    return f"my guess is you're {belief.claim}"


class BeliefStore:
    def __init__(self, path: Path = BELIEFS_FILE) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._beliefs: list[Belief] = [
            b for b in (Belief.from_dict(r) for r in load_jsonl(self._path, [])) if b is not None
        ]

    def _save(self) -> None:
        save_jsonl_atomic(self._path, [b.to_dict() for b in self._beliefs])

    def infer(self, subject: str, claim: str, confidence: float, evidence: list[str] | None = None,
              now: float | None = None) -> Belief | None:
        """Record or refresh an inference. A claim you already rejected is
        never guessed again (None); a confirmed one is left as it is."""
        now = time.time() if now is None else now
        confidence = max(0.0, min(1.0, confidence))
        with self._lock:
            for b in self._beliefs:
                if b.subject == subject and b.claim == claim:
                    if b.retired:
                        return None
                    if b.status == INFERRED:
                        b.confidence, b.updated_at = confidence, now
                        b.evidence = list(evidence or b.evidence)
                        self._save()
                    return b
            belief = Belief(subject, claim, INFERRED, confidence, list(evidence or []), created_at=now, updated_at=now)
            self._beliefs.append(belief)
            self._save()
            return belief

    def confirm(self, belief_id: str, now: float | None = None) -> Belief | None:
        with self._lock:
            for b in self._beliefs:
                if b.id == belief_id and not b.retired:
                    b.status, b.confidence = CONFIRMED, 1.0
                    b.updated_at = time.time() if now is None else now
                    self._save()
                    return b
        return None

    def retire(self, belief_id: str) -> Belief | None:
        with self._lock:
            for b in self._beliefs:
                if b.id == belief_id:
                    b.retired = True
                    self._save()
                    return b
        return None

    def mark_asked(self, belief_id: str, now: float | None = None) -> None:
        with self._lock:
            for b in self._beliefs:
                if b.id == belief_id:
                    b.asked_at = time.time() if now is None else now
            self._save()

    def get(self, belief_id: str) -> Belief | None:
        with self._lock:
            return next((b for b in self._beliefs if b.id == belief_id), None)

    def active(self) -> list[Belief]:
        with self._lock:
            return [b for b in self._beliefs if not b.retired]

    def confirmed(self) -> list[Belief]:
        return [b for b in self.active() if b.status == CONFIRMED]

    def ask_candidate(self, now: float | None = None) -> Belief | None:
        """The best inference worth one yes/no question: sure enough, not
        asked about in the last day."""
        now = time.time() if now is None else now
        ready = [
            b for b in self.active()
            if b.status == INFERRED and b.confidence >= ASK_FLOOR
            and (not b.asked_at or now - b.asked_at >= ASK_COOLDOWN_S)
        ]
        return max(ready, key=lambda b: b.confidence, default=None)

    def forget_matching(self, term: str) -> int:
        """Deletes beliefs whose claim or subject mentions `term`."""
        needle = term.strip().lower()
        if not needle:
            return 0
        with self._lock:
            kept = [b for b in self._beliefs if needle not in f"{b.subject} {b.claim}".lower()]
            removed = len(self._beliefs) - len(kept)
            if removed:
                self._beliefs = kept
                self._save()
        return removed

    def forget_all(self) -> int:
        with self._lock:
            removed = len(self._beliefs)
            self._beliefs = []
            self._save()
        return removed

    def forget_today(self, now: float | None = None) -> int:
        from datetime import datetime

        today = datetime.fromtimestamp(time.time() if now is None else now).date()
        with self._lock:
            kept = [b for b in self._beliefs if datetime.fromtimestamp(b.created_at).date() != today]
            removed = len(self._beliefs) - len(kept)
            self._beliefs = kept
            self._save()
        return removed
