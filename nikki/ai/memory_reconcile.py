from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache

EXPLICIT_SOURCES = frozenset({"voice", "profile", "correction", "user", "setup", "typed"})
SINGLE_VALUED = frozenset({"name", "lives_in", "from", "birthday", "job", "works_at"})
CHOICE = frozenset({"prefers", "decision"})
USE_FAMILY = frozenset({"prefers", "works_with"})
SCOPED = frozenset({"prefers", "decision", "works_with", "likes", "dislikes"})
TEMPORARY_OK = frozenset({"prefers", "works_with", "likes", "dislikes"})
OPPOSITES = {"likes": "dislikes", "dislikes": "likes"}
RETRACT = "no_longer"
REVERSIBLE = frozenset({"replaced", "newer", "contradicted", "retracted", "user_confirmed_change"})
ADDITIVE_CATEGORIES = frozenset({"approval"})

_CATEGORY_TERMS: dict[str, tuple[str, ...]] = {
    "browser": ("chrome", "chromium", "firefox", "edge", "brave", "safari", "opera", "vivaldi", "tor browser"),
    "database": (
        "postgresql", "mysql", "mariadb", "sqlite", "mongodb", "redis", "oracle", "sql server", "cassandra",
        "dynamodb", "supabase", "firebase", "cockroachdb", "duckdb",
    ),
    "editor": (
        "vs code", "visual studio", "vim", "neovim", "emacs", "sublime text", "pycharm", "intellij", "webstorm",
        "cursor", "zed", "notepad++", "android studio", "xcode", "eclipse", "rider", "helix",
    ),
    "os": ("windows", "linux", "ubuntu", "macos", "debian", "fedora", "arch linux", "wsl"),
    "shell": ("powershell", "bash", "zsh", "cmd", "git bash", "nushell"),
    "language": (
        "python", "javascript", "typescript", "java", "kotlin", "golang", "rust", "c#", "c++", "ruby", "php",
        "swift", "dart", "scala", "elixir",
    ),
    "frontend": ("react", "vue", "angular", "svelte", "next.js", "nuxt"),
    "drink": ("tea", "coffee", "chai", "green tea"),
    "package_manager": ("npm", "yarn", "pnpm", "pip", "poetry", "conda"),
}
_ALIASES = {
    "visual studio code": "vs code", "vscode": "vs code", "postgres": "postgresql", "nvim": "neovim",
    "mongo": "mongodb", "google chrome": "chrome", "microsoft edge": "edge", "mac os": "macos", "osx": "macos",
    "nextjs": "next.js", "ms sql": "sql server", "mssql": "sql server", "sublime": "sublime text", "go lang": "golang",
}
_CATEGORY_WORDS = {
    "browser": "browser", "web browser": "browser", "browsing": "browser",
    "database": "database", "databases": "database", "db": "database",
    "editor": "editor", "code editor": "editor", "text editor": "editor", "ide": "editor",
    "os": "os", "operating system": "os",
    "shell": "shell", "terminal": "shell",
    "language": "language", "programming language": "language",
    "frontend": "frontend", "frontend framework": "frontend", "ui framework": "frontend",
    "drink": "drink", "package manager": "package_manager",
}
_REPLY_HEADS = r"(?:explanations?|answers?|replies|reply|responses?|summaries|summary)"
_SPOKEN_LANGUAGES = (
    "english", "hindi", "telugu", "tamil", "kannada", "malayalam", "marathi", "bengali", "gujarati", "punjabi",
    "urdu", "spanish", "french", "german", "japanese", "chinese", "arabic",
)
_LANGUAGE_ALT = "|".join(_SPOKEN_LANGUAGES)
_STYLE_CATEGORIES: tuple[tuple[str, re.Pattern], ...] = (
    ("approval", re.compile(
        r"^(?:always\s+)?(?:asking|checking with me|checking|confirmation|confirming|approval|permission)"
        r"(?:\s+(?:me|from me))?(?:\s+first)?\s+before\b"
    )),
    ("instructions", re.compile(
        r"\bstep[- ]by[- ]step(?:\s+(?:instructions|guides?|explanations?|answers?|steps|walkthroughs?))?\b|"
        r"\b(?:numbered|short|brief|detailed|exact)\s+(?:instructions|steps)\b"
    )),
    ("commands", re.compile(
        r"\b(?:windows|powershell|cmd|command prompt|bash|linux|unix|macos|zsh|wsl|shell|terminal|cli|git bash)"
        r"(?:\s+and\s+\w+)?\s+(?:commands?|command lines?|scripts?|one-liners?)\b"
    )),
    ("reply_language", re.compile(
        rf"\b{_REPLY_HEADS}\s+in\s+(?:{_LANGUAGE_ALT})\b|\b(?:{_LANGUAGE_ALT})\s+(?:replies|answers|responses)\b"
    )),
    ("answer_length", re.compile(
        r"\b(?:short|shorter|brief|briefer|concise|quick|succinct|crisp|to-the-point|detailed|long|longer|thorough|"
        r"in-depth|in depth|elaborate|comprehensive|full)(?:\s+and\s+\w+)?\s+" + _REPLY_HEADS + r"\b"
    )),
    ("explanation_level", re.compile(
        r"\b(?:simple|simpler|plain|basic|beginner-friendly|beginner friendly|easy|layman|technical|advanced|expert|"
        r"expert-level|low-level|high-level)(?:\s+and\s+\w+)?\s+" + _REPLY_HEADS + r"\b|"
        r"\bplain (?:english|language)\b|\bsimple (?:terms|words|language)\b|\blayman'?s terms\b"
    )),
    ("ai_model", re.compile(
        r"\b(?:local|lightweight|light|small|smaller|tiny|large|larger|bigger|cloud|hosted|offline|online|"
        r"open[- ]source|cpu|on-device)\s+(?:\w+\s+){0,2}?(?:ai\s+)?(?:models?|llms?)\b"
    )),
)
_BOUND_L, _BOUND_R = r"(?<![\w#+.])", r"(?![\w#+])"
_ALIAS_RE = re.compile(
    _BOUND_L + "(" + "|".join(re.escape(a) for a in sorted(_ALIASES, key=len, reverse=True)) + ")" + _BOUND_R
)
_TERM_CATEGORY = {term: cat for cat, terms in _CATEGORY_TERMS.items() for term in terms}
_TERM_RE = re.compile(
    _BOUND_L + "(" + "|".join(re.escape(t) for t in sorted(_TERM_CATEGORY, key=len, reverse=True)) + ")" + _BOUND_R
)

_LEAD_CORRECTION = re.compile(r"^(?:actually|correction|no wait|sorry|i meant)\b[,:]?\s*", re.I)
_LEAD_CHANGE = re.compile(r"^(?:now|from now on|these days|nowadays|going forward|instead)\b[,:]?\s*", re.I)
_LEAD_ADDITIVE = re.compile(r"^(?:also|in addition|besides)\b[,:]?\s*", re.I)
_TRAIL_ADDITIVE = re.compile(r"(?:,\s*|\s+)(?:as well|too)$", re.I)
_LEAD_DEFAULT = re.compile(r"^(?:always)\b[,:]?\s*", re.I)
_TRAIL_DEFAULT = re.compile(r"(?:,\s*|\s+)(?:by default|as (?:my |the |our )?default)$", re.I)
_NAMED_OLD = re.compile(
    r"(?:,\s*|\s+)(?:instead of|in place of)\s+(?P<old>.+?)$|(?:,\s*|\s+and\s+)not\s+(?P<neg>.+?)(?:\s+any ?more)?$",
    re.I,
)
_TRAIL_CHANGE = re.compile(
    r"(?:,\s*|\s+)(?:now|instead|these days|nowadays|from now on|going forward|any ?more|again)$", re.I
)
_TEMPORARY = re.compile(
    r"(?:,\s*|\s+)(?:(?P<day>for now|just for now|for today|today|tonight|for tonight|for the day|right now|"
    r"temporarily|for this session|for the time being)"
    r"|(?P<task>for (?:this|the) (?:particular |current |one )?(?:task|run)|this time(?: only)?)"
    r"|(?P<week>this week|for this week|for the week)"
    r"|for (?:the next )?(?P<n>\d+|a|an|one|two|three|four|five|six|seven|few|couple of|a few|a couple of) "
    r"(?P<unit>minute|hour|day|week)s?"
    r"|until (?P<until>tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|the weekend))$",
    re.I,
)
_LEAD_TEMPORARY = re.compile(
    r"^(?:(?P<day>for now|just for now|for today|today|tonight|for tonight|right now|temporarily|for this session|for the time being)"
    r"|(?P<task>for (?:this|the) (?:particular |current |one )?(?:task|run)|this time(?: only)?))\b[,:]?\s*",
    re.I,
)
_TASK_TEMP_ONLY = re.compile(
    r"(?:,\s*|\s+)(?P<task>for (?:this|the) (?:particular |current |one )?(?:task|run)|this time(?: only)?)$|"
    r"^(?P<task_lead>for (?:this|the) (?:particular |current |one )?(?:task|run)|this time(?: only)?)\b[,:]?\s*",
    re.I,
)
_SCOPE = re.compile(
    r"^(?P<core>.+?)\s+(?:for|in|on|at|when|while|with)\s+(?:the |my |our |this |a )?"
    r"(?P<ctx>[\w.#+'-]+(?: [\w.#+'-]+){0,3}?)(?: project| projects)?$",
    re.I,
)
_AS_CATEGORY = re.compile(r"^(?P<core>.+?)\s+as\s+(?:my|a|the|our)\s+(?P<cat>[\w ]{2,30})$", re.I)
_FAVORITE = re.compile(r"^(?:my\s+)?favou?rite\s+(?P<cat>[\w ]{1,30}?)\s+(?:is|are)\s+(?P<val>.+)$", re.I)
_PREFERRED = re.compile(r"^(?:my\s+)?preferred\s+(?P<cat>[\w ]{1,30}?)\s+(?:is|are)\s+(?P<val>.+)$", re.I)
_NOTE_PROJECT = re.compile(
    r"^(?:the\s+)?(?P<ctx>[\w.#+'-]+(?:\s+[\w.#+'-]+){0,2}?)\s+(?:uses?|is using|are using|runs? on|is on)\s+(?P<val>.+)$",
    re.I,
)
_NOTE_PROJECT_CHANGE = re.compile(
    r"^(?:we|i|they)\s+(?:have\s+|'ve\s+)?(?:switched|moved|migrated|upgraded|updated|downgraded|changed)"
    r"(?:\s+(?P<ctx>(?:(?:the|our|my)\s+)?[\w.#+'-]+(?:\s+[\w.#+'-]+){0,2}?))?\s+(?:over\s+)?to\s+(?P<val>.+)$",
    re.I,
)
_NOTE_GENERIC_CTX = frozenset({"project", "the project", "my project", "our project", "this project", "we", "they", "it", "this", "application", "app"})
_VERSION_RE = re.compile(r"\b(?:version\s+\d+(?:\.\d+)*|v\d+(?:\.\d+)*)\b", re.I)
_NOTE_IDENTITY = (
    (re.compile(r"^(?:my name is|i'?m called|call me)\s+(?P<val>.+)$", re.I), "name"),
    (re.compile(r"^(?:i\s+)?live in\s+(?P<val>.+)$", re.I), "lives_in"),
    (re.compile(r"^(?:i\s+)?work at\s+(?P<val>.+)$", re.I), "works_at"),
    (re.compile(r"^(?:(?:i\s+)?work as(?: an?)?|my job is)\s+(?P<val>.+)$", re.I), "job"),
    (re.compile(r"^my birthday is\s+(?P<val>.+)$", re.I), "birthday"),
    (re.compile(r"^(?:i'?m|am|i am)\s+from\s+(?P<val>.+)$", re.I), "from"),
)
_RETRACT_VALUE = re.compile(r"^(?P<verb>use|like|prefer|work with|drink|eat|play|watch|listen to)\s+(?P<what>.+)$", re.I)
_SAID_CORRECTION = re.compile(r"^(?:actually|correction|no wait|sorry|i meant|that's wrong|that is wrong)\b", re.I)
_SAID_CHANGE = re.compile(
    r"\b(?:switched|moved|changed|migrated|upgraded|updated|downgraded)(?:\s+(?:over|the\s+\w+|my\s+\w+|our\s+\w+|\w+))?(?: from .+?)? to\b|"
    r"\bfrom now on\b|\bnowadays\b|\bthese days\b|\binstead\b|\bany ?more\b|\bno longer\b|\bnow\b|\bagain\b",
    re.I,
)
_SAID_ADDITIVE = re.compile(r"\b(?:also|as well|too)\b", re.I)
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "few": 3, "a few": 3, "couple of": 2, "a couple of": 2}
_UNIT_S = {"minute": 60, "hour": 3600, "day": 86400, "week": 7 * 86400}
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_RETRACT_TARGETS = {
    "use": USE_FAMILY, "work with": USE_FAMILY, "prefer": frozenset({"prefers"}),
    "like": frozenset({"likes", "prefers"}),
}
_RETRACT_DEFAULT = frozenset({"likes", "prefers", "works_with", "note"})


def squash(text: str) -> str:
    return " ".join(str(text).split()).strip(" ,.;:!?")


def norm(text: str) -> str:
    return squash(text).lower()


def canon(text: str) -> str:
    return _ALIAS_RE.sub(lambda m: _ALIASES[m.group(1)], norm(text))


def mentions(haystack: str, needle: str) -> bool:
    needle = canon(needle)
    if not needle:
        return False
    return re.search(_BOUND_L + re.escape(needle) + _BOUND_R, canon(haystack)) is not None


def style_category(text: str) -> str:
    lowered = canon(text)
    for category, pattern in _STYLE_CATEGORIES:
        if pattern.search(lowered):
            return category
    return ""


def style_mentions(text: str) -> list[tuple[str, str]]:
    lowered = canon(text)
    return [(category, m.group(0)) for category, pattern in _STYLE_CATEGORIES if (m := pattern.search(lowered))]


def category_terms(category: str) -> tuple[str, ...]:
    return _CATEGORY_TERMS.get(category, ())


def category_words() -> dict[str, str]:
    return dict(_CATEGORY_WORDS)


def term_mentions(text: str) -> list[tuple[str, str, int]]:
    return [(m.group(1), _TERM_CATEGORY[m.group(1)], m.start()) for m in _TERM_RE.finditer(canon(text))]


def detect_category(text: str) -> str:
    style = style_category(text)
    if style:
        return style
    found = {_TERM_CATEGORY[m.group(1)] for m in _TERM_RE.finditer(canon(text))}
    if len(found) == 1:
        return found.pop()
    if not found and _VERSION_RE.search(norm(text)):
        return "version"
    return ""


@dataclass(frozen=True)
class Shape:
    core: str
    category: str
    scope: str
    slot: str


def _strip_cues(text: str) -> str:
    while True:
        m = (
            _LEAD_CORRECTION.match(text)
            or _LEAD_CHANGE.match(text)
            or _LEAD_ADDITIVE.match(text)
            or _LEAD_DEFAULT.match(text)
            or _LEAD_TEMPORARY.match(text)
        )
        if not m:
            break
        text = text[m.end():]
    m = _NAMED_OLD.search(text)
    if m:
        text = text[: m.start()]
    m = _TEMPORARY.search(text)
    if m:
        text = text[: m.start()]
    m = _TRAIL_CHANGE.search(text)
    if m:
        text = text[: m.start()]
    m = _TRAIL_DEFAULT.search(text)
    if m:
        text = text[: m.start()]
    m = _TRAIL_ADDITIVE.search(text)
    if m:
        text = text[: m.start()]
    return squash(text)


def _clean_note_scope(ctx: str) -> str:
    cleaned = norm(ctx)
    if cleaned in _NOTE_GENERIC_CTX:
        return ""
    for suffix in (" application", " app", " desktop", " project", " projects"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
            break
    if cleaned in _NOTE_GENERIC_CTX:
        return ""
    return canon(cleaned)


@lru_cache(maxsize=4096)
def shape(predicate: str, value: str) -> Shape:
    text = _strip_cues(squash(value))
    if predicate in SINGLE_VALUED:
        return Shape(text, "", "", predicate)
    if predicate == RETRACT:
        m = _RETRACT_VALUE.match(text)
        return Shape(m.group("what") if m else text, "", "", "")
    if predicate == "note":
        m = _FAVORITE.match(text)
        if m:
            return Shape(squash(m.group("val")), "", "", f"favorite:{norm(m.group('cat'))}")
        m = _PREFERRED.match(text)
        if m:
            raw_cat = norm(m.group("cat"))
            cat = _CATEGORY_WORDS.get(raw_cat, raw_cat)
            return Shape(squash(m.group("val")), cat, "", f"prefers:{cat}@")
        for pattern, identity in _NOTE_IDENTITY:
            m = pattern.match(text)
            if m:
                return Shape(squash(m.group("val")), "", "", f"note:{identity}")
        m = _NOTE_PROJECT.match(text) or _NOTE_PROJECT_CHANGE.match(text)
        if m:
            val = squash(m.group("val"))
            cat = detect_category(val)
            if cat:
                sc = _clean_note_scope(m.group("ctx") or "")
                return Shape(val, cat, sc, f"note:{cat}@{sc}")
        return Shape(text, "", "", "")
    if predicate not in SCOPED:
        return Shape(text, "", "", "")
    core, category, scope = text, "", ""
    m = _AS_CATEGORY.match(core)
    if m and norm(m.group("cat")) in _CATEGORY_WORDS:
        category, core = _CATEGORY_WORDS[norm(m.group("cat"))], squash(m.group("core"))
    whole_style = style_category(core)
    m = None if whole_style == "approval" else _SCOPE.match(core)
    if m and whole_style and style_category(m.group("core")) != whole_style:
        m = None
    if m:
        ctx = norm(m.group("ctx"))
        if ctx in _CATEGORY_WORDS:
            category = category or _CATEGORY_WORDS[ctx]
        else:
            scope = canon(ctx)
        core = squash(m.group("core"))
    category = category or detect_category(core)
    return Shape(core, category, scope, f"{predicate}:{category}@{scope}" if category else "")


def slot_kind(slot: str) -> str:
    head = slot.split(":", 1)[0]
    if slot_category(slot) in ADDITIVE_CATEGORIES:
        return "multi"
    if head == "note" and "@" in slot:
        return "choice"
    if head in SINGLE_VALUED or head in ("favorite", "note"):
        return "single"
    if head in CHOICE:
        return "choice"
    return "multi"


def slot_category(slot: str | None) -> str:
    if not slot or ":" not in slot:
        return ""
    return slot.split(":", 1)[1].split("@", 1)[0]


def _cat_scope(slot: str | None) -> str:
    return slot.split(":", 1)[1] if slot and ":" in slot else ""


def _expiry(m: re.Match, now: float) -> float:
    current = datetime.fromtimestamp(now)
    end_of_day = datetime.combine(current.date(), datetime.max.time()).replace(microsecond=0)
    groups = m.groupdict()
    if groups.get("day") or groups.get("task") or groups.get("task_lead"):
        return end_of_day.timestamp()
    if groups.get("week"):
        return (end_of_day + timedelta(days=6 - current.weekday())).timestamp()
    if groups.get("n"):
        word = m.group("n").lower()
        count = int(word) if word.isdigit() else _NUMBERS.get(word, 1)
        return now + count * _UNIT_S[m.group("unit").lower()]
    until = m.group("until").lower()
    today = current.date()
    if until == "tomorrow":
        day = today + timedelta(days=1)
    else:
        target = 5 if until == "the weekend" else _WEEKDAYS.index(until)
        day = today + timedelta(days=((target - today.weekday()) % 7) or 7)
    return datetime.combine(day, datetime.min.time()).timestamp()


@dataclass(frozen=True)
class Statement:
    predicate: str
    value: str
    value_norm: str
    shape: Shape
    cue: str
    replaces: str
    expires_at: float | None


def _told(said: str) -> str:
    lowered = said.lower()
    idx = lowered.find("remember that")
    told = said[idx + len("remember that"):] if idx != -1 else said
    return squash(told)


def said_cue(said: str | None) -> str:
    if not said:
        return ""
    told = _told(said)
    if _SAID_CORRECTION.match(told):
        return "correction"
    if _SAID_CHANGE.search(told) or _NAMED_OLD.search(told):
        return "change"
    if _SAID_ADDITIVE.search(told):
        return "additive"
    return ""


def analyze(predicate: str, value: str, said: str | None = None, now: float | None = None) -> Statement:
    now = time.time() if now is None else now
    text = squash(value)
    cue, replaces, expires_at = said_cue(said), "", None
    while True:
        m = _LEAD_CORRECTION.match(text)
        if m:
            text, cue = text[m.end():], "correction"
            continue
        m = _LEAD_CHANGE.match(text)
        if m:
            text, cue = text[m.end():], cue if cue == "correction" else "change"
            continue
        m = _LEAD_ADDITIVE.match(text)
        if m:
            text, cue = text[m.end():], cue or "additive"
            continue
        m = _LEAD_DEFAULT.match(text)
        if m:
            text = text[m.end():]
            continue
        if predicate in TEMPORARY_OK and expires_at is None:
            m = _LEAD_TEMPORARY.match(text)
            if m:
                expires_at, text = _expiry(m, now), text[m.end():]
                continue
        break
    m = _NAMED_OLD.search(text)
    if m:
        old_text, text = m.group("old") or m.group("neg"), text[: m.start()]
        timed = _TEMPORARY.search(" " + old_text) if predicate in TEMPORARY_OK else None
        if timed:
            expires_at, old_text = _expiry(timed, now), (" " + old_text)[: timed.start()]
        replaces, cue = canon(old_text), cue if cue == "correction" else "change"
    if predicate in TEMPORARY_OK and expires_at is None:
        m = _TEMPORARY.search(text)
        if m:
            expires_at, text = _expiry(m, now), text[: m.start()]
    elif predicate == "note" and expires_at is None:
        m = _TASK_TEMP_ONLY.search(text)
        if m:
            expires_at = _expiry(m, now)
            text = text[m.end():] if m.group("task_lead") else text[: m.start()]
    m = _TRAIL_CHANGE.search(text)
    if m:
        text, cue = text[: m.start()], cue if cue == "correction" else "change"
    m = _TRAIL_DEFAULT.search(text)
    if m:
        text = text[: m.start()]
    m = _TRAIL_ADDITIVE.search(text)
    if m:
        text, cue = text[: m.start()], cue or "additive"
    text = squash(text)
    found = shape(predicate, text)
    if predicate == RETRACT:
        cue, replaces = "retract", canon(found.core)
    return Statement(predicate, text, text.lower(), found, cue, replaces, expires_at)


def relevant_predicates(predicate: str) -> frozenset[str]:
    related = {predicate, RETRACT, "decision"} | USE_FAMILY
    if predicate in OPPOSITES:
        related.add(OPPOSITES[predicate])
    if predicate == RETRACT:
        related |= _RETRACT_DEFAULT
    if predicate in SINGLE_VALUED or predicate in CHOICE or predicate in USE_FAMILY:
        related.add("note")
    if predicate == "note":
        related |= SINGLE_VALUED | CHOICE | USE_FAMILY | {"note"}
    return frozenset(related)


def linked_slot(slot: str) -> str:
    return f"note:{slot}" if slot in SINGLE_VALUED else ""


def classify_memory(row: dict, now: float | None = None) -> str:
    now = time.time() if now is None else now
    reason = str(row.get("change_reason") or "")
    predicate = str(row.get("predicate") or "")
    if predicate == RETRACT or reason in ("retracted", "less_reliable", "user_kept_older"):
        return "deprecated"
    if row.get("superseded_by"):
        return "historical"
    expires = row.get("expires_at")
    if expires is not None:
        return "temporary" if float(expires) > now else "historical"
    if str(row.get("source") or "") == "correction" or reason == "correction":
        return "explicit_correction"
    if _status(row) == "proposed":
        return "proposed"
    if row.get("scope"):
        return "project_specific"
    if predicate in ("works_with", "decision"):
        return "working_preference"
    if predicate in ("prefers", "likes", "dislikes") or predicate in SINGLE_VALUED or str(row.get("slot") or "").startswith("favorite:"):
        return "long_term_preference"
    return "active_instruction"


def is_active(row: dict, now: float) -> bool:
    if row.get("superseded_by"):
        return False
    expires = row.get("expires_at")
    return expires is None or float(expires) > now


def row_shape(row: dict) -> Shape:
    return shape(str(row.get("predicate", "")), str(row.get("value", "")))


@dataclass
class Changes:
    insert: dict | None = None
    updates: dict[str, dict] = field(default_factory=dict)
    deletes: set[str] = field(default_factory=set)

    def update(self, row_id: str, **fields) -> None:
        self.updates.setdefault(row_id, {}).update(fields)

    def supersede(self, row_id: str, by: str, reason: str, now: float) -> None:
        self.update(row_id, superseded_by=by, superseded_at=now, change_reason=reason, updated_at=now)

    @property
    def rewrites(self) -> bool:
        return bool(self.updates or self.deletes)


@dataclass(frozen=True)
class Resolution:
    outcome: str
    fact_id: str | None = None
    predicate: str = ""
    value: str = ""
    previous: tuple[str, ...] = ()
    conflict_id: str | None = None
    reason: str = ""
    expires_at: float | None = None

    @property
    def stored(self) -> bool:
        return self.outcome not in ("blank", "duplicate", "reaffirmed")


def _status(row: dict) -> str:
    return str(row.get("status") or "confirmed")


def _same_family(row: dict, statement: Statement) -> bool:
    family_preds = USE_FAMILY | {"note"}
    return (
        statement.predicate in family_preds
        and row.get("predicate") in family_preds
        and bool(statement.shape.category)
        and (statement.predicate in USE_FAMILY or str(statement.shape.slot).startswith("note:"))
        and (row.get("predicate") in USE_FAMILY or str(row.get("slot") or "").startswith("note:"))
        and _cat_scope(row.get("slot")) == _cat_scope(statement.shape.slot)
    )


def _is_duplicate(row: dict, statement: Statement) -> bool:
    if row.get("predicate") != statement.predicate:
        return False
    if row.get("value_norm") == statement.value_norm:
        return True
    return bool(statement.shape.slot) and row.get("slot") == statement.shape.slot and (
        canon(row_shape(row).core) == canon(statement.shape.core)
    )


def _new_row(statement: Statement, subject: str, source: str, confidence: float, importance: float,
             said: str | None, now: float, status: str) -> dict:
    return {
        "id": uuid.uuid4().hex,
        "kind": "fact",
        "subject": subject,
        "predicate": statement.predicate,
        "value": statement.value,
        "value_norm": statement.value_norm,
        "content": f"{subject} {statement.predicate} {statement.value}",
        "status": status,
        "confidence": confidence,
        "importance": importance,
        "source": source,
        "evidence": squash(said)[:300] if said else None,
        "created_at": now,
        "updated_at": now,
        "last_used_at": now,
        "expires_at": statement.expires_at,
        "slot": statement.shape.slot,
        "scope": statement.shape.scope,
        "superseded_by": None,
        "superseded_at": None,
        "change_reason": None,
        "conflicts_with": None,
    }


def plan_learn(
    rows: list[dict],
    predicate: str,
    value: str,
    *,
    subject: str = "user",
    source: str = "voice",
    confidence: float = 1.0,
    importance: float = 0.6,
    said: str | None = None,
    correction: bool = False,
    target_id: str | None = None,
    now: float | None = None,
) -> tuple[Resolution, Changes]:
    now = time.time() if now is None else now
    statement = analyze(predicate, value, said=said, now=now)
    changes = Changes()
    if not statement.value:
        return Resolution("blank"), changes
    explicit = source in EXPLICIT_SOURCES
    correcting = correction or statement.cue == "correction"
    live = [r for r in rows if r.get("subject") == subject and is_active(r, now)]
    by_id = {r["id"]: r for r in live}
    slot = statement.shape.slot
    dup = next((r for r in live if _is_duplicate(r, statement)), None)
    target = by_id.get(target_id) if target_id else None
    same_slot = [r for r in live if slot and r.get("slot") == slot and r is not dup]
    family = [r for r in live if r is not dup and r not in same_slot and _same_family(r, statement)]
    allowed = {predicate, "decision", "note"} | USE_FAMILY
    named = [
        r for r in live
        if statement.replaces and r is not dup and r.get("predicate") in allowed and r.get("predicate") != RETRACT
        and (r.get("predicate") != "note" or r.get("slot"))
        and mentions(row_shape(r).core, statement.replaces)
    ]
    retracts = [
        r for r in live
        if predicate != RETRACT and r.get("predicate") == RETRACT and mentions(statement.shape.core, row_shape(r).core)
    ]
    opposite = [
        r for r in live
        if r.get("predicate") == OPPOSITES.get(predicate) and canon(row_shape(r).core) == canon(statement.shape.core)
    ]
    partner = linked_slot(slot)
    linked = [
        r for r in live
        if explicit and partner and r.get("slot") == partner and canon(row_shape(r).core) != canon(statement.shape.core)
    ]

    if dup is not None:
        fields = {"last_used_at": now, "updated_at": now}
        if explicit and _status(dup) != "confirmed":
            fields.update(status="confirmed", conflicts_with=None)
        if statement.expires_at is None and dup.get("expires_at") is not None:
            fields["expires_at"] = None
        changes.update(dup["id"], **fields)
        displaced: list[tuple[dict, str]] = []
        if target is not None and target is not dup:
            displaced.append((target, "correction"))
        if explicit and _status(dup) == "disputed" and dup.get("conflicts_with") in by_id:
            displaced.append((by_id[dup["conflicts_with"]], "user_confirmed_change"))
        if explicit:
            displaced += [(r, "user_kept_older") for r in live if r.get("conflicts_with") == dup["id"]]
        if explicit and (correcting or statement.cue == "change"):
            reason = "correction" if correcting else "replaced"
            displaced += [(r, reason) for r in (named or same_slot + family)]
        displaced += [(r, "correction" if correcting else "newer") for r in linked]
        seen: set[str] = set()
        previous = []
        for row, reason in displaced:
            if row["id"] in seen or row is dup:
                continue
            seen.add(row["id"])
            changes.supersede(row["id"], dup["id"], reason, now)
            previous.append(row["value"])
        outcome = "reaffirmed" if previous else "duplicate"
        return Resolution(outcome, dup["id"], predicate, dup["value"], tuple(previous)), changes

    status = "confirmed" if explicit else "proposed"
    targets: list[dict] = []
    reason = ""
    outcome = "added"
    conflict: dict | None = None
    keeper: dict | None = None

    if target_id is not None:
        targets, reason, outcome = ([target] if target is not None else []), "correction", "updated"
    elif predicate == RETRACT:
        scope = _RETRACT_TARGETS.get(_retract_verb(statement.value), _RETRACT_DEFAULT)
        targets = [
            r for r in live
            if r.get("predicate") in scope and mentions(row_shape(r).core, statement.replaces)
        ]
        reason, outcome = "retracted", "retracted"
    elif statement.expires_at is not None:
        outcome = "temporary"
    elif correcting:
        targets = named or same_slot or family or opposite
        if not targets and correction and predicate != "note":
            same_pred = [r for r in live if r.get("predicate") == predicate]
            targets = same_pred[-1:]
        targets = targets + [r for r in retracts if r not in targets]
        reason, outcome = "correction", "updated"
    elif statement.cue == "change":
        targets = (named or same_slot + family) + retracts + opposite
        reason, outcome = "replaced", "updated"
    else:
        same_slot = [r for r in same_slot if r.get("expires_at") is None]
        family = [r for r in family if r.get("expires_at") is None]
        confirmed_old = [r for r in same_slot + opposite if _status(r) == "confirmed"]
        if not explicit and confirmed_old:
            keeper, outcome = confirmed_old[-1], "kept_existing"
        elif statement.cue == "additive":
            if same_slot and slot_kind(slot) == "single":
                targets, reason, outcome = list(same_slot), "newer", "updated"
        elif same_slot:
            kind = slot_kind(slot)
            settled = [r for r in same_slot if _status(r) == "confirmed"]
            if not explicit and not settled:
                higher = [r for r in same_slot if float(r.get("confidence", 1.0)) > confidence + 0.1]
                if higher:
                    keeper, outcome = higher[-1], "kept_existing"
                elif kind in ("single", "choice"):
                    targets, reason, outcome = list(same_slot), "newer", "updated"
            elif kind == "single" or not settled:
                targets, reason, outcome = list(same_slot), "newer", "updated"
            elif kind == "choice":
                conflict, status, outcome = settled[-1], "disputed", "ambiguous"
        elif explicit and family:
            settled_family = [
                r for r in family
                if _status(r) == "confirmed"
                and canon(row_shape(r).core) != canon(statement.shape.core)
                and (predicate in CHOICE or r.get("predicate") in CHOICE)
            ]
            if settled_family:
                conflict, status, outcome = settled_family[-1], "disputed", "ambiguous"
        elif not explicit and family:
            settled_family = [
                r for r in family
                if _status(r) == "confirmed"
                and canon(row_shape(r).core) != canon(statement.shape.core)
                and (predicate in CHOICE or r.get("predicate") in CHOICE)
            ]
            if settled_family:
                keeper, outcome = settled_family[-1], "kept_existing"
        if keeper is None:
            if opposite:
                targets += opposite
                reason, outcome = reason or "contradicted", "updated" if outcome == "added" else outcome
            if retracts:
                targets += retracts
                reason, outcome = reason or "replaced", "updated" if outcome == "added" else outcome

    if linked and keeper is None and conflict is None and outcome != "temporary":
        targets += linked
        reason = reason or "newer"
        if outcome == "added":
            outcome = "updated"

    if not explicit and keeper is None and conflict is None:
        trusted = [t for t in targets if _status(t) == "confirmed"]
        if trusted:
            conflict, status, outcome = trusted[-1], "disputed", "ambiguous"
            targets = [t for t in targets if _status(t) != "confirmed"]

    row = _new_row(statement, subject, source, confidence, importance, said, now, status)
    if keeper is not None:
        row.update(superseded_by=keeper["id"], superseded_at=now, change_reason="less_reliable")
    if conflict is not None:
        row["conflicts_with"] = conflict["id"]
    changes.insert = row
    previous: list[str] = []
    seen_ids: set[str] = set()
    for old in targets:
        if old["id"] in seen_ids:
            continue
        seen_ids.add(old["id"])
        row_reason = reason
        if old.get("predicate") == RETRACT and reason not in ("correction", "retracted"):
            row_reason = "replaced"
        elif old in opposite and reason == "newer":
            row_reason = "contradicted"
        changes.supersede(old["id"], row["id"], row_reason, now)
        previous.append(old["value"])
    if outcome == "updated" and not previous:
        outcome = "added"
    if outcome == "retracted" and not previous:
        outcome = "added"
    return (
        Resolution(
            outcome,
            row["id"],
            predicate,
            statement.value,
            (conflict["value"],) if conflict is not None else ((keeper["value"],) if keeper is not None else tuple(previous)),
            conflict["id"] if conflict is not None else None,
            reason,
            statement.expires_at,
        ),
        changes,
    )


def _retract_verb(value: str) -> str:
    m = _RETRACT_VALUE.match(squash(value))
    return m.group("verb").lower() if m else ""


def plan_resolve(rows: list[dict], fact_id: str, choice: str, now: float | None = None) -> tuple[tuple[str, str] | None, Changes]:
    now = time.time() if now is None else now
    changes = Changes()
    by_id = {r["id"]: r for r in rows}
    new = by_id.get(fact_id)
    if new is None or new.get("superseded_by") or not new.get("conflicts_with"):
        return None, changes
    old = by_id.get(new["conflicts_with"])
    if old is None:
        return None, changes
    if choice == "old":
        changes.update(new["id"], conflicts_with=old["id"])
        changes.supersede(new["id"], old["id"], "user_kept_older", now)
    else:
        changes.update(new["id"], status="confirmed", conflicts_with=None, updated_at=now)
        if choice == "new" and not old.get("superseded_by"):
            changes.update(old["id"], conflicts_with=new["id"])
            changes.supersede(old["id"], new["id"], "user_confirmed_change", now)
    return (old["value"], new["value"]), changes


def plan_expire(rows: list[dict], fact_id: str, now: float | None = None) -> Changes:
    now = time.time() if now is None else now
    changes = Changes()
    target = next((r for r in rows if r.get("id") == fact_id), None)
    if target is None or not is_active(target, now):
        return changes
    changes.update(fact_id, expires_at=now, updated_at=now)
    for r in rows:
        if r.get("superseded_by") == fact_id and r.get("change_reason") in REVERSIBLE:
            changes.update(r["id"], superseded_by=None, superseded_at=None, change_reason=None, updated_at=now)
    return changes


def plan_delete(rows: list[dict], ids) -> Changes:
    by_id = {r["id"]: r for r in rows}
    link = {r["id"]: r.get("superseded_by") for r in rows}
    doomed = {i for i in ids if i in by_id}
    changes = Changes()
    queue = list(doomed)
    while queue:
        gone = queue.pop()
        successor, seen = link.get(gone), {gone}
        while successor and successor in doomed and successor not in seen:
            seen.add(successor)
            successor = link.get(successor)
        if successor not in by_id or successor in doomed:
            successor = None
        for r in rows:
            rid = r["id"]
            if rid in doomed:
                continue
            if link.get(rid) == gone:
                if successor is not None:
                    link[rid] = successor
                    changes.update(rid, superseded_by=successor)
                elif r.get("change_reason") in REVERSIBLE:
                    link[rid] = None
                    changes.update(rid, superseded_by=None, superseded_at=None, change_reason=None)
                else:
                    doomed.add(rid)
                    queue.append(rid)
            if r.get("conflicts_with") == gone:
                fields = {"conflicts_with": None}
                if _status(r) == "disputed":
                    fields["status"] = "confirmed"
                changes.update(rid, **fields)
    for rid in doomed:
        changes.updates.pop(rid, None)
    changes.deletes = doomed
    return changes


def parse_conflict_answer(text: str, old: str, new: str) -> str | None:
    said = norm(text)
    if not said:
        return None
    if re.search(r"\b(?:both|either|each of them|all of them|keep (?:them )?both|depends)\b", said):
        return "both"
    has_old, has_new = mentions(said, old), mentions(said, new)
    negated_old = re.search(r"\b(?:not|no longer|instead of)\s+" + re.escape(canon(old)), canon(said)) is not None
    negated_new = re.search(r"\b(?:not|no longer|instead of)\s+" + re.escape(canon(new)), canon(said)) is not None
    if has_new and (not has_old or negated_old) and not negated_new:
        return "new"
    if has_old and (not has_new or negated_new) and not negated_old:
        return "old"
    if re.search(r"\b(?:the new one|new one|newer|switch(?:ed)?|changed|yes|yeah|yep|correct|right|just that)\b", said):
        return "new"
    if re.search(r"\b(?:the old one|old one|older|still|same as before|no|nope|keep the old)\b", said):
        return "old"
    if re.search(r"^now\b|\bnow$", said):
        return "new"
    return None


def key_term(predicate: str, value: str) -> str:
    core = canon(shape(predicate, value).core)
    m = _TERM_RE.search(core)
    return m.group(1) if m else core


def describe_when(ts: float | None, now: float | None = None) -> str:
    if not ts:
        return ""
    now = time.time() if now is None else now
    moment = datetime.fromtimestamp(float(ts))
    today = datetime.fromtimestamp(now).date()
    clock = moment.strftime("%I:%M %p").lstrip("0")
    if moment.date() == today:
        return f"today {clock}"
    if moment.date() == today + timedelta(days=1):
        return f"tomorrow {clock}"
    if moment.date() == today - timedelta(days=1):
        return f"yesterday {clock}"
    return f"{moment.strftime('%b')} {moment.day}"


def describe_day(ts: float | None) -> str:
    if not ts:
        return ""
    moment = datetime.fromtimestamp(float(ts))
    return f"{moment.strftime('%b')} {moment.day}" if moment.date() != date.today() else "today"
