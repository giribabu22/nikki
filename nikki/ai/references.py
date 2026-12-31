from __future__ import annotations

import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, Iterable

from nikki.ai import memory_reconcile as mr

RESOLVED = "resolved"
AMBIGUOUS = "ambiguous"
NOT_FOUND = "not_found"
EXPIRED = "expired"
UNAVAILABLE = "unavailable"
BLOCKED = "blocked"

CONFIDENCE = {
    "named": 1.0,
    "ordinal": 0.95,
    "single": 0.9,
    "recency": 0.9,
    "same": 0.9,
    "relation": 0.85,
    "focus": 0.8,
    "tie": 0.5,
    "none": 0.0,
}
RESOLVE_AT = 0.75

WINDOW_TURNS = 16
SESSION_GAP_S = 3 * 3600.0
FOCUS_USER_TURNS = 2
ACTION_LOG_SIZE = 25
READING_LOG_SIZE = 12
TASK_STALE_S = 7 * 86400.0

_FILE_EXT = (
    r"py|pyw|ipynb|js|jsx|mjs|ts|tsx|json|md|txt|ya?ml|toml|ini|cfg|conf|env|csv|tsv|log|html?|css|scss|sql|sh|bat|"
    r"ps1|xml|docx?|xlsx?|pptx?|pdf|png|jpe?g|gif|svg|zip|java|kt|go|rs|c|cpp|h|hpp|cs|rb|php|vue|lock|dockerfile"
)
_FILE_RE = re.compile(
    r"(?<![\w/\\.@-])(?P<v>(?:[A-Za-z]:[\\/])?(?:[\w.-]+[\\/])*[\w-][\w.-]*\.(?:" + _FILE_EXT + r"))(?![\w@])",
    re.IGNORECASE,
)
_URL_RE = re.compile(
    r"(?P<v>https?://[^\s,;)>\]]+|(?<![\w@.-])(?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\."
    r"(?:com|org|net|io|dev|in|co|ai|app|edu|gov|me|info|tv)(?:/[^\s,;)>\]]*)?)(?![\w.-]*@)",
    re.IGNORECASE,
)
_FOLDER_RE = re.compile(r"\b(?:the\s+|my\s+)?(?P<v>[A-Z]?[\w-]{2,30})\s+(?:folder|directory)\b")
_ITEM_RE = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•]|\(?[a-e]\))\s+(?P<item>\S.*)$", re.MULTILINE)
_ITEM_HEAD_CUT = re.compile(r"\s+[-–—]\s+|:\s|\s\(|,\s|\.\s")
_MARKDOWN = re.compile(r"[*_`#]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_INLINE_SPLIT = re.compile(r",\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+")

_ORDINALS = {
    "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
    "fifth": 5, "5th": 5, "last": -1, "final": -1,
}
_OPTION_NOUN = r"(?:one|option|choice|approach|alternative|suggestion|idea|item|answer|way|pick)"
_ORDINAL_RE = re.compile(
    r"\b(?:the\s+)?(?P<ord>first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|last|final)\s+" + _OPTION_NOUN + r"\b"
    r"|\b(?:option|choice|number)\s+(?P<num>[1-9])\b",
    re.IGNORECASE,
)
_OTHER_RE = re.compile(r"\bthe\s+other\s+" + _OPTION_NOUN + r"\b", re.IGNORECASE)

_KIND_WORDS = {
    "file": "file", "document": "file", "doc": "file", "script": "file", "config": "file", "config file": "file",
    "configuration file": "file",
    "folder": "folder", "directory": "folder",
    "project": "project", "repo": "project", "repository": "project",
    "website": "website", "site": "website", "url": "website",
    "command": "action", "operation": "action", "action": "action",
    "option": "option", "approach": "option", "choice": "option", "alternative": "option",
    "decision": "decision",
}
_TYPED_RE = re.compile(
    r"\b(?P<det>that|this|those|these|the\s+same|the\s+previous|the\s+earlier|the\s+last|the\s+other)\s+"
    r"(?P<noun>configuration\s+file|config\s+file|[a-z]+)\b",
    re.IGNORECASE,
)
_PRONOUN_FRAME = re.compile(
    r"\b(?P<verb>explain|compare|describe|summari[sz]e|elaborate\s+on|tell\s+me\s+(?:more\s+)?about|"
    r"what\s+are\s+the\s+(?:pros|cons|advantages|disadvantages|benefits|drawbacks|trade-?offs)\s+of|"
    r"use|choose|pick|go\s+with|switch\s+to|install|set\s+up|look\s+up|search\s+for|open|show\s+me)\s+"
    r"(?P<pro>it|that|this|them|those)\b(?!\s*(?:'s|is|was|are|were)\b)",
    re.IGNORECASE,
)
_WITH_PRONOUN = re.compile(
    r"\bcompar(?:e|ing)\b.*?\b(?:with|against|and|to)\s+(?P<pro>it|that|this)\b(?=\s*[.?!]*$)", re.IGNORECASE
)
_FOLDER_SKIP = frozenset({"that", "this", "the", "my", "same", "previous", "other", "last", "earlier", "a", "your",
                          "which", "what", "new", "those", "these", "every", "each", "any", "one"})
_DEICTIC = frozenset({"this", "these"})
_CHANGE_RE = re.compile(
    r"\b(?P<verb>change|switch|set|make|replace|move)\s+(?P<pro>it|that|this)\s+(?:to|with|into)\s+(?P<new>[\w.#+ -]{1,40}?)\s*[.?!]*$",
    re.IGNORECASE,
)
_SAME_RE = re.compile(
    r"^(?:(?:ok|okay|now|and|great|good|nice|thanks)[, ]+)*(?:nikki,?\s+)?(?:please\s+|can\s+you\s+|could\s+you\s+)?"
    r"(?:do|run|try)\s+(?:the\s+same|that|it|the\s+same\s+thing)\s+(?:for|with|on|in)\s+(?:the\s+)?"
    r"(?P<target>[\w.#+' -]{2,40}?)(?:\s+(?:project|repo|too|as\s+well))?\s*[.?!]*$",
    re.IGNORECASE,
)
_ENTITY_FOLLOW_UP = re.compile(
    r"^(?:(?:and|so|ok|okay|hey)[, ]+)*(?:nikki,?\s+)?(?:what\s+about|how\s+about|any\s+news\s+(?:on|about)|"
    r"anything\s+(?:on|about)|what'?s\s+(?:the\s+)?(?:update|status)\s+(?:on|of|with))\s+"
    r"(?P<name>[\w.#+' -]{2,40}?)\s*[?.!]*$",
    re.IGNORECASE,
)
_FOLLOW_UP_STOP = frozenset({
    "it", "that", "this", "them", "those", "these", "there", "then", "now", "today", "tomorrow", "tonight",
    "yesterday", "you", "me", "us", "him", "her", "the weather", "weather", "lunch", "dinner", "later",
    "the other one", "the other option", "the rest", "next", "the next one", "more",
})
_REPEAT_RE = re.compile(
    r"^(?:(?:ok|okay|now|please|nikki)[, ]+)*(?:please\s+|can\s+you\s+|could\s+you\s+)?(?:"
    r"(?:run|do|try|redo|repeat|perform)\s+(?:that|it|this|the\s+same\s+thing|"
    r"the\s+(?:previous|last|earlier)\s+(?P<kind1>command|operation|action|step|search|task))\s+again"
    r"|(?:redo|rerun|re-run)\s+(?:that|it|the\s+(?:previous|last|earlier)\s+(?P<kind2>command|operation|action|step|search|task))"
    r"|repeat\s+the\s+(?:previous|last|earlier)\s+(?P<kind3>command|operation|action|step|search|task)"
    r"|(?:do|run|try)\s+(?:it|that)\s+one\s+more\s+time"
    r")\s*[.?!]*$",
    re.IGNORECASE,
)
_CONTINUE_RE = re.compile(
    r"^(?:(?:ok|okay|now|please|nikki|so)[, ]+)*(?:please\s+|can\s+you\s+|could\s+you\s+|let'?s\s+)?"
    r"(?:continue|resume|carry\s+on\s+with|pick\s+up|finish)\s+"
    r"(?:(?:the|my|our|that|your)\s+)?(?:(?P<which>previous|last|earlier|unfinished|interrupted|paused|pending|stopped|old)\s+)?"
    r"(?:(?P<project>[\w.#+' -]{2,30}?)\s+)?(?:task|job|work(?:flow)?|operation)"
    r"(?:\s+(?:we|i|you)\s+(?:started|began|were\s+doing|left|paused)(?:\s+(?P<when>yesterday|earlier|today|this\s+morning|last\s+night))?)?"
    r"(?:\s+(?:from|at)\s+(?:the\s+)?(?:last\s+step|last\s+checkpoint|where\s+it\s+stopped))?\s*[.?!]*$"
    r"|^(?:(?:ok|okay|now|please|nikki|so)[, ]+)*(?:please\s+)?(?:continue|resume|carry\s+on)\s+from\s+"
    r"(?:the\s+last\s+(?:step|checkpoint)|there|where\s+it\s+(?:stopped|failed))\s*[.?!]*$",
    re.IGNORECASE,
)
_NOT_REPEATABLE = re.compile(
    r"FORGET|DELETE|CLEAR|ERASE|WIPE|REMOVE|UNINSTALL|SHUTDOWN|SHUT_DOWN|RESTART|REBOOT|LOG_?OFF|LOCK|QUIT|EXIT|EMPTY|"
    r"UNDO|CANCEL|CONFIRM|STOP|SEND|PAY|PURCHASE|BUY|SUBMIT|REPEAT|REFERENCE|PREFERENCE|REMEMBER|CORRECT"
)
_KIND_TAGS = {
    "file": "file", "folder": "folder", "website": "website", "project": "project",
}


@dataclass(frozen=True)
class Mention:
    kind: str
    value: str
    turn_at: float
    role: str
    position: int
    ordinal: int | None = None
    category: str = ""
    project: str = ""
    session: bool = True


@dataclass(frozen=True)
class ActionRecord:
    intent: str
    text: str
    ok: bool
    is_action: bool
    risk: str
    source: str
    at: float
    detail: str = ""


@dataclass
class Resolution:
    expression: str
    span: tuple[int, int]
    object_type: str
    status: str
    value: str = ""
    object_id: str = ""
    source_turn_at: float | None = None
    source_task_id: str = ""
    project: str = ""
    confidence: float = 0.0
    method: str = "none"
    candidates: tuple[str, ...] = ()
    metadata: dict = field(default_factory=dict)

    @property
    def resolved(self) -> bool:
        return self.status == RESOLVED and self.confidence >= RESOLVE_AT


@dataclass
class Reading:
    text: str
    resolutions: list[Resolution] = field(default_factory=list)
    rewritten: str = ""
    project: str = ""

    @property
    def needs_answer(self) -> Resolution | None:
        return next((r for r in self.resolutions if r.status != RESOLVED), None)

    @property
    def changed(self) -> bool:
        return bool(self.rewritten) and self.rewritten != self.text

    def lines(self) -> list[str]:
        out = []
        for r in self.resolutions:
            if not r.resolved:
                continue
            where = ""
            if r.method == "ordinal":
                where = f" (item {r.metadata.get('ordinal')} of the list I gave)"
            elif r.method in ("focus", "single", "relation"):
                where = " (from earlier in this conversation)"
            elif r.method == "same":
                where = " (repeating their earlier request)"
            out.append(f'"{r.expression}" means {r.value}{where}')
        return out


class _Log:
    def __init__(self, size: int) -> None:
        self._lock = threading.Lock()
        self._items: deque = deque(maxlen=size)

    def add(self, item: Any) -> None:
        with self._lock:
            self._items.append(item)

    def items(self) -> list:
        with self._lock:
            return list(self._items)


_STATE_LOCK = threading.Lock()


def _log(state: Any, name: str, size: int) -> _Log | None:
    if state is None:
        return None
    found = getattr(state, name, None)
    if isinstance(found, _Log):
        return found
    with _STATE_LOCK:
        found = getattr(state, name, None)
        if isinstance(found, _Log):
            return found
        try:
            created = _Log(size)
            setattr(state, name, created)
            return created
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ai.references:259", _nikki_exc)
            return None


def note_action(state: Any, intent: str, text: str, result: Any, source: str = "voice", risk: str = "low") -> None:
    if result is None or not intent or not text:
        return
    is_action = bool(getattr(result, "is_action", False))
    if not is_action and risk == "low":
        return
    if intent.startswith("REFERENCE_") or intent in ("CONFIRM_REQUIRED", "CONFIRM", "CANCEL"):
        return
    log = _log(state, "reference_actions", ACTION_LOG_SIZE)
    if log is None:
        return
    log.add(ActionRecord(
        intent=intent,
        text=str(text).strip(),
        ok=bool(getattr(result, "ok", True)),
        is_action=is_action,
        risk=str(getattr(risk, "value", risk) or "low"),
        source=str(source or "voice"),
        at=time.time(),
        detail=str(getattr(result, "detail", "") or "")[:160],
    ))


def actions(state: Any) -> list[ActionRecord]:
    log = getattr(state, "reference_actions", None)
    return log.items() if isinstance(log, _Log) else []


def note_reading(state: Any, reading: Reading) -> None:
    if not reading.changed:
        return
    log = _log(state, "reference_readings", READING_LOG_SIZE)
    if log is not None:
        log.add((reading.text.strip(), reading.rewritten))
    try:
        state.last_references = reading
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.references:299", _nikki_exc)


def _readings(state: Any) -> dict[str, str]:
    log = getattr(state, "reference_readings", None)
    return dict(log.items()) if isinstance(log, _Log) else {}


def repeatable(record: ActionRecord) -> bool:
    return record.risk != "high" and not _NOT_REPEATABLE.search(record.intent)


def _clean_item(item: str) -> str:
    item = _MARKDOWN.sub("", item).strip()
    item = _ITEM_HEAD_CUT.split(item, maxsplit=1)[0].strip(" .:;!?\"'")
    words = item.split()
    return " ".join(words[:6]) if words else ""


def _name_like(word: str) -> bool:
    return bool(word) and (word[0].isupper() or word[0].isdigit() or any(c in word for c in ".#+") or bool(mr.term_mentions(word)))


def _tail_name(item: str) -> str:
    words = item.split()
    tail: list[str] = []
    for word in reversed(words):
        if not _name_like(word):
            break
        tail.append(word)
    return " ".join(reversed(tail)) if tail else item


def options_in(text: str) -> list[str]:
    if not text:
        return []
    items = [_clean_item(m.group("item")) for m in _ITEM_RE.finditer(text)]
    items = [i for i in items if i]
    if len(items) >= 2:
        return list(dict.fromkeys(items))[:8]
    for sentence in _SENTENCE_SPLIT.split(text):
        body = sentence.split(":", 1)[1] if ":" in sentence else sentence
        body = _MARKDOWN.sub("", body).strip(" .!?")
        if "," not in body and " or " not in body and " and " not in body:
            continue
        parts = [p.strip(" .!?\"'") for p in _INLINE_SPLIT.split(body)]
        parts = [p for p in parts if p]
        if len(parts) < 2 or len(parts) > 8:
            continue
        longest_rest = max(len(p.split()) for p in parts[1:])
        if len(parts[0].split()) > longest_rest:
            parts[0] = _tail_name(parts[0])
        if all(1 <= len(p.split()) <= 4 and _name_like(p.split()[0]) for p in parts):
            return list(dict.fromkeys(parts))
    return []


def _session_turns(turns: list[Any], now: float, include_old: bool) -> tuple[list[Any], list[Any]]:
    turns = [t for t in turns if getattr(t, "role", "") in ("user", "assistant") and str(getattr(t, "text", "")).strip()]
    turns = turns[-WINDOW_TURNS * 2:]
    start = 0
    for i in range(len(turns) - 1, 0, -1):
        if float(turns[i].at) - float(turns[i - 1].at) >= SESSION_GAP_S:
            start = i
            break
    if include_old:
        return turns[-WINDOW_TURNS:], []
    current = turns[start:]
    if current and now - float(current[-1].at) >= SESSION_GAP_S:
        return [], turns[-WINDOW_TURNS:]
    older = turns[:start]
    return current[-WINDOW_TURNS:], older[-WINDOW_TURNS:]


def _original(text: str, start: int, length: int) -> str:
    return text[start:start + length]


def mentions_in(text: str, *, role: str, turn_at: float, position: int, projects: Iterable[str] = (),
                session: bool = True) -> list[Mention]:
    found: list[Mention] = []
    known = {mr.canon(p): p for p in projects if p}
    lowered = mr.canon(text)
    named_projects = []
    for key in sorted(known, key=len, reverse=True):
        m = re.search(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])", lowered)
        if m:
            shown = re.search(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])", text, re.IGNORECASE)
            named_projects.append((key, shown.group(0) if shown else known[key]))
    tag = named_projects[0][0] if len(named_projects) == 1 else ""
    base = {"turn_at": turn_at, "role": role, "position": position, "project": tag, "session": session}
    for _key, shown in named_projects:
        found.append(Mention(kind="project", value=shown, **{**base, "project": mr.canon(shown)}))
    taken: list[tuple[int, int]] = []
    for m in _FILE_RE.finditer(text):
        value = m.group("v")
        if re.fullmatch(r"[A-Z][\w]*\.js", value) or value.lower() in ("node.js", "vue.js", "next.js", "react.js"):
            continue
        found.append(Mention(kind="file", value=value, **base))
        taken.append(m.span())
    for m in _URL_RE.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        found.append(Mention(kind="website", value=m.group("v").rstrip("."), **base))
    for m in _FOLDER_RE.finditer(text):
        if m.group("v").lower() not in _FOLDER_SKIP:
            found.append(Mention(kind="folder", value=m.group("v"), **base))
    for term, category, start in mr.term_mentions(text):
        shown = _original(text, start, len(term)) or term
        found.append(Mention(kind="tech", value=shown, category=category, **base))
    if role == "assistant":
        for i, item in enumerate(options_in(text), start=1):
            category = next((c for _t, c, _s in mr.term_mentions(item)), "")
            found.append(Mention(kind="option", value=item, ordinal=i, category=category, **base))
    return found


@dataclass
class Window:
    mentions: list[Mention]
    old: list[Mention]
    turns: list[Any]
    lists: list[list[Mention]]


def window(state: Any, text: str = "", now: float | None = None, projects: Iterable[str] = ()) -> Window:
    now = time.time() if now is None else now
    conv = getattr(state, "conversation", None)
    raw: list[Any] = []
    if conv is not None:
        getter = getattr(conv, "recent_turns", None)
        try:
            raw = list(getter(WINDOW_TURNS * 2)) if callable(getter) else list(getattr(conv, "_turns", []))[-WINDOW_TURNS * 2:]
        except Exception:
            raw = []
    if raw and getattr(raw[-1], "role", "") == "user" and str(getattr(raw[-1], "text", "")).strip() == text.strip():
        raw = raw[:-1]
    include_old = bool(re.search(r"\b(?:yesterday|earlier today|last time|the other day|before)\b", text, re.IGNORECASE))
    current, older = _session_turns(raw, now, include_old)
    rewrites = _readings(state)
    mentions: list[Mention] = []
    lists: list[list[Mention]] = []
    for pos, turn in enumerate(current):
        said = str(turn.text)
        if turn.role == "user":
            said = rewrites.get(said.strip(), said)
        found = mentions_in(said, role=turn.role, turn_at=float(turn.at), position=pos, projects=projects)
        mentions.extend(found)
        options = [m for m in found if m.kind == "option"]
        if len(options) >= 2:
            lists.append(options)
    old: list[Mention] = []
    for pos, turn in enumerate(older):
        old.extend(mentions_in(str(turn.text), role=turn.role, turn_at=float(turn.at), position=pos,
                               projects=projects, session=False))
    return Window(mentions=mentions, old=old, turns=current, lists=lists)


def _distinct(mentions: Iterable[Mention]) -> list[Mention]:
    seen: dict[str, Mention] = {}
    for m in mentions:
        key = mr.canon(m.value)
        if key in seen:
            del seen[key]
        seen[key] = m
    return list(seen.values())


def _kind_matches(m: Mention, kind: str, category: str = "") -> bool:
    if kind == "tech":
        return m.kind in ("tech", "option") and (not category or m.category == category)
    if kind == "option":
        return m.kind == "option"
    if kind == "any":
        return m.kind in ("tech", "option", "project", "file", "folder", "website")
    if kind == "openable":
        return m.kind in ("file", "folder", "website")
    return m.kind == kind


def _in_scope(m: Mention, project: str) -> bool:
    return not project or not m.project or m.project == project or m.kind == "project"


def _focus(candidates: list[Mention], win: Window) -> Mention | None:
    by_turn: dict[int, list[Mention]] = {}
    for m in candidates:
        if m.role == "user":
            by_turn.setdefault(m.position, []).append(m)
    if not by_turn:
        return None
    user_turns = sorted((i for i, t in enumerate(win.turns) if t.role == "user"), reverse=True)[:FOCUS_USER_TURNS]
    latest = max(by_turn)
    if latest not in user_turns:
        return None
    values = _distinct(by_turn[latest])
    return values[0] if len(values) == 1 else None


def _result(expression: str, span: tuple[int, int], object_type: str, status: str, *,
            chosen: Mention | None = None, method: str = "none", candidates: Iterable[Mention] = (),
            project: str = "", **metadata: Any) -> Resolution:
    names = tuple(dict.fromkeys(m.value for m in candidates))
    return Resolution(
        expression=expression,
        span=span,
        object_type=object_type,
        status=status,
        value=chosen.value if chosen is not None else "",
        source_turn_at=chosen.turn_at if chosen is not None else None,
        project=project or (chosen.project if chosen is not None else ""),
        confidence=CONFIDENCE.get(method, 0.0) if status == RESOLVED else (CONFIDENCE["tie"] if status == AMBIGUOUS else 0.0),
        method=method,
        candidates=names,
        metadata=metadata,
    )


def _pick(expression: str, span: tuple[int, int], kind: str, win: Window, project: str, *,
          category: str = "", exclude: Iterable[str] = (), recency: bool = False, plural: bool = False) -> Resolution:
    skip = {mr.canon(x) for x in exclude if x}
    eligible = [m for m in win.mentions if _kind_matches(m, kind, category) and _in_scope(m, project)
                and mr.canon(m.value) not in skip]
    object_type = category or kind
    if not eligible:
        stale = _distinct(m for m in win.old if _kind_matches(m, kind, category) and mr.canon(m.value) not in skip)
        if stale:
            return _result(expression, span, object_type, EXPIRED, candidates=stale[-3:][::-1], project=project)
        return _result(expression, span, object_type, NOT_FOUND, project=project)
    distinct = _distinct(eligible)
    if plural:
        latest = max(m.position for m in eligible)
        group = _distinct(m for m in eligible if m.position == latest)
        if len(group) >= 2:
            joined = Mention(kind=kind, value=" and ".join(m.value for m in group), turn_at=group[-1].turn_at,
                             role=group[-1].role, position=latest, project=group[-1].project)
            return _result(expression, span, object_type, RESOLVED, chosen=joined, method="relation",
                           candidates=group, project=project)
    if len(distinct) == 1:
        return _checked(_result(expression, span, object_type, RESOLVED, chosen=distinct[0], method="single",
                                candidates=distinct, project=project))
    if recency:
        newest = max(distinct, key=lambda m: (m.position, m.turn_at))
        return _checked(_result(expression, span, object_type, RESOLVED, chosen=newest, method="recency",
                                candidates=distinct, project=project))
    focused = _focus(eligible, win)
    if focused is not None:
        return _checked(_result(expression, span, object_type, RESOLVED, chosen=focused, method="focus",
                                candidates=distinct, project=project))
    ordered = sorted(distinct, key=lambda m: (m.position, m.turn_at), reverse=True)[:3]
    return _result(expression, span, object_type, AMBIGUOUS, candidates=ordered, project=project)


def _checked(res: Resolution) -> Resolution:
    if res.object_type in ("file", "folder") and res.value and os.path.isabs(res.value) and not os.path.exists(res.value):
        return replace(res, status=UNAVAILABLE, confidence=0.0)
    return res


def _ordinal(m: re.Match, win: Window, project: str) -> Resolution:
    expression = m.group(0)
    if m.group("num"):
        index = int(m.group("num"))
    else:
        index = _ORDINALS[m.group("ord").lower()]
    if not win.lists:
        return _result(expression, m.span(), "option", NOT_FOUND, project=project)
    options = win.lists[-1]
    if index == -1:
        index = len(options)
    if not 1 <= index <= len(options):
        return _result(expression, m.span(), "option", NOT_FOUND, candidates=options, project=project,
                       ordinal=index)
    chosen = options[index - 1]
    return _result(expression, m.span(), "option", RESOLVED, chosen=chosen, method="ordinal",
                   candidates=options, project=project, ordinal=index)


def _other(m: re.Match, win: Window, project: str, taken: set[str]) -> Resolution:
    expression = m.group(0)
    if not win.lists:
        return _result(expression, m.span(), "option", NOT_FOUND, project=project)
    options = win.lists[-1]
    list_pos = options[0].position
    named = {mr.canon(x.value) for x in win.mentions if x.role == "user" and x.position > list_pos} | taken
    rest = [o for o in options if mr.canon(o.value) not in named and not any(
        mr.mentions(n, mr.canon(o.value)) for n in named)]
    if len(rest) == 1:
        return _result(expression, m.span(), "option", RESOLVED, chosen=rest[0], method="relation",
                       candidates=options, project=project)
    if not rest:
        return _result(expression, m.span(), "option", NOT_FOUND, candidates=options, project=project)
    return _result(expression, m.span(), "option", AMBIGUOUS, candidates=rest[:3], project=project)


def _apply(text: str, resolutions: list[Resolution]) -> str:
    out = text
    for r in sorted(resolutions, key=lambda r: r.span[0], reverse=True):
        if not r.resolved:
            continue
        a, b = r.span
        out = out[:a] + r.value + out[b:]
    return out


def template(text: str, pending: Resolution, others: list[Resolution]) -> str:
    out = _apply(text, [r for r in others if r is not pending])
    shift = sum(len(r.value) - (r.span[1] - r.span[0]) for r in others if r is not pending and r.resolved
                and r.span[0] < pending.span[0])
    a, b = pending.span[0] + shift, pending.span[1] + shift
    return out[:a].replace("{", "{{").replace("}", "}}") + "{}" + out[b:].replace("{", "{{").replace("}", "}}")


def _overlaps(span: tuple[int, int], used: list[tuple[int, int]]) -> bool:
    return any(span[0] < b and a < span[1] for a, b in used)


def read(state: Any, text: str, *, now: float | None = None, projects: Iterable[str] = ()) -> Reading:
    from nikki.ai import preferences

    text = str(text or "")
    reading = Reading(text=text)
    if not has_reference(text):
        return reading
    known = set(projects) or preferences.project_names(state)
    memory = getattr(state, "semantic_memory", None)
    try:
        if memory is not None:
            known |= {f["scope"] for f in memory.facts() if f.get("scope")}
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.references:629", _nikki_exc)
    project = preferences.detect_project(text, known)
    reading.project = project
    win = window(state, text, now=now, projects=known)
    used: list[tuple[int, int]] = []
    found: list[Resolution] = []
    named_here = {mr.canon(m.value) for m in mentions_in(text, role="user", turn_at=0.0, position=-1, projects=known)}

    for m in _ORDINAL_RE.finditer(text):
        res = _ordinal(m, win, project)
        found.append(res)
        used.append(m.span())
    taken = {mr.canon(r.value) for r in found if r.resolved}
    for m in _OTHER_RE.finditer(text):
        if _overlaps(m.span(), used):
            continue
        found.append(_other(m, win, project, taken))
        used.append(m.span())

    change = _CHANGE_RE.search(text)
    if change and not _overlaps(change.span("pro"), used):
        new = change.group("new").strip()
        category = next((c for _t, c, _s in mr.term_mentions(new)), "")
        if category:
            res = _pick(change.group("pro"), change.span("pro"), "tech", win, project, category=category, exclude=[new])
            if res.status == AMBIGUOUS:
                focused = _focus([x for x in win.mentions if _kind_matches(x, "tech", category)
                                  and mr.canon(x.value) != mr.canon(new)], win)
                if focused is not None:
                    res = _result(change.group("pro"), change.span("pro"), category, RESOLVED, chosen=focused,
                                  method="focus", candidates=[], project=project)
            found.append(res)
            used.append(change.span("pro"))

    for m in _TYPED_RE.finditer(text):
        if _overlaps(m.span(), used):
            continue
        noun = m.group("noun").lower()
        det = re.sub(r"\s+", " ", m.group("det").lower())
        kind = _KIND_WORDS.get(noun)
        category = ""
        if kind is None:
            category = mr.category_words().get(noun, "") or (noun if noun in _categories() else "")
            if not category:
                continue
            kind = "tech"
        if kind == "action":
            continue
        if kind == "decision":
            res = _decision(state, m.group(0), m.span(), win, project)
            if res.status in (NOT_FOUND,) and det in _DEICTIC:
                continue
            found.append(res)
            used.append(m.span())
            continue
        if kind == "option" and det == "the other":
            continue
        recency = det in ("the previous", "the last", "the earlier")
        plural = det in ("those", "these")
        res = _pick(m.group(0), m.span(), kind, win, project, category=category, exclude=named_here,
                    recency=recency, plural=plural)
        if det in _DEICTIC and res.status in (NOT_FOUND, EXPIRED):
            continue
        found.append(res)
        used.append(m.span())

    taken = {mr.canon(r.value) for r in found if r.resolved} | named_here
    for frame in (_PRONOUN_FRAME, _WITH_PRONOUN):
        for m in frame.finditer(text):
            span = m.span("pro")
            if _overlaps(span, used):
                continue
            verb = (m.groupdict().get("verb") or "").lower()
            kind = "openable" if verb in ("open", "show me") else "any"
            pro = m.group("pro").lower()
            res = _pick(m.group("pro"), span, kind, win, project, exclude=taken, plural=pro in ("them", "those"))
            if res.status in (NOT_FOUND, EXPIRED):
                continue
            found.append(res)
            used.append(span)

    reading.resolutions = sorted(found, key=lambda r: r.span[0])
    if reading.resolutions and all(r.resolved for r in reading.resolutions):
        reading.rewritten = _apply(text, reading.resolutions)
    return reading


def _categories() -> set[str]:
    return set(mr.category_words().values())


def has_reference(text: str) -> bool:
    text = text or ""
    if _ORDINAL_RE.search(text) or _OTHER_RE.search(text) or _PRONOUN_FRAME.search(text) or _WITH_PRONOUN.search(text):
        return True
    change = _CHANGE_RE.search(text)
    if change and mr.term_mentions(change.group("new")):
        return True
    for m in _TYPED_RE.finditer(text):
        noun = m.group("noun").lower()
        if noun in _KIND_WORDS or noun in mr.category_words() or noun in _categories():
            return True
    return False


def _decision(state: Any, expression: str, span: tuple[int, int], win: Window, project: str) -> Resolution:
    memory = getattr(state, "semantic_memory", None)
    if memory is None:
        return _result(expression, span, "decision", NOT_FOUND, project=project)
    try:
        try:
            rows = memory.facts(predicates=frozenset({"decision"}))
        except TypeError:
            rows = [f for f in memory.facts() if f.get("predicate") == "decision"]
        history = memory.history(predicate="decision") if callable(getattr(memory, "history", None)) else []
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.references:745", _nikki_exc)
        return _result(expression, span, "decision", UNAVAILABLE, project=project)
    rows = [r for r in rows if r.get("status") != "proposed" and (not project or not r.get("scope") or r.get("scope") == project)]
    said = " ".join(str(t.text) for t in win.turns)
    def as_mention(row: dict) -> Mention:
        return Mention(kind="decision", value=str(row.get("value") or ""), turn_at=float(row.get("updated_at") or 0.0),
                       role="memory", position=-1, project=str(row.get("scope") or ""))
    talked = [r for r in rows if mr.mentions(mr.canon(said), mr.canon(str(r.get("value") or "")))]
    pool = talked or rows
    if len(pool) == 1:
        res = _result(expression, span, "decision", RESOLVED, chosen=as_mention(pool[0]),
                      method="focus" if talked else "single", candidates=[as_mention(pool[0])], project=project)
        res.object_id = str(pool[0].get("id") or "")
        return res
    if len(pool) > 1:
        return _result(expression, span, "decision", AMBIGUOUS, candidates=[as_mention(r) for r in pool[-3:]][::-1],
                       project=project)
    replaced = [h for h in history or [] if mr.mentions(mr.canon(said), mr.canon(str(h.get("value") or "")))]
    if replaced:
        newest = replaced[-1]
        return _result(expression, span, "decision", EXPIRED, project=project,
                       candidates=[Mention(kind="decision", value=str(newest.get("value") or ""), turn_at=0.0,
                                           role="memory", position=-1)],
                       replaced_by=str(newest.get("replaced_by") or ""))
    return _result(expression, span, "decision", NOT_FOUND, project=project)


def same_for(state: Any, text: str, *, projects: Iterable[str] = ()) -> Resolution | None:
    m = _SAME_RE.match(str(text or "").strip())
    if not m:
        return None
    target = m.group("target").strip()
    if target.lower() in _FOLLOW_UP_STOP:
        return None
    from nikki.ai import preferences

    known = set(projects) or preferences.project_names(state)
    source = _previous_request(state, text)
    span = (0, len(text))
    if source is None:
        return Resolution(expression=m.group(0), span=span, object_type="request", status=NOT_FOUND)
    request, at = source
    old_projects = [p for p in known if re.search(r"(?<![\w-])" + re.escape(mr.canon(p)) + r"(?![\w-])", mr.canon(request))]
    if old_projects and mr.canon(old_projects[0]) != mr.canon(target):
        rewritten = re.sub(r"(?<![\w-])" + re.escape(mr.canon(old_projects[0])) + r"(?![\w-])", target, request,
                           count=1, flags=re.IGNORECASE)
    elif re.search(r"(?<![\w-])" + re.escape(target) + r"(?![\w-])", request, re.IGNORECASE):
        rewritten = request
    else:
        rewritten = f"{request.rstrip(' .?!')} for {target}"
    return Resolution(
        expression=m.group(0), span=span, object_type="request", status=RESOLVED, value=rewritten,
        source_turn_at=at, project=mr.canon(target), confidence=CONFIDENCE["same"], method="same",
        candidates=(request,), metadata={"source": request},
    )


def _previous_request(state: Any, text: str) -> tuple[str, float] | None:
    now = time.time()
    records = [r for r in actions(state) if now - r.at < SESSION_GAP_S and r.source in ("voice", "text", "typed", "chat")]
    win = window(state, text)
    rewrites = _readings(state)
    asked = [t for t in win.turns if t.role == "user" and len(str(t.text).split()) >= 3
             and not _SAME_RE.match(str(t.text).strip()) and not _REPEAT_RE.match(str(t.text).strip())]
    latest_turn = asked[-1] if asked else None
    latest_action = records[-1] if records else None
    if latest_action is not None and (latest_turn is None or latest_action.at >= float(latest_turn.at) - 1.0):
        return latest_action.text, latest_action.at
    if latest_turn is not None:
        said = str(latest_turn.text).strip()
        return rewrites.get(said, said), float(latest_turn.at)
    return None


def repeat_request(text: str) -> str | None:
    m = _REPEAT_RE.match(str(text or "").strip())
    if not m:
        return None
    return (m.group("kind1") or m.group("kind2") or m.group("kind3") or "").lower()


def last_action(state: Any, kind: str = "", now: float | None = None) -> Resolution:
    now = time.time() if now is None else now
    records = [r for r in actions(state) if now - r.at < SESSION_GAP_S]
    if kind == "search":
        records = [r for r in records if "SEARCH" in r.intent or "search" in r.text.lower()]
    elif kind == "task":
        records = [r for r in records if r.intent.startswith("AGENT_")]
    span = (0, 0)
    if not records:
        older = [r for r in actions(state) if now - r.at >= SESSION_GAP_S]
        status = EXPIRED if older else NOT_FOUND
        return Resolution(expression="that", span=span, object_type="action", status=status,
                          candidates=tuple(r.text for r in older[-2:]))
    newest = records[-1]
    conv_turns = []
    conv = getattr(state, "conversation", None)
    getter = getattr(conv, "recent_turns", None)
    if callable(getter):
        try:
            conv_turns = [t for t in getter(8) if t.role == "user"]
        except Exception:
            conv_turns = []
    trigger = max((i for i, t in enumerate(conv_turns) if str(t.text).strip() == newest.text), default=None)
    after = conv_turns[trigger + 1:] if trigger is not None else [t for t in conv_turns if float(t.at) > newest.at]
    later_requests = [t for t in after if not _REPEAT_RE.match(str(t.text).strip())]
    distinct = list(dict.fromkeys(r.text for r in reversed(records)))
    if later_requests and len(distinct) > 1 and not kind:
        return Resolution(expression="that", span=span, object_type="action", status=AMBIGUOUS,
                          candidates=tuple(distinct[:3]), confidence=CONFIDENCE["tie"], method="tie")
    status = RESOLVED if repeatable(newest) else BLOCKED
    return Resolution(
        expression="that", span=span, object_type="action", status=status, value=newest.text,
        object_id=newest.intent, source_turn_at=newest.at,
        confidence=CONFIDENCE["recency"] if status == RESOLVED else 0.0, method="recency",
        candidates=tuple(distinct[:3]), metadata={"intent": newest.intent, "risk": newest.risk, "ok": newest.ok,
                                                  "source": newest.source},
    )


@dataclass(frozen=True)
class TaskRef:
    task_id: str
    goal: str
    status: str
    updated_at: float
    last_step: str = ""
    steps_done: int = 0


def continue_request(text: str) -> dict | None:
    m = _CONTINUE_RE.match(str(text or "").strip())
    if not m:
        return None
    info = m.groupdict()
    project = (info.get("project") or "").strip()
    if project.lower() in ("the", "my", "our", "that", "your", "this", "web", "agent", "same", "browser", "current"):
        project = ""
    which = (info.get("which") or "").lower()
    when = (info.get("when") or "").lower()
    day_word = re.match(r"^(yesterday|today|this morning|last night)(?:'?s)?$", project.lower())
    if day_word:
        project, when = "", when or {"this morning": "today"}.get(day_word.group(1), day_word.group(1))
    lowered = str(text).lower()
    from_step = bool(re.search(r"\b(?:from|at)\s+(?:the\s+)?(?:last\s+(?:step|checkpoint)|there|where\s+it\s+(?:stopped|failed))", lowered))
    started = bool(re.search(r"\b(?:we|i|you)\s+(?:started|began|were\s+doing|left|paused)\b", lowered))
    if not (which or when or project or from_step or started):
        return None
    return {"which": which, "project": project, "when": when}


_OPEN_STATUSES = ("paused", "waiting_approval", "waiting_user", "running", "planning", "created", "verifying", "failed",
                  "interrupted", "recoverable")


def _task_ref(row: dict, plan: dict | None) -> TaskRef:
    plan = plan if isinstance(plan, dict) else {}
    done = [str(s) for s in plan.get("completed_steps") or [] if str(s).strip()]
    return TaskRef(
        task_id=str(row.get("id") or ""),
        goal=str(row.get("user_request") or "").strip(),
        status=str(row.get("status") or ""),
        updated_at=float(row.get("updated_at") or row.get("created_at") or 0.0),
        last_step=done[-1] if done else "",
        steps_done=len(done),
    )


def unfinished_tasks(store: Any, info: dict, now: float | None = None, limit: int = 30) -> tuple[str, list[TaskRef]]:
    from datetime import datetime, timedelta

    now = time.time() if now is None else now
    try:
        if hasattr(store, "list_open_tasks"):
            rows = store.list_open_tasks(limit=limit, statuses=_OPEN_STATUSES)
        else:
            rows = store.list_tasks(limit=limit)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.references:922", _nikki_exc)
        return UNAVAILABLE, []
    open_rows = [r for r in rows if str(r.get("status") or "") in _OPEN_STATUSES and r.get("id")]
    if info.get("project"):
        wanted = mr.canon(info["project"])
        open_rows = [r for r in open_rows if (mr.canon(str(r.get("project") or "")) == wanted)
                     or wanted in mr.canon(str(r.get("user_request") or ""))]
    when = info.get("when") or ""
    if when:
        today = datetime.fromtimestamp(now).date()
        day = today - timedelta(days=1) if when in ("yesterday", "last night") else today
        open_rows = [r for r in open_rows if datetime.fromtimestamp(float(r.get("updated_at") or r.get("created_at") or 0)).date() == day]
    if not open_rows:
        return NOT_FOUND, []
    loader = getattr(store, "load_plan", None)
    refs = []
    for r in open_rows:
        try:
            plan = loader(r["id"]) if callable(loader) else None
        except Exception:
            plan = None
        refs.append(_task_ref(r, plan))
    refs.sort(key=lambda t: t.updated_at, reverse=True)
    fresh = [t for t in refs if now - t.updated_at < TASK_STALE_S]
    if not fresh:
        return EXPIRED, refs[:3]
    if len(fresh) == 1:
        return RESOLVED, fresh
    session = str(info.get("session") or "")
    if session:
        mine = {str(r["id"]) for r in open_rows if str(r.get("session_id") or "") == session}
        same = [t for t in fresh if t.task_id in mine]
        if len(same) == 1:
            return RESOLVED, same
    return AMBIGUOUS, fresh[:3]


def entity_follow_up(text: str) -> str | None:
    m = _ENTITY_FOLLOW_UP.match(str(text or "").strip())
    if not m:
        return None
    name = m.group("name").strip(" ?.!'\"")
    lowered = name.lower()
    if not name or lowered in _FOLLOW_UP_STOP or lowered.startswith(("the other", "the first", "the second", "the last")):
        return None
    if _ORDINAL_RE.search(name) or _OTHER_RE.search(name) or lowered.split()[0] in ("it", "that", "this", "them", "those"):
        return None
    return name


def _word_in(name: str, text: str) -> bool:
    return bool(re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text or "", re.IGNORECASE))


def _when(ts: float | None, now: float) -> str:
    if not ts:
        return ""
    return mr.describe_when(ts, now)


def about(state: Any, name: str, now: float | None = None, limit: int = 3) -> list[str]:
    now = time.time() if now is None else now
    found: list[tuple[float, str]] = []
    reminders = getattr(state, "reminders", None)
    if reminders is not None:
        try:
            rows = reminders.list_active() if hasattr(reminders, "list_active") else reminders.pending()
        except Exception:
            rows = []
        for r in rows or []:
            what = str(r.get("what") or "")
            if not _word_in(name, what):
                continue
            due = r.get("due_at")
            if due is None and r.get("due") is not None:
                try:
                    due = r["due"].timestamp()
                except Exception:
                    due = None
            status = str(r.get("status") or "pending")
            when = _when(due, now)
            if status in ("delivered", "missed", "acknowledged"):
                line = f"I reminded you {when} to {what}." if when else f"I already reminded you to {what}."
            else:
                line = f"You have a reminder {when} to {what}." if when else f"You have a reminder to {what}."
            found.append((float(due or 0.0), line))
    memory = getattr(state, "semantic_memory", None)
    if memory is not None:
        try:
            facts = memory.facts()
        except Exception:
            facts = []
        from nikki.ai.semantic_memory import fact_line

        for f in facts:
            if f.get("status") == "proposed":
                continue
            if _word_in(name, str(f.get("value") or "")) or _word_in(name, str(f.get("content") or "")):
                found.append((float(f.get("updated_at") or f.get("created_at") or 0.0), f"I remember: {fact_line(f)}."))
    notes = getattr(state, "notes", None)
    if notes is not None:
        try:
            items = notes.list_items(include_done=False)
        except Exception:
            items = []
        for item in items or []:
            if _word_in(name, str(item.get("text") or "")):
                label = "To-do" if item.get("kind") == "todo" else "Note"
                found.append((0.0, f"{label}: {item.get('text')}."))
    seen = list(dict.fromkeys(line for _ts, line in found))
    return seen[:limit]


def clarify(res: Resolution) -> str:
    noun = {"option": "one", "tech": "one", "any": "one", "openable": "one", "action": "one", "request": "one"}.get(
        res.object_type, res.object_type)
    names = list(res.candidates)
    if res.status == AMBIGUOUS and names:
        if len(names) == 2:
            choices = f"{names[0]} or {names[1]}"
        else:
            choices = ", ".join(names[:-1]) + f", or {names[-1]}"
        return f"Which {noun} do you mean: {choices}?"
    if res.status == EXPIRED and res.metadata.get("replaced_by"):
        return (f"{names[0]} was an earlier {noun}; it was replaced by {res.metadata['replaced_by']}. "
                "Tell me if you want to go back to it.")
    if res.status == EXPIRED and names:
        return f"We haven't talked about a {noun} recently. Earlier it was {names[0]}. Do you mean that one?"
    if res.status == UNAVAILABLE:
        return f"{res.value} isn't there anymore, so I can't use it."
    if res.object_type == "option" and res.metadata.get("ordinal") and names:
        return f"I only gave {len(names)} options, so I'm not sure which one you mean."
    if res.object_type == "option":
        return "I don't have a list of options in this conversation. Which one do you mean?"
    return f"I'm not sure which {noun} you mean. Can you name it?"


def choose(answer: str, candidates: Iterable[str]) -> str | None:
    names = list(candidates)
    said = mr.canon(answer)
    for word, index in _ORDINALS.items():
        if re.search(rf"\b{word}\b", said):
            index = len(names) if index == -1 else index
            return names[index - 1] if 1 <= index <= len(names) else None
    digit = re.search(r"\b([1-9])\b", said)
    if digit and int(digit.group(1)) <= len(names):
        return names[int(digit.group(1)) - 1]
    hits = [n for n in names if mr.canon(n) and (mr.canon(n) in said or (len(said) >= 3 and said in mr.canon(n)))]
    if len(hits) == 1:
        return hits[0]
    words = {w for w in re.findall(r"[\w.#+-]+", said) if w not in _ANSWER_FILLER and len(w) > 1}
    overlap = [n for n in names if words & {w.rstrip("s") for w in re.findall(r"[\w.#+-]+", mr.canon(n))} | (
        words & set(re.findall(r"[\w.#+-]+", mr.canon(n))))]
    return overlap[0] if len(overlap) == 1 else None


_ANSWER_FILLER = frozenset({"the", "one", "a", "an", "that", "this", "please", "i", "mean", "it", "is", "about", "with",
                            "for", "to", "of", "my", "yes", "no", "ok", "okay", "yeah", "task", "file", "option"})
