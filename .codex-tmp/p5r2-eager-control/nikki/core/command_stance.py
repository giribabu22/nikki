from __future__ import annotations

import re
from typing import Any, Callable, Iterable

COMMAND = "command"
NEGATED = "negated"
QUESTION = "question"
MENTION = "mention"

FORGET = "forget"
REMEMBER = "remember"
ASK = "ask"
NEGATE = "negated"
STATEMENT = "statement"

_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "`": "'"})

_CONTRACTIONS = tuple((re.compile(p), r) for p, r in (
    (r"\bdon'?t\b", "do not"), (r"\bdoesn'?t\b", "does not"), (r"\bdidn'?t\b", "did not"),
    (r"\bwon'?t\b", "will not"), (r"\bcan'?t\b", "can not"), (r"\bcannot\b", "can not"),
    (r"\bshouldn'?t\b", "should not"), (r"\bwouldn'?t\b", "would not"), (r"\bcouldn'?t\b", "could not"),
    (r"\bmustn'?t\b", "must not"), (r"\bisn'?t\b", "is not"), (r"\baren'?t\b", "are not"),
    (r"\bwasn'?t\b", "was not"), (r"\bhaven'?t\b", "have not"), (r"\bhasn'?t\b", "has not"),
    (r"\bi'll\b", "i will"), (r"\bi'd\b", "i would"), (r"\bi'm\b", "i am"), (r"\bi've\b", "i have"),
    (r"\byou'll\b", "you will"), (r"\byou'd\b", "you would"), (r"\byou're\b", "you are"),
    (r"\bwe'll\b", "we will"), (r"\bwe're\b", "we are"), (r"\blet's\b", "let us"),
    (r"\bwhat's\b", "what is"), (r"\bhow's\b", "how is"), (r"\bit's\b", "it is"),
    (r"\bthat's\b", "that is"), (r"\bshe'll\b", "she will"), (r"\bhe'll\b", "he will"),
))

_POLITE_LEAD = re.compile(r"^\s*if you (?:do not|don't) mind,\s*")
_WORD_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)*")

_FILLERS = frozenset({
    "please", "pls", "plz", "kindly", "just", "now", "also", "and", "so", "then", "ok", "okay", "alright",
    "right", "hey", "hi", "hello", "yo", "nikki", "niki", "nicky", "nikky", "yes", "yeah", "yep", "well",
    "um", "umm", "uh", "uhh", "hmm", "actually", "listen", "look", "oh", "go", "ahead", "quickly",
})
_NEGATIONS = frozenset({"not", "never", "no", "nor", "neither", "nothing"})
_SUBJECTS = frozenset({
    "i", "we", "he", "she", "they", "it", "my", "our", "his", "her", "their", "people", "someone",
    "somebody", "everyone", "everybody", "nobody", "mom", "dad", "this", "that",
})
_QUESTION_WORDS = frozenset({
    "what", "how", "why", "when", "where", "which", "who", "whom", "whose", "whether", "if", "wonder",
    "wondering", "suppose", "supposing", "should", "shall", "maybe", "might", "unless", "explain",
})
_QUESTION_PAIRS = frozenset({
    ("do", "i"), ("did", "i"), ("can", "i"), ("could", "i"), ("may", "i"), ("must", "i"), ("would", "i"),
    ("will", "i"), ("am", "i"), ("do", "we"), ("did", "we"), ("can", "we"), ("could", "we"), ("will", "we"),
    ("is", "it"), ("is", "there"), ("are", "there"), ("would", "it"), ("will", "it"), ("does", "it"),
    ("do", "you"), ("did", "you"), ("have", "you"), ("are", "you"), ("does", "that"), ("is", "that"),
    ("in", "case"), ("any", "idea"),
    ("can", "you"), ("could", "you"), ("would", "you"), ("will", "you"),
})
_REQUEST_FRAME_RE = re.compile(
    r"(?:i (?:want|need|would like) you to"
    r"|i am (?:asking|telling) you to"
    r"|let us"
    r"|time to)"
)
_COMPLEMENT_STARTERS = frozenset({
    "is", "was", "are", "were", "will", "would", "has", "have", "had", "can", "could", "should", "does",
    "did", "do", "am", "be", "been", "being", "might", "must", "shall", "may",
})

TAIL_FILLERS = frozenset(_FILLERS | {
    "for", "me", "completely", "entirely", "fully", "thanks", "thank", "you", "away", "all", "of", "it",
    "everything", "the", "my", "your", "permanently", "forever",
})


def normalize(text: str) -> str:
    lowered = (text or "").translate(_APOSTROPHES).lower()
    for pattern, replacement in _CONTRACTIONS:
        lowered = pattern.sub(replacement, lowered)
    return lowered


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(normalize(text))


def _content(words: Iterable[str]) -> list[str]:
    return [w for w in words if w not in _FILLERS]


def _has_question(words: list[str]) -> bool:
    if any(w in _QUESTION_WORDS for w in words):
        return True
    return any((a, b) in _QUESTION_PAIRS for a, b in zip(words, words[1:]))


def _clause_stance(lead: str) -> str:
    words = _words(lead)
    content = _content(words)
    if not content:
        return COMMAND
    if _has_question(content):
        return QUESTION
    if any(w in _NEGATIONS for w in words):
        if content[0] in _SUBJECTS and "you" not in content:
            return MENTION
        return NEGATED
    if _REQUEST_FRAME_RE.fullmatch(" ".join(content)):
        return COMMAND
    return MENTION


def stance(text: str, start: int, end: int | None = None, *, tail_words: frozenset[str] | None = TAIL_FILLERS) -> str:
    source = (text or "").translate(_APOSTROPHES).lower()
    if "?" in source:
        return QUESTION
    if any(mark in source for mark in ('"', '“', '”')) or source.strip().startswith("'"):
        return MENTION
    prefix = _POLITE_LEAD.sub("", source[:max(0, start)])
    result = _clause_stance(prefix)
    if result != COMMAND or end is None:
        return result
    tail = source[end:]
    tail_tokens = _words(tail)
    if tail_tokens[:1] in (["s"], ["'s"]):
        tail_tokens = tail_tokens[1:]
    if tail_tokens and tail_tokens[0] in _COMPLEMENT_STARTERS:
        return MENTION
    if tail_words is not None and any(w not in tail_words for w in tail_tokens):
        return MENTION
    return COMMAND


def _phrase_pattern(phrases: Iterable[str]) -> re.Pattern:
    ordered = sorted({p.lower() for p in phrases}, key=len, reverse=True)
    return re.compile(r"\b(" + "|".join(re.escape(p) for p in ordered) + r")\b")


def guarded(
    trigger: re.Pattern | Iterable[str],
    *,
    tail_words: frozenset[str] | None = TAIL_FILLERS,
) -> Callable[[str], dict[str, Any] | None]:
    phrases = None if isinstance(trigger, re.Pattern) else list(trigger)
    pattern = trigger if isinstance(trigger, re.Pattern) else _phrase_pattern(phrases or [])

    def match(text: str) -> dict[str, Any] | None:
        cleaned = (text or "").translate(_APOSTROPHES).lower()
        for found in pattern.finditer(cleaned):
            if stance(cleaned, found.start(), found.end(), tail_words=tail_words) != COMMAND:
                continue
            topic = found.groupdict().get("topic")
            if topic and (
                set(_words(topic)) & (_NEGATIONS | {"if", "unless", "except", "but", "instead", "then"})
                or not topic.strip()
            ):
                continue
            if phrases is None:
                return found.groupdict()
            matched = found.group(1)
            return {"matched_phrase": next((p for p in phrases if p.lower() == matched), matched)}
        return None

    match.trigger = pattern
    return match


_NEGATED_REQUEST_RE = re.compile(
    r"(?:(?:no|nope) )?(?:(?:i|we) do not (?:want|need) you to|you do not (?:need|have) to|no need (?:to|for)"
    r"|do not|not|never)\b"
)
_NOT_A_REFUSAL_RE = re.compile(r"(?:never mind|do not disturb|do not let me forget)\b")


def negated_request(text: str) -> bool:
    lead = " ".join(_content(_words(text)))
    if _NOT_A_REFUSAL_RE.match(lead):
        return False
    return _NEGATED_REQUEST_RE.match(lead) is not None


_DELETE_VERBS = frozenset({"forget", "clear", "delete", "erase", "wipe", "remove"})
_MEMORY_VERB_RE = re.compile(r"\b(forget|clear|delete|erase|wipe|remove|remember)\b")
_REMEMBER_FACT_RE = re.compile(r"\bremember that\b")


def match_remember_fact(text: str) -> dict[str, str] | None:
    found = _REMEMBER_FACT_RE.search(text)
    if found is None:
        return None
    lead = _content(_words(text[:found.start()]))
    polite_request = lead in (["could", "you"], ["can", "you"], ["would", "you"], ["will", "you"])
    if not polite_request and stance(text, found.start()) != COMMAND:
        return None
    return {"matched_phrase": found.group()}


def memory_intention(text: str) -> str | None:
    cleaned = (text or "").translate(_APOSTROPHES).lower()
    found = _MEMORY_VERB_RE.search(cleaned)
    if found is None:
        return None
    verb = found.group(1)
    if verb == "remember" and match_remember_fact(cleaned):
        return REMEMBER
    kind = stance(cleaned, found.start(), None)
    if kind == QUESTION:
        return ASK
    if kind == MENTION:
        return STATEMENT
    if verb in _DELETE_VERBS:
        if kind == COMMAND:
            return FORGET
        return REMEMBER if verb == "forget" else NEGATE
    return REMEMBER if kind == COMMAND else NEGATE
