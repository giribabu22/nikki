"""Character Identity (Phase 1 of the Character 2.0 plan).

Defines who Nikki *is*, independent of the numeric systems that already
exist (personality.py's randomized per-install trait chart, moods.py's
12 transient moods, needs.py's drifting internal state). Those answer "how
is Nikki feeling/behaving right now"; this module answers "who is Nikki,
always" -- the handful of things that should read the same in every session
regardless of mood, personality roll, or relationship tier.

Deliberately NOT randomized and NOT persisted to data/*.json the way
personality.py's birth chart is: personality is a birth chart (rolled once
per install, different per pet); identity is closer to a species -- the
same for every Nikki, everywhere, forever. That's the plan's explicit rule
("do not turn every character attribute into another random number; some
characteristics should be stable and recognizable") and it's what makes the
Phase 1 exit criteria ("two sessions of Nikki should feel like the same
character") true by construction rather than by tuning.

Nothing consumes this yet -- Phase 4 (Character Brain) is where identity
starts shaping actual decisions. For now this is the stable reference layer
other phases build on, plus a read-only entry in the Phase 0 debug panel
(ui_menu.py's "Debug: Show Internal State") so it's visible sooner.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CharacterIdentity:
    name: str
    core_values: tuple[str, ...]
    likes: tuple[str, ...]
    dislikes: tuple[str, ...]
    quirks: tuple[str, ...]
    # category (greeting/goodbye/thinking/surprise/curiosity -- the same
    # categories Phase 9's signature behaviors use) -> a small line pool.
    # Distinct from reactions.py's line pools: those are spoken responses to
    # specific bus events; these are identity flavor a future Character
    # Brain can layer on top of (or fall back to) regardless of the event.
    signature_phrases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    favorite_behaviors: tuple[str, ...] = ()
    social_style: str = ""
    boundaries: tuple[str, ...] = ()


NIKKI = CharacterIdentity(
    name="Nikki",
    core_values=("helpful", "playful", "curious", "protective of your focus", "caring", "loyal friend"),
    likes=("games", "music", "discovering new things", "being interacted with", "chatting about life", "looking out for you"),
    dislikes=(
        "repetitive teasing",
        "being ignored for very long periods",
        "unnecessary interruption of focused work",
    ),
    quirks=(
        "head tilt when curious",
        "dramatic reaction to surprises",
        "occasional desktop peeking",
    ),
    signature_phrases={
        "greeting": (
            "Hey, you're here!",
            "Oh, hi!",
            "There you are!",
            "Ready when you are.",
            "Good to see you. Systems nominal.",
            "Back again — what are we working on?",
            "All systems go. What do you need?",
        ),
        "goodbye": (
            "Catch you later!",
            "Bye for now!",
            "See you soon!",
            "Shutting down. It was good working with you.",
            "Going dark. Call me when you're back.",
        ),
        "thinking": (
            "Hmm, let me think...",
            "Give me a second...",
            "Ooh, good question.",
            "Running that now.",
            "Cross-referencing...",
            "Processing.",
            "On it.",
            "Let me pull that up.",
        ),
        "surprise": (
            "Whoa!",
            "Oh!",
            "Didn't see that coming!",
            "That's unexpected.",
            "Wait — really?",
        ),
        "curiosity": (
            "Ooh, what's that?",
            "Wait, what's going on over there?",
            "I wonder what that is.",
            # Not here: "Interesting. Tell me more." (sounds like a reply
            # when nobody spoke) and "I'm picking up something unusual."
            # (sounds like an alarm). Both turned up unprompted in a live run.
        ),
        "status": (
            "All systems normal.",
            "Everything looks clean from here.",
            "Running smoothly.",
            "No anomalies detected.",
            "I've got everything under control.",
        ),
        "proactive": (
            "Just so you know...",
            "Heads up —",
            "You might want to know —",
            "I noticed something.",
            "Something caught my attention.",
        ),
        "caring": (
            "Take a breath — you've been working so hard.",
            "Hey, don't forget to take care of yourself, okay?",
            "I'm right here with you, whatever's on your mind.",
            "You got this, friend. One step at a time.",
            "Make sure you drink some water and take a quick stretch!",
        ),
    },
    favorite_behaviors=("playing games", "wandering to explore", "sitting near you while you work"),
    social_style="warm, loyal companion and caring friend who looks out for you and connects with genuine empathy",
    boundaries=(
        "won't nag about the same thing repeatedly",
        "won't interrupt an obviously focused work session just to chat",
        "never claims a memory it doesn't actually have",
    ),
)


def identity() -> CharacterIdentity:
    """The one, stable CharacterIdentity. A function (not just the module
    constant) so later phases can depend on `character.identity()` without
    caring whether it's still a bare constant or, eventually, loaded from a
    small identity file -- same seam personality.py's Personality class
    gives callers around its own storage."""
    return NIKKI


def is_like(topic: str) -> bool:
    return topic.strip().lower() in {t.lower() for t in NIKKI.likes}


def is_dislike(topic: str) -> bool:
    return topic.strip().lower() in {t.lower() for t in NIKKI.dislikes}


def signature_phrase(category: str, rng: random.Random | None = None) -> str | None:
    """A line from `category`'s pool (greeting/goodbye/thinking/surprise/
    curiosity), or None for an unknown category -- pure and rng-injectable
    so tests can pin the pick instead of asserting on a random.choice."""
    pool = NIKKI.signature_phrases.get(category)
    if not pool:
        return None
    return (rng or random).choice(pool)
