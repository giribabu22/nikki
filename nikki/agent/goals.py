from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from nikki.automation import web_goal

_FILE_TASK_RE = re.compile(
    r"\b(?:rename|move|copy|delete|remove|tidy|organize|sort|clean up)\b.*\b"
    r"(?:files?|pdfs?|screenshots?|photos?|images?|videos?|documents?|downloads?|desktop|folder|folders)\b"
    r"|\b(?:files?|pdfs?|screenshots?|folders?)\b.*\b(?:in|from|to|into|by date|by type)\b",
    re.IGNORECASE,
)
_WEB_MIXED_RE = re.compile(r"https?://|\b(?:download|website|web ?page|online|browser)\b|\.(?:com|in|org|test)\b", re.IGNORECASE)
_APP_NAMES = (
    r"(?:notepad|calculator|calc|paint|file explorer|explorer|vs ?code|visual studio code|"
    r"windows terminal|terminal|powershell|cmd|settings|snipping tool|word|excel|powerpoint|"
    r"outlook|teams|spotify|task manager|window|(?:open|active|all|running)\s+windows|"
    r"desktop app|installed app|application|clipboard)"
)
_APP_VERBS = (
    r"(?:open|launch|start|focus|switch to|close|minimize|maximize|restore|snap|"
    r"click|type|press|hotkey|shortcut|send keys|paste|copy|inspect|controls|read|list)"
)
_APP_TASK_RE = re.compile(
    rf"\b{_APP_VERBS}\b.*\b{_APP_NAMES}\b"
    rf"|\b{_APP_NAMES}\b.*\b(?:click|type|press|close|focus|snap|minimize|maximize|restore|controls|paste|hotkey|shortcut)\b"
    rf"|\b(?:list|show)\s+(?:open\s+)?windows\b|\bclipboard\b",
    re.IGNORECASE,
)
_HYBRID_WEB_HINT_RE = re.compile(
    r"\b(?:download\b.*\b(?:move|copy|rename|organize|save to|open in)|"
    r"save\b.*\b(?:notepad|word|excel|file|desktop|documents|downloads))\b",
    re.IGNORECASE,
)

_ACTION_RE = re.compile(
    r"\b(remind|reminders?|timer|alarm|schedule|open|launch|start|play|pause|search|google|look ?up|find|"
    r"weather|forecast|temperature|rain(ing)?|music|song|playlist|interview|practi[cs]e|remember|note|"
    r"focus|disturb|cpu|ram|memory|battery|charge|power|disk|system|time|date|screenshot|lock|click|type|window|notepad|app|set|turn (on|off)|check|"
    r"switch|close|minimize|restore|maximize|snap|move|arrange|tile|split|edge|(?:left|right) (?:side|half)|save|terminal|powershell|cmd|browser|tab|tabs|reload|refresh|navigate|zoom|"
    r"volume|mute|unmute|read (?:a |the |this |my )?file|summar(?:ize|y)|git status|git diff|run (?:the )?tests|diagnose|"
    r"show|list|later|tomorrow|tonight|minutes?|hours?|o'?clock|\d{1,2}(:\d\d)? ?(am|pm)|"
    r"book (?:a|an|me|my|the|tickets?|flights?|hotels?|tables?|cabs?|rooms?|seats?)|"
    r"order (?:a|an|me|some|the|food|pizza|groceries)|buy|purchase|add to (?:my |the )?cart|checkout|cheapest|"
    r"prices?|compare|research|flights?|hotels?|fill (?:in |out )?(?:the |a |this )?form|sign up|website|online|"
    r"rename|tidy|organize|downloads?|documents?|desktop)\b",
    re.IGNORECASE,
)

_META_CHAT_RE = re.compile(
    r"\b(?:what can you do|things you can do|your capabilities|your skills|who are you|"
    r"tell me about yourself|give (?:me )?(?:very )?short answers?|shorter answers?|answer in short|be brief)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Goal:
    domain: str
    kind: str
    raw: str
    text: str
    site: str = ""
    query: str = ""
    slots: dict[str, Any] = field(default_factory=dict)
    source: str = "rule"

    @property
    def wants_action(self) -> bool:
        return self.kind not in ("chat", "ask")


def _try_file_goal(text: str) -> Optional[Goal]:
    try:
        from nikki.automation import file_goal  # type: ignore[attr-defined]
    except Exception:
        file_goal = None
    if file_goal is not None and hasattr(file_goal, "parse"):
        fg = file_goal.parse(text)
        if fg is not None:
            domain = "hybrid" if _WEB_MIXED_RE.search(text) else "files"
            return Goal(
                domain=domain,
                kind=getattr(fg, "kind", "task"),
                raw=text,
                text=getattr(fg, "goal", "") or web_goal.clean(text),
                slots=dict(getattr(fg, "slots", {}) or {}),
                source="file_goal",
            )
    if _FILE_TASK_RE.search(text):
        domain = "hybrid" if _WEB_MIXED_RE.search(text) else "files"
        return Goal(domain=domain, kind="task", raw=text, text=web_goal.clean(text), source="file_goal")
    return None


def _classify_with_smol(text: str, classifier: Optional[Callable[[str], Optional[str]]] = None) -> str:
    if classifier is not None:
        verdict = (classifier(text) or "").strip().lower()
        return verdict if verdict in ("chat", "do", "ask") else "chat"
    try:
        from nikki.ai import llm, smol_brain

        if not smol_brain.ready():
            return "chat"
        reply = llm.chat(
            [
                {
                    "role": "system",
                    "content": (
                        "Classify the user's message with one word only: "
                        "do (needs an action or tool), ask (needs clarification), or chat (conversation)."
                    ),
                },
                {"role": "user", "content": text},
            ],
            max_tokens=6,
            temperature=0.0,
            timeout=5.0,
        )
        word = (reply or "").strip().lower().strip(".,!?")
        if word in ("chat", "do", "ask"):
            return word
    except Exception:
        pass
    return "chat"


def parse(
    text: str,
    *,
    allow_llm: bool = False,
    classifier: Optional[Callable[[str], Optional[str]]] = None,
) -> Goal:
    raw = str(text or "")
    cleaned = web_goal.clean(raw)

    wg = web_goal.parse(raw)
    if wg is not None:
        is_hybrid = bool(
            _FILE_TASK_RE.search(raw) or _APP_TASK_RE.search(raw) or _HYBRID_WEB_HINT_RE.search(raw)
        )
        return Goal(
            domain="hybrid" if is_hybrid else "web",
            kind=wg.kind,
            raw=raw,
            text=wg.goal or cleaned,
            site=wg.site,
            query=wg.query,
            source="web_goal",
        )

    fg = _try_file_goal(raw)
    if fg is not None:
        return fg

    if _META_CHAT_RE.search(raw):
        return Goal(domain="chat", kind="chat", raw=raw, text=cleaned, source="rule")

    if _APP_TASK_RE.search(raw):
        domain = "hybrid" if _WEB_MIXED_RE.search(raw) else "apps"
        return Goal(domain=domain, kind="task", raw=raw, text=cleaned, source="app_goal")

    if _ACTION_RE.search(raw):
        domain = "hybrid" if (_WEB_MIXED_RE.search(raw) and (_FILE_TASK_RE.search(raw) or _HYBRID_WEB_HINT_RE.search(raw))) else "general"
        return Goal(domain=domain, kind="do", raw=raw, text=cleaned, source="rule")

    if allow_llm:
        verdict = _classify_with_smol(raw, classifier=classifier)
        if verdict == "do":
            return Goal(domain="general", kind="do", raw=raw, text=cleaned, source="classifier")
        if verdict == "ask":
            return Goal(domain="chat", kind="ask", raw=raw, text=cleaned, source="classifier")

    return Goal(domain="chat", kind="chat", raw=raw, text=cleaned, source="rule")


def wants_action(text: str) -> bool:
    return parse(text, allow_llm=False).wants_action
