"""The pet's mood vocabulary -- 12 moods (the original four plus eight new
ones), each fully described by the data below and mapped onto sprite clips:
a mood says which clip the pet rests in (base_clip), how likely it is to
sit, turn around mid-walk, walk speed and pause lengths, the listening-glow
tint, the drawn-face expression (fallback path), and the things it says
unprompted. ui.py reads all of this from here so the mood system stays one
table instead of a wall of parallel dicts.

Most moods reuse the shared clips: "excited" rests in the walk clip (paces
in place), "content"/"sleepy" rest in the sleepy clip, everything else
rests in idle. "grumpy" is the one mood with its own dedicated pose -- the
generated skins (assets/skins/) ship a slumped-frown GRUMPY clip, and on
the built-in hand-drawn sheet (which has no such row) it degrades to idle.
Walk/turn/sit/bow clips are shared by every mood.
"""
from __future__ import annotations

# The full vocabulary. Order roughly matters for default-weight fallbacks.
MOODS = [
    "happy",
    "curious",
    "sleepy",
    "playful",
    "excited",
    "silly",
    "grumpy",
    "nervous",
    "content",
    "proud",
    "grateful",
    "shocked",
]

# base_clip: which sprite clip plays as the "at rest" pose. Every mood now
# has its own dedicated clip (make_avatar.py rows 17-24, sprites.HAPPY..
# SHOCKED) except sleepy/content (share the lounging "sleepy" pose) and
# excited (paces in place on the "walk" clip) -- those three already read
# fine sharing art, unlike the old scheme where 8 of the 12 moods all fell
# back to plain "idle". ui_animation.py's _sync_action falls back to idle
# itself if a clip resolves empty (a skin that hasn't been regenerated with
# rows 17-24 yet, e.g. a third-party skin folder), so this mapping is safe
# to point at clips that may not exist on every skin.
BASE_CLIP = {
    "happy": "happy",
    "curious": "curious",
    "sleepy": "sleepy",
    "playful": "playful",
    "excited": "happy",
    "silly": "silly",
    "grumpy": "grumpy",
    "nervous": "nervous",
    "content": "sleepy",
    "proud": "proud",
    "grateful": "grateful",
    "shocked": "shocked",
}

SIT_CHANCE = {
    "happy": 0.2,
    "curious": 0.15,
    "sleepy": 0.7,
    "playful": 0.1,
    "excited": 0.05,
    "silly": 0.1,
    "grumpy": 0.3,
    "nervous": 0.1,
    "content": 0.6,
    "proud": 0.2,
    "grateful": 0.3,
    "shocked": 0.1,
}

REVERSAL_CHANCE = {  # per-walk chance of changing its mind and heading back
    "happy": 0.25,
    "curious": 0.3,
    "sleepy": 0.1,
    "playful": 0.4,
    "excited": 0.5,
    "silly": 0.35,
    "grumpy": 0.15,
    "nervous": 0.2,
    "content": 0.08,
    "proud": 0.2,
    "grateful": 0.2,
    "shocked": 0.3,
}

# (min, max) idle pause between walks, in ms. Flat 30-70 *seconds* across
# every mood -- briefly tried 4-10 minutes, reverted after that read as "it
# stopped moving" rather than "it's pacing itself"; the original 4-10
# *seconds* swung too far the other way (combined with SIT_CHANCE, the pet
# could stand back up and sit right back down every 15-20s, reading as
# flickery/twitchy rather than settled). 30-70s holds each pose noticeably
# longer while still clearly alive. Kept as a per-mood dict, all moods
# pointing at the same range, so call sites that do
# WANDER_PAUSE_MS.get(mood, ...) don't need to change.
_FLAT_PAUSE = (30_000, 70_000)
WANDER_PAUSE_MS = {mood: _FLAT_PAUSE for mood in MOODS}

WALK_SPEED_PX = {  # per animation tick (~33ms) -- calm, natural movement
    "happy": 2.2,
    "curious": 2.2,
    "sleepy": 1.2,
    "playful": 2.8,
    "excited": 3.2,
    "silly": 2.8,
    "grumpy": 1.6,
    "nervous": 2.4,
    "content": 1.2,
    "proud": 2.2,
    "grateful": 2.0,
    "shocked": 1.6,
}

# Listening-glow tint (used by the breathing halo and sound waves). Thinking
# keeps its warm amber regardless of mood.
GLOW = {
    "happy": (115, 195, 255),   # fresh blue
    "curious": (120, 220, 200),  # teal
    "sleepy": (180, 160, 230),   # lavender
    "playful": (255, 150, 200),  # pink
    "excited": (255, 190, 110),  # warm orange
    "silly": (255, 130, 220),    # hot pink
    "grumpy": (150, 160, 175),   # slate
    "nervous": (200, 175, 120),  # mustard
    "content": (130, 215, 185),  # mint
    "proud": (255, 215, 120),    # gold
    "grateful": (165, 185, 255), # soft periwinkle
    "shocked": (225, 225, 245),  # pale
}

# Drawn-face fallback expression per mood (used only when sprite art is
# missing): mouth style + whether the eyes rest as sleepy slits.
FACE_MOUTH = {
    "happy": "smile",
    "curious": "neutral",
    "sleepy": "neutral",
    "playful": "smile",
    "excited": "smile",
    "silly": "smile",
    "grumpy": "frown",
    "nervous": "frown",
    "content": "smile",
    "proud": "smile",
    "grateful": "smile",
    "shocked": "o",
}
FACE_SLEEPY_EYES = {"sleepy", "content", "grumpy"}

QUIPS = {
    "happy": ["Just enjoying the desktop!", "Life's good today.", "Tap me if you need anything."],
    "curious": ["What are you working on?", "I wonder what's on your screen.", "Ooh, interesting."],
    "sleepy": ["*yawn* getting a bit sleepy...", "Might take a little nap soon."],
    "playful": ["Wanna see me walk around?", "I could use a little attention.", "Bored, tap me!"],
    "excited": ["So much energy today!", "Woo, I could run laps!", "Everything is exciting right now."],
    "silly": ["*giggles*", "I'm in a silly mood.", "Bet you can't catch me!", "Boop!"],
    "grumpy": ["Hmph.", "Not in the mood right now.", "*grumbles*", "Could you maybe not?"],
    "nervous": ["Everything okay out there?", "*peeks around*", "That was a loud noise."],
    "content": ["Mm, this is nice.", "Just cozily sitting here.", "Happy to be here."],
    "proud": ["I did that pretty well, if I say so myself.", "Feeling accomplished today.", "*chest puff*"],
    "grateful": ["Thanks for keeping me company.", "I appreciate you.", "Glad we hang out."],
    "shocked": ["Whoa!", "Did you see that?!"],
}

# Mood shifts are weighted by time of day: sleepy at 2am, playful mid-
# afternoon reads as having a rhythm, not dice-rolling. Each row sums to 1.
MOOD_WEIGHTS_BY_HOUR = {
    "night": {"sleepy": 0.30, "content": 0.15, "grateful": 0.10, "happy": 0.10, "curious": 0.08, "proud": 0.05, "silly": 0.05, "excited": 0.04, "playful": 0.04, "nervous": 0.03, "grumpy": 0.03, "shocked": 0.03},  # 23:00-05:59
    "morning": {"happy": 0.25, "curious": 0.20, "excited": 0.15, "grateful": 0.10, "content": 0.10, "proud": 0.05, "silly": 0.05, "playful": 0.04, "nervous": 0.02, "shocked": 0.02, "grumpy": 0.01, "sleepy": 0.01},  # 06:00-10:59
    "midday": {"curious": 0.22, "happy": 0.18, "excited": 0.12, "content": 0.12, "playful": 0.10, "silly": 0.08, "proud": 0.06, "grateful": 0.05, "nervous": 0.03, "shocked": 0.02, "grumpy": 0.01, "sleepy": 0.01},  # 11:00-16:59
    "evening": {"playful": 0.22, "happy": 0.18, "excited": 0.14, "silly": 0.12, "content": 0.10, "grateful": 0.08, "curious": 0.06, "proud": 0.04, "nervous": 0.02, "shocked": 0.02, "grumpy": 0.01, "sleepy": 0.01},  # 17:00-20:59
    "late_evening": {"sleepy": 0.20, "content": 0.18, "happy": 0.12, "grateful": 0.10, "playful": 0.10, "curious": 0.08, "excited": 0.06, "silly": 0.06, "proud": 0.04, "nervous": 0.02, "grumpy": 0.02, "shocked": 0.02},  # 21:00-22:59
}


def weights_for_hour(hour: int) -> dict[str, float]:
    if hour >= 23 or hour < 6:
        return MOOD_WEIGHTS_BY_HOUR["night"]
    if hour < 11:
        return MOOD_WEIGHTS_BY_HOUR["morning"]
    if hour < 17:
        return MOOD_WEIGHTS_BY_HOUR["midday"]
    if hour < 21:
        return MOOD_WEIGHTS_BY_HOUR["evening"]
    return MOOD_WEIGHTS_BY_HOUR["late_evening"]


def pick_mood(current: str | None, hour: int, rng=None, weights: dict[str, float] | None = None) -> str:
    """Weighted mood choice for a drift, excluding the current mood. When
    `weights` is given it replaces the hour table (Phase 3: a context-
    assembled table from hour + needs + recent sensor events); None keeps
    the plain time-of-day weighting."""
    import random

    rng = rng or random
    table = weights if weights is not None else weights_for_hour(hour)
    choices = [m for m in MOODS if m != current] or MOODS
    w = [table.get(m, 0.05) for m in choices]
    return rng.choices(choices, weights=w, k=1)[0]


def startup_mood(hour: int, rng=None, weights: dict[str, float] | None = None) -> str:
    """Mood the pet wakes up in -- any of the twelve, hour-weighted (or
    context-weighted when `weights` is given)."""
    import random

    rng = rng or random
    table = weights if weights is not None else weights_for_hour(hour)
    return rng.choices(MOODS, weights=[table.get(m, 0.05) for m in MOODS], k=1)[0]
