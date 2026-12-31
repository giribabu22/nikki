from __future__ import annotations

import logging
import re
from typing import Any, Callable, Optional

from nikki.agent import app_planner, app_work

log = logging.getLogger(__name__)

_YES_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|yes|yeah|yep|sure|please|haan|nikki|now)[,.!\s]*)*(?:go ahead|do it|do that|carry on|continue|start|go on|proceed)?"
    r"(?:[,\s]+(?:nikki|please|now))*[.!\s]*$", re.IGNORECASE)
_NO_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|nikki)[,\s]+)*(?:no|nope|nah|cancel|never ?mind|leave it|forget (?:it|that)|don'?t|stop|not now)\b[^?]{0,24}$", re.IGNORECASE)
_EDIT_RE = re.compile(
    r"\b(?:colou?r|paint|fill|draw|sketch|erase|rub out|write|type|put|add|insert|make|change|turn|set|replace|remove|delete|undo|"
    r"redo|move|drag|resize|bold|italic|underline|highlight|select|copy|paste|cut|click|press|tap|open|close|scroll|save|rename|"
    r"zoom|crop|rotate|flip|clear|calculate|multiply|divide|subtract|sort|filter|search|find|go to|switch|tick|untick|check|"
    r"uncheck|choose|pick|minimi[sz]e|maximi[sz]e|snap|continue|finish|fix|correct|translate|format)\b", re.IGNORECASE)
_DRAW_RE = re.compile(r"\b(?:colou?r|paint|fill|draw|sketch|erase|add|make|put|write|change|turn)\b", re.IGNORECASE)
_THAT_RE = re.compile(r"\b(?:it|them|this|that|these|those|there|here|one|ones)\b", re.IGNORECASE)
_TAKE_BACK_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|no|please|nikki|can you|could you)[,\s]+)*(?:undo|redo|take (?:it|that|this) back|put it back|revert)"
    r"(?:\s+(?:it|that|this|the last (?:one|change|step)|please|again))*[.!?\s]*$", re.IGNORECASE)
_TALK_RE = re.compile(
    r"\b(?:how are you|thank|thanks|good (?:morning|night|evening|job)|i (?:feel|love|like|think|am|was)|i'm|what do you think|"
    r"looks? (?:nice|good|great|pretty)|remind(?:er|ers)?\b|remind me|timer|alarm|your voice|my voice|the subject|(?:be|talk) (?:quiet|louder|faster|slower)|meeting|weather|news|volume|music|song)\b", re.IGNORECASE)
_PARTS = frozenset({
    "roof", "wall", "walls", "door", "window", "windows", "house", "leaves", "trunk", "tree", "sun", "moon", "star", "cloud", "heart",
    "flower", "petals", "background", "sky", "grass", "drawing", "picture"})


def _plain_colours(text: str) -> bool:
    colours = app_planner.colours_in(text)
    if not colours:
        return False
    rest = app_planner._COLOUR_WORD_RE.sub(" ", text.lower())
    return not re.sub(r"\b(?:and|with|in|colou?rs?|please|use|make|it|them|the|nikki|maybe|just|let'?s|say|ok(?:ay)?|for|that)\b|[^\w]", "", rest).strip()


def _names_app(text: str, app: str) -> bool:
    from nikki.agent.session_tracker import _APP_ALIASES, normalize_app

    key = normalize_app(app)[0]
    names = {app.lower(), *(alias for alias, (known, _label) in _APP_ALIASES.items() if known == key and not alias.endswith(".exe"))}
    names -= {"code", "wt", "calc.exe"}
    return any(re.search(rf"\b(?:in|into|on|inside|using|with|to|from|of|the|that|this|my)\s+(?:the\s+)?{re.escape(n)}\b", text, re.IGNORECASE)
               for n in names if n)


def quick(text: str, work: app_work.Work) -> Optional[bool]:
    said = " ".join(str(text or "").split())
    if not said:
        return False
    if work.asked:
        return None if _TALK_RE.search(said) and not _EDIT_RE.search(said) else True
    edits = bool(_EDIT_RE.search(said))
    if _names_app(said, work.app) and edits:
        return True
    if _TAKE_BACK_RE.match(said):
        return work.age() < 15 * 60
    if work.drawing:
        words = set(re.findall(r"[a-z]+", said.lower()))
        parts = _PARTS | {str(m.get("what") or "") for m in work.marks}
        if _plain_colours(said):
            return True
        if _DRAW_RE.search(said) and (words & parts and (app_planner.colours_in(said) or _THAT_RE.search(said))
                                      or _THAT_RE.search(said) and re.search(r"\b(?:colou?r|paint|fill)", said, re.IGNORECASE)):
            return True
    if _TALK_RE.search(said) or not edits:
        return False
    return None


_SYSTEM = (
    "The user and the assistant Nikki were just working in an app on the user's PC. Decide what the user's new sentence is for. "
    '"app": it asks to change, press, write, find or read something in that same app. "other": it is small talk, a question about '
    'something else, or a task for another app, a website or Nikki herself.\n'
    'Examples while working in Notepad: "add eggs too" app. "make it shorter" app. "save this" app. "open YouTube" other. '
    '"make a plan for my day" other. "speak slower" other. "set an alarm" other. "find a good restaurant" other.\n'
    'Reply with JSON only: {"for":"app"} or {"for":"other"}.')


_GO_RE = re.compile(r"^(?:.*?\b)?(?:open|launch|start|play|go to|switch to|search|google)\s+(?:the |my |up )?(?P<what>.+)$", re.IGNORECASE)
_SITES_RE = re.compile(
    r"\b(?:youtube|google|gmail|facebook|instagram|whatsapp|twitter|netflix|spotify|amazon|flipkart|linkedin|chatgpt|github|"
    r"reddit|wikipedia|website|browser|internet|online|web)\b|\.(?:com|in|org|net)\b", re.IGNORECASE)


def elsewhere(text: str, app: str) -> bool:
    if _SITES_RE.search(text) and not _SITES_RE.search(app):
        return True
    going = _GO_RE.match(text)
    if going is None:
        return False
    from nikki.agent.app_worker import _starts, known_app
    from nikki.agent.session_tracker import normalize_app

    named = next((name for name in _starts(going.group("what")) if known_app(name)), "")
    return bool(named) and normalize_app(named)[0] != normalize_app(app)[0]


def by_model(text: str, work: app_work.Work, ask: Optional[Callable[..., Optional[str]]] = None) -> bool:
    shape = {"type": "json_schema", "json_schema": {"name": "place", "strict": True, "schema": {
        "type": "object", "properties": {"for": {"type": "string", "enum": ["app", "other"]}}, "required": ["for"],
        "additionalProperties": False}}}
    told = [f"App: {work.app}."]
    if work.request:
        told.append(f'The user\'s last request there: "{work.request[:160]}"')
    if work.did:
        told.append(f"What Nikki did: {work.did[:200]}.")
    if work.asked:
        told.append(f'Nikki asked: "{work.asked[:160]}"')
    told.append(f'New sentence: "{text}"')
    try:
        reply = (ask or app_planner._ask_model)(
            [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": "\n".join(told)}],
            max_tokens=20, shape=shape, timeout=6.0)
        value = app_planner._loads(reply or "")
    except Exception:
        log.exception("could not ask the model where a request belongs")
        return False
    return isinstance(value, dict) and value.get("for") == "app"


def ready() -> bool:
    try:
        from nikki.agent.drivers import get_driver
        from nikki.ai import llm

        supports = getattr(get_driver(), "supports", None)
        return callable(supports) and supports("act") is True and bool(llm.available())
    except Exception:
        log.exception("could not ask the desktop engine what it supports")
        return False


def still_open(work: app_work.Work) -> bool:
    from nikki.agent.session_tracker import _default_window_verifier

    live = _default_window_verifier(work.hwnd)
    if live is not None and int(live.get("pid") or 0) == work.pid:
        return True
    app_work.forget(work.hwnd)
    return False


def _own_route(text: str, work: app_work.Work) -> bool:
    if work.app != "Paint" or work.asked:
        return False
    from nikki.agent.control import paint_request

    if not paint_request(text):
        return False
    from nikki.agent.nuace import Blocked
    from nikki.agent.skills.paint import understand

    try:
        return understand(text).mode in ("draw", "save", "resize", "crop")
    except Blocked:
        return False


def goal_for(text: str, *, taken_elsewhere: Callable[[str], bool] = lambda _t: False,
             ask: Optional[Callable[..., Optional[str]]] = None) -> str:
    work = app_work.current()
    if work is None:
        return ""
    said = " ".join(str(text or "").split())
    belongs = quick(said, work)
    if belongs is None and elsewhere(said, work.app):
        return ""
    if belongs is False or (belongs is None and taken_elsewhere(said)) or _own_route(said, work):
        return ""
    if work.asked and taken_elsewhere(said) and not (_YES_RE.match(said) or _NO_RE.match(said)):
        return ""
    if not ready() or not still_open(work):
        return ""
    if belongs is None and not by_model(said, work, ask):
        return ""
    return said


def declines(text: str) -> bool:
    return app_work.question() is not None and bool(_NO_RE.match(" ".join(str(text or "").split())))


def names_open_app(goal: str) -> bool:
    if not ready():
        return False
    try:
        from nikki.agent.app_worker import app_in
        from nikki.agent.drivers import get_driver

        rows = [dict(w) for w in (get_driver().list_windows(limit=100) or {}).get("windows") or ()]
        name, opens, rest = app_in(goal, rows)
    except Exception:
        log.exception("could not look for the app that was named")
        return False
    return bool(name) and (bool(rest) or not opens) and bool(_EDIT_RE.search(goal))


def told_last() -> str:
    work = app_work.current()
    if work is None:
        return ""
    if work.asked:
        return f'You are waiting for an answer in {work.app}: "{work.asked}"'
    if work.state in ("verified", "uncertain", "done") and work.did:
        sure = "" if work.state != "uncertain" else " (not confirmed)"
        return f"The last thing you really did in {work.app}: {work.did}{sure}. Nothing is running now."
    return f'The last request in {work.app} ("{work.request[:80]}") was not finished. Nothing is running now.' if work.request else ""


