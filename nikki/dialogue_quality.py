"""Dialogue quality (Phase 11 of the Character 2.0 plan): "reduce
repetitive dialogue" and "prefer callbacks when memory supports them."

Two independent pieces:

1. `DialogueHistory` -- a rolling, in-memory record of recently-spoken
   lines (session-scoped; this is chatter *variety*, not a store worth
   persisting across restarts). `pick_fresh()` extends ui_speech.py's old
   "just exclude the single last line" rule (still there, for the common
   2-3 line pool case) to "exclude anything said in the last `window_s`",
   without ever going silent -- if every option in the pool was said
   recently, it falls back to a plain random choice rather than being
   stuck with nothing to say.

2. `callback_line()` -- an occasional personal callback built from
   semantic_memory.py's facts (Phase 6) ("Speaking of which, I remember you
   like pizza.") instead of generic chatter, when there's something to
   call back to. Pure/rng-injectable so tests can pin the pick; returns
   None (never fabricates) when there are no facts yet.

Deliberately not attempting the plan's other two dialogue rules ("shorter
lines during focused work" / "more playful lines during relaxed periods")
as new machinery here -- nikki/social_awareness.py's interaction-policy
tiers (Phase 8) already throttle *how often* Nikki speaks during focused
work down to near-silence, which covers the same intent without needing a
second, separate "line length" categorization of every existing pool.
"""
from __future__ import annotations

import random
import threading
import time

_DEFAULT_WINDOW_S = 1800.0  # ~30 min: how long a line stays "recently said"

_CALLBACK_TEMPLATES = {
    "likes": "Speaking of which, I remember you like {value}.",
    "dislikes": "I still remember you're not a fan of {value}.",
    "works_with": "How's {value} going, by the way?",
    "prefers": "Still team {value}, right?",
    "note": "You mentioned {value} once -- still true?",
}


class DialogueHistory:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._said_at: dict[str, float] = {}

    def record(self, line: str, now: float | None = None) -> None:
        if not line:
            return
        with self._lock:
            self._said_at[line] = now if now is not None else time.time()

    def recently_said(self, line: str, window_s: float = _DEFAULT_WINDOW_S, now: float | None = None) -> bool:
        now = now if now is not None else time.time()
        with self._lock:
            last = self._said_at.get(line)
        return last is not None and (now - last) < window_s

    def pick_fresh(
        self, pool: list[str], window_s: float = _DEFAULT_WINDOW_S, now: float | None = None, rng: random.Random | None = None
    ) -> str:
        """A random pick from `pool`, preferring lines not said in the last
        `window_s` -- falls back to the full pool (never returns nothing)
        if every option was recently said. Records the pick before
        returning, so back-to-back calls naturally rotate through the pool
        instead of clustering on one line."""
        rng = rng or random
        fresh = [line for line in pool if not self.recently_said(line, window_s, now)]
        chosen = rng.choice(fresh) if fresh else rng.choice(pool)
        self.record(chosen, now)
        return chosen


def callback_line(facts: list[dict], rng: random.Random | None = None) -> str | None:
    """A personal callback line built from one of semantic_memory.py's
    facts, or None when there aren't any yet -- never invents content."""
    if not facts:
        return None
    rng = rng or random
    fact = rng.choice(facts)
    template = _CALLBACK_TEMPLATES.get(fact.get("predicate", ""), _CALLBACK_TEMPLATES["note"])
    value = fact.get("value")
    if not value:
        return None
    return template.format(value=value)
