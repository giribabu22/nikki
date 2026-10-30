"""Social awareness / interaction policy (Phase 8 of the Character 2.0
plan): "improve Nikki's social awareness" so she becomes more active when
the user is available and quieter when they're busy.

Two layers:

1. `classify_activity()` maps the signals that already exist --
   context.classify_focus()'s coarse bucket (fullscreen/music/video/
   coding/normal, unchanged), the hour, and whether the user's gone
   OS-idle (session_watch.py) -- onto the plan's richer category
   vocabulary. Several of the plan's example categories (READING vs
   BROWSING vs WORKING vs FOCUSED, GAMING vs a fullscreen video) aren't
   actually distinguishable with the sensors this app has -- no keystroke-
   rate or per-app content reading -- so this is honest about it: those
   collapse onto the best available bucket rather than pretending to a
   precision the signals don't support. The full vocabulary is still
   defined so later phases (or a genuinely new sensor) have somewhere to
   plug in without a rename.

2. `policy_for()` maps a category onto one of four interaction tiers (the
   plan's own rule list, minus "actively interacting -> high engagement",
   which is already structural -- state_machine.py's CONVERSATION/
   ATTENTION tiers already outrank AMBIENT regardless of activity
   category, so there's nothing for this layer to add there):

     QUIET       meeting / fullscreen (game or video) -- no ambient
                 chatter at all
     SUPPRESSED  working/coding -- "highly focused", rare interruptions
     SUBTLE      music/late-night/generic normal use -- "mildly focused"
     ENGAGED     idle / stepped away -- "allow more interaction"

Wired into the existing ambient-chatter guards (ui_speech.py's
_maybe_quip/_maybe_fidget, replacing their old ad hoc
`focus_mode in ("fullscreen", "coding")` checks) and two purely-flavor
reactions (_on_habit_detected/_on_routine_transition) -- deliberately NOT
wired into the once-a-day morning briefing/evening recap, which mark
themselves "already announced today" the instant they're due regardless of
whether they actually got to speak; adding a stricter gate there risks a
whole day silently going by with no briefing.
"""
from __future__ import annotations

# -- category vocabulary (plan section 12) -----------------------------

WORKING = "WORKING"
GAMING = "GAMING"
WATCHING = "WATCHING"
MEETING = "MEETING"
MUSIC = "MUSIC"
READING = "READING"
BROWSING = "BROWSING"
IDLE = "IDLE"
AWAY = "AWAY"
FOCUSED = "FOCUSED"
RELAXING = "RELAXING"
LATE_NIGHT = "LATE_NIGHT"
BUSY = "BUSY"

# -- interaction policy tiers --------------------------------------------

QUIET = "quiet"
SUPPRESSED = "suppressed"
SUBTLE = "subtle"
ENGAGED = "engaged"

_POLICY = {
    MEETING: QUIET,
    GAMING: QUIET,
    WATCHING: QUIET,
    WORKING: SUPPRESSED,
    BUSY: SUPPRESSED,
    MUSIC: SUBTLE,
    LATE_NIGHT: SUBTLE,
    FOCUSED: SUBTLE,
    READING: SUBTLE,
    BROWSING: SUBTLE,
    IDLE: ENGAGED,
    RELAXING: ENGAGED,
    AWAY: ENGAGED,
}

_LATE_NIGHT_HOURS = range(0, 6)  # midnight-5:59am

# How much _next_quip_delay_ms's base interval scales per tier -- lower
# means quips come *more* often (the "more active when available" half of
# the exit criteria); QUIET/SUPPRESSED barely matter since callers already
# skip quipping outright at those tiers, but a value is defined for every
# tier so the mapping stays total.
_QUIP_INTERVAL_MULTIPLIER = {
    QUIET: 2.0,
    SUPPRESSED: 1.5,
    SUBTLE: 1.0,
    ENGAGED: 0.7,
}


def classify_activity(focus_mode: str, hour: int, meeting_active: bool = False, os_idle: bool = False) -> str:
    """The richer activity category for `focus_mode` (context.
    classify_focus's output), `hour` (0-23), and the two signals
    classify_focus doesn't see: an active scheduled meeting
    (meetings.py) and OS-level input idleness (session_watch.py)."""
    if meeting_active:
        return MEETING
    if os_idle:
        return AWAY
    if focus_mode == "fullscreen":
        return GAMING
    if focus_mode == "video":
        return WATCHING
    if focus_mode == "music":
        return MUSIC
    if focus_mode == "coding":
        return WORKING
    if hour in _LATE_NIGHT_HOURS:
        return LATE_NIGHT
    return FOCUSED


def policy_for(category: str) -> str:
    """The interaction tier for `category`, defaulting to SUBTLE for an
    unrecognized category rather than raising -- "mildly focused" is a
    reasonable, non-disruptive default when the category system doesn't
    have an entry."""
    return _POLICY.get(category, SUBTLE)


def allows_ambient(category: str) -> bool:
    """False only at the QUIET tier (meeting/fullscreen) -- the coarse
    yes/no most ambient-reaction call sites need."""
    return policy_for(category) != QUIET


def allows_chatter(focus_mode: str, hour: int, meeting_active: bool = False, os_idle: bool = False) -> bool:
    """True unless the current tier is QUIET or SUPPRESSED -- stricter
    than allows_ambient(): used by the idle-quip/fidget timers, which
    should back off during focused work (SUPPRESSED), not just full
    meetings/fullscreen (QUIET)."""
    tier = policy_for(classify_activity(focus_mode, hour, meeting_active, os_idle))
    return tier not in (QUIET, SUPPRESSED)


def quip_interval_multiplier(category: str) -> float:
    return _QUIP_INTERVAL_MULTIPLIER.get(policy_for(category), 1.0)
