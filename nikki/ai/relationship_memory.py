"""Relationship milestones (Phase 5 of the Character 2.0 plan): "make
relationship progression visibly meaningful" by remembering the *moments*
that built it, not just the affection score.

Complements affection.py's continuous 0-100 score/tier -- unchanged here --
with a persisted, one-time-only record of a handful of firsts: the plan's
own list (first_meeting, first_game, first_win, first_long_conversation,
first_compliment, first_nickname, first_shared_routine). Each is marked at
most once, ever; reaching one fires a small celebratory line (see
MILESTONE_LINES) through the same ambient-speech path every other reaction
uses (see ui_reactions.py's _on_milestone_reached).

first_long_conversation is a documented simplification: nothing in the
codebase tracks a single conversation's duration, so this counts the Nth
"conversation" affection event (a full tap -> listen -> respond cycle) as
the proxy for "a real, ongoing back-and-forth" instead of one unusually
long exchange -- same kind of deliberate, documented simplification as the
old roadmap's Phase 5 hour-vs-weekday habit choice.
"""
from __future__ import annotations

import threading
import time

from nikki.core import debug_log
from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

RELATIONSHIP_MILESTONES_FILE = DATA_DIR / "relationship_milestones.json"

MILESTONES = (
    "first_meeting",
    "first_game",
    "first_win",
    "first_long_conversation",
    "first_compliment",
    "first_nickname",
    "first_shared_routine",
)

MILESTONE_LINES = {
    "first_meeting": "Hi! I don't think we've met -- I'm Nikki!",
    "first_game": "That was our first game together!",
    "first_win": "My first win with you -- I'll remember this one!",
    "first_long_conversation": "We're really getting the hang of talking, huh?",
    "first_compliment": "That's the nicest thing anyone's said to me today.",
    "first_nickname": "Ooh, I get to use your nickname now!",
    "first_shared_routine": "I'm starting to learn your routines -- I like that.",
}

# See module docstring: the Nth "conversation" event stands in for a single
# long one, since per-conversation duration isn't tracked anywhere.
_CONVERSATIONS_FOR_LONG_CONVERSATION = 5


def milestone_line(name: str) -> str | None:
    return MILESTONE_LINES.get(name)


class RelationshipMemory:
    def __init__(self, path=RELATIONSHIP_MILESTONES_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._reached: dict[str, float] = self._load()
        self._conversation_count = 0
        self._bus = None

    def _load(self) -> dict[str, float]:
        data = load_json(self._path, {})
        reached: dict[str, float] = {}
        if isinstance(data, dict):
            for name in MILESTONES:
                try:
                    if name in data:
                        reached[name] = float(data[name])
                except (TypeError, ValueError):
                    pass  # one bad entry shouldn't poison the rest
        return reached

    def _save(self) -> None:
        save_json_atomic(self._path, dict(self._reached))

    def reached(self, name: str) -> bool:
        with self._lock:
            return name in self._reached

    def all_reached(self) -> dict[str, float]:
        with self._lock:
            return dict(self._reached)

    def mark(self, name: str, now: float | None = None) -> bool:
        """Marks `name` reached if this is the first time. Returns whether
        this call was the one that actually reached it -- False for an
        unknown name or one already reached, so callers can fire a
        celebration exactly once, never repeat one."""
        if name not in MILESTONES:
            return False
        now = time.time() if now is None else now
        with self._lock:
            if name in self._reached:
                return False
            self._reached[name] = now
            self._save()
        debug_log.log("memory", action="milestone", milestone=name)
        if self._bus is not None:
            self._bus.publish("milestone_reached", milestone=name)
        return True

    def forget_all(self) -> int:
        """Clears every reached milestone -- "clear relationship history"
        (Section 21). Deliberately does not touch affection.py's
        continuous score/tier -- see module docstring: that's a separate
        concept this store only ever complements, never owns."""
        with self._lock:
            removed = len(self._reached)
            self._reached = {}
            self._conversation_count = 0
            if removed:
                self._save()
        return removed

    def note_conversation(self) -> bool:
        """Counts one finished conversation cycle; marks
        first_long_conversation once the configured threshold is crossed."""
        with self._lock:
            self._conversation_count += 1
            count = self._conversation_count
        if count >= _CONVERSATIONS_FOR_LONG_CONVERSATION:
            return self.mark("first_long_conversation")
        return False

    def _on_game_win(self, **_ignored) -> None:
        self.mark("first_game")
        self.mark("first_win")

    def _on_game_loss(self, **_ignored) -> None:
        self.mark("first_game")

    def subscribe_to(self, bus) -> None:
        self._bus = bus
        bus.subscribe("tap", lambda **_ignored: self.mark("first_meeting"))
        bus.subscribe("game_win", self._on_game_win)
        bus.subscribe("game_loss", self._on_game_loss)
        bus.subscribe("praise", lambda **_ignored: self.mark("first_compliment"))
        bus.subscribe("habit_detected", lambda **_ignored: self.mark("first_shared_routine"))
