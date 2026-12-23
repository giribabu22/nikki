from __future__ import annotations

import re

_LEAD = (
    r"(?:(?:ok(?:ay)?|hey|hi|nikki|niki|nicky|nicki|please|now|so|just|and|can you|could you|will you|would you"
    r"|you can|i want you to|i need you to|let'?s|go ahead and|from now on)\s+)*"
)
_TAIL = (
    r"(?:\s+(?:please|now|nikki|niki|nicky|nicki|for now|from now on|for a while|for some time|again|thanks|thank you))*"
)
_KEEP = r"(?:\s+(?:but|and|just|only)\b.*)?"
_MODE = (
    r"(?:silent|silence|no[ -]?(?:speak|speaking|speech|talk|talking|voice|sound)"
    r"|without (?:voice|speaking|talking|sound)|text[ -]?only|text|chat[ -]?only|typing)"
)

_OFF_RES = [
    re.compile(
        rf"^{_LEAD}(?:turn off|switch off|shut off|disable|deactivate|stop|end|exit|leave|quit|cancel|close"
        rf"|get out of|come out of|no more)\s+(?:the\s+|your\s+|this\s+)?{_MODE}\s+mode{_TAIL}$"
    ),
    re.compile(rf"^{_LEAD}(?:(?:turn|switch|take|put)\s+)?(?:the\s+|your\s+|this\s+)?{_MODE}\s+mode\s+(?:off|of|disabled){_TAIL}$"),
    re.compile(
        rf"^{_LEAD}(?:(?:turn on|switch on|enable|activate|start|use|go back to|switch back to|back to)\s+)?(?:the\s+)?"
        rf"(?:voice|speaking|talking|speech|talk)\s+mode(?:\s+on)?{_TAIL}$"
    ),
    re.compile(
        rf"^{_LEAD}(?:turn|switch|put)\s+(?:your\s+voice\s+(?:back\s+)?on|on\s+your\s+voice(?:\s+back)?"
        rf"|back\s+on\s+your\s+voice){_TAIL}$"
    ),
    re.compile(rf"^{_LEAD}(?:unmute|enable|use|bring back)\s+your\s+voice(?:\s+back)?{_TAIL}$"),
    re.compile(
        rf"^{_LEAD}(?:(?:start|resume)\s+)?(?:speak|speaking|talk|talking)(?:\s+to\s+me)?"
        rf"\s+(?:again|out loud|aloud|normally|now)(?:\s+again)?{_TAIL}$"
    ),
    re.compile(rf"^{_LEAD}(?:start|resume)\s+(?:speaking|talking)(?:\s+to\s+me)?{_TAIL}$"),
]

_ON_RES = [
    re.compile(
        rf"^{_LEAD}(?:(?:turn on|switch on|enable|activate|start|use|enter|go in|go into|go to|go on|go|switch to"
        rf"|switch into|change to|get into|be in|stay in|put yourself in|put yourself on|put yourself into|turn)\s+)?"
        rf"(?:the\s+|your\s+)?{_MODE}\s+mode(?:\s+(?:on|enabled))?{_TAIL}{_KEEP}$"
    ),
    re.compile(rf"^{_LEAD}(?:turn|switch|shut)\s+(?:off\s+your\s+voice|your\s+voice\s+off){_TAIL}{_KEEP}$"),
    re.compile(rf"^{_LEAD}(?:mute|disable)\s+your\s+(?:voice|speech){_TAIL}{_KEEP}$"),
    re.compile(
        rf"^{_LEAD}(?:do|work|reply|answer|respond)(?:\s+(?:it|everything|things|the work|my work|tasks|the tasks"
        rf"|my tasks|what i say|what i ask))?\s+(?:silently|without (?:speaking|talking|saying anything|any voice"
        rf"|your voice|voice|a word|sound)){_TAIL}$"
    ),
    re.compile(
        rf"^{_LEAD}(?:reply|answer|respond|talk to me|give me|show me)(?:\s+(?:me|replies|answers|your replies"
        rf"|your answers))?\s+(?:only\s+)?(?:in|by|with|through|as|using)\s+(?:text|texts|writing|typing|chat"
        rf"|the bubble)(?:\s+only)?{_TAIL}$"
    ),
]

_DONT_SPEAK_BUT_DO_RE = re.compile(
    r"\b(?:don'?t|do not|no need to|never|no)\s+(?:speak|speaking|talk|talking|say anything|reply out loud"
    r"|answer out loud)(?:\s+(?:anything|out loud|aloud|to me|at all))*\s+(?:but|and|just|only|simply)\b.*"
    r"\b(?:do|doing|work|working|follow|obey|execute|run|type|text|write|show|reply|answer|respond|commands?"
    r"|tasks?|what i (?:say|ask|tell))\b"
)
_MAX_WORDS = 20


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[.,!?;:\"]+", " ", (text or "").lower()).split())


def silent_request(text: str) -> str | None:
    lowered = _normalize(text)
    if not lowered:
        return None
    if any(r.match(lowered) for r in _OFF_RES):
        return "off"
    if any(r.match(lowered) for r in _ON_RES):
        return "on"
    if len(lowered.split()) <= _MAX_WORDS and _DONT_SPEAK_BUT_DO_RE.search(lowered):
        return "on"
    return None
