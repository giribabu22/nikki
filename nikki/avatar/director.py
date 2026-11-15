"""Behavior Director: the one engine behind everything Nikki's body does.

Before this, ~70 call sites set her body -- wander, the reaction table,
emotion gestures, idle quips, fidgets, hand play -- each with its own dice
and its own copy of "is a gesture OK right now?". None knew what the others
had just done, so a fidget could land on top of a greeting, a bow followed
every remark, and she'd wander off mid-way through you talking to her. It
read as random because it was: independent systems taking turns.

Now there is one picture of what she's doing, and everything answers to it:

  mode      What she's doing as a whole right now -- talking with you,
            being held, napping, resting, exploring, playing... derived
            every tick from the pet's state and her daily-life activity
            (goals.py), highest priority first (MODE_ORDER).
  profile   Each mode's way of carrying herself (PROFILES): which flourishes
            fit it, how often she fidgets and with what, whether she may
            wander off or make idle remarks, whether she faces you.
  beats     One memory of her recent flourishes, shared by every system, so
            they're spaced like one person's (BEAT_GAP_S), don't repeat
            (REPEAT_S), and don't interrupt a mode she's only just entered
            (SETTLE_S).

Two kinds of request. A *reactive* beat answers something that just
happened -- you praised her, a game ended, a line she's saying carries a
gesture -- and always plays (it's recorded so the ambient ones give it room).
An *ambient* beat is one she could equally skip -- a fidget, the flourish
after an idle remark, a gesture from a mood drifting -- and plays only when
it fits the mode and the moment.

Human touches that fall out of this: after a conversation (or being picked
up) she stays with you for ATTENTIVE_S -- facing you, no wandering off --
before going back to her day; arriving somewhere, she first looks over at
you; fidgets come from what she's doing and how she feels, not a coin flip.

Pure (no Qt): the Bubble feeds it signals and executes its answers
(nikki/ui/ui_director.py), so every rule here is unit-testable.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from nikki.ai import goals

CONVERSING = "conversing"
HANDLED = "handled"
PERFORMING = "performing"
ASLEEP = "asleep"
ATTENTIVE = "attentive"
FOCUS = "focus"
PLAYING = "playing"
EXPLORING = "exploring"
RESTING = "resting"
PRESENT = "present"

# Fidgets the Bubble knows how to execute (ui_director.py's _do_fidget).
GLANCE = "glance"  # a quick look away and back
LOOK_AROUND = "look_around"  # a slower look both ways
LOOK_AT_USER = "look_at_user"  # turns to you
HOP = "hop"
STRETCH = "stretch"
WAVE = "wave"  # a little wave at you -- the same clip her performances use

BEAT_GAP_S = 5.0  # no two flourishes closer than this, from whichever systems
SETTLE_S = 2.0  # a newly entered mode gets this long before any ambient flourish
REPEAT_S = 60.0  # the same flourish doesn't come back sooner (a hop sooner)
REPEAT_HOP_S = 15.0
ATTENTIVE_S = 20.0  # how long she stays with you after a chat / being handled
ARRIVE_LOOK_S = (1.2, 2.2)  # after a walk ends, when she looks over at you

_ALL_FLOURISHES = frozenset({
    GLANCE, LOOK_AROUND, LOOK_AT_USER, HOP, STRETCH, WAVE,
    "bow", "cheer", "celebrate", "thank_you", "tease", "sad", "apology", "spin", "huff", "dance",
})

# Ambient unprompted flourishes: calm, human micro-actions. Theatrical or dramatic
# actions (dance, spin, cheer, celebrate) are strictly reactive or LLM-commanded,
# never triggered as unprompted idle ambient fidgets.
_AMBIENT_PRESENT_FLOURISHES = frozenset({
    GLANCE, LOOK_AROUND, LOOK_AT_USER, HOP, STRETCH, WAVE, "thank_you", "bow",
})


@dataclass(frozen=True)
class ModeProfile:
    label: str  # how the debug HUD / tray tooltip says it: "Nikki is <label>"
    flourishes: frozenset[str]  # ambient flourishes that fit this mode
    fidget_s: tuple[float, float] | None  # seconds between fidgets; None = she keeps still
    fidgets: tuple[str, ...]  # the fidgets that fit, most typical first
    wander: bool  # may set off on a walk
    quips: bool  # may make an unprompted remark
    face_user: bool  # keeps turned toward you
    # Where her eyes go (avatar_3d.py's AvatarDriver): "user" (eye contact),
    # "cursor", "near_cursor" (the pointer when it's near her), "ahead" (the
    # clip leads), "down".
    look: str = "near_cursor"


PROFILES: dict[str, ModeProfile] = {
    CONVERSING: ModeProfile("talking with you", frozenset(), None, (), False, False, True, look="user"),
    HANDLED: ModeProfile("in your hands", frozenset(), None, (), False, False, True, look="user"),
    PERFORMING: ModeProfile("in the middle of a moment", frozenset(), None, (), False, False, False, look="user"),
    ASLEEP: ModeProfile("napping", frozenset(), None, (), False, False, False, look="down"),
    ATTENTIVE: ModeProfile(
        "paying attention to you",
        frozenset({GLANCE, LOOK_AT_USER, WAVE, "thank_you", "bow"}),
        (25.0, 50.0), (LOOK_AT_USER, GLANCE, WAVE), False, False, True, look="user",
    ),
    FOCUS: ModeProfile("keeping quiet while you focus", frozenset({GLANCE, LOOK_AT_USER}), (60.0, 120.0), (GLANCE,), False, False, False, look="ahead"),
    PLAYING: ModeProfile(
        "playing",
        frozenset({HOP, GLANCE, LOOK_AROUND, LOOK_AT_USER, WAVE, "tease"}),
        (20.0, 45.0), (HOP, LOOK_AT_USER, LOOK_AROUND, WAVE), True, True, False, look="cursor",
    ),
    EXPLORING: ModeProfile("exploring", frozenset({HOP}), None, (), True, True, False, look="ahead"),
    RESTING: ModeProfile(
        "resting",
        frozenset({GLANCE, LOOK_AT_USER, STRETCH, "sad", "apology", "thank_you", "bow", "wave"}),
        (30.0, 60.0), (GLANCE, STRETCH, LOOK_AT_USER), True, True, False,
    ),
    PRESENT: ModeProfile(
        "hanging out",
        _AMBIENT_PRESENT_FLOURISHES,
        (45.0, 90.0),
        (GLANCE, LOOK_AROUND, LOOK_AT_USER, HOP, STRETCH, WAVE),
        True, True, False,
    ),
}

# Highest priority first: her mode is the first one whose signals hold.
MODE_ORDER = (CONVERSING, HANDLED, PERFORMING, ASLEEP, ATTENTIVE, FOCUS, PLAYING, EXPLORING, RESTING, PRESENT)

# How a mood leans her fidgets (multiplier on the fidget's base weight).
_MOOD_FIDGET_BIAS: dict[str, dict[str, float]] = {
    "playful": {HOP: 3.0, LOOK_AROUND: 1.5, WAVE: 1.5},
    "excited": {HOP: 3.0, WAVE: 2.0},
    "silly": {HOP: 2.0, LOOK_AROUND: 1.5},
    "happy": {HOP: 1.5, LOOK_AT_USER: 1.5, WAVE: 2.0},
    "curious": {LOOK_AROUND: 3.0, GLANCE: 1.5},
    "nervous": {GLANCE: 2.5, LOOK_AROUND: 1.5, HOP: 0.3, WAVE: 0.3},
    "sleepy": {STRETCH: 3.0, HOP: 0.1, LOOK_AROUND: 0.3, WAVE: 0.1},
    "content": {GLANCE: 1.5, STRETCH: 1.5, HOP: 0.5, WAVE: 0.6},
    "grateful": {LOOK_AT_USER: 2.5, WAVE: 2.0},
    "proud": {LOOK_AROUND: 1.5},
    "grumpy": {GLANCE: 1.5, HOP: 0.1, LOOK_AT_USER: 0.3, WAVE: 0.1},
}

# How her personality leans them (personality.py traits, 0-1): a trait that
# boosts scales 1x-2x, one that reduces 1x-0.5x.
_TRAIT_FIDGET_BIAS: dict[str, dict[str, str]] = {
    GLANCE: {"curious": "boost"},
    LOOK_AROUND: {"curious": "boost", "explorer": "boost", "shy": "reduce"},
    LOOK_AT_USER: {"helpful": "boost", "talkative": "boost"},
    HOP: {"mischievous": "boost", "lazy": "reduce"},
    STRETCH: {"lazy": "boost"},
    WAVE: {"talkative": "boost", "shy": "reduce"},
}

# Coding isn't here: she already stays off your window then (ui_wander.py),
# and a little life at the edge of the screen is welcome while you work.
_FOCUS_MODES = frozenset({"music", "video", "fullscreen"})
_PLAY_GOALS = frozenset({goals.PLAY, goals.GET_ATTENTION, goals.DANCE})
_REST_GOALS = frozenset({goals.REST, goals.SUPPORT_FOCUS, goals.STAY_NEAR_USER})


@dataclass(frozen=True)
class DirectorSignals:
    """The pet's state for one tick -- plain data the Bubble assembles."""

    status: str = "idle"  # Bubble.status
    voice_live: bool = False  # her line's audio is playing
    dragging: bool = False
    petting: bool = False
    falling: bool = False
    performing: bool = False  # celebrating / dancing / playing dead / a pose you picked from the menu
    napping: bool = False
    focus_mode: str = "normal"  # DesktopContext.focus_mode
    wandering: bool = False
    cursor_play: bool = False  # following / chasing / running from the cursor
    sitting: bool = False
    goal: str | None = None  # NikkiState.daily_life.current_goal
    mood: str = "happy"


def mode_for(signals: DirectorSignals, attentive: bool = False) -> str:
    """Her mode for this tick: the first in MODE_ORDER whose signals hold."""
    s = signals
    if s.status in ("listening", "thinking", "speaking") or s.voice_live:
        return CONVERSING
    if s.dragging or s.petting or s.falling:
        return HANDLED
    if s.status == "reacting" or s.performing:
        return PERFORMING
    if s.napping or s.goal == goals.NAP:
        return ASLEEP
    if attentive:
        return ATTENTIVE
    if s.focus_mode in _FOCUS_MODES:
        return FOCUS
    if s.cursor_play or (s.goal in _PLAY_GOALS and not s.sitting):
        return PLAYING
    if s.wandering:
        return EXPLORING
    if s.sitting or s.goal in _REST_GOALS:
        return RESTING
    return PRESENT


class BehaviorDirector:
    """One per Bubble. observe() every tick; ask admit() / fidget_due() /
    may_wander() / may_quip(); the Bubble executes whatever it allows."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self.mode = PRESENT
        self.mode_since = 0.0
        self._attentive_until = 0.0
        self._last_beat_at = float("-inf")
        self._last_by_kind: dict[str, float] = {}
        self._last_fidget: str | None = None
        self._next_fidget_at: float | None = None
        self._arrive_look_at: float | None = None
        self.fidget_scale = 1.0  # user_controls' fidget frequency: >1 fidgets more often
        self.recent: list[tuple[float, str, bool]] = []  # (time, beat, reactive), newest last

    @property
    def profile(self) -> ModeProfile:
        return PROFILES[self.mode]

    def observe(self, signals: DirectorSignals, now: float) -> bool:
        """Updates her mode from this tick's signals; True when it changed."""
        mode = mode_for(signals, attentive=now < self._attentive_until)
        if mode == self.mode:
            return False
        if self.mode in (CONVERSING, HANDLED) and mode not in (CONVERSING, HANDLED):
            # Done talking / put down: stay with you a moment before
            # wandering back into her day -- and re-derive, since this
            # makes ATTENTIVE the answer unless something outranks it.
            self._attentive_until = now + ATTENTIVE_S
            mode = mode_for(signals, attentive=True)
        self.mode = mode
        self.mode_since = now
        self._schedule_fidget(now)
        return True

    # -- beats -----------------------------------------------------------------

    def admit(self, beat: str, now: float, *, reactive: bool = False) -> bool:
        """May this flourish play now? Reactive beats always may (and are
        recorded, so ambient ones give them room); ambient ones must fit the
        mode, the moment, and not repeat."""
        if not reactive and self.reason_to_skip(beat, now):
            return False
        self._record(beat, now, reactive)
        return True

    def reason_to_skip(self, beat: str, now: float) -> str | None:
        """Why an ambient beat wouldn't play now, or None if it would."""
        if beat not in self.profile.flourishes:
            return f"{beat} doesn't fit {self.mode}"
        if now - self.mode_since < SETTLE_S:
            return f"still settling into {self.mode}"
        if now - self._last_beat_at < BEAT_GAP_S:
            return "too soon after the last beat"
        repeat = REPEAT_HOP_S if beat == HOP else REPEAT_S
        if now - self._last_by_kind.get(beat, float("-inf")) < repeat:
            return f"{beat} just happened"
        return None

    def least_recent(self, candidates: list[str]) -> str:
        """Of several flourishes that could answer the same moment (hand
        play's "do a trick"), the one she's done least lately -- ties broken
        at random -- so she doesn't repeat herself. Not recorded: admit()
        does that."""
        never = float("-inf")
        oldest = min(self._last_by_kind.get(c, never) for c in candidates)
        return self._rng.choice([c for c in candidates if self._last_by_kind.get(c, never) == oldest])

    def _record(self, beat: str, now: float, reactive: bool) -> None:
        self._last_beat_at = now
        self._last_by_kind[beat] = now
        self.recent.append((now, beat, reactive))
        del self.recent[:-12]

    # -- autonomous rhythm -------------------------------------------------------

    def _schedule_fidget(self, now: float, delay: float | None = None) -> None:
        span = self.profile.fidget_s
        if span is None:
            self._next_fidget_at = None
            return
        if delay is None:
            delay = self._rng.uniform(*span) / max(self.fidget_scale, 0.05)
        self._next_fidget_at = now + delay

    def fidget_due(self, mood: str, now: float, traits: dict[str, float] | None = None) -> str | None:
        """The fidget she does now, if one is due -- chosen from what fits
        the mode, leaned by mood and personality, never the same one twice
        running."""
        if self._arrive_look_at is not None and now >= self._arrive_look_at:
            # Just got somewhere: look over at you first (the mode changed as
            # she stopped walking, so this skips the settling rule).
            self._arrive_look_at = None
            if LOOK_AT_USER in self.profile.flourishes and now - self._last_beat_at >= BEAT_GAP_S:
                self._record(LOOK_AT_USER, now, False)
                self._last_fidget = LOOK_AT_USER
                return LOOK_AT_USER
        if self._next_fidget_at is None:
            if self.profile.fidget_s is not None:
                self._schedule_fidget(now)  # first ask in a mode that fidgets (e.g. at startup)
            return None
        if now < self._next_fidget_at:
            return None
        self._schedule_fidget(now)
        options = [f for f in self.profile.fidgets if f != self._last_fidget] or list(self.profile.fidgets)
        bias = _MOOD_FIDGET_BIAS.get(mood, {})
        traits = traits or {}

        def weight(i: int, fidget: str) -> float:
            w = (len(options) - i) * bias.get(fidget, 1.0)  # earlier = more typical of the mode
            for trait, direction in _TRAIT_FIDGET_BIAS.get(fidget, {}).items():
                value = traits.get(trait, 0.0)
                w *= 1.0 + value if direction == "boost" else 1.0 - 0.5 * value
            return max(w, 0.01)

        weights = [weight(i, f) for i, f in enumerate(options)]
        for fidget in self._rng.choices(options, weights=weights, k=len(options)):
            if self.admit(fidget, now):
                self._last_fidget = fidget
                return fidget
        return None

    def arrived(self, now: float) -> None:
        """A walk just ended: the next thing she does is look over at you."""
        self._arrive_look_at = now + self._rng.uniform(*ARRIVE_LOOK_S)

    def may_wander(self) -> bool:
        return self.profile.wander

    def may_quip(self) -> bool:
        return self.profile.quips

    def faces_user(self) -> bool:
        return self.profile.face_user
