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
    r"\b(?:tired|sleepy|exhausted|thak gay[aei]|bohot thak|neend(?: aa rahi)?|sone ja rah[aei])\b",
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
    r"^(?:thanks|thank you|thx|thank u|shukriya|dhanyavad|dhanyawad)\b",
    "Anytime!",
    "You got it!",
)
_rule(
    r"^(?:no+|nah|nope)?[ ,]*(?:nothing|nothing much|kuch nahi|nahi kuch)\b",
    "Fair enough. I'll be right here.",
    "Okay! Just say the word if something comes up.",
)
_rule(
    r"^(?:hi|hey|hello|hii+|yo|sup|namaste|namaskar)\b",
    "Hey! What's up?",
    "Hi! Good to hear you.",
)
_rule(
    r"\b(?:sit (?:there|here|with me)|stay (?:there|here)|just sit)\b",
    "Okay, I'll just sit here with you.",
)
_rule(
    r"\b(?:stressed|rough day|bad day|tough day|anxious|overwhelmed|mood off|tension|pareshan|udaas|bura lag raha)\b",
    "Take a deep breath. You're doing your best, and I'm right here with you.",
    "That sounds like a lot. I'm right here if you want to talk it through.",
)
_rule(
    r"\b(?:i (?:finally )?(?:did it|passed|aced it|fixed it|finished it)|finally (?:finished|done)"
    r"|it(?:'s| is) (?:finally )?working(?: now)?|it works now)\b",
    "Yes! Huge win! So proud of you!",
    "Awesome work! You totally crushed that.",
)
_rule(
    r"\b(?:who are you|who r u|what are you|what's your story|tell me about yourself)\b",
    "I'm Nikki! Your companion on this desktop -- here to help, chat, play, and keep you company.",
    "I'm Nikki, your desktop partner! Ready for work, games, music, or just a good chat.",
)
_rule(
    r"\b(?:love you|you're cute|you are cute|so sweet|best friend|i like you)\b",
    "Aww, thank you! You're pretty awesome yourself.",
    "That just made my whole {part}! Right back at you.",
)
_rule(
    r"\b(?:talk to me|can we talk|let's chat|want to chat|tell me something)\b",
    "I'm all ears! What's on your mind this {part}?",
    "Always! Tell me what you're thinking about.",
)
_rule(
    r"\b(?:are you there|can you hear me|are you listening|you listening)\b|^(?:testing|mic check)\b",
    "Loud and clear! I'm right here.",
    "Yep, hearing you perfectly! What's up?",
)
_rule(
    r"\b(?:good morning|morning nikki)\b",
    "Good morning! Hope your day gets off to a great start.",
    "Morning! Ready when you are.",
)
_rule(
    r"\b(?:good night|going to sleep|sweet dreams|off to bed|shubh ratri)\b",
    "Good night! Rest well and have sweet dreams.",
    "Sleep well! I'll keep an eye on things while you rest.",
)

_DISTRESS_REPLIES = (
    "I'm really sorry things feel so heavy right now. I'm right here with you — take your time, no rush.",
    "That sounds really hard to carry alone. Take a breath; I'm right here listening whenever you want to talk.",
    "You don't have to pretend everything's fine with me. I'm right here beside you.",
)


def distress_reply(rng: random.Random | None = None, history=None) -> str:
    """Warm, empathetic offline support when the user expresses deep distress."""
    rng = rng or random
    if history is not None and hasattr(history, "pick_fresh"):
        return history.pick_fresh(list(_DISTRESS_REPLIES), rng=rng)
    return rng.choice(_DISTRESS_REPLIES)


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
    stop = {"now", "tonight", "today", "yaar", "bro", "later", "again", "with", "on", "and", "for"}
    kept = []
    for word in words:
        if word.lower() in stop:
            break
        kept.append(word)
    thing = " ".join(kept[:4])
    return thing[:1].upper() + thing[1:] if thing else ""


def reply(text: str, hour: int, rng: random.Random | None = None, history=None) -> str | None:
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
        part = _part_of_day(hour)
        formatted = [r.format(thing=thing, part=part) for r in replies]
        if history is not None and hasattr(history, "pick_fresh"):
            return history.pick_fresh(formatted, rng=rng)
        return rng.choice(formatted)
    return None
