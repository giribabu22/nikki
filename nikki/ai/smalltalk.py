"""Small talk Nikki can answer without her AI brain.

When every model is unreachable (free models get rate-limited), ordinary
chat used to get "My head's a little foggy -- ask me again in a minute?"
even for "what are you doing" or "I'm bored". This answers the everyday
lines a friend would answer without thinking, in the same easy tone,
Hinglish included. Anything else (a real question) returns None and the
caller keeps its honest "my brain isn't answering" line.

Pure: reply() takes the text and the hour, so tests drive it directly.
"""
from __future__ import annotations

import random
import re

# (pattern, replies). First match wins, so specific lines come first.
# A reply may use {thing} (what they're watching/playing) and {part} (the
# part of the day: morning/afternoon/evening/night).
_RULES: list[tuple[re.Pattern, tuple[str, ...]]] = []


def _rule(pattern: str, *replies: str) -> None:
    _RULES.append((re.compile(pattern, re.IGNORECASE), replies))


_rule(
    r"\b(?:watch(?:ing)?|gonna watch|going to watch|planning to watch)\s+(?P<thing>[\w' ]{2,40})",
    "Ooh, {thing}! Enjoy it. I'll keep it down.",
    "{thing}? Good pick. Have fun, I'll be right here.",
)
_rule(
    r"\b(?:play(?:ing)?)\s+(?P<thing>(?!rock|music|song)[\w' ]{2,30})",
    "{thing}, nice! Good luck.",
)
_rule(
    r"\b(?:bor(?:ed|ing)|so bored|nothing to do)\b",
    "Bored, huh? Want to play rock paper scissors with me, or should I put on some music?",
    "Boredom alert! We could play a game, or I can find you a song. Your pick.",
)
_rule(
    r"\b(?:tired|sleepy|exhausted|thak gaya|neend)\b",
    "You sound tired. Maybe a short break, or some water?",
    "Long {part}, huh? Go easy on yourself.",
)
_rule(
    r"\b(?:need to|have to|got to|gotta|must) (?:do |finish )?(?:some )?work\b|\bwork (?:hai|karna)\b",
    "Got it, work mode. I'll stay quiet so you can focus.",
    "Okay, go get it done. I'll be right here if you need me.",
)
_rule(
    r"\b(?:are you|r u) (?:mad|angry|upset|annoyed)\b|\bgussa\b",
    "Not at all! I'm just a little slow sometimes.",
    "Me? Never. Just thinking slowly today.",
)
_rule(
    r"\b(?:what(?:'s| is| are)? (?:you|u) doing|wyd|what are you up to|kya kar rah[ei])\b",
    "Just hanging out on your taskbar this {part}. What about you?",
    "Keeping an eye on things down here. You?",
)
_rule(
    r"\b(?:how are you|how r u|how(?:'s| is) it going|kaise ho|kaisi ho)\b",
    "I'm good! Happy you asked. How's your {part} going?",
    "Doing great. How about you?",
)
_rule(
    r"^(?:thanks|thank you|thx|thank u|shukriya|dhanyavad)\b",
    "Anytime!",
    "Happy to help.",
)
_rule(
    r"^(?:no+|nah|nope)?[ ,]*(?:nothing|nothing much|kuch nahi|nahi kuch)\b",
    "Fair enough. I'll be right here.",
    "Okay! Just say the word if something comes up.",
)
_rule(
    r"^(?:hi|hey|hello|hii+|yo|sup|namaste)\b",
    "Hey! What's up?",
    "Hi! Good to hear you.",
)
_rule(
    r"\b(?:sit (?:there|here|with me)|stay (?:there|here)|just sit)\b",
    "Okay, I'll just sit here with you.",
)


def _part_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def _clean_thing(raw: str) -> str:
    words = raw.strip().split()
    # "naruto now", "naruto tonight yaar": the thing, not the filler after it.
    stop = {"now", "tonight", "today", "yaar", "bro", "later", "again", "with", "on", "and", "for"}
    kept = []
    for word in words:
        if word.lower() in stop:
            break
        kept.append(word)
    thing = " ".join(kept[:4])
    return thing[:1].upper() + thing[1:] if thing else ""


def reply(text: str, hour: int, rng: random.Random | None = None) -> str | None:
    """A friendly answer to an everyday line, or None when it isn't small
    talk she can answer without thinking."""
    said = (text or "").strip()
    if not said:
        return None
    rng = rng or random
    for pattern, replies in _RULES:
        match = pattern.search(said)
        if not match:
            continue
        thing = _clean_thing(match.groupdict().get("thing") or "")
        if "{thing}" in replies[0] and not thing:
            continue
        return rng.choice(replies).format(thing=thing, part=_part_of_day(hour))
    return None
