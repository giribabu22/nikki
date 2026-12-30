"""The user's own goals (P6.2 of docs/NIKKI_INTELLIGENCE_PLAN.md): week,
month and long-term. Not Nikki's behavioural goals (nikki/ai/goals.py).

A goal is only ever created because the user said it ("my goal this week is
to finish the planner"). Progress is never guessed from screen time: it is
the share of linked to-dos that are done (to-dos whose words overlap the
goal's), else the share of milestones ticked, else unknown.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

GOALS_FILE = DATA_DIR / "user_goals.json"
HORIZONS = ("week", "month", "long")
_REVIEW_AFTER_S = {"week": 7 * 86400.0, "month": 31 * 86400.0}


def horizon_from(word: str | None) -> str:
    word = (word or "").lower()
    if word.startswith("week"):
        return "week"
    if word.startswith("month"):
        return "month"
    return "long"


@dataclass
class UserGoal:
    horizon: str
    text: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    created_at: float = field(default_factory=time.time)
    milestones: list[dict] = field(default_factory=list)
    status: str = "active"


def _words(text: str) -> set[str]:
    from nikki.mind import recall

    return recall._keywords(text)


class GoalStore:
    def __init__(self, path: Path = GOALS_FILE) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        raw = load_json(self._path, [])
        self._goals = [UserGoal(**g) for g in raw if isinstance(g, dict) and g.get("text") and g.get("horizon") in HORIZONS] if isinstance(raw, list) else []

    def _save(self) -> None:
        save_json_atomic(self._path, [asdict(g) for g in self._goals])

    def set(self, horizon: str, text: str, now: float | None = None) -> UserGoal:
        """Add a goal the user stated. Saying the same goal again returns the
        existing one instead of duplicating it."""
        text = " ".join(text.split()).strip(" .")
        with self._lock:
            for g in self._goals:
                if g.status == "active" and g.horizon == horizon and g.text.lower() == text.lower():
                    return g
            goal = UserGoal(horizon, text, created_at=time.time() if now is None else now)
            self._goals.append(goal)
            self._save()
            return goal

    def active(self, horizon: str | None = None) -> list[UserGoal]:
        with self._lock:
            return [g for g in self._goals if g.status == "active" and (horizon is None or g.horizon == horizon)]

    def find(self, query: str) -> UserGoal | None:
        low = query.lower().strip()
        with self._lock:
            for g in reversed(self._goals):
                if g.status == "active" and (low in g.text.lower() or g.text.lower() in low):
                    return g
        return None

    def _finish(self, query: str, status: str) -> UserGoal | None:
        goal = self.find(query)
        if goal is not None:
            with self._lock:
                goal.status = status
                self._save()
        return goal

    def achieve(self, query: str) -> UserGoal | None:
        return self._finish(query, "achieved")

    def drop(self, query: str) -> UserGoal | None:
        return self._finish(query, "dropped")

    def due_for_review(self, now: float | None = None) -> list[UserGoal]:
        """Week and month goals that have run past their period: reviewed
        with the user (keep, change or drop), never silently dropped."""
        now = time.time() if now is None else now
        return [g for g in self.active() if g.horizon in _REVIEW_AFTER_S and now - g.created_at >= _REVIEW_AFTER_S[g.horizon]]

    def linked_todos(self, goal: UserGoal, notes) -> list[dict]:
        wanted = _words(goal.text)
        if not wanted:
            return []
        return [t for t in notes.list_items(kind="todo", include_done=True) if _words(t["text"]) & wanted]

    def progress(self, goal: UserGoal, notes=None) -> float | None:
        linked = self.linked_todos(goal, notes) if notes is not None else []
        if linked:
            return sum(1 for t in linked if t.get("done")) / len(linked)
        if goal.milestones:
            return sum(1 for m in goal.milestones if m.get("done")) / len(goal.milestones)
        return None

    def goal_words(self) -> set[str]:
        """Every active goal's keywords -- a to-do sharing one is goal-linked."""
        words: set[str] = set()
        for g in self.active():
            words |= _words(g.text)
        return words

    def _drop(self, gone) -> int:
        with self._lock:
            kept = [g for g in self._goals if not gone(g)]
            removed = len(self._goals) - len(kept)
            if removed:
                self._goals = kept
                self._save()
        return removed

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        return self._drop(lambda g: needle in f"{g.text} {g.milestones}".lower()) if needle else 0

    def forget_since(self, cutoff: float) -> int:
        return self._drop(lambda g: g.created_at >= cutoff)

    def forget_all(self) -> int:
        with self._lock:
            removed = len(self._goals)
            self._goals = []
            self._save()
        return removed


def describe_goals(store: GoalStore, notes=None) -> str:
    labels = {"week": "this week", "month": "this month", "long": "long term"}
    goals = store.active()
    if not goals:
        return "You haven't told me any goals yet. Say, my goal this week is, and then the goal."
    parts = []
    for g in goals:
        p = store.progress(g, notes)
        parts.append(f"{labels[g.horizon]}: {g.text}" + (f" ({round(p * 100)}% of its to-dos done)" if p is not None else ""))
    return "Your goals. " + "; ".join(parts) + "."
