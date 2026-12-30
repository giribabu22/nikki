from __future__ import annotations

import dataclasses
import re
import time
from dataclasses import dataclass
from typing import Any, Iterable

from nikki.ai import memory_reconcile as mr

PREFERENCE_PREDICATES = frozenset({"prefers", "works_with", "likes", "dislikes", "decision", "note"})
TIERS = ("default", "global", "project", "task", "current_turn")
_RANK = {name: i for i, name in enumerate(TIERS)}

DOMAINS = {
    "answer_length": "communication",
    "explanation_level": "communication",
    "reply_language": "communication",
    "commands": "work_habits",
    "instructions": "work_habits",
    "approval": "work_habits",
    "browser": "tools",
    "editor": "tools",
    "shell": "tools",
    "os": "tools",
    "database": "development",
    "language": "development",
    "frontend": "development",
    "package_manager": "development",
    "ai_model": "development",
    "version": "development",
}
_DOMAIN_ORDER = {"communication": 0, "work_habits": 1, "tools": 2, "development": 3, "general": 4}
_LABELS = {
    "answer_length": "answer length",
    "explanation_level": "explanation style",
    "reply_language": "reply language",
    "package_manager": "package manager",
    "ai_model": "AI models",
    "os": "operating system",
    "approval": "approval",
}
_ALWAYS = frozenset({"answer_length", "explanation_level", "reply_language"})
_TRIGGERS = {
    "browser": re.compile(
        r"\b(?:browse|browsing|website|websites|web ?page|webpage|site|url|link|links|tab|tabs|online|internet|"
        r"google|youtube|search the web|look (?:it|this|that) up)\b|\.(?:com|org|net|io|in)\b"
    ),
    "database": re.compile(
        r"\b(?:sql|schema|schemas|table|tables|query|queries|migration|migrations|orm|backend|persistence|"
        r"data model|store (?:the )?data)\b"
    ),
    "editor": re.compile(r"\b(?:ide|open (?:the |this |my )?(?:code|project|file|folder|repo))\b"),
    "shell": re.compile(r"\b(?:terminal|command|commands|cli|script|scripts|run (?:this|it|the))\b"),
    "os": re.compile(r"\b(?:install|installing|setup|set up|command|commands|terminal)\b"),
    "language": re.compile(
        r"\b(?:code|coding|script|program|function|implement|implementation|class|backend|service|api)\b"
    ),
    "frontend": re.compile(r"\b(?:frontend|front-end|front end|ui|component|components|web app|webapp|dashboard)\b"),
    "package_manager": re.compile(r"\b(?:install|installing|package|packages|dependency|dependencies|library|libraries)\b"),
    "ai_model": re.compile(r"\b(?:model|models|llm|llms|ai|inference|brain)\b"),
    "commands": re.compile(
        r"\b(?:command|commands|terminal|install|installing|run|setup|set up|configure|script|cli|"
        r"how do i|how to|how can i)\b"
    ),
    "instructions": re.compile(
        r"\b(?:how do i|how to|how can i|steps|guide|walk me through|set up|setup|install|configure|explain)\b"
    ),
    "approval": re.compile(
        r"\b(?:click|type|fill|open|close|move|delete|send|submit|book|buy|order|desktop|app|apps|window|"
        r"browser|task|do it|go ahead)\b"
    ),
}
_LEAD_VERB = re.compile(
    r"^(?:to\s+)?(?:use|using|keep using|keep|go with|going with|stick with|stay with|switch to|work with|"
    r"working with|working on)\s+",
    re.I,
)
_SHORT_WORDS = re.compile(r"\b(?:short|shorter|brief|briefer|concise|quick|succinct|crisp|to-the-point)\b")
_DETAIL_WORDS = re.compile(r"\b(?:detailed|long|longer|thorough|in-depth|in depth|elaborate|comprehensive|full)\b")
_BRIEF_NOW = re.compile(
    r"\b(?:briefly|in short|short answer|quick answer|keep it short|tl;?dr|in one line|one sentence|in a sentence|"
    r"concisely|be brief|short version)\b"
)
_DETAIL_NOW = re.compile(
    r"\b(?:in detail|detailed|step by step|explain everything|long answer|elaborate|full breakdown|in depth|"
    r"in-depth|thoroughly)\b"
)
_NEGATED = re.compile(
    r"\b(?:don't|do not|never|not|without|no|avoid|instead of|rather than|except|other than)\s+"
    r"(?:use\s+|using\s+|in\s+|with\s+|open\s+|the\s+)?$"
)
_ASK_NOW = re.compile(r"\b(?:ask|check with|confirm with)\s+(?:me\s+)?(?:first\s+)?before\s+(?P<what>[\w' -]{2,60})")
_APPROVAL_TARGETS = (
    ("all", re.compile(
        r"\b(?:everything|anything|any action|all actions|every action|acting|doing anything|any step|every step)\b"
    )),
    ("desktop", re.compile(r"\b(?:desktop|computer|pc|apps?|applications?|windows?|screen|mouse|keyboard)\b")),
    ("click", re.compile(r"\b(?:click|clicks|clicking|press|pressing)\b")),
    ("fill", re.compile(r"\b(?:typ(?:e|es|ing)|fill(?:ing)?|forms?|enter(?:ing)? text|inputs?)\b")),
    ("download", re.compile(r"\b(?:download|downloads|downloading)\b")),
)
_WORD = re.compile(r"[a-z0-9#+.'-]+")
_STOP = frozenset(
    "the and for you your are was were with that this have has had not but what when where who how why can could "
    "would should will just like about from they them their there then than its it's i'm i've don't did does into "
    "out get got really very some any all much more most been our yeah okay nikki said say know think want need "
    "going use using prefer please always".split()
)


@dataclass(frozen=True)
class Preference:
    id: str
    predicate: str
    value: str
    core: str
    category: str
    scope: str
    status: str
    expires_at: float | None
    source: str
    evidence: str | None
    created_at: float
    conflicts_with: str | None

    @property
    def negative(self) -> bool:
        return self.predicate == "dislikes"

    @property
    def tier(self) -> str:
        if self.expires_at is not None:
            return "task"
        return "project" if self.scope else "global"

    @property
    def domain(self) -> str:
        return DOMAINS.get(self.category, "general")

    @property
    def key(self) -> str:
        return self.category or f"general:{mr.canon(self.core)}"


def from_fact(fact: Any) -> Preference | None:
    if not isinstance(fact, dict):
        return None
    predicate = str(fact.get("predicate") or "")
    value = str(fact.get("value") or "").strip()
    if predicate not in PREFERENCE_PREDICATES or not value:
        return None
    try:
        found = mr.shape(predicate, value)
        slot = str(fact.get("slot") or "") or found.slot
        category = mr.slot_category(slot) or found.category
        if predicate == "note" and not (
            slot.startswith(("prefers:", "favorite:")) or (slot.startswith("note:") and "@" in slot)
        ):
            return None
        if predicate in ("likes", "works_with", "decision") and not category:
            return None
        expires = fact.get("expires_at")
        return Preference(
            id=str(fact.get("id") or ""),
            predicate=predicate,
            value=value,
            core=_LEAD_VERB.sub("", found.core).strip() or found.core,
            category=category,
            scope=str(fact.get("scope") or "") or found.scope,
            status=str(fact.get("status") or "confirmed"),
            expires_at=float(expires) if expires is not None else None,
            source=str(fact.get("source") or "voice"),
            evidence=fact.get("evidence") or None,
            created_at=float(fact.get("created_at") or 0.0),
            conflicts_with=fact.get("conflicts_with") or None,
        )
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Choice:
    category: str
    values: tuple[str, ...]
    tier: str
    scope: str = ""
    scope_label: str = ""
    expires_at: float | None = None
    facts: tuple[Preference, ...] = ()
    overridden: tuple[Preference, ...] = ()
    unsettled: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    disputed_id: str = ""

    @property
    def label(self) -> str:
        if not self.category:
            return "general"
        return _LABELS.get(self.category, self.category.replace("_", " "))

    @property
    def value(self) -> str | None:
        return self.values[0] if self.values and not self.unsettled else None


@dataclass(frozen=True)
class PreferenceSet:
    request: str = ""
    project: str = ""
    choices: tuple[Choice, ...] = ()
    relevant_ids: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.choices)

    def choice(self, category: str) -> Choice | None:
        return next((c for c in self.choices if c.category == category), None)

    def value(self, category: str) -> str | None:
        found = self.choice(category)
        return found.value if found is not None else None

    def applied(self) -> tuple[Preference, ...]:
        return tuple(p for c in self.choices if c.values or c.avoid for p in c.facts)

    def unrelated(self, fact: Any) -> bool:
        pref = from_fact(fact)
        if pref is None or not (pref.category or pref.scope or pref.expires_at is not None):
            return False
        return pref.id not in self.relevant_ids

    def answer_length(self) -> str | None:
        value = self.value("answer_length")
        if not value:
            return None
        lowered = value.lower()
        if _DETAIL_WORDS.search(lowered):
            return "detailed"
        if _SHORT_WORDS.search(lowered):
            return "short"
        return None

    def approval_targets(self) -> frozenset[str]:
        found_choice = self.choice("approval")
        if found_choice is None or not found_choice.values:
            return frozenset()
        targets: set[str] = set()
        for value in found_choice.values:
            lowered = value.lower()
            matched = {name for name, pattern in _APPROVAL_TARGETS if pattern.search(lowered)}
            targets |= matched or {"all"}
        return frozenset(targets)

    def lines(self, now: float | None = None, limit: int = 8) -> list[str]:
        out = []
        for c in self.choices:
            if c.tier == "current_turn" and not c.overridden:
                continue
            line = _line(c, now)
            if line:
                out.append(line)
        return out[:limit]


def _words(text: str) -> set[str]:
    return {w.strip(".'-").rstrip("s") for w in _WORD.findall(text.lower()) if len(w) >= 3 and w not in _STOP}


def _named_categories(lowered: str) -> set[str]:
    named = set()
    for word, category in mr.category_words().items():
        if re.search(r"(?<![\w-])" + re.escape(word) + r"(?![\w-])", lowered):
            named.add(category)
    return named


def detect_project(text: str, known: Iterable[str]) -> str:
    words = {w.strip(".'-,") for w in re.findall(r"[\w#+.'-]+", mr.canon(text))}
    for name in sorted({mr.canon(k) for k in known if k}, key=len, reverse=True):
        if name and set(name.split()) <= words:
            return name
    return ""


def explicit(request: str) -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    lowered = mr.canon(request)
    use: dict[str, list[str]] = {}
    avoid: dict[str, list[str]] = {}
    for term, category, start in mr.term_mentions(request):
        said = re.search(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])", request, re.I)
        shown = said.group(0) if said else term
        if _NEGATED.search(lowered[max(0, start - 30):start]):
            avoid.setdefault(category, []).append(shown)
        else:
            use.setdefault(category, []).append(shown)
    for category, span in mr.style_mentions(request):
        if category != "approval":
            use.setdefault(category, []).append(span)
    if _DETAIL_NOW.search(lowered):
        use["answer_length"] = ["detailed answers"]
    elif _BRIEF_NOW.search(lowered):
        use["answer_length"] = ["short answers"]
    asked = _ASK_NOW.search(lowered)
    if asked:
        use.setdefault("approval", []).append(f"asking before {asked.group('what').strip()}")
    categories = set(use) | set(avoid)
    return {
        c: (tuple(dict.fromkeys(use.get(c, ()))), tuple(dict.fromkeys(avoid.get(c, ()))))
        for c in categories
    }


def _relevant(pref: Preference, lowered: str, project: str, action: bool,
              mentioned: set[str], named: set[str]) -> bool:
    if pref.category in _ALWAYS:
        return True
    if pref.category == "approval":
        return action or bool(_TRIGGERS["approval"].search(lowered))
    if pref.scope and project and pref.scope == project:
        return True
    if not lowered:
        return False
    if mr.mentions(lowered, pref.core):
        return True
    if pref.category:
        if pref.category in mentioned or pref.category in named:
            return True
        trigger = _TRIGGERS.get(pref.category)
        return bool(trigger and trigger.search(lowered))
    return bool(_words(pref.core) & _words(lowered))


def _display_scope(scope: str, prefs: Iterable[Preference]) -> str:
    if not scope:
        return ""
    pattern = re.compile(r"(?<![\w-])" + re.escape(scope) + r"(?![\w-])", re.I)
    for p in prefs:
        for text in (p.evidence or "", p.value):
            m = pattern.search(text)
            if m:
                return m.group(0)
    return scope[:1].upper() + scope[1:]


def _choose(key: str, group: list[Preference], said: dict, by_id: dict[str, Preference]) -> Choice:
    category = group[0].category
    newest_first = sorted(group, key=lambda p: p.created_at, reverse=True)
    positives = [p for p in newest_first if not p.negative]
    negatives = [p for p in newest_first if p.negative]
    use_now, avoid_now = said.get(category, ((), ())) if category else ((), ())
    scope = next((p.scope for p in newest_first if p.scope), "")
    scope_label = _display_scope(scope, group)
    if use_now:
        return Choice(category, tuple(use_now), "current_turn", scope, scope_label,
                      overridden=tuple(positives), avoid=tuple(avoid_now))
    if avoid_now:
        dropped = [p for p in positives if any(mr.mentions(p.core, a) for a in avoid_now)]
        if dropped:
            return Choice(category, (), "current_turn", scope, scope_label, overridden=tuple(dropped),
                          avoid=tuple(avoid_now))
    if category == "approval":
        top_tier = max((p.tier for p in positives), key=_RANK.__getitem__, default="global")
        return Choice(category, tuple(dict.fromkeys(p.core for p in positives)), top_tier, scope, scope_label,
                      facts=tuple(positives))
    top_rank = max(_RANK[p.tier] for p in group)
    tier = TIERS[top_rank]
    top = [p for p in positives if _RANK[p.tier] == top_rank]
    lower = tuple(p for p in positives if _RANK[p.tier] < top_rank)
    top_negatives = [n for n in negatives if _RANK[n.tier] == top_rank]
    avoid = tuple(dict.fromkeys(
        [n.core for n in top_negatives]
        + [n.core for n in negatives if _RANK[n.tier] < top_rank and not any(mr.mentions(p.core, n.core) for p in top)]
    ))
    expires = next((p.expires_at for p in top + top_negatives if p.expires_at is not None), None)
    disputed = next((p for p in top if p.status == "disputed"), None)
    if disputed is None:
        top_ids = {p.id for p in top}
        disputed = next((d for d in positives if d.status == "disputed" and d.conflicts_with in top_ids), None)
    if disputed is not None:
        older = by_id.get(disputed.conflicts_with or "")
        pair = tuple(dict.fromkeys(v for v in ((older.core if older else ""), disputed.core) if v))
        return Choice(category, (), tier, scope, scope_label, expires, tuple(top), lower, pair, avoid, disputed.id)
    values = tuple(dict.fromkeys(
        p.core for p in top
        if not any(mr.mentions(p.core, n.core) and n.created_at >= p.created_at for n in top_negatives)
    ))
    facts = tuple(p for p in top if p.core in values) + tuple(top_negatives)
    return Choice(category, values, tier, scope, scope_label, expires, facts, lower, (), avoid)


def resolve(
    facts: Iterable[Any] | None,
    request: str = "",
    *,
    project: str = "",
    projects: Iterable[str] = (),
    action: bool = False,
    now: float | None = None,
) -> PreferenceSet:
    now = time.time() if now is None else now
    prefs: list[Preference] = []
    for fact in facts or ():
        if not isinstance(fact, dict) or fact.get("superseded_by"):
            continue
        try:
            if fact.get("expires_at") is not None and float(fact["expires_at"]) <= now:
                continue
        except (TypeError, ValueError):
            continue
        pref = from_fact(fact)
        if pref is not None:
            prefs.append(pref)
    request = str(request or "")
    known = {p.scope for p in prefs if p.scope} | {mr.canon(p) for p in projects if p}
    current_project = mr.canon(project) if project else detect_project(request, known)
    lowered = mr.canon(request)
    said = explicit(request) if request else {}
    mentioned = {category for _t, category, _s in mr.term_mentions(request)} if request else set()
    named = _named_categories(lowered) if request else set()
    by_id = {p.id: p for p in prefs if p.id}
    groups: dict[str, list[Preference]] = {}
    relevant_ids: set[str] = set()
    for pref in prefs:
        if pref.scope and pref.scope != current_project:
            continue
        if not _relevant(pref, lowered, current_project, action, mentioned, named):
            continue
        relevant_ids.add(pref.id)
        if pref.status == "proposed":
            continue
        groups.setdefault(pref.key, []).append(pref)
    choices = [_choose(key, group, said, by_id) for key, group in groups.items()]
    for category, (use_now, avoid_now) in said.items():
        if category not in groups and use_now and category in _ALWAYS:
            choices.append(Choice(category, use_now, "current_turn", avoid=avoid_now))
    choices.sort(key=lambda c: (_DOMAIN_ORDER.get(DOMAINS.get(c.category, "general"), 9), c.label))
    return PreferenceSet(request, current_project, tuple(choices), frozenset(relevant_ids))


def _line(c: Choice, now: float | None) -> str:
    if c.unsettled:
        if len(c.unsettled) > 1:
            return (f"{c.label}: not settled, they said {c.unsettled[0]} and later {c.unsettled[-1]}; "
                    "ask which before relying on either")
        return f"{c.label}: {c.unsettled[0]} is not confirmed yet; ask before relying on it"
    if c.values:
        text = f"{c.label}: {', '.join(c.values)}"
        if c.avoid:
            text += f"; avoid {', '.join(c.avoid)}"
    elif c.avoid:
        text = f"avoid {', '.join(c.avoid)}"
    else:
        return ""
    notes = []
    if c.tier == "current_turn":
        notes.append("asked for in this message")
    elif c.tier == "task":
        until = mr.describe_when(c.expires_at, now)
        notes.append(f"only for the current task, until {until}" if until else "only for the current task")
    if c.scope and c.tier != "current_turn":
        notes.append(f"for {c.scope_label or c.scope} only")
    shadowed = [p for p in c.overridden if not p.negative and p.core not in c.values]
    top = max((_RANK[p.tier] for p in shadowed), default=0)
    usual = [p.core for p in shadowed if _RANK[p.tier] == top]
    if usual:
        notes.append(f"instead of their usual {', '.join(dict.fromkeys(usual))}")
    return f"{text} ({'; '.join(notes)})" if notes else text


def for_memory(memory: Any, request: str = "", *, project: str = "", projects: Iterable[str] = (),
               action: bool = False, now: float | None = None) -> PreferenceSet:
    facts_fn = getattr(memory, "facts", None)
    if not callable(facts_fn):
        return PreferenceSet(str(request or ""))
    try:
        try:
            facts = facts_fn(predicates=PREFERENCE_PREDICATES)
        except TypeError:
            facts = facts_fn()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.preferences:481", _nikki_exc)
        return PreferenceSet(str(request or ""))
    return resolve(facts, request, project=project, projects=projects, action=action, now=now)


def project_names(state: Any) -> set[str]:
    registry = getattr(state, "projects", None)
    try:
        return {str(p.name).lower() for p in registry.tracked()} if registry is not None else set()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.preferences:490", _nikki_exc)
        return set()


def for_state(state: Any, request: str = "", *, action: bool = False, remember: bool = True) -> PreferenceSet:
    memory = getattr(state, "semantic_memory", None)
    if memory is None:
        return PreferenceSet(str(request or ""))
    found = for_memory(memory, request, projects=project_names(state), action=action)
    if remember and request:
        note_applied(state, found)
    return found


def note_applied(state: Any, found: PreferenceSet) -> None:
    if state is None or not found:
        return
    try:
        state.last_preferences = found
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.preferences:509", _nikki_exc)


def preferred(state: Any, category: str, request: str = "") -> str | None:
    found = for_state(state, request)
    return found.value(category)


def browser_app(value: str | None) -> str | None:
    if not value:
        return None
    for term, category, _start in mr.term_mentions(value):
        if category == "browser":
            return term
    return None


def tighten_policy(policy: Any, targets: Iterable[str]) -> Any:
    wanted = set(targets or ())
    if policy is None or not wanted:
        return policy
    fields: dict[str, Any] = {}
    if wanted & {"all", "desktop"}:
        fields["desktop_needs_approval"] = True
    if wanted & {"all", "click"}:
        fields["click_needs_approval"] = True
    if wanted & {"all", "fill"}:
        fields["fill_needs_approval"] = True
    if "download" in wanted and getattr(policy, "download", "approval") == "auto":
        fields["download"] = "approval"
    fields = {k: v for k, v in fields.items() if hasattr(policy, k) and getattr(policy, k) != v}
    if not fields:
        return policy
    try:
        return dataclasses.replace(policy, **fields)
    except (TypeError, ValueError):
        return policy


def _quote(text: str) -> str:
    return mr.squash(text).rstrip(".!?")


def _because(pref: Preference, scope_label: str, now: float | None) -> str:
    when = mr.describe_day(pref.created_at)
    if pref.status == "proposed":
        return f"I only guessed that you prefer {pref.core}; you never confirmed it, so I shouldn't rely on it."
    said = f': "{_quote(pref.evidence)}".' if pref.evidence else f" that you prefer {pref.core}."
    lead = f"Because you told me {when}{said}" if when == "today" else f"Because on {when} you told me{said}"
    if not when:
        lead = f"Because you told me{said}"
    if pref.status == "disputed":
        return lead + " You also told me something different, so it isn't settled yet."
    if pref.tier == "task":
        until = mr.describe_when(pref.expires_at, now)
        return lead + (f" That's only for the current task, until {until}." if until else " That's only for the current task.")
    if pref.scope:
        return lead + f" It's your preference for {scope_label or pref.scope}, so I only use it there."
    return lead + " It's one of your general preferences."


def explain(
    term: str,
    facts: Iterable[Any] | None,
    *,
    last: PreferenceSet | None = None,
    history: Iterable[dict] | None = None,
    now: float | None = None,
) -> str | None:
    wanted = mr.squash(term)
    if not wanted:
        return None

    def hit(text: str) -> bool:
        return bool(text) and (mr.mentions(text, wanted) or mr.mentions(wanted, text))

    if last is not None:
        for c in last.choices:
            if not any(hit(v) for v in c.values):
                continue
            if c.tier == "current_turn":
                usual = [p.core for p in c.overridden if not p.negative]
                tail = f", over your usual {', '.join(dict.fromkeys(usual))}" if usual else ""
                return f"You asked for {wanted} in that message, so it took priority{tail}."
            pref = next((p for p in c.facts if hit(p.core)), None)
            if pref is not None:
                return _because(pref, c.scope_label, now)
    prefs = [p for p in (from_fact(f) for f in facts or ()) if p is not None]
    for pref in sorted(prefs, key=lambda p: p.created_at, reverse=True):
        if hit(pref.core):
            return _because(pref, _display_scope(pref.scope, [pref]), now)
    for entry in reversed(list(history or ())):
        value = str(entry.get("value") or "")
        if entry.get("predicate") not in PREFERENCE_PREDICATES or not hit(mr.shape(entry["predicate"], value).core):
            continue
        core = mr.shape(entry["predicate"], value).core
        newer = entry.get("replaced_by")
        when = mr.describe_day(entry.get("ended_at"))
        if newer:
            newer_core = mr.shape(entry["predicate"], str(newer)).core
            return (f"{core} was an earlier preference; you changed it to {newer_core} {when}, "
                    f"so I shouldn't be using {core} now.")
        return f"{core} was only a temporary preference, and it ended {when}."
    return None


_WORD_CATEGORIES = {
    "explanation": ("answer_length", "explanation_level"),
    "explanations": ("answer_length", "explanation_level"),
    "answer": ("answer_length", "explanation_level"),
    "answers": ("answer_length", "explanation_level"),
    "replies": ("answer_length", "explanation_level", "reply_language"),
    "reply": ("answer_length", "explanation_level", "reply_language"),
    "responses": ("answer_length", "explanation_level"),
    "answer length": ("answer_length",),
    "answer style": ("answer_length", "explanation_level"),
    "explanation style": ("explanation_level",),
    "reply language": ("reply_language",),
    "language to reply in": ("reply_language",),
    "commands": ("commands",),
    "command style": ("commands",),
    "instructions": ("instructions",),
    "model": ("ai_model",),
    "models": ("ai_model",),
    "ai model": ("ai_model",),
    "ai models": ("ai_model",),
    "llm": ("ai_model",),
    "approvals": ("approval",),
    "approval": ("approval",),
    "databases": ("database",),
    "browsers": ("browser",),
    "editors": ("editor",),
}


def categories_for(word: str) -> tuple[str, ...]:
    cleaned = mr.norm(word)
    cleaned = re.sub(r"^(?:kind of|type of|sort of)\s+", "", cleaned)
    if cleaned in _WORD_CATEGORIES:
        return _WORD_CATEGORIES[cleaned]
    named = mr.category_words().get(cleaned)
    if named:
        return (named,)
    if cleaned.replace(" ", "_") in DOMAINS:
        return (cleaned.replace(" ", "_"),)
    return ()


@dataclass(frozen=True)
class Answer:
    text: str
    found: bool
    dispute: tuple[str, str, str] | None = None


def _values(prefs: list[Preference]) -> str:
    cores = list(dict.fromkeys(p.core for p in prefs))
    return cores[0] if len(cores) == 1 else ", ".join(cores[:-1]) + f" and {cores[-1]}"


def _group_sentence(label: str, group: list[Preference], project: str, now: float | None) -> tuple[str, tuple | None]:
    newest = sorted(group, key=lambda p: p.created_at, reverse=True)
    disputed = next((p for p in newest if p.status == "disputed"), None)
    if disputed is not None:
        older = next((p for p in newest if p.id == disputed.conflicts_with), None)
        if older is not None:
            return (
                f"I'm not sure about your {label}: you told me {older.core}, and later {disputed.core}. "
                "Which is it now?",
                (disputed.id, older.value, disputed.value),
            )
    temp = [p for p in newest if p.tier == "task" and not p.negative]
    scoped = [p for p in newest if p.tier == "project" and not p.negative and (not project or p.scope == project)]
    general = [p for p in newest if p.tier == "global" and not p.negative]
    avoid = [p for p in newest if p.negative and p.tier != "task"]
    parts = []
    if temp:
        until = mr.describe_when(temp[0].expires_at, now)
        parts.append(f"Right now it's {_values(temp)}" + (f", until {until}" if until else "") + ".")
    if project and scoped:
        parts.append(f"For {_display_scope(project, scoped)} you use {_values(scoped)}.")
        if general and {p.core for p in general} != {p.core for p in scoped}:
            parts.append(f"In general you prefer {_values(general)}.")
    else:
        if general:
            parts.append(("Usually you prefer " if temp else "You prefer ") + f"{_values(general)}.")
        by_scope: dict[str, list[Preference]] = {}
        for p in scoped:
            by_scope.setdefault(p.scope, []).append(p)
        for scope, prefs in list(by_scope.items())[:3]:
            parts.append(f"For {_display_scope(scope, prefs)} it's {_values(prefs)}.")
    if avoid:
        parts.append(f"You'd rather avoid {_values(avoid)}.")
    return " ".join(parts), None


def answer(
    facts: Iterable[Any] | None,
    categories: Iterable[str] = (),
    project: str = "",
    now: float | None = None,
) -> Answer:
    now = time.time() if now is None else now
    wanted = tuple(categories or ())
    scope = mr.canon(project) if project else ""
    prefs = []
    for fact in facts or ():
        pref = from_fact(fact)
        if pref is None or (pref.expires_at is not None and pref.expires_at <= now):
            continue
        if wanted and pref.category not in wanted:
            continue
        if scope and pref.scope and pref.scope != scope:
            continue
        if not wanted and scope and pref.scope != scope:
            continue
        prefs.append(pref)
    told = [p for p in prefs if p.status != "proposed"]
    label = " or ".join(dict.fromkeys(_LABELS.get(c, c.replace("_", " ")) for c in wanted)) or "preferences"
    if not told:
        guessed = [p for p in prefs if p.status == "proposed"]
        if guessed:
            return Answer(f"I've guessed {_values(guessed)}, but you haven't confirmed it.", False)
        where = f" for {project}" if project else ""
        if wanted:
            return Answer(f"You haven't told me which {label} you prefer{where}.", False)
        return Answer(f"You haven't told me any preferences{where} yet.", False)
    groups: dict[str, list[Preference]] = {}
    for p in told:
        groups.setdefault(p.key, []).append(p)
    ordered = sorted(groups.values(), key=lambda g: (_DOMAIN_ORDER.get(g[0].domain, 9), g[0].key))
    sentences = []
    for group in ordered[:6]:
        group_label = _LABELS.get(group[0].category, group[0].category.replace("_", " ")) or "that"
        text, dispute = _group_sentence(group_label, group, scope, now)
        if dispute is not None:
            return Answer(text, True, dispute)
        if text:
            if not wanted or len(ordered) > 1:
                text = f"{group_label[:1].upper()}{group_label[1:]}: {text[:1].lower()}{text[1:]}" if group[0].category else text
            sentences.append(text)
    if not sentences:
        return Answer(f"You haven't told me which {label} you prefer.", False)
    return Answer(" ".join(sentences), True)


def describe_applied(found: PreferenceSet | None) -> str | None:
    if not found:
        return None
    parts = []
    for c in found.choices:
        if not c.values or (c.tier == "current_turn" and not c.overridden):
            continue
        if c.tier == "current_turn":
            why = "you asked for it"
        elif c.tier == "task":
            why = "just for the current task"
        elif c.tier == "project":
            why = f"your {c.scope_label or c.scope} preference"
        else:
            why = "your general preference"
        parts.append(f"{c.label} {', '.join(c.values)} ({why})")
    if not parts:
        return None
    return "I followed these preferences: " + "; ".join(parts[:5]) + "."


@dataclass(frozen=True)
class Statement:
    kind: str
    predicate: str = ""
    value: str = ""
    core: str = ""
    project: str = ""
    cue: str = ""

    def with_project(self, project: str) -> "Statement":
        value = f"{self.core} for {project}" + (f" {self.cue}" if self.cue else "")
        return dataclasses.replace(self, kind="project", project=project, value=value)


_FILLER = re.compile(r"^(?:(?:ok(?:ay)?|hey|nikki|niki|so|and|also|oh|well)[,!]?\s+)+", re.I)
_POLITE = re.compile(r"^(?:can|could|would|will)\s+you\s+(?:please\s+)?", re.I)
_QUESTION = re.compile(
    r"^(?:what|which|why|how|when|where|who|whose|can|could|would|will|do|does|did|is|are|am|should|shall|may|"
    r"might|have|has)\b",
    re.I,
)
_TASK_CUE = (
    r"for this task|for the task|for the current task|for this particular task|this time only|just this time|"
    r"this time|just for now|for now|for today|today|for tonight|tonight|right now|temporarily|for this session|"
    r"for the time being"
)
_TASK_LEAD = re.compile(rf"^(?P<cue>{_TASK_CUE})\b[,:]?\s+(?P<rest>.+)$", re.I)
_TASK_TRAIL = re.compile(rf"^(?P<rest>.+?)[,]?\s+(?P<cue>{_TASK_CUE})$", re.I)
_STABLE_CUE = r"always|from now on|going forward|by default|in future|in the future|from here on|every time|as a rule"
_STABLE_LEAD = re.compile(rf"^(?P<cue>{_STABLE_CUE})\b[,:]?\s+(?P<rest>.+)$", re.I)
_STABLE_TRAIL = re.compile(rf"^(?P<rest>.+?)[,]?\s+(?P<cue>{_STABLE_CUE})$", re.I)
_PROJECT_LEAD = re.compile(
    r"^(?:for|in|on|within)\s+(?:the\s+)?(?P<project>[a-z0-9][\w.#+'-]*(?:\s+[\w.#+'-]+){0,2}?)"
    r"(?P<suffix>\s+(?:project|repo|codebase|app))?[,:]?\s+"
    r"(?P<rest>(?:(?:let's|we|i|you|please|always)\s+)*(?:use|keep|keep using|stick with|stay with|go with|prefer|"
    r"switch to|should use|must use|use only|only use|don't use|do not use|never use|avoid)\b.+)$",
    re.I,
)
_NOT_PROJECTS = frozenset({
    "this task", "the task", "the current task", "this particular task", "this one", "now", "today", "tonight",
    "this time", "the time being", "this session", "a while", "example", "instance", "sure", "real", "fact",
    "general", "short", "future", "the future", "me", "you", "us", "it", "that", "now on", "a sec", "a second",
    "a minute", "a bit", "good", "reference", "free", "once", "starters", "each", "every", "all", "both",
    "this case", "that case", "case", "a change", "later", "morning", "mornings", "evening", "evenings", "night",
    "nights", "weekend", "weekends", "weekdays", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "work", "home", "a moment", "a change",
})
_THIS_PROJECT = frozenset({
    "this", "this project", "the project", "project", "our project", "my project", "this repo", "the repo",
    "this codebase", "the codebase", "this app", "the app", "current project", "this current project",
})
_DEMOTE = re.compile(
    r"^(?:no,?\s+)?(?:that|this|it)\s+(?:was|is)\s+(?:only|just)\s+(?:for|meant for)\s+(?:the|that|this)\s+"
    r"(?:previous|last|earlier|other|one|old)?\s*(?:task|time|run|session|job|one)$|"
    r"^(?:no,?\s+)?(?:that|it)\s+was\s+(?:only|just)\s+(?:temporary|a one-?off|a one time thing|for that)$|"
    r"^(?:that was )?only for the (?:previous|last) task$",
    re.I,
)
_RELAX_APPROVAL = re.compile(
    r"^(?:you\s+)?(?:don't|do not|never|no need to)\s+(?:need to\s+|have to\s+)?(?:ask|check with|confirm with)\s+"
    r"(?:me\s+)?(?:first\s+)?(?:before|for)\b|^stop asking (?:me )?(?:before|for|first)\b|^no need to ask\b",
    re.I,
)
_RETRACT = re.compile(
    r"^(?:please\s+)?(?:stop|quit)\s+(?:using|giving me|showing me|sending me|suggesting|recommending)\s+(?P<v>.+)$|"
    r"^(?:please\s+)?(?:don't|do not)\s+(?:use|give me|show me|suggest|recommend)\s+(?P<v2>.+?)\s+any ?more$",
    re.I,
)
_D_PREFER_NOT = re.compile(
    r"^(?:i|we)(?:\s+|(?=\'))(?:(?:always|usually|generally|really)\s+)?(?:prefer|would prefer|'d prefer|would rather|'d rather)"
    r"\s+not\s+(?:to\s+)?(?:use|using|get|getting|have)\s+(?P<v>.+)$",
    re.I,
)
_D_PREFER = re.compile(
    r"^(?:i|we)(?:\s+|(?=\'))(?:(?:always|usually|generally|mostly|really|strongly)\s+)?"
    r"(?:prefer|would prefer|'d prefer|would rather have|'d rather have|would rather use|'d rather use)\s+(?P<v>.+)$",
    re.I,
)
_D_WANT = re.compile(r"^(?:i|we)(?:\s+|(?=\'))(?:(?:always|usually|really)\s+)?(?:want|like|would like|'d like)\s+(?P<v>.+)$", re.I)
_D_STYLE = re.compile(
    r"^(?:(?:please\s+)?(?:keep|make)|(?:i|we)\s+(?:like|prefer|want))\s+(?:your\s+|the\s+|my\s+)?"
    r"(?P<head>answers?|explanations?|replies|reply|responses?)\s+(?P<adj>[\w-]+(?:\s+and\s+[\w-]+)?)$",
    re.I,
)
_D_AVOID = re.compile(
    r"^(?:please\s+)?(?:never|don't|do not|avoid|stop)\s+(?:use|using|suggest|suggesting|recommend|recommending)"
    r"\s+(?P<v>.+)$",
    re.I,
)
_D_USE = re.compile(
    r"^(?:please\s+)?(?:(?:let's|we|i|you)\s+(?:should\s+|will\s+|must\s+|always\s+)?)?"
    r"(?:use only|only use|use|keep using|keep|stick with|stay with|go with|choose|pick|default to|switch over to|"
    r"switch to|prefer)\s+(?P<v>.+)$",
    re.I,
)
_D_GIVE = re.compile(r"^(?:please\s+)?(?:give|show|send|tell|write)\s+(?:me\s+)?(?P<v>.+)$", re.I)
_D_EXPLAIN = re.compile(
    r"^(?:please\s+)?(?:explain|answer|reply|respond|talk|speak|write)(?:\s+(?:things|everything|to me|me))?\s+"
    r"(?P<how>simply|in simple terms|in plain english|in plain language|plainly|briefly|in short|concisely|"
    r"in detail|in depth|in more detail|step by step|in (?P<lang>" + "|".join(mr._SPOKEN_LANGUAGES) + r"))$",
    re.I,
)
_D_BE = re.compile(
    r"^(?:please\s+)?(?:be|stay|keep it)\s+(?P<adj>brief|concise|short|detailed|thorough|simple|technical)$", re.I
)
_D_ASK = re.compile(
    r"^(?:please\s+)?(?:ask|check with|confirm with)\s+(?:me\s+)?(?:first\s+)?before\s+(?P<what>.+)$", re.I
)
_HEADS = {"answer": "answers", "explanation": "explanations", "reply": "replies", "response": "responses"}
_HOW = {
    "simply": "simple explanations", "in simple terms": "simple explanations", "in plain english": "simple explanations",
    "in plain language": "simple explanations", "plainly": "simple explanations", "briefly": "short answers",
    "in short": "short answers", "concisely": "short answers", "in detail": "detailed answers",
    "in depth": "detailed answers", "in more detail": "detailed answers", "step by step": "step-by-step instructions",
}
_BE = {
    "brief": "short answers", "concise": "short answers", "short": "short answers", "detailed": "detailed answers",
    "thorough": "detailed answers", "simple": "simple explanations", "technical": "technical explanations",
}
_ARTICLE = re.compile(r"^(?:the|a|an|my|your)\s+", re.I)
_COMPARE = re.compile(r"^(?P<a>.+?)\s+(?:to|over)\s+(?P<b>.+)$", re.I)
_TO_VERB = re.compile(r"\bto\s+(?!use\b)[a-z]+", re.I)
_PREPOSITION = re.compile(r"\s(?:for|in|on|at|when|while|with)\s", re.I)
_TRAIL_CHANGE = re.compile(r"(?:,\s*|\s+)(?:now|instead|again|these days|nowadays|any ?more)$", re.I)
_NEVER = re.compile(r"^(?:please\s+)?never\s+", re.I)


def _clean(value: str) -> str:
    cleaned = _ARTICLE.sub("", mr.squash(value)).strip(" ,.;:!?")
    return _TRAIL_CHANGE.sub("", cleaned).strip(" ,")


def _style_value(head: str, adj: str) -> str:
    head = head.lower()
    return f"{adj.lower()} {_HEADS.get(head.rstrip('s'), head)}"


def _directive(text: str, *, strict: bool) -> tuple[str, str] | None:
    text = mr.squash(text).strip(" ,.;:!")
    for pattern in (_STABLE_LEAD, _STABLE_TRAIL):
        m = pattern.match(text)
        if m:
            text = m.group("rest")
    m = _D_STYLE.match(text)
    if m and mr.style_category(_style_value(m.group("head"), m.group("adj"))):
        return "prefers", _style_value(m.group("head"), m.group("adj"))
    m = _D_EXPLAIN.match(text)
    if m:
        lang = m.group("lang")
        return "prefers", (f"replies in {lang.title()}" if lang else _HOW[m.group("how").lower()])
    m = _D_BE.match(text)
    if m:
        return "prefers", _BE[m.group("adj").lower()]
    m = _D_ASK.match(text)
    if m:
        return "prefers", f"asking before {_clean(m.group('what'))}"
    m = _D_PREFER_NOT.match(text) or _D_AVOID.match(text)
    if m:
        value = _clean(m.group("v"))
        return ("dislikes", value) if value else None
    m = _D_PREFER.match(text)
    if m:
        value = _clean(_LEAD_VERB.sub("", m.group("v")))
        compared = _COMPARE.match(value)
        if compared:
            a, b = _clean(compared.group("a")), _clean(compared.group("b"))
            if mr.detect_category(a) and mr.detect_category(a) == mr.detect_category(b):
                return "prefers", f"{a} instead of {b}"
            return None
        if _TO_VERB.search(value) or (strict and not mr.detect_category(value)):
            return None
        return "prefers", value
    m = _D_WANT.match(text)
    if m:
        value = _clean(m.group("v"))
        return ("prefers", value) if mr.style_category(value) else None
    m = _D_USE.match(text)
    if m:
        value = _clean(m.group("v"))
        if not value or (strict and not mr.detect_category(value)):
            return None
        return "prefers", value
    m = _D_GIVE.match(text)
    if m:
        value = _clean(m.group("v"))
        return ("prefers", value) if mr.style_category(value) or mr.detect_category(value) else None
    return None


def _project_name(raw: str, suffix: str | None) -> tuple[str, bool]:
    name = mr.squash(raw)
    full = f"{name}{suffix or ''}".strip().lower()
    if full in _THIS_PROJECT or name.lower() in _THIS_PROJECT:
        return "", True
    if name.lower() in _NOT_PROJECTS or full in _NOT_PROJECTS:
        return "", False
    return name, False


def _body(text: str, *, strict: bool) -> Statement | None:
    m = _PROJECT_LEAD.match(text)
    if m:
        project, this_project = _project_name(m.group("project"), m.group("suffix"))
        if project or this_project:
            found = _directive(m.group("rest"), strict=False)
            if found is None or _PREPOSITION.search(f" {found[1]} "):
                return None
            predicate, core = found
            if this_project:
                return Statement("this_project", predicate, "", core)
            return Statement("project", predicate, f"{core} for {project}", core, project)
    found = _directive(text, strict=strict)
    if found is None:
        return None
    return Statement("stable", found[0], found[1], found[1])


def parse_statement(text: str) -> Statement | None:
    said = mr.squash(text or "")
    if not said or said.endswith("?") or "remember that" in said.lower():
        return None
    said = _FILLER.sub("", said).rstrip(" .!")
    polite = _POLITE.match(said)
    if polite:
        rest = said[polite.end():]
        if not (_STABLE_LEAD.match(rest) or _STABLE_TRAIL.match(rest) or _TASK_LEAD.match(rest)
                or _TASK_TRAIL.match(rest)):
            return None
        said = rest
    if not said or _QUESTION.match(said):
        return None
    if _DEMOTE.match(said):
        return Statement("demote")
    if _RELAX_APPROVAL.match(said):
        return Statement("relax_approval")
    m = _TASK_LEAD.match(said) or _TASK_TRAIL.match(said)
    if m:
        rest = mr.squash(m.group("rest")).strip(" ,")
        cue = "for this task" if re.search(r"task|time", m.group("cue"), re.I) else "for now"
        stop = re.match(r"^(?:please\s+)?(?:stop|quit)\s+using\s+(?P<v>.+)$", rest, re.I)
        found = Statement("stable", "dislikes", _clean(stop.group("v")), _clean(stop.group("v"))) if stop else _body(
            rest, strict=False
        )
        if found is None or found.kind == "stable" and not found.value:
            return None
        if found.kind == "this_project":
            return dataclasses.replace(found, cue=cue)
        value = f"{found.value} {cue}"
        return dataclasses.replace(found, kind="task", value=value, cue=cue)
    m = _RETRACT.match(said)
    if m:
        value = _clean(m.group("v") or m.group("v2") or "")
        return Statement("retract", mr.RETRACT, f"use {value}", value) if value else None
    stable_cue = bool(_STABLE_LEAD.match(said) or _STABLE_TRAIL.match(said) or _NEVER.match(said))
    found = _body(said, strict=not stable_cue)
    if found is None:
        return None
    if found.kind == "stable" and not stable_cue and not (
        _D_PREFER.match(said) or _D_PREFER_NOT.match(said) or _D_STYLE.match(said) or _D_WANT.match(said)
    ):
        return None
    return found
