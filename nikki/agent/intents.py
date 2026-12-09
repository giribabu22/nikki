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
_FROM_PLANNER = re.compile(r"^web (?P<kind>research|task)\s*:\s*(?P<goal>.+)$")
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


def _has_task() -> bool:
    runner = control._runner(create=False)
    return runner is not None and runner.task_id is not None


def _short(text: str) -> bool:
    return len(text.split()) <= 6


def match_task(text: str) -> dict | None:
    m = _FROM_PLANNER.match(text)
    if m:
        return {"goal": m.group("goal").strip(), "kind": "research" if m.group("kind") == "research" else ""}
    m = _ALWAYS.match(text)
    if m:
        return {"goal": m.group("goal").strip(), "kind": ""}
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


def _reply(intent: str, ok: bool, text: str, *, action: bool = False) -> ActionResult:
    from nikki.interaction import tts

    tts.say(text)
    return ActionResult(intent=intent, ok=ok, speech=text, is_action=action, data={"for_model": text})


def register(cmd_mod: Any) -> None:
    def _handle_task(state, text, match_info=None, **_kw):
        info = match_info or match_task(text.lower().strip()) or {}
        ok, speech = control.start(state, info.get("goal") or text, info.get("kind") or None)
        if ok:
            cmd_mod._action_done(state, "agent_task", info.get("goal") or text)
        return _reply("AGENT_TASK", ok, speech, action=ok)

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
    REGISTRY.register(Intent(name="AGENT_TASK", description="Research, compare or do a task on the web in Nikki's own browser",
                             risk=Risk.LOW, priority=85, category=cat, matcher=match_task, handler=_handle_task))
