"""Generalized reaction registry (Phase 9 of the living-companion roadmap).

Replaces ui.py's hardcoded reaction `if`-chain (proximity greeting, music
dance, presence greeting, notification speech, pickup/drag teasing) with a
declarative table now that the Phase 0 bus carries all these events anyway.
The line pools are moved here *verbatim* from ui.py so no content is lost
(tests/test_reactions.py pins each ported entry to its original lines), and
one dispatcher in ui.py consults the table via bus subscription.

New entries added as table rows, not new `if` branches in ui.py:
  - click          -> small jump flourish
  - double_click   -> surprised line + jump
  - meeting_started-> quiet mode (mutes the pet) using meetings.py data
  - ignored        -> a visible sulk (EMO-style: being left alone long
    enough for affection's multi-day grace decay to actually apply gets a
    physical reaction, not just a quieter mood/needs number)

A reaction entry is a dict:
  lines      spoken lines (or prefix + the event's text for notifications)
  cooldown_s minimum seconds between firings (None/unset = no limit)
  chance     probability of firing when triggered (default 1.0)
  condition  named predicate evaluated against the dispatcher's context
  animation  "dance" | "jump" | "surprised" | "slide" | "sulk" | "celebrate"
             | "die" | "wave" | "happy" | "bow" | "stretch" | "spin"
             | "random" (one of the others) | None
  action     "quiet_mode" | None
  mood       the emotion this reaction speaks in (one of moods.MOODS) --
             the Nikki Performance Controller's per-line emotion, so the
             line's voice delivery AND its body action (performance.py's
             matrix) match what the animation is already doing, instead of
             an excited cheer being spoken in whatever the ambient mood
             happens to be. Omitted = fall back to the persistent mood.

response_for(event, ctx) is the pure decision: given the event name and a
context snapshot (status, dragging, wandering, dancing, last-firing times,
now, roll), it returns the entry to execute or None. Everything Qt-specific
lives in ui_reactions.py's dispatcher; this module is pure so tests can drive it.
"""
from __future__ import annotations

import logging
import random
from typing import Any

logger = logging.getLogger(__name__)


PROXIMITY_LINES = ["Oh, hi there!", "Oo, you're close!", "Hello!", "*peeks up at you*"]

MUSIC_LINES = [
    "Ooh, I like this song!",
    "Woo, some music!",
    "*dances along*",
    "This one's got a good beat.",
    "Ba-dum-dum, ba-dum-dum!",
]

PRESENCE_LINES = ["Oh, hi there!"]

NOTIFICATION_PREFIX = "New notification: "

DRAG_FIRST_LINES = ["Whee!", "Where are we going?", "Okay!"]

DRAG_ANNOYED_LINES = [
    "Okay, that's enough moving me around!",
    "Hey! A little personal space, please.",
    "Alright, alright, put me down!",
]

FALL_LINES = ["Whoaaa!", "Oof!", "Down we go!", "Gravity wins again!"]

PUSHED_LINES = [
    "Whoa!",
    "Hey! Watch it!",
    "Careful!",
    "Whoa, easy there!",
    "Oof! Almost lost my footing!",
    "Hey, what was that for?",
]

PUSHED_GRUMPY_LINES = [
    "Stop pushing me!",
    "Hey! Hands to yourself!",
    "I have feelings too, you know!",
    "Knock it off!",
    "Okay, that's really not funny anymore.",
]

CLICK_LINES = []

DOUBLE_CLICK_LINES = ["Whoa!", "A double click, huh?", "*startled*"]

MEETING_STARTED_LINES = [
    "Meeting time — I'll go quiet.",
    "In {text} — quiet mode on.",
]

WINDOW_MOVED_LINES = [
    "Whoa, that window moved!",
    "*loses its balance*",
    "Careful with that window!",
]

SULK_LINES = [
    "*sulks* You've been gone a while...",
    "Oh, so you DO remember I exist.",
    "*turns away, a little hurt*",
    "I was starting to think you forgot about me.",
]

PETTED_LINES = [
    "*happy wiggle*",
    "Mmm, that's nice.",
    "Aww!",
    "*leans into it*",
]

RUN_AWAY_LINES = ["Catch me if you can!", "*bolts*", "Can't catch me!"]

CHASE_START_LINES = ["Come here, you!", "I'm gonna get you!", "*takes off after the cursor*"]

GOTCHA_LINES = ["Gotcha!", "Got you!", "*pounces triumphantly*", "Ha! Caught you!"]

SIT_BESIDE_LINES = ["Hi! Mind if I sit here?", "*settles in beside you*"]

WELCOME_BACK_LINES = ["Welcome back!", "Oh, hi again!", "*bounces over*", "There you are!"]

BUILD_SUCCESS_LINES = ["Build's green! Nice work!", "It passed! Woo!", "*cheers* Build succeeded!"]

BUILD_FAILURE_LINES = ["Aw, the build failed.", "*looks disappointed* Build's red.", "Uh oh, that one broke."]

DOWNLOAD_COMPLETED_PREFIX = "Download finished: "

WEATHER_RAIN_LINES = ["Looks like rain -- *pops open a tiny umbrella*", "Rainy out there today!"]

WEATHER_SNOW_LINES = ["Ooh, snow! *bundles up*", "Brr, it's snowing out there."]

WEATHER_SUNNY_LINES = ["Sunny out! *puts on sunglasses*", "What a bright day!"]

DEATH_LINES = [
    "You got me! *dramatic collapse*",
    "Ugh... tell my charger... I loved her...",
    "*gasps* Right in the... wherever pets keep their feelings...",
    "Oh, the humanity! *keels over*",
]

REVIVE_LINES = [
    "Okay, I'm alive again!",
    "*sits up* Wow, that felt weird.",
    "Back from the beyond. Nice shot though.",
    "Respawned! Try to miss next time.",
]

GAME_WIN_LINES = [
    "Woohoo, you win! *confetti explosion*",
    "Yes! Nailed it! Victory is yours!",
    "*throws confetti* Well played!",
    "You got me! Nice work, champ!",
]

GESTURE_FIST_LINES = ["Ooh, a fist bump?", "*bumps back*", "Grabby hands!"]

GESTURE_POINT_LINES = ["What are you pointing at?", "*looks where you're pointing*", "Ooh, over there?"]

HAND_WAVE_LINES = ["Hi!", "Hello!", "*waves back*", "Hey there!"]
HAND_FIST_LINES = ["Yeah!", "Woo!", "Let's go!"]
HAND_THUMBS_UP_LINES = ["Thanks!", "Yay!", "*beams*", "Aww, thank you!"]
HAND_POINT_LINES = ["Watch this!", "Ta-da!", "How about this?", "Ooh, a trick!"]

GAME_LOSS_LINES = [
    "Ha! Better luck next time.",
    "*does a little victory dance* Too easy!",
    "Nice try... not quite though!",
    "I win this one -- don't feel too bad about it.",
]


REACTIONS = {
    "proximity": [
        {"lines": PROXIMITY_LINES, "cooldown_s": 600, "condition": "idle_and_not_dragging", "mood": "curious"},
    ],
    "music": [
        {
            "cooldown_s": 120,
            "chance": 0.4,
            "condition": "music_ok",
            "animation": "dance",
        },
    ],
    "long_listening": [
        {"lines": MUSIC_LINES, "cooldown_s": 60, "condition": "music_ok", "mood": "playful"},
    ],
    "presence": [
        {"lines": PRESENCE_LINES, "cooldown_s": 180, "condition": "idle_and_not_dragging", "mood": "happy"},
    ],
    "notification": [
        {"prefix": NOTIFICATION_PREFIX, "cooldown_s": 15, "condition": "idle_and_not_dragging", "mood": "curious"},
    ],
    "drag": [
        {"lines": DRAG_FIRST_LINES, "condition": "always", "mood": "playful"},
    ],
    "teased": [
        {"lines": DRAG_ANNOYED_LINES, "condition": "always", "mood": "grumpy"},
    ],
    "pushed": [
        {"lines": PUSHED_LINES, "cooldown_s": 3, "condition": "always", "animation": "stumble", "mood": "shocked"},
    ],
    "fell": [
        {"lines": FALL_LINES, "cooldown_s": 60, "condition": "always", "animation": "landing", "mood": "shocked"},
    ],
    "click": [
        {"lines": CLICK_LINES, "cooldown_s": 0, "condition": "always", "animation": "jump"},
    ],
    "double_click": [
        {"lines": DOUBLE_CLICK_LINES, "cooldown_s": 0, "condition": "always", "animation": "surprised", "mood": "shocked"},
    ],
    "meeting_started": [
        {"lines": MEETING_STARTED_LINES, "cooldown_s": 0, "condition": "always", "action": "quiet_mode", "mood": "content", "ambient": False},
    ],
    "window_moved": [
        {"cooldown_s": 15, "condition": "idle_and_not_dragging", "animation": "stumble", "mood": "shocked"},
    ],
    "ignored": [
        {"lines": SULK_LINES, "cooldown_s": 3600, "condition": "idle_and_not_dragging", "animation": "sulk", "mood": "grumpy"},
    ],
    "petted": [
        {"lines": PETTED_LINES, "cooldown_s": 2, "condition": "always", "animation": "jump", "mood": "happy"},
    ],
    "run_away": [
        {"lines": RUN_AWAY_LINES, "cooldown_s": 300, "condition": "always", "mood": "playful"},
    ],
    "chase_start": [
        {"lines": CHASE_START_LINES, "cooldown_s": 300, "condition": "always", "mood": "playful"},
    ],
    "chase_caught": [
        {"lines": GOTCHA_LINES, "cooldown_s": 0, "condition": "always", "animation": "jump", "mood": "excited"},
    ],
    "sit_beside": [
        {"lines": SIT_BESIDE_LINES, "cooldown_s": 300, "condition": "always", "mood": "happy"},
    ],
    "welcomed_back": [
        {"lines": WELCOME_BACK_LINES, "cooldown_s": 600, "condition": "idle_and_not_dragging", "animation": "jump", "mood": "happy"},
    ],
    "build_success": [
        {"lines": BUILD_SUCCESS_LINES, "cooldown_s": 0, "condition": "always", "animation": "jump", "mood": "excited"},
    ],
    "build_failure": [
        {"lines": BUILD_FAILURE_LINES, "cooldown_s": 0, "condition": "always", "animation": "sulk", "mood": "grumpy"},
    ],
    "download_completed": [
        {"prefix": DOWNLOAD_COMPLETED_PREFIX, "cooldown_s": 0, "condition": "idle_and_not_dragging", "mood": "happy"},
    ],
    "weather_rain": [
        {"lines": WEATHER_RAIN_LINES, "cooldown_s": 1800, "condition": "idle_and_not_dragging", "mood": "content"},
    ],
    "weather_snow": [
        {"lines": WEATHER_SNOW_LINES, "cooldown_s": 1800, "condition": "idle_and_not_dragging", "mood": "excited"},
    ],
    "weather_sunny": [
        {"lines": WEATHER_SUNNY_LINES, "cooldown_s": 1800, "condition": "idle_and_not_dragging", "mood": "happy"},
    ],
    "quick_draw_hit": [
        {"lines": DEATH_LINES, "cooldown_s": 0, "condition": "always", "animation": "die", "mood": "shocked"},
    ],
    "game_win": [
        {"lines": GAME_WIN_LINES, "cooldown_s": 0, "condition": "always", "animation": "celebrate", "ambient": False, "mood": "excited"},
    ],
    "game_loss": [
        {"lines": GAME_LOSS_LINES, "cooldown_s": 0, "condition": "always", "animation": "jump", "ambient": False, "mood": "playful"},
    ],
    "gesture_fist": [
        {"lines": GESTURE_FIST_LINES, "cooldown_s": 20, "condition": "always", "animation": "jump", "mood": "playful"},
    ],
    "gesture_point": [
        {"lines": GESTURE_POINT_LINES, "cooldown_s": 20, "condition": "always", "mood": "curious"},
    ],
    "hand_play_wave": [
        {"lines": HAND_WAVE_LINES, "cooldown_s": 2, "condition": "always", "animation": "wave", "mood": "happy"},
    ],
    "hand_play_fist": [
        {"lines": HAND_FIST_LINES, "cooldown_s": 2, "condition": "always", "animation": "celebrate", "mood": "excited"},
    ],
    "hand_play_thumbs_up": [
        {"lines": HAND_THUMBS_UP_LINES, "cooldown_s": 2, "condition": "always", "animation": "happy", "mood": "grateful"},
    ],
    "hand_play_point": [
        {"lines": HAND_POINT_LINES, "cooldown_s": 2, "condition": "always", "animation": "random", "mood": "playful"},
    ],
    "user_sad": [
        {"lines": ["Hey, you seem a little down. I'm right here if you want to talk."], "cooldown_s": 300, "condition": "idle_and_not_dragging", "mood": "content"},
    ],
    "user_tired": [
        {"lines": ["You look a bit worn out -- maybe take a quick water break or rest your eyes."], "cooldown_s": 300, "condition": "idle_and_not_dragging", "mood": "content"},
    ],
}


def condition_met(name: str, ctx: dict) -> bool:
    """Evaluate a named predicate against the dispatcher's context dict."""
    if name in (None, "always"):
        return True
    if name == "idle_and_not_dragging":
        return ctx.get("status") == "idle" and not ctx.get("dragging", False)
    if name == "music_ok":
        return (
            ctx.get("status") == "idle"
            and not ctx.get("dragging", False)
            and not ctx.get("wandering", False)
            and not ctx.get("dancing", False)
        )
    return True


def response_for(event: str, ctx: dict) -> dict | None:
    """The entry to execute for this event, or None when gated out by
    condition, cooldown, or chance. Pure -- ui_reactions.py's dispatcher runs the
    result."""
    entry = (REACTIONS.get(event) or [None])[0]
    if entry is None:
        return None
    if not condition_met(entry.get("condition"), ctx):
        return None
    cooldown = entry.get("cooldown_s", 0)
    last = ctx.get("last", {})
    if last.get(event, -cooldown) + cooldown > ctx.get("now", 0.0):
        return None
    if ctx.get("roll", 1.0) > entry.get("chance", 1.0):
        return None
    return entry


def resolve_reaction_speech(
    event: str,
    entry: dict,
    ctx: dict | None = None,
    payload: dict | None = None,
    state: Any = None,
) -> tuple[str | None, str | None, str | None]:
    """Resolve speech for a triggered reaction, delegating to dynamic LLM generation
    or autonomous brain reasoning instead of playing static repetitive lines.
    
    Returns (spoken_text, emotion, body_action).
    - If the autonomous brain/LLM chooses silence (e.g. user busy or subtle moment), returns (None, None, None).
    - If dynamic LLM provides speech, returns the dynamic natural utterance, emotion, and body animation.
    - If the LLM is offline or uninitialized, falls back cleanly to entry['lines'] or prefix.
    """
    ctx_dict = dict(ctx or {})
    if payload:
        ctx_dict.update(payload)
    text = (payload or {}).get("text") or ctx_dict.get("text") or ""

    if not entry.get("prefix") and not entry.get("lines"):
        return None, entry.get("mood"), entry.get("animation")

    try:
        from nikki.ai import intelligence
        if hasattr(intelligence, "evaluate_proactive_opportunity"):
            opp = intelligence.evaluate_proactive_opportunity(state, event, ctx_dict)
            if opp is not None:
                should_speak = opp.get("should_speak", True) if isinstance(opp, dict) else getattr(opp, "should_speak", True)
                if not should_speak:
                    return None, None, None
                speech = opp.get("speech") if isinstance(opp, dict) else getattr(opp, "speech", None)
                if speech and str(speech).strip():
                    emotion = opp.get("emotion") if isinstance(opp, dict) else getattr(opp, "emotion", None)
                    body_action = opp.get("body_action") if isinstance(opp, dict) else getattr(opp, "body_action", None)
                    return str(speech).strip(), emotion or entry.get("mood"), body_action or entry.get("animation")
    except Exception as exc:
        logger.debug("Dynamic speech evaluation for %s failed: %s", event, exc)

    if entry.get("prefix") and text:
        return f"{entry['prefix']}{text}", entry.get("mood"), entry.get("animation")
    if entry.get("lines"):
        lines = entry["lines"]
        if event == "pushed" and ctx_dict.get("mood") == "grumpy":
            lines = PUSHED_GRUMPY_LINES
        line = random.choice(lines)
        if "{text}" in line and text:
            line = line.format(text=text)
        return line, entry.get("mood"), entry.get("animation")

    return None, entry.get("mood"), entry.get("animation")
