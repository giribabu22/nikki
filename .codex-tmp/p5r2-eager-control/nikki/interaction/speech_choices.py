"""Local, side-effect-free interpretation of alternative transcripts."""
from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from nikki.automation import app_launcher
from nikki.interaction import follow_up, stt_filter


@dataclass(frozen=True)
class Context:
    recent: tuple[str, ...] = ()
    kind: str = ""
    expects: str = ""
    question: str = ""
    choices: tuple[str, ...] = ()

    @classmethod
    def from_state(cls, state) -> Context:
        conversation = getattr(state, "conversation", None)
        recent = getattr(conversation, "recent_turns", lambda n: [])(2)
        now = time.monotonic()
        turns = tuple(t.text for t in recent if 0 <= now - t.timestamp <= 90)
        store = getattr(state, "threads", None)
        pending = store.active() if store is not None else None
        if pending is None:
            return cls(turns)
        choices = (getattr(pending, "context", None) or {}).get("candidates", ())
        return cls(turns, pending.kind, getattr(pending, "expects", ""),
                   getattr(pending, "question", ""), tuple(_normal(str(c)) for c in choices or ()))


@dataclass(frozen=True)
class Decision:
    text: str
    rank: int = 0
    clarification: str = ""


def _normal(text: str) -> str:
    return " ".join(stt_filter._tokens(unicodedata.normalize("NFC", text.casefold().replace("’", "'"))))


_INDIC_YES = {"haan", "हाँ", "हां", "avunu", "అవును"}
_INDIC_NO = {"nahi", "nahin", "नहीं", "kaadu", "kadu", "కాదు", "వద్దు", "vaddu"}
_YES = {"yes", "yes please", "go ahead", "okay", "ok", "yeah", "yep", "sure"} | _INDIC_YES
_NO = {"no", "no thanks", "no thank you", "nope"} | _INDIC_NO
_NEGATIVE = {"no", "not", "never", "don't", "dont", "cancel", "mat", "मत"} | _INDIC_NO
_ADDRESS = re.compile(r"^(?:(?:hey|ok|okay|hi) )?(?:nikki|niki|nicky|nicki|nikky|निक्की|నిక్కీ) ")
_REQUEST = re.compile(r"^(?:(?:can|could|will|would) you )?(?:please )?")
_ACTION = re.compile(
    r"^(open|launch|start|close|quit|exit|delete|remove|move|copy|rename|send|save|share|call|message|"
    r"email|buy|order|pay|transfer|install|uninstall|run|lock|unlock|mute|unmute|shut down|restart|"
    r"play|pause|stop|continue|cancel|undo|set|remind|schedule|turn on|turn off) (.+)$"
)
_APP_ALIASES = {
    "note bad": "notepad", "note pad": "notepad", "what sap": "whatsapp", "whats app": "whatsapp",
    "what's app": "whatsapp", "you tube": "youtube", "get hub": "github", "git hub": "github",
    "flip cart": "flipkart", "we s code": "vs code", "v s code": "vs code",
}
_APPS = set(app_launcher.SYSTEM_APPS) | set(app_launcher.ALIASES.values()) | set(_APP_ALIASES.values()) | {
    "chrome", "edge", "firefox", "excel", "word", "spotify",
}
_MIXED_OPEN = re.compile(r"(.+?) (?:kholo|खोलो|open cheyyi|open cheyi|ఓపెన్ చెయ్యి)")
_NUMBERS = {word: str(n) for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split()
)}
_NUMBERS.update(thirty="30", forty="40", fifty="50", sixty="60")
_TIME = re.compile(r"(?:at |in )?\d+(?: \d+)?(?: am| pm| minutes?| hours?)?")


def _time_words(text: str) -> str:
    return " ".join(_NUMBERS.get(word, word) for word in text.split())


def _request(text: str) -> str:
    return _REQUEST.sub("", _ADDRESS.sub("", text)).removesuffix(" please")


def _action(text: str) -> tuple[str, str]:
    request = _request(text)
    match = _ACTION.fullmatch(request)
    mixed = _MIXED_OPEN.fullmatch(request)
    if mixed:
        verb, target = "open", mixed[1]
    elif match:
        verb, target = match.groups()
    else:
        return "", ""
    if verb in {"open", "launch", "close"}:
        target = _APP_ALIASES.get(target, target)
        if re.fullmatch("[a-z0-9 ]+", target):
            target = app_launcher.canonical_name(target)
    return verb, target


def _answer(text: str) -> str:
    if text in _YES:
        return "yes"
    if text in _NO:
        return "no"
    return ""


def is_closer(text: str, state) -> bool:
    """Keep a short answer such as 'done' available to its pending question."""
    if not follow_up.is_quiet_closer(text):
        return False
    from nikki.ai import threads

    store = getattr(state, "threads", None)
    pending = store.active() if store is not None else None
    if pending is None:
        return True
    if threads.is_cancel(text):
        return False
    if pending.kind == threads.REMINDER_ACK and threads.parse_done_or_later(text):
        return False
    return not (getattr(pending, "expects", "") == "yes_no" and threads.parse_yes_no(text) is False)


def _conflict(first: str, other: str, context: Context) -> str:
    if first == other:
        return ""
    if _answer(first) and _answer(other) and _answer(first) != _answer(other):
        return "Did you say yes or no?"
    if context.expects == "yes_no" and _answer(first) != _answer(other):
        return "Please repeat your answer to my question."
    if context.expects == "done_or_later" and {first, other} == {"done", "later"}:
        return "Did you say done or later?"
    if context.expects == "time":
        a, b = _time_words(first), _time_words(other)
        if a != b and _TIME.fullmatch(a) and _TIME.fullmatch(b):
            return "What time did you mean?"
    if context.choices and first in context.choices and other in context.choices:
        return "Which option did you mean?"
    if bool(set(first.split()) & _NEGATIVE) != bool(set(other.split()) & _NEGATIVE):
        return "I may have missed a negative. Please say that again."
    verb, target = _action(first)
    alt_verb, alt_target = _action(other)
    if verb and alt_verb and verb != alt_verb:
        return f"Did you say {verb} or {alt_verb}? Please repeat the full request."
    if bool(verb) != bool(alt_verb):
        return "Were you asking me to do something? Please repeat the full request."
    if verb and verb == alt_verb and target != alt_target:
        if verb in {"open", "close", "launch"} and target in _APPS and alt_target in _APPS:
            return f"Did you mean {target} or {alt_target}? Please repeat the full request."
        if verb in {"set", "remind", "schedule"}:
            if _time_words(target) == _time_words(alt_target):
                return ""
            return "Please repeat the full request, including the time or duration."
        return f"Please repeat what you want me to {verb}."
    return ""


def choose(alternatives: list[str], context: Context, *, preferred: str = "") -> Decision:
    """Prefer provider order. Only promote supported readings of the same request."""
    if not alternatives:
        return Decision("")
    original = alternatives[0]
    words = [_normal(t) for t in alternatives]
    first = words[0]
    if follow_up.is_stop_interrupt(original):
        return Decision(original)
    # A garbled first result can hide a disagreement between two valid replies.
    for i, word in enumerate(words):
        for other in words[i + 1:]:
            prompt = _conflict(word, other, context)
            if prompt:
                return Decision("", clarification=prompt)

    # Free-form dictation, confirmations and explicit refusals must stay literal.
    if (context.kind in {"confirm", "confirm_situation", "note_capture", "todo_capture"}
            or context.expects == "yes_no" or _answer(first) or set(first.split()) & _NEGATIVE):
        if context.kind in {"break_offer", "practice_offer"} and first in _INDIC_YES | _INDIC_NO:
            return Decision(_answer(first))
        return Decision(original)
    verb, target = _action(first)
    if verb in {"open", "launch"} and target in _APPS:
        if _MIXED_OPEN.fullmatch(_request(first)):
            return Decision(f"open {target}")
        if _request(first).removeprefix(verb + " ") in _APP_ALIASES:
            return Decision(f"{verb} {target}")
    if verb or not first:
        return Decision(original)
    # Restrict recent context to short replies and narrowly scoped topic repairs.
    question = _normal(context.question)
    recent = [_normal(t) for t in context.recent]
    if not question and recent and context.recent[-1].rstrip().endswith("?"):
        question = recent[-1]
    history = " ".join([*recent, question]).split()

    def offered(phrase: str) -> bool:
        return phrase in context.choices or f" {phrase} " in f" {question} "

    for rank, candidate in enumerate(words[1:], 1):
        if not candidate or _action(candidate)[0] or _answer(candidate) or follow_up.is_live_interrupt(candidate):
            continue
        if context.expects == "time" and first == "at ate" and candidate == "at eight":
            return Decision(alternatives[rank], rank)
        if first.endswith("normal chart") and candidate == first.removesuffix("chart") + "chat":
            if "chat" in history or "conversation" in history:
                return Decision(alternatives[rank], rank)
        if (len(first.split()) <= 3 and len(candidate.split()) <= 3 and offered(candidate) and not offered(first)
                and SequenceMatcher(None, first, candidate).ratio() >= 0.7):
            return Decision(alternatives[rank], rank)
        if "ai" in history and re.search(r"\b(?:about|of|on) (?:all|eye)$", first):
            if candidate == first.rsplit(" ", 1)[0] + " ai":
                return Decision(alternatives[rank], rank)
    if preferred in alternatives:
        rank = alternatives.index(preferred)
        if not _answer(words[rank]) and not follow_up.is_live_interrupt(preferred):
            return Decision(preferred, rank)
    return Decision(original)
