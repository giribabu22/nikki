"""Voice and typed commands for agent tasks: start one ("research ...",
"compare ...", "go to site.com and ..."), and pause, resume, stop, take
control or ask about it. Control phrases only match while a task exists,
or when they say "web task" or "agent" outright, so "stop" and "pause"
still mean the music the rest of the time."""
from __future__ import annotations

import re
from typing import Any

from nikki.agent import control
from nikki.core.intents import REGISTRY, ActionResult, Intent, Risk

_LEAD = r"^(?:(?:hey |ok |okay )?nikki,?\s+)?(?:please\s+|can you\s+|could you\s+|would you\s+|i need you to\s+)?"
_FROM_PLANNER = re.compile(r"^(?:web|agent|desktop|file) (?P<kind>research|task)\s*:\s*(?P<goal>.+)$")
_LOCAL_TASK = re.compile(_LEAD + r"(?:start|run|do) (?:a |this )?(?:desktop|app|file|local) task(?: to)?:?\s+(?P<goal>.+)$")
_GENERIC_TASK = re.compile(_LEAD + r"(?:start|run|do) (?:a |this )?task(?: to)?:?\s+(?P<goal>.+)$")
_ALWAYS = re.compile(_LEAD + r"(?P<goal>(?:research|compare|do (?:some )?research on)\b.+)$")
_WHEN_ON = (
    re.compile(_LEAD + r"(?P<goal>(?:look into|find out|look up)\b.+)$"),
    re.compile(_LEAD + r"(?:use|open) (?:your|the agent'?s?|a) browser (?:to|and)\s+(?P<goal>.+)$"),
    re.compile(_LEAD + r"(?P<goal>(?:go to|open|visit) (?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+\S* and .+)$"),
    re.compile(_LEAD + r"(?:start|run|do) (?:a |this )?(?:web |browser )?task(?: to)?:?\s+(?P<goal>.+)$"),
    re.compile(_LEAD + r"(?P<goal>find (?:and|then) .+)$"),
)
_SITES = (
    r"(?:amazon|flipkart|myntra|meesho|ajio|nykaa|snapdeal|ebay|walmart|etsy|aliexpress|bestbuy|"
    r"swiggy|zomato|bigbasket|blinkit|zepto|irctc|makemytrip|goibibo|cleartrip|booking|airbnb|expedia|"
    r"skyscanner|tripadvisor|redbus|bookmyshow|wikipedia|reddit|github|stack ?overflow|linkedin|indeed|naukri|"
    r"quora|imdb|google maps)"
)
_FORM_TASK = re.compile(
    _LEAD + r"(?P<goal>(?:fill(?: in| out)?|complete|submit)\b.*\bform\b.*\b(?:on|at)\s+"
    r"(?:(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+\S*|" + _SITES + r")\b.*)$"
)
_EXPLICIT = r"(?:web task|agent task|browser task|the agent|your agent|web research)"
_TASK_WORD = r"(?:task|research|browsing|it|that|this)"
_STOP = re.compile(rf"\b(?:stop|cancel|end|abort|quit|kill)\b(?:\s+(?:the|your|my|this|that))?\s*{_TASK_WORD}?\b")
_PAUSE = re.compile(rf"\b(?:pause|hold)\b(?:\s+(?:on|up))?(?:\s+(?:the|your|my|this|that))?\s*{_TASK_WORD}?\b|^(?:wait|hang on|hold on)\b")
_RESUME = re.compile(
    rf"\b(?:resume|continue|carry on|keep going|go on|go ahead and continue)\b(?:\s+(?:the|your|my|this|that))?\s*{_TASK_WORD}?\b|"
    r"^(?:i'?m done|i'?m back|done|all done|you can continue)\b"
)
_TAKE = re.compile(r"\b(?:take control|let me take over|i'?ll take (?:it|over)(?: from here)?|i'?ll do it myself|give me control)\b")
_STATUS = re.compile(
    r"\b(?:what are you doing|what(?:'s| is) the (?:task )?status|how(?:'s| is) (?:the|your|that) (?:task|research) going|"
    r"where are you (?:at|up to)|are you done|task status|status of the task)\b"
)


_ORDINAL = {
    "first": 0, "1st": 0, "one": 0, "1": 0, "second": 1, "2nd": 1, "two": 1, "2": 1,
    "third": 2, "3rd": 2, "three": 2, "3": 2, "fourth": 3, "4th": 3, "four": 3, "4": 3,
    "fifth": 4, "5th": 4, "five": 4, "5": 4, "sixth": 5, "6th": 5, "six": 5, "6": 5, "last": -1,
}
_LINK_WORD = r"(?:link|result|source|site|page|website|article|one)s?"
_OPEN_VERB = r"(?:open|read|check|try|visit|look at|go to|show me|summari[sz]e)"
_OPEN_NTH = re.compile(
    _LEAD + _OPEN_VERB + r"\s+(?:the\s+)?(?:(?P<ord>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|last)\s+"
    + _LINK_WORD + r"|" + _LINK_WORD + r"\s+(?:number\s+)?(?P<num>[1-6]|one|two|three|four|five|six))\b"
)
_OPEN_OTHER = re.compile(
    _LEAD + _OPEN_VERB + r"\s+(?:the\s+)?(?:other|another|next|remaining|rest of the|more)\s+" + _LINK_WORD + r"\b"
)
_LIST_LINKS = re.compile(
    r"\b(?:what|which|list|show me|tell me)\b.*\b(?:links|results|sources|sites)\b.*\b(?:found|find|got|have|read|there)\b|"
    r"^(?:list|show me) (?:the )?(?:links|results|sources)\b"
)
_GO_BACK = re.compile(r"^(?:(?:ok |okay |now )?(?:nikki,?\s+)?(?:please\s+)?)(?:go back|go to the previous page|back one page|previous page)\b")
_NEXT_TASK = re.compile(
    _LEAD + r"(?:(?P<pre>after that|then|next|also|and then|once (?:that'?s|you'?re) done)[, ]+|"
    r"(?P<inst>instead|actually|forget (?:that|it)|scratch that)[, ]+)"
    r"(?P<goal>(?:research|compare|look (?:into|up)|find out|do (?:some )?research on)\b.+?)"
    r"(?:\s+(?:next|after that|afterwards|later|instead))?[.!?]*$"
)
_TASK_THEN = re.compile(
    _LEAD + r"(?P<goal>(?:research|compare|look (?:into|up)|find out)\b.+?)\s+(?P<when>next|after that|afterwards|instead)[.!?]*$"
)
_NAMED = re.compile(
    r"\b(?:from|in|of|for) (?:the|your|my|that) (?:last )?(?:web task|agent task|browser task|research|web research|search|web search)\b|"
    r"\b(?:the agent|your agent|your research|your web research|your search)\b"
)
_TELL_TASK = re.compile(r"\btell (?:the|your) (?:web task|agent|agent task|browser task) to\s+(?P<what>.+)$")
_STEER = re.compile(
    r"^(?:(?:ok |okay |now |no,? )?(?:nikki,?\s+)?(?:please\s+)?)"
    r"(?:click|tap|press|scroll|type|search (?:for|instead)|select|choose|pick|look for|sort|filter|"
    r"open (?:the|that|this) (?:\w+ )?(?:link|tab|page|result|menu|section|article|review)s?|"
    r"go to (?:the )?(?:\w+ )?(?:tab|page|section|reviews?|top|bottom)|"
    r"close (?:the|that) (?:popup|pop-up|dialog|banner)|accept (?:the )?cookies|reject (?:the )?cookies|instead)\b"
)


def match_open_link(text: str) -> Any:
    text = text.strip().lower()
    m = _OPEN_NTH.search(text)
    if m:
        key = m.group("ord") or m.group("num")
        return {"which": _ORDINAL[key]} if _in_context(text) else None
    if _OPEN_OTHER.search(text) and _in_context(text):
        return {"which": "other"}
    return None


def _in_context(text: str) -> bool:
    return bool(_NAMED.search(text)) or control.recent_runner() is not None


def match_list_links(text: str) -> bool:
    text = text.strip().lower()
    return _in_context(text) and bool(_LIST_LINKS.search(text))


def match_go_back(text: str) -> bool:
    text = text.strip().lower()
    if not _GO_BACK.search(text):
        return False
    return bool(_NAMED.search(text)) or (control.recent_runner() is not None and _short(text))


def match_next_task(text: str) -> Any:
    text = text.strip().lower()
    m = _NEXT_TASK.match(text)
    if m:
        return {"goal": m.group("goal").strip(), "mode": "instead" if m.group("inst") else "after"}
    m = _TASK_THEN.match(text)
    if m and control.active_runner() is not None:
        return {"goal": m.group("goal").strip(), "mode": "instead" if m.group("when") == "instead" else "after"}
    return None


def match_steer(text: str) -> bool:
    if _TELL_TASK.search(text.strip().lower()):
        return True
    runner = control.active_runner()
    if runner is None or getattr(runner, "task_type", "") == "research":
        return False
    text = text.strip().lower()
    if _OTHER_TARGET.search(text) or re.search(r"\b(?:volume|brightness|notepad|calculator|window|screenshot)\b", text):
        return False
    return len(text.split()) <= 14 and bool(_STEER.search(text))


def _has_task() -> bool:
    runner = control._runner(create=False)
    return runner is not None and runner.task_id is not None


def _short(text: str) -> bool:
    return len(text.split()) <= 6


def match_task(text: str) -> dict | None:
    from nikki.agent import goals

    m = _FROM_PLANNER.match(text)
    if m:
        return {"goal": m.group("goal").strip(), "kind": "research" if m.group("kind") == "research" else ""}
    m = _ALWAYS.match(text)
    if m:
        return {"goal": m.group("goal").strip(), "kind": ""}
    m = _LOCAL_TASK.match(text)
    if m:
        return {"goal": m.group("goal").strip(), "kind": ""}
    m = _GENERIC_TASK.match(text)
    if m:
        goal = m.group("goal").strip()
        if control.enabled() or goals.parse(goal).domain in ("files", "apps"):
            return {"goal": goal, "kind": ""}
    if control.enabled():
        m = _FORM_TASK.match(text)
        if m:
            return {"goal": m.group("goal").strip(), "kind": "interactive"}
        for pattern in _WHEN_ON:
            m = pattern.match(text)
            if m:
                return {"goal": m.group("goal").strip(), "kind": ""}
    return None


_OTHER_TARGET = re.compile(
    r"\b(?:music|song|songs|playback|video|timer|alarm|interview|reminder|meeting|recording|listening|talking|game|"
    r"download(?:ing)?|update|focus|break)\b"
)


def _control_match(pattern: re.Pattern, text: str) -> bool:
    if re.search(_EXPLICIT, text) and pattern.search(text):
        return True
    if _OTHER_TARGET.search(text):
        return False
    return control.active_runner() is not None and _short(text) and bool(pattern.search(text))


_STOP_ALL = re.compile(
    r"^(?:(?:hey |ok )?nikki[,!. ]+)?(?:please )?"
    r"(?:stop everything|stop all (?:tasks|automation|actions)|cancel everything|emergency stop)\b(?:\s+now)?[.! ]*$"
)


def match_stop_all(text: str) -> bool:
    return bool(_STOP_ALL.match(text.strip()))


def match_stop(text: str) -> bool:
    return _control_match(_STOP, text)


def match_pause(text: str) -> bool:
    return _control_match(_PAUSE, text) and not _STOP.search(text)


def match_resume(text: str) -> bool:
    return _control_match(_RESUME, text)


def match_take_control(text: str) -> bool:
    named = bool(re.search(_EXPLICIT, text))
    return (named or control.active_runner() is not None) and bool(_TAKE.search(text))


def match_status(text: str) -> bool:
    if re.search(_EXPLICIT, text) and re.search(r"\b(?:status|doing|going|done)\b", text):
        return True
    return _has_task() and bool(_STATUS.search(text))


def match_file_tidy(text: str) -> dict | None:
    from nikki.automation import file_goal

    fg = file_goal.parse(text)
    if fg is None:
        return None
    if fg.kind == "undo" and "file" not in (text or "").lower():
        return None
    return {"goal": fg.goal, "kind": fg.kind}


def _reply(intent: str, ok: bool, text: str, *, action: bool = False) -> ActionResult:
    from nikki.interaction import tts

    tts.say(text)
    return ActionResult(intent=intent, ok=ok, speech=text, is_action=action, data={"for_model": text})


def register(cmd_mod: Any) -> None:
    def _handle_task(state, text, match_info=None, **_kw):
        from nikki.agent.skills import files_tidy

        info = match_info or match_task(text.lower().strip()) or {}
        goal = info.get("goal") or text
        ok, speech = control.start(state, goal, info.get("kind") or None)
        if not ok and control._perm_granted(control.FILES_PERMISSION) and files_tidy.can_handle(goal):
            ok, speech, _data = files_tidy.run_goal(goal, check_permission=True)
        if ok:
            cmd_mod._action_done(state, "agent_task", goal)
        return _reply("AGENT_TASK", ok, speech, action=ok)

    def _handle_file_tidy(state, text, match_info=None, **_kw):
        from nikki.agent.skills import files_tidy

        info = match_info or match_file_tidy(text) or {}
        goal = str(info.get("goal") or text or "").strip()
        ok, speech, data = files_tidy.run_goal(goal, check_permission=True)
        if ok:
            cmd_mod._action_done(state, "file_tidy", goal)
        return ActionResult(
            intent="FILE_TIDY",
            ok=ok,
            speech=speech,
            detail=goal,
            is_action=ok,
            data={**dict(data or {}), "for_model": speech},
        )

    def _handle_stop(state, text, **_kw):
        ok, speech = control.stop()
        return _reply("AGENT_STOP", ok, speech, action=ok)

    def _handle_stop_all(state, text, **_kw):
        ok, speech = control.stop_everything(via="voice")
        return _reply("STOP_EVERYTHING", ok, speech, action=True)

    def _handle_pause(state, text, **_kw):
        ok, speech = control.pause()
        return _reply("AGENT_PAUSE", ok, speech, action=ok)

    def _handle_resume(state, text, **_kw):
        ok, speech = control.resume()
        return _reply("AGENT_RESUME", ok, speech, action=ok)

    def _handle_take_control(state, text, **_kw):
        ok, speech = control.take_control()
        return _reply("AGENT_TAKE_CONTROL", ok, speech, action=ok)

    def _handle_status(state, text, **_kw):
        return _reply("AGENT_STATUS", True, control.status_line())

    def _handle_open_link(state, text, match_info=None, **_kw):
        info = match_info or match_open_link(text) or {}
        runner = control.active_runner()
        if runner is not None and getattr(runner, "task_type", "") != "research":
            ok, speech = control.steer(text)
        else:
            ok, speech = control.open_link(state, info.get("which", "other"))
        return _reply("AGENT_OPEN_LINK", ok, speech, action=ok)

    def _handle_list_links(state, text, **_kw):
        runner = control.recent_runner()
        links = list(getattr(runner, "links", None) or []) if runner is not None else []
        return _reply("AGENT_LIST_LINKS", bool(links), control.links_line(links))

    def _handle_go_back(state, text, **_kw):
        ok, speech = control.go_back(state)
        return _reply("AGENT_GO_BACK", ok, speech, action=ok)

    def _handle_next_task(state, text, match_info=None, **_kw):
        info = match_info or match_next_task(text) or {}
        ok, speech = control.research_next(state, info.get("goal") or text, info.get("mode") or "after")
        return _reply("AGENT_NEXT_TASK", ok, speech, action=ok)

    def _handle_steer(state, text, **_kw):
        told = _TELL_TASK.search(text.strip().lower())
        ok, speech = control.steer(told.group("what") if told else text)
        return _reply("AGENT_STEER", ok, speech, action=ok)

    cat = "Web Agent"
    REGISTRY.register(Intent(name="STOP_EVERYTHING", description="Stop every task now and cancel questions waiting for your OK",
                             risk=Risk.LOW, priority=99, category=cat, matcher=match_stop_all, handler=_handle_stop_all))
    REGISTRY.register(Intent(name="AGENT_STOP", description="Stop the running web task", risk=Risk.LOW, priority=97,
                             category=cat, matcher=match_stop, handler=_handle_stop))
    REGISTRY.register(Intent(name="AGENT_TAKE_CONTROL", description="Pause the web task so you can use its browser",
                             risk=Risk.LOW, priority=97, category=cat, matcher=match_take_control, handler=_handle_take_control))
    REGISTRY.register(Intent(name="AGENT_PAUSE", description="Pause the running web task", risk=Risk.LOW, priority=96,
                             category=cat, matcher=match_pause, handler=_handle_pause))
    REGISTRY.register(Intent(name="AGENT_RESUME", description="Resume the paused web task", risk=Risk.LOW, priority=96,
                             category=cat, matcher=match_resume, handler=_handle_resume))
    REGISTRY.register(Intent(name="AGENT_STATUS", description="Say what the web task is doing", risk=Risk.LOW, priority=90,
                             category=cat, matcher=match_status, handler=_handle_status))
    REGISTRY.register(Intent(name="AGENT_NEXT_TASK", description="Research something else next, or instead of the current task",
                             risk=Risk.LOW, priority=95, category=cat, matcher=match_next_task, handler=_handle_next_task))
    REGISTRY.register(Intent(name="AGENT_OPEN_LINK", description="Open another link from the last web search, like 'open the second link'",
                             risk=Risk.LOW, priority=95, category=cat, matcher=match_open_link, handler=_handle_open_link))
    REGISTRY.register(Intent(name="AGENT_LIST_LINKS", description="List the links the last web search found",
                             risk=Risk.LOW, priority=94, category=cat, matcher=match_list_links, handler=_handle_list_links))
    REGISTRY.register(Intent(name="AGENT_GO_BACK", description="Go back a page in the web task",
                             risk=Risk.LOW, priority=94, category=cat, matcher=match_go_back, handler=_handle_go_back))
    REGISTRY.register(Intent(name="AGENT_STEER", description="Tell the running web task what to do next, like 'click the reviews tab'",
                             risk=Risk.LOW, priority=93, category=cat, matcher=match_steer, handler=_handle_steer))
    REGISTRY.register(Intent(name="AGENT_TASK", description="Research, compare or do a task on the web in Nikki's own browser",
                             risk=Risk.LOW, priority=85, category=cat, matcher=match_task, handler=_handle_task))
    REGISTRY.register(Intent(
        name="FILE_TIDY",
        description="Organize, move, or rename files in allowed folders",
        risk=Risk.MEDIUM,
        priority=68,
        category="Files",
        matcher=match_file_tidy,
        handler=_handle_file_tidy,
        confirm_prompt=lambda text, info: f"Should I {info.get('goal') or text}?",
    ))
