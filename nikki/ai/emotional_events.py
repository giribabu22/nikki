"""Emotional event engine (Phase 2 of the Character 2.0 plan).

Subscribes to the same bus events emotion_rules.EMOTION_RULES documents,
applies each rule's cooldown, and keeps a short-lived, decaying record of
which moods are currently "caused" by a recent event -- bias_weights()
hands that to mood_weighting.assemble_weights (via its optional
`extra_bias` parameter) so the periodic mood pick leans toward a genuinely
recent cause instead of drawing purely from hour/needs/ambient-sensor
context. Every accepted event is also written to debug_log so "why did her
mood just shift" is always answerable from the debug panel.

Deliberately does not touch needs.py's or affection.py's own event->delta
application -- those remain the underlying state model, unchanged, per the
plan. This is a purely additive layer.
"""
from __future__ import annotations

import threading
import time

from nikki.core import debug_log
from nikki.ai.emotion_rules import EMOTION_RULES, full_effect, rule_for

# How long a single accepted event keeps coloring the mood-bias table
# before it fully decays away (seconds, wall-clock via time.monotonic --
# same clock mood_weighting.RecentEvents uses).
_BIAS_WINDOW_S = 300.0


class EmotionalEventTracker:
    """Pure state (no Qt/bus coupling beyond subscribe_to) so it's easy to
    unit test with an injected clock."""

    def __init__(self, window_s: float = _BIAS_WINDOW_S) -> None:
        self._window_s = window_s
        self._lock = threading.Lock()
        self._last_fired: dict[str, float] = {}
        self._active: dict[str, tuple[float, dict[str, float]]] = {}  # event -> (fired_at, mood_bias)

    def apply_event(self, event: str, now: float | None = None) -> bool:
        """Applies `event`'s rule if one exists and its cooldown has
        elapsed. Returns whether it was accepted (for tests); rejected
        events (unknown, or still cooling down) are silently skipped, same
        "no queueing" convention reactions.py's cooldowns use."""
        rule = rule_for(event)
        if rule is None:
            return False
        now = time.monotonic() if now is None else now
        last = self._last_fired.get(event, -rule.cooldown_s - 1.0)
        if now - last < rule.cooldown_s:
            return False
        self._last_fired[event] = now
        with self._lock:
            self._active[event] = (now, dict(rule.mood_bias))
        debug_log.log("mood", reason="emotional_event", event=event, **full_effect(event))
        return True

    def bias_weights(self, now: float | None = None) -> dict[str, float]:
        """Additive mood-weight shifts from every still-active event,
        linearly faded out over `_window_s` so a cause's influence tapers
        off instead of cutting out abruptly."""
        now = time.monotonic() if now is None else now
        combined: dict[str, float] = {}
        with self._lock:
            expired = [e for e, (fired_at, _) in self._active.items() if now - fired_at > self._window_s]
            for e in expired:
                del self._active[e]
            items = list(self._active.items())
        for _event, (fired_at, mood_bias) in items:
            age_fraction = max(0.0, 1.0 - (now - fired_at) / self._window_s)
            for mood, weight in mood_bias.items():
                combined[mood] = combined.get(mood, 0.0) + weight * age_fraction
        return combined

    def subscribe_to(self, bus) -> None:
        for event in EMOTION_RULES:
            bus.subscribe(event, lambda _e=event, **_payload: self.apply_event(_e))
