"""The emotion engine: the one owner of what Nikki feels right now.

Before this, mood had five writers (startup, the drift timer, the activity
system, the LLM's emotion tag, and the menu) each assigning Bubble.mood and
NikkiState.mood by hand, and an event like praise only *biased* the next
drift pick 5-10 minutes later -- so a "proud" thank-you line was spoken by
a body still showing whatever the ambient mood happened to be, and nothing
recorded why a mood was what it was. Everything that reads mood (sprite
pose, glow, walk speed, face, voice delivery, the LLM's context) now reads
it from here, and everything that changes it goes through here.

Two layers:

  baseline  the ambient mood: the drift timer's pick (mood_weighting), or
            the current activity's mood (goals.STYLES). No expiry -- it
            holds until the next drift or activity change.
  reaction  a caused, temporary emotion (emotion_rules.EMOTION_RULES'
            `reaction`): praised -> proud, teased -> grumpy, said good
            night -> sleepy. It has an intensity that decays over its hold
            time, and on expiry it settles through a softer mood (grumpy ->
            content, shocked -> curious) before returning to the baseline,
            so she doesn't snap from cross to cheerful in one frame.

The visible mood is the reaction while one is live, else the baseline. A
weaker reaction can't stomp a stronger live one (a stray tap doesn't erase
the pride of a game win); the same mood again refreshes it instead.

Context shapes the reaction before it lands (_contextualize): a hello after
an hour away is excited, not just happy; teasing from a friend reads as
banter (playful) until it keeps going; "good night" at 3pm is a goodbye,
not bedtime; relationship tier and personality scale the intensity. That
context comes from the existing stores through `context_fn` -- this module
keeps no memory of its own beyond the last few causes.

Pure and Qt-free: the bus is only touched by subscribe_to, and listeners
(BrowserWorker republishes each update as "emotion_update") are called on
whatever thread caused it, outside the lock. They hear every reaction --
including a refresh of the same mood, and a cue that was too weak to change
the feeling (`acknowledged`), so the body can still answer a hello while
she's busy being excited about something else.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from nikki.ai import emotion_rules
from nikki.ai.emotional_events import EmotionalEventTracker
from nikki.core import debug_log

# A live reaction only gives way to one at least this strong relative to
# its own current (decayed) intensity.
_PREEMPT_RATIO = 0.75
# A decaying reaction never fades below this share of its peak before it
# expires -- the last minute of "proud" still reads as proud.
_DECAY_FLOOR = 0.25
# Where a strong reaction passes through on its way back to baseline.
SETTLE = {
    "shocked": "curious",
    "grumpy": "content",
    "nervous": "content",
    "excited": "happy",
    "proud": "happy",
}
_SETTLE_HOLD_S = 60.0
_SETTLE_INTENSITY = 0.3
_SETTLE_MIN_PEAK = 0.5  # only a reaction this strong needs settling down from
# Teasing within this long of the last tease escalates instead of reading
# as fresh banter.
_TEASE_ESCALATION_S = 300.0
_TEASE_EVENTS = ("teased", "user_teased")
# Absence that makes a greeting a reunion.
_REUNION_ABSENCE_S = 3600.0
_SHORT_ABSENCE_S = 600.0
_BEDTIME_HOURS = (*range(20, 24), *range(0, 6))

_RELATIONSHIP_WARMTH = {
    "stranger": 0.8,
    "acquaintance": 0.9,
    "friend": 1.0,
    "close friend": 1.1,
    "best friend": 1.2,
}
_BANTER_LEVELS = ("friend", "close friend", "best friend")
# Reactions that grow with closeness (missing you counts too).
_WARM_EVENTS = frozenset({
    "praise", "user_praised", "user_greeted", "user_thanked", "welcomed_back", "petted", "ignored",
})
# Social attention a shy Nikki takes more quietly.
_SHY_EVENTS = frozenset({"praise", "user_praised", "user_greeted", "user_thanked", "petted"})
_COMPETITIVE_EVENTS = frozenset({"game_win", "game_loss", "user_accomplished", "build_success"})


def semantic_event(event: str, payload: dict) -> str | None:
    """Bus events whose meaning depends on their payload, mapped to the
    rule they stand for: going idle or locking the screen is the user
    leaving; coming back is handled by "welcomed_back", which those same
    edges already publish."""
    if event == "idle_state":
        return "user_left" if payload.get("idle") else None
    if event == "session_locked":
        return "user_left" if payload.get("locked") else None
    return event


@dataclass(frozen=True)
class EmotionContext:
    """What a reaction is judged against, assembled from the existing
    stores by NikkiState (affection, availability, personality,
    daily_life). Defaults are a neutral friend at midday."""

    hour: int = 12
    affection_level: str = "friend"
    absence_s: float = 0.0  # how long the user was away before their latest return
    traits: dict[str, float] = field(default_factory=dict)
    activity: str | None = None


@dataclass(frozen=True)
class EmotionalState:
    """One snapshot of what Nikki feels. `cause` is the event behind a
    reaction (None for a baseline mood); `reason` is the human-readable
    why, for the HUD and the log."""

    mood: str | None
    intensity: float
    baseline: str | None
    previous: str | None = None
    cause: str | None = None
    reason: str = ""
    since: float = 0.0
    until: float | None = None  # reaction expiry; None = the baseline, which doesn't expire
    peak: float = 0.0
    settling: bool = False
    # A notification-only state: `cause` was noticed but didn't change the
    # feeling (a hello while still excited from a win). Listeners can still
    # answer it -- she waves -- but the engine's state is unchanged.
    acknowledged: bool = False

    @property
    def reacting(self) -> bool:
        return self.until is not None


class EmotionEngine:
    def __init__(
        self,
        context_fn: Callable[[], EmotionContext] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._context_fn = context_fn or EmotionContext
        self._clock = clock
        self._lock = threading.Lock()
        self._state = EmotionalState(mood=None, intensity=0.0, baseline=None)
        self._listeners: list[Callable[[EmotionalState, EmotionalState], None]] = []
        self._last_cause_at: dict[str, float] = {}
        # The periodic drift's event bias (emotion_rules' mood_bias), owned
        # here so every event reaches both layers through one subscription.
        self.bias = EmotionalEventTracker()

    # -- reading ------------------------------------------------------------

    @property
    def state(self) -> EmotionalState:
        with self._lock:
            return self._state

    @property
    def mood(self) -> str | None:
        return self.state.mood

    def intensity(self, now: float | None = None) -> float:
        """The current intensity: a reaction's decays linearly from its
        peak toward _DECAY_FLOOR of it over the hold; a baseline mood sits
        at its own fixed level."""
        now = self._clock() if now is None else now
        with self._lock:
            return self._effective_intensity(self._state, now)

    @staticmethod
    def _effective_intensity(state: EmotionalState, now: float) -> float:
        if not state.reacting:
            return state.intensity
        span = max(state.until - state.since, 1e-6)
        progress = min(1.0, max(0.0, (now - state.since) / span))
        return state.peak * (1.0 - (1.0 - _DECAY_FLOOR) * progress)

    def add_listener(self, fn: Callable[[EmotionalState, EmotionalState], None]) -> None:
        self._listeners.append(fn)

    # -- writing ------------------------------------------------------------

    def set_baseline(self, mood: str, reason: str = "drift", now: float | None = None) -> bool:
        """The ambient mood underneath any reaction -- the drift timer's or
        the current activity's. Returns whether the *visible* mood changed
        (it doesn't while a reaction is live; the new baseline waits under
        it)."""
        now = self._clock() if now is None else now
        with self._lock:
            old = self._state
            if old.baseline == mood and (old.reacting or old.mood == mood):
                return False
            if old.reacting:
                self._state = replace(old, baseline=mood)
                new = None
            else:
                new = self._state = EmotionalState(
                    mood=mood, intensity=0.4, baseline=mood, previous=old.mood, reason=reason, since=now,
                )
        debug_log.log("emotion", kind="baseline", old=old.baseline, new=mood, reason=reason, visible=new is not None)
        if new is not None and new.mood != old.mood:
            self._notify(old, new)
            return True
        return False

    def feel(self, event: str, now: float | None = None, **payload) -> EmotionalState | None:
        """An event happened: tilt the drift (the bias tracker) and, when
        its rule has a reaction, react right now -- shaped by context. The
        new state, or None if the event caused no visible reaction."""
        now = self._clock() if now is None else now
        self.bias.apply_event(event, now=now)
        meaning = semantic_event(event, payload)
        rule = emotion_rules.rule_for(meaning) if meaning else None
        if rule is None or rule.reaction is None:
            return None
        last = self._last_cause_at.get(meaning)
        if last is not None and now - last < rule.cooldown_s:
            return None
        shaped = self._contextualize(meaning, rule, self._safe_context(), now)
        self._last_cause_at[meaning] = now
        if shaped is None:
            return None
        mood, intensity, hold_s = shaped
        return self._react(mood, intensity, hold_s, cause=meaning, reason=rule.explain, now=now)

    def express(
        self, mood: str, intensity: float, cause: str, reason: str, hold_s: float = 90.0, now: float | None = None
    ) -> EmotionalState | None:
        """A reaction decided elsewhere -- the emotion the LLM tagged its
        own reply with. Same arbitration as feel(): it can't stomp a
        stronger live reaction (the reply to "good night" stays sleepy even
        if the model tags it happy)."""
        now = self._clock() if now is None else now
        return self._react(mood, intensity, hold_s, cause=cause, reason=reason, now=now)

    def tick(self, now: float | None = None) -> bool:
        """Expire a finished reaction: settle through a softer mood if it
        was strong, else return to the baseline. Cheap -- one comparison
        when nothing is due -- so the anim tick can call it. Returns
        whether the visible mood changed."""
        now = self._clock() if now is None else now
        with self._lock:
            old = self._state
            if not old.reacting or now < old.until:
                return False
            settle = SETTLE.get(old.mood)
            if not old.settling and settle and settle != old.baseline and old.peak >= _SETTLE_MIN_PEAK:
                new = EmotionalState(
                    mood=settle, intensity=_SETTLE_INTENSITY, baseline=old.baseline, previous=old.mood,
                    cause=old.cause, reason=f"settling down after: {old.reason}", since=now,
                    until=now + _SETTLE_HOLD_S, peak=_SETTLE_INTENSITY, settling=True,
                )
            else:
                new = EmotionalState(
                    mood=old.baseline, intensity=0.4, baseline=old.baseline, previous=old.mood,
                    reason="back to baseline", since=now,
                )
            self._state = new
        debug_log.log("emotion", kind="decay", old=old.mood, new=new.mood, reason=new.reason)
        if new.mood != old.mood:
            self._notify(old, new)
        return new.mood != old.mood

    # -- internals ----------------------------------------------------------

    def _react(
        self, mood: str, intensity: float, hold_s: float, cause: str, reason: str, now: float
    ) -> EmotionalState | None:
        intensity = max(0.0, min(1.0, intensity))
        with self._lock:
            old = self._state
            current = self._effective_intensity(old, now)
            if old.reacting and old.mood == mood:
                # The same feeling again: it lasts longer and comes back to
                # full strength, but she doesn't re-enter it from scratch.
                new = replace(
                    old, peak=max(current, intensity), since=now, until=max(old.until, now + hold_s),
                    cause=cause, reason=reason, settling=False, previous=old.previous,
                )
            elif old.reacting and intensity <= current:
                new = None
            else:
                new = EmotionalState(
                    mood=mood, intensity=intensity, baseline=old.baseline, previous=old.mood, cause=cause,
                    reason=reason, since=now, until=now + hold_s, peak=intensity,
                )
            if new is not None:
                self._state = new
        if new is None:
            debug_log.log(
                "emotion", kind="suppressed", event=cause, wanted=mood, kept=old.mood,
                reason=f"{old.mood} ({current:.2f}) outweighs {mood} ({intensity:.2f})",
            )
            self._notify(old, replace(old, cause=cause, reason=reason, settling=False, acknowledged=True))
            return None
        debug_log.log(
            "emotion", kind="reaction", event=cause, old=old.mood, new=mood,
            intensity=round(new.peak, 2), hold_s=round(new.until - now), reason=reason,
        )
        self._notify(old, new)
        return new

    def _contextualize(
        self, event: str, rule: emotion_rules.EmotionRule, ctx: EmotionContext, now: float
    ) -> tuple[str, float, float] | None:
        """The rule's reaction, adjusted for who Nikki is with, what time it
        is and what just happened. (mood, intensity, hold_s), or None when
        the context cancels it."""
        mood, intensity, hold_s = rule.reaction, rule.intensity, rule.hold_s
        traits = ctx.traits or {}
        if event in _TEASE_EVENTS:
            recent_tease = any(
                now - self._last_cause_at.get(e, float("-inf")) < _TEASE_ESCALATION_S for e in _TEASE_EVENTS
            )
            if recent_tease:
                intensity += 0.15  # it's still going: genuinely annoyed now
            elif ctx.affection_level in _BANTER_LEVELS or traits.get("mischievous", 0.0) >= 0.6:
                mood, intensity = "playful", 0.5  # from a friend, the first tease is a game
        elif event in ("user_greeted", "welcomed_back"):
            if ctx.absence_s >= _REUNION_ABSENCE_S:
                mood, intensity = "excited", intensity + 0.2
            elif event == "welcomed_back" and ctx.absence_s < _SHORT_ABSENCE_S:
                intensity *= 0.6  # back from making a coffee, not a reunion
        elif event == "user_said_goodnight" and ctx.hour not in _BEDTIME_HOURS:
            mood, intensity, hold_s = "content", 0.4, 300.0  # a goodbye, not bedtime
        if event in _WARM_EVENTS:
            intensity *= _RELATIONSHIP_WARMTH.get(ctx.affection_level, 1.0)
        if event in _SHY_EVENTS:
            intensity *= 1.0 - 0.3 * traits.get("shy", 0.0)
        if event in _COMPETITIVE_EVENTS:
            intensity *= 1.0 + 0.3 * traits.get("competitive", 0.0)
        return mood, min(1.0, intensity), hold_s

    def _safe_context(self) -> EmotionContext:
        try:
            return self._context_fn()
        except Exception as exc:  # a broken store must not stop her feeling anything
            debug_log.log("emotion", kind="context_error", error=f"{type(exc).__name__}: {exc}")
            return EmotionContext()

    def _notify(self, old: EmotionalState, new: EmotionalState) -> None:
        for fn in list(self._listeners):
            try:
                fn(old, new)
            except Exception as exc:
                handler = getattr(fn, "__qualname__", repr(fn))
                debug_log.log("emotion", kind="listener_error", handler=handler, error=f"{type(exc).__name__}: {exc}")

    def subscribe_to(self, bus) -> None:
        """Every event with a rule, plus the presence edges semantic_event
        maps -- one subscription feeding both the drift bias and the
        reaction layer."""
        events = set(emotion_rules.EMOTION_RULES) | {"idle_state", "session_locked"}
        for event in events:
            bus.subscribe(event, lambda _e=event, **payload: self.feel(_e, **payload))
