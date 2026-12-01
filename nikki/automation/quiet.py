""""Be quiet" in the ways people actually say it.

commands._MUTE_RE only took "mute" / "go to sleep" alone. From real use, all
of these went to small talk and she kept talking:

    "Mute yourself. Mute."            "Be quiet."
    "Sleep mute."                     "Okay, you can mute you can sit for a while"
    "Hey, I knew you were listening. Can you silent for some time?"
    "can you quite mute for some time because you are disturbing me"

quiet_request() recognizes them (including Whisper's "quite" for "quiet"),
while leaving alone sentences that only mention the words: "let me unmute",
"mute the volume" (the system-volume intent), "my commute", "the mutex",
"I couldn't sleep", "don't be quiet", "it's quiet in here".

It returns the duration when one is given ("for 20 minutes", "for some
time"), so the caller can make the quiet expire on its own.
"""
from __future__ import annotations

import re
from datetime import timedelta

# Phrases that are a request for her to stop talking.
_QUIET_RE = re.compile(
    r"\b(?:"
    r"mute(?: your ?self)?"
    r"|be (?:quiet|quite|silent)"
    r"|(?:stay|keep|go|remain) (?:quiet|quite|silent)"
    r"|(?:can|could|will|would) you (?:please )?(?:be |stay |keep |go )?(?:quiet|quite|silent)"
    r"|quiet (?:down|please|now|for)"
    r"|silent (?:for|please|now|mode)"
    r"|silence(?: please| now)?$"
    r"|shut up"
    r"|stop talking"
    r"|(?:don'?t|do not) (?:talk|speak|say anything)"
    r"|(?:you are|you're) (?:disturbing|distracting|bothering) me"
    r"|(?:shh+|shush|hush)"
    r"|zip it"
    r"|keep it down"
    r"|go to sleep"
    r")\b"
)
# Mentions that are not a request to her.
_NOT_QUIET_RE = re.compile(
    r"\bunmute\b"
    r"|\bmute (?:the |my )?(?:volume|sound|audio|speakers?|laptop|computer|pc|system|tab|video|mic|microphone|call)\b"
    r"|\b(?:volume|sound|audio)\b.*\bmute\b"
    r"|\b(?:don'?t|do not|never|no need to|not) (?:be |go |stay |keep )?(?:mute|quiet|silent)\b"
    r"|\b(?:couldn'?t|can'?t|could not|cannot|didn'?t|did not|unable to) go to sleep\b"
    r"|\b(?:it'?s|it is|so|very|too) (?:quiet|silent)\b"
    r"|\bwhy (?:are|were) you (?:quiet|silent|mute)"
)
# Longer than this and the words are more likely a story than a request
# ("my friend told me to shut up and ..."), unless the request opens it or
# the sentence explicitly addresses her ("you are disturbing me").
_MAX_WORDS = 16
_ADDRESSED_RE = re.compile(r"\b(?:you|yourself|nikki|niki|nicky)\b")

_SOME_TIME = timedelta(minutes=30)
_A_BIT = timedelta(minutes=10)
_DURATION_RE = re.compile(r"\bfor (?P<n>\d+|a|an|one|two|five|ten|fifteen|twenty|thirty) ?(?P<unit>min(?:ute)?s?|hours?|hrs?)\b")
_WORD_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30}


def quiet_request(text: str) -> tuple[bool, timedelta | None]:
    """(is a request to be quiet, how long -- None for until woken)."""
    lowered = " ".join((text or "").lower().replace(".", " . ").split())
    if not lowered or _NOT_QUIET_RE.search(lowered):
        return False, None
    match = _QUIET_RE.search(lowered)
    if match is None:
        return False, None
    words = lowered.split()
    if len(words) > _MAX_WORDS and match.start() > 12 and not _ADDRESSED_RE.search(lowered):
        return False, None
    return True, _duration(lowered)


def _duration(lowered: str) -> timedelta | None:
    m = _DURATION_RE.search(lowered)
    if m:
        raw = m.group("n")
        n = int(raw) if raw.isdigit() else _WORD_NUMBERS.get(raw, 1)
        unit = m.group("unit")
        return timedelta(hours=n) if unit.startswith("h") else timedelta(minutes=n)
    if re.search(r"\bfor (?:some|a little) (?:time|while)\b", lowered):
        return _SOME_TIME
    if re.search(r"\bfor a (?:bit|while|few minutes|moment)\b", lowered):
        return _A_BIT
    return None
