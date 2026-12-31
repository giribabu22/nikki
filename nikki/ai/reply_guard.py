from __future__ import annotations

import random
import re

from nikki.core import debug_log

_STATES = (
    r"(?:open|opened|reopened|closed|running|playing|paused|muted|unmuted|focused|restored|recovered"
    r"|minimi[sz]ed|maximi[sz]ed|back up|up and running|on (?:your )?screen|scheduled|saved|sent)"
)

_CLAIMS = tuple(re.compile(p, re.IGNORECASE) for p in (
    rf"\b(?:is|are) now {_STATES}\b",
    r"\bshould (?:now )?be back (?:where|to|on|up|in)\b",
    r"^confirmed\s*[!.]",
    r"^(?:done|all set|all done|there you go|there we go)\s*[!.]\s+"
    r"(?:(?:it|that)(?:'s| is)|your\b|the\b|i(?:'ve| have)\b|everything(?:'s| is)\b)",
    r"\bi(?:'ve| have)?(?: just| now| already)? (?:opened|reopened|launched|relaunched|restarted|restored|recovered"
    r"|closed|minimi[sz]ed|maximi[sz]ed|muted|unmuted|scheduled|emailed|installed|uninstalled|downloaded|uploaded)"
    r"\b(?! up\b)(?! my\b)(?! myself\b)",
    r"\bi(?:'ve| have)?(?: just| now| already)? set (?:up )?(?:a|an|the|your) (?:reminder|timer|alarm|meeting|event)\b",
    r"\bi(?:'ve| have)?(?: just| now| already)? (?:turned|switched) (?:on|off|up|down) (?:the|your)\b",
    r"\bi(?:'ve| have)?(?: just| now| already)? (?:brought|pulled) (?:back|up) (?:it|that|chrome|the|your)\b",
    r"\b(?:let me|i'?ll|i will|i'?m going to|i am going to) (?:do|handle|take care of|sort out|get on) (?:that|it|this)"
    r"\b(?! (?:math|sum|calculation|breakup|mess|feeling|feelings|thoughts|emotion|emotions|pain|grief|stress|day|week|life|on my own|myself)\b)",
    r"^(?:(?:okay|ok|alright|sure(?: thing)?|got it|you got it)[,!.]?\s+)?on it\b",
    r"^(?:(?:okay|ok|alright|sure(?: thing)?|got it|on it)[,!.]?\s+)?(?:i'?m |i am )?(?:now )?(?:opening|reopening|launching"
    r"|restarting|restoring|recovering|closing|minimi[sz]ing|maximi[sz]ing|muting|unmuting|scheduling"
    r"|pulling up|bringing up|bringing back|setting (?:a|an|the|your|up)|turning (?:on|off|up|down)"
    r"|switching (?:to|on|off)|making sure (?:your|the|that|it|chrome))\b",
    r"\bi(?:'ve| have)?(?: just| now| already)? (?:colou?red|painted|drew|drawn|filled|erased|typed|clicked|pressed|pasted|deleted)"
    r" (?:it|that|them|in|on|the|your|a|an)\b",
    r"\bi(?:'m| am| can| will|'ll)(?: now| just)? (?:start(?:ing)? (?:to )?|begin(?:ning)? (?:to )?|getting (?:started )?(?:on )?)?"
    r"(?:colou?ring|painting|drawing|filling|typing|erasing) (?:it|that|them|the|your|in)\b",
    r"\bi(?:'m| am) getting (?:the|those|these|your) .{1,40}\bready\b",
    r"\bthe (?:house|drawing|picture|roof|canvas|document|page) (?:is|looks|is looking)(?: \w+){0,3} now\b",
))

_NARRATION = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"^(?:(?:okay|ok|alright|sure|hmm)[,!.]?\s+)?(?:let me|lemme) (?:check|look|verify|confirm|make sure|see if"
    r"|double[- ]check)\b",
    r"^(?:checking|verifying|confirming)(?: (?:now|that|it|on that))?\W*$",
))

_FILLER = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\bfeel free to (?:ask|reach out|let me know)\b",
    r"\bif you (?:need|have|want) (?:any(?:thing)?(?: other| more| further| else)?|other|more|further)"
    r" (?:assistance|help|questions?|tasks?)\b",
    r"^(?:is there )?any(?:thing)? (?:other|else|more)\b[^.!?]{0,40}\b(?:tasks?|help|assist(?:ance)?|questions?"
    r"|do for you)\b",
    r"\bhow (?:can|may) i (?:help|assist)\b",
    r"\b(?:i'?m|i am) (?:always )?here to (?:help|assist)\b",
    r"\b(?:always )?happy to (?:help|assist)\b",
    r"\bglad i could (?:help|assist)\b",
    r"\blet me know if (?:you need|there'?s) (?:anything|any)\b",
    r"\bhope (?:this|that) helps\b",
))
_FILLER_MAX_WORDS = 35

_NAME = r"(?:nikki|nicky|niki|nicki|nikky|nikkei)"
_SELF_POSSESSIVE_OK = (
    r"(?!\s+(?:here|back|got|gonna|going|ready|on|been|not|always|never|still|all|just|feeling|happy|proud|so"
    r"|really|very|right|listening|thinking)\b)"
)

_OUT_OF_CHARACTER = tuple(re.compile(p, re.IGNORECASE) for p in (
    rf"\b{_NAME}'s\b{_SELF_POSSESSIVE_OK}",
    rf"\b(?:related to|about|regarding|for|version of|part of|behind|like) {_NAME}\b",
    rf"\b(?:program|app|application|assistant|bot|chatbot|character|person|someone|somebody|software|tool|ai)"
    rf" (?:called|named) {_NAME}\b",
    rf"\b(?:another|other|real|original|actual) (?:{_NAME}|nick)\b",
    rf"\bnot (?:the |really |actually )*(?:{_NAME}|nick)\b",
    rf"\bboth (?:{_NAME}|nick)\b",
    r"\b(?:i'?m|i am)(?: just| only| actually| really| more like| basically| simply)* (?:a|an|your)"
    r"(?: [\w-]+){0,3} (?:chat ?bot|language model|ai model|ai program|computer program|virtual assistant"
    r"|digital assistant|assistant program|virtual companion|digital companion|ai companion)\b",
    r"\b(?:i'?m|i am)(?: just| only| actually| really| basically| simply)* (?:a|an|your)"
    r"(?: (?:intelligent|smart|friendly|helpful|virtual|digital|ai|simple|little|computer|conversational|large))*"
    r" (?:bot|ai|assistant|program|language model)\b",
    r"\b(?:i'?m|i am)(?: just| only| merely)? (?:software|code|a script|an algorithm)\b",
    r"\bi (?:don'?t|do not) have (?:personal )?(?:feelings|emotions|a body|a physical body|consciousness)\b",
    r"\b(?:my|the) (?:developers|creators|programmers|engineers)\b",
    r"\b(?:i'?m|i am|i was) (?:designed|programmed|built|trained) to\b",
    r"\bmy (?:main |primary |sole )?purpose is\b",
    r"\bmy (?:speech|emotion) (?:is|field)\b",
    r"\bas an? (?:ai|language model|large language model|chat ?bot|virtual assistant|digital assistant|virtual companion)\b",
    r"\bchat ?bot (?:chat ?bot|assistant)\b",
))

IDENTITY_LINES = (
    "I'm Nikki, and I'm ready to help.",
    "It's me, Nikki, right here and ready to help.",
)

HONEST_LINES = (
    "Wait, I haven't actually done anything there. What do you want me to do?",
    "Hold on, I didn't actually do that. Can you tell me again what you need?",
)

_ABBREVIATIONS = frozenset({"mr", "mrs", "ms", "dr", "st", "vs", "e.g", "i.e", "approx", "etc"})
_JUNK_LINE = re.compile(r"^\s*(?:null|none|undefined|n/a)\s*(?:\n|$)", re.IGNORECASE)


def _split_sentences(text: str) -> list[str]:
    """Split text into sentences without breaking on common abbreviations (Dr., e.g., etc.)."""
    raw = (text or "").strip()
    if not raw:
        return []
    parts = re.split(r"([.!?]+(?:\s+|$))", raw)
    sentences: list[str] = []
    current = ""
    for part in parts:
        if not part:
            continue
        current += part
        if re.search(r"[.!?]+(?:\s+|$)", part):
            s_clean = current.strip()
            words = s_clean.split()
            last_word = words[-1].rstrip(".!?").lower() if words else ""
            if last_word in _ABBREVIATIONS:
                continue
            if s_clean:
                sentences.append(s_clean)
            current = ""
    if current.strip():
        sentences.append(current.strip())
    return sentences or [raw]


def is_action_claim(sentence: str) -> bool:
    return any(p.search(sentence) for p in _CLAIMS)


def is_narration(sentence: str) -> bool:
    return any(p.search(sentence) for p in _NARRATION)


def is_out_of_character(sentence: str) -> bool:
    return any(p.search(sentence) for p in _OUT_OF_CHARACTER)


def is_filler(sentence: str) -> bool:
    return len(sentence.split()) <= _FILLER_MAX_WORDS and any(p.search(sentence) for p in _FILLER)


class ReplyGuard:
    def __init__(self, rng: random.Random | None = None, *, allow_claims: bool = False) -> None:
        self.blocked = False
        self._rng = rng or random
        self._allow_claims = allow_claims
        self._spoke = False
        self._dropped_narration = False
        self._dropped_filler: str | None = None

    def _honest(self) -> str:
        self._spoke = True
        return self._rng.choice(HONEST_LINES)

    def check(self, sentence: str) -> list[str]:
        text = _JUNK_LINE.sub("", sentence).strip()
        if self.blocked or not text:
            return []
        if not self._allow_claims and is_action_claim(text):
            self.blocked = True
            debug_log.log("reply_guard", action="blocked_claim", sentence=text[:160])
            return [self._honest()]
        if is_out_of_character(text):
            debug_log.log("reply_guard", action="dropped_out_of_character", sentence=text[:160])
            if self._spoke:
                return []
            self._spoke = True
            return [self._rng.choice(IDENTITY_LINES)]
        if is_narration(text):
            self._dropped_narration = True
            return []
        if is_filler(text):
            self._dropped_filler = self._dropped_filler or text
            return []
        if not self._spoke:
            text = text[0].upper() + text[1:]
        self._spoke = True
        return [text]

    def finish(self) -> list[str]:
        if self._spoke:
            return []
        if self._dropped_narration:
            return [self._honest()]
        if self._dropped_filler:
            self._spoke = True
            return [self._dropped_filler]
        return []


def clean(text: str, rng: random.Random | None = None, *, allow_claims: bool = False) -> str:
    guard = ReplyGuard(rng, allow_claims=allow_claims)
    lines: list[str] = []
    for sentence in _split_sentences(text):
        lines.extend(guard.check(sentence))
    lines.extend(guard.finish())
    return " ".join(lines)
