"""Voice and typed commands for agent tasks: start one ("research ...",
"compare ...", "go to site.com and ..."), and pause, resume, stop, take
control or ask about it. Control phrases only match while a task exists,
or when they say "web task" or "agent" outright, so "stop" and "pause"
still mean the music the rest of the time."""
from __future__ import annotations

import inspect
import os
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
_STOP = re.compile(rf"\b(?:stop|cancel|end|abort|quit|kill)\b(?:\s+(?:the|your|my|this|that|current))+(?:\s+{_TASK_WORD})?\b|\b(?:stop|cancel|end|abort)\s+{_TASK_WORD}\b")
_STOP_CURRENT_TASK = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|nikki|please)[,\s]+)*(?:stop|cancel|end|abort)\s+(?:the\s+)?(?:current|active|running|this)\s+task[\s.?!]*$",
    re.IGNORECASE,
)
_BARE_STOP = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|nikki|please)[,\s]+)*(?:stop|cancel|end|abort|quit|kill)(?:\s+(?:now|please))?[\s.!]*$",
    re.IGNORECASE,
)
_TASK_START_PREFIX = re.compile(r"^\s*(?:web task|web research|agent task|browser task)\s*:", re.IGNORECASE)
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
_UNDO_STEP_RE = re.compile(
    _LEAD
    + r"(?:(?:undo|revert)(?:\s+(?:that|it|this|the\s+(?:last|previous)\s+(?:step|action|change|edit|move)|(?:last|previous)\s+(?:step|action|change|edit|move)))?"
    + r"|cancel\s+(?:the\s+)?last\s+(?:step|action))\s*[.!?]*$",
    re.IGNORECASE,
)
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
_REDIRECT_LEAD = re.compile(
    r"^(?:(?:ok(?:ay)?|now|no|wait|hang on|hold on)[, ]+)?(?:nikki,?\s+)?(?:please\s+)?"
    r"(?:actually|instead|scratch that|forget that|never ?mind that|never ?mind,? do|"
    r"change (?:that|it|course|the goal|the task)(?:\s+to)?|"
    r"redirect(?:\s+to)?|switch to|focus (?:only )?on|narrow (?:it )?down|limit (?:it|results?) to|"
    r"skip (?:that|this)|exclude\b|ignore\b|"
    r"(?:use|search|check|try|do|compare|look (?:up|for|into))\s+.+?\s+instead)\b"
)
_REDIRECT_ANY = re.compile(
    r"\b(?:instead|rather than|scratch that|forget that|redirect to|switch to|"
    r"change (?:the )?(?:query|search|site|topic|goal|filter|sort) to)\b"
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


def match_undo(text: str) -> bool:
    cleaned = (text or "").strip().lower()
    if not cleaned or "tab" in cleaned:
        return False
    if not _UNDO_STEP_RE.match(cleaned):
        return False
    if "file" in cleaned and control.active_runner() is None and control.recent_runner() is None:
        return False
    return (
        control.active_runner() is not None
        or control.recent_runner() is not None
        or any(w in cleaned for w in ("task", "agent", "step"))
    )


def match_go_back(text: str) -> Any:
    cleaned = text.strip().lower()
    if match_undo(cleaned):
        return {"mode": "undo"}
    if not _GO_BACK.search(cleaned):
        return False
    return bool(_NAMED.search(cleaned)) or (control.recent_runner() is not None and _short(cleaned))


def match_next_task(text: str) -> Any:
    text = text.strip().lower()
    m = _NEXT_TASK.match(text)
    if m:
        return {"goal": m.group("goal").strip(), "mode": "instead" if m.group("inst") else "after"}
    m = _TASK_THEN.match(text)
    if m and control.active_runner() is not None:
        return {"goal": m.group("goal").strip(), "mode": "instead" if m.group("when") == "instead" else "after"}
    return None


def _parse_steer(text: str) -> tuple[str, str]:
    raw = (text or "").strip()
    lowered = raw.lower()
    told = _TELL_TASK.search(lowered)
    what = told.group("what").strip() if told else raw
    runner = control.active_runner()
    is_research = runner is not None and getattr(runner, "task_type", "") == "research"
    is_redirect = (
        is_research
        or len(lowered.split()) > 14
        or bool(_REDIRECT_LEAD.search(lowered) or _REDIRECT_ANY.search(lowered))
    )
    return what, ("redirect" if is_redirect else "append")


def match_steer(text: str) -> bool:
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return False
    if _TELL_TASK.search(cleaned):
        return True
    runner = control.active_runner()
    if runner is None:
        return False
    if match_quick_control(cleaned) is not None or match_next_task(cleaned) is not None:
        return False
    if (
        match_stop_all(cleaned)
        or match_stop(cleaned)
        or match_pause(cleaned)
        or match_resume(cleaned)
        or match_take_control(cleaned)
        or bool(match_go_back(cleaned))
        or match_status(cleaned)
    ):
        return False
    if _OTHER_TARGET.search(cleaned) or re.search(r"\b(?:volume|brightness|notepad|calculator|window|screenshot)\b", cleaned):
        return False
    return bool(_STEER.search(cleaned) or _REDIRECT_LEAD.search(cleaned) or _REDIRECT_ANY.search(cleaned))


def _has_task() -> bool:
    runner = control._runner(create=False)
    return runner is not None and runner.task_id is not None


def _short(text: str) -> bool:
    return len(text.split()) <= 6


def match_task(text: str) -> dict | None:
    from nikki.agent import goals

    if control.paint_request(text):
        return {"goal": text.strip(), "kind": "nuace"}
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
    cleaned = text.strip()
    if _TASK_START_PREFIX.match(cleaned):
        return False
    if _STOP_CURRENT_TASK.match(cleaned):
        return True
    if _BARE_STOP.match(cleaned) and control.active_runner() is not None:
        return True
    return _control_match(_STOP, cleaned) and not match_undo(cleaned)


def match_pause(text: str) -> bool:
    return _control_match(_PAUSE, text) and not _STOP.search(text) and not match_undo(text)


def match_resume(text: str) -> bool:
    cleaned = text.strip()
    if _TASK_START_PREFIX.match(cleaned):
        return False
    return _control_match(_RESUME, cleaned)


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
        if control.active_runner() is None and control.recent_runner() is None:
            return None
    return {"goal": fg.goal, "kind": fg.kind}


_NAMED_COLORS = {
    "white": "#FFFFFF",
    "black": "#000000",
    "red": "#EF4444",
    "green": "#22C55E",
    "blue": "#3B82F6",
    "dark blue": "#0F172AD9",
    "navy": "#0F172AD9",
    "dark": "#0F172AD9",
    "light": "#F8FAFC",
    "slate": "#1E293B",
    "yellow": "#FACC15",
    "amber": "#F59E0B",
    "orange": "#FF6B35",
    "cyan": "#06B6D4",
    "aqua": "#06B6D4",
    "teal": "#14B8A6",
    "purple": "#A855F7",
    "violet": "#8B5CF6",
    "pink": "#EC4899",
    "magenta": "#D946EF",
    "gray": "#6B7280",
    "grey": "#6B7280",
}
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$", re.IGNORECASE)
_CURSOR_SPEED_RE = re.compile(
    _LEAD
    + r"(?:(?:set|change|make|adjust)\s+(?:the\s+)?(?:agent\s+|mouse\s+)?cursor\s+speed\s+(?:to\s+)?(?P<val1>slow|normal|fast|medium|default|\d+(?:\.\d+)?)"
    + r"|(?:agent\s+|mouse\s+)?cursor\s+speed\s+(?:to\s+)?(?P<val2>slow|normal|fast|medium|default|\d+(?:\.\d+)?)"
    + r"|(?:set|make)\s+(?:the\s+)?(?:agent\s+|mouse\s+)cursor\s+(?P<val3>slow|normal|fast|slower|faster)"
    + r"|(?P<val4>slow|normal|fast)\s+(?:agent\s+|mouse\s+)?cursor\s+speed)\s*[.!?]*$",
    re.IGNORECASE,
)
_OVERLAY_CLEAR_RE = re.compile(
    _LEAD
    + r"(?:clear|hide|remove|dismiss|close)\s+(?:the\s+)?(?:coaching\s+|screen\s+|text\s+)?(?:overlay|overlays|annotations)\s*[.!?]*$",
    re.IGNORECASE,
)
_OVERLAY_TOGGLE_RE = re.compile(
    _LEAD
    + r"(?:(?P<on>enable|show|turn\s+on|activate)\s+(?:the\s+)?(?:coaching\s+|text\s+)?overlay"
    + r"|(?P<off>disable|turn\s+off|deactivate)\s+(?:the\s+)?(?:coaching\s+|text\s+)?overlay"
    + r"|(?:coaching\s+|text\s+)?overlay\s+(?P<state>on|off))\s*[.!?]*$",
    re.IGNORECASE,
)
_OVERLAY_COLOR_RE = re.compile(
    _LEAD
    + r"(?:(?:set|change|make)\s+(?:the\s+)?(?:coaching\s+)?overlay\s+(?:(?P<slot1>text|foreground|fg|background|bg)\s+)?(?:colou?r\s+)?(?:to\s+)?(?P<c1>[#a-z0-9 ]+)"
    + r"|(?:coaching\s+)?overlay\s+(?P<slot2>text|foreground|fg|background|bg)\s+(?:colou?r\s+)?(?:to\s+)?(?P<c2>[#a-z0-9 ]+)"
    + r"|(?:coaching\s+)?overlay\s+colou?r\s+(?:to\s+)?(?P<c3>[#a-z0-9 ]+))\s*[.!?]*$",
    re.IGNORECASE,
)
_MIC_MUTE_TOGGLE_RE = re.compile(
    _LEAD
    + r"(?:(?P<toggle>toggle\s+(?:the\s+)?(?:mic(?:rophone)?\s+)?mute|toggle\s+(?:the\s+)?mic(?:rophone)?)"
    + r"|(?P<mute>mute\s+(?:the\s+)?mic(?:rophone)?)"
    + r"|(?P<unmute>unmute\s+(?:the\s+)?mic(?:rophone)?))\s*[.!?]*$",
    re.IGNORECASE,
)


def _resolve_color(raw: str) -> str | None:
    cleaned = " ".join((raw or "").strip().lower().split())
    if not cleaned:
        return None
    if _HEX_COLOR_RE.match(cleaned):
        if len(cleaned) == 4:
            r, g, b = cleaned[1], cleaned[2], cleaned[3]
            return f"#{r}{r}{g}{g}{b}{b}".upper()
        return cleaned.upper()
    return _NAMED_COLORS.get(cleaned)


def _normalize_cursor_speed(raw: str) -> str | None:
    val = (raw or "").strip().lower()
    mapping = {"slow": "slow", "slower": "slow", "normal": "normal", "medium": "normal", "default": "normal", "fast": "fast", "faster": "fast"}
    if val in mapping:
        return mapping[val]
    try:
        num = max(0.25, min(4.0, float(val)))
        return f"{num:g}"
    except ValueError:
        return None


def _save_setting(name: str, value: Any) -> None:
    try:
        from nikki.core import settings

        if name in settings.SETTINGS:
            settings.save(name, value)
            return
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.intents:418", _nikki_exc)
    text_val = ("true" if value else "false") if isinstance(value, bool) else str(value).strip()
    if text_val:
        os.environ[name] = text_val


def match_quick_control(text: str) -> dict[str, Any] | None:
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return None
    m = _MIC_MUTE_TOGGLE_RE.match(cleaned)
    if m:
        action = "toggle" if m.group("toggle") else ("mute" if m.group("mute") else "unmute")
        return {"kind": "mic_mute", "action": action}
    m = _CURSOR_SPEED_RE.match(cleaned)
    if m:
        try:
            from nikki.perception import gesture_tuning

            if gesture_tuning.change_for(cleaned) is not None and "agent" not in cleaned and "mouse" not in cleaned:
                return None
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.intents:440", _nikki_exc)
        raw_val = m.group("val1") or m.group("val2") or m.group("val3") or m.group("val4") or ""
        speed = _normalize_cursor_speed(raw_val)
        if speed is not None:
            return {"kind": "cursor_speed", "speed": speed}
    if _OVERLAY_CLEAR_RE.match(cleaned):
        return {"kind": "overlay_clear"}
    m = _OVERLAY_TOGGLE_RE.match(cleaned)
    if m:
        enabled = bool(m.group("on")) or (m.group("state") or "").lower() == "on"
        return {"kind": "overlay_toggle", "enabled": enabled}
    m = _OVERLAY_COLOR_RE.match(cleaned)
    if m:
        slot_raw = (m.group("slot1") or m.group("slot2") or "text").strip().lower()
        color_raw = (m.group("c1") or m.group("c2") or m.group("c3") or "").strip()
        color_hex = _resolve_color(color_raw)
        if color_hex is not None:
            slot = "bg" if slot_raw in ("background", "bg") else "text"
            return {"kind": "overlay_color", "slot": slot, "color": color_hex, "color_name": color_raw}
    return None


def handle_quick_control(
    state: Any,
    text: str,
    match_info: dict[str, Any] | None = None,
    *,
    speak: bool = True,
) -> ActionResult | None:
    info = match_info if match_info is not None else match_quick_control(text)
    if not info:
        return None
    bus = getattr(state, "bus", None)
    kind = info["kind"]

    if kind == "cursor_speed":
        speed = info["speed"]
        _save_setting("NIKKI_AGENT_CURSOR_SPEED", speed)
        if bus is not None:
            bus.publish("cursor_speed_changed", speed=speed)
        speech = f"Cursor speed set to {speed}."
        if speak:
            from nikki.interaction import tts

            tts.say(speech)
        return ActionResult(intent="AGENT_CURSOR_SPEED", ok=True, speech=speech, detail=speed, is_action=True,
                            data={"speed": speed, "for_model": speech})

    if kind == "overlay_clear":
        if bus is not None:
            bus.publish("coaching_overlay_clear")
        for runner in (control.active_runner(), control.recent_runner()):
            ovl = (getattr(runner, "adapters", None) or {}).get("overlay") if runner is not None else None
            if ovl is not None and hasattr(ovl, "clear"):
                try:
                    ovl.clear()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("agent.intents:497", _nikki_exc)
        speech = "Overlay cleared."
        if speak:
            from nikki.interaction import tts

            tts.say(speech)
        return ActionResult(intent="OVERLAY_CLEAR", ok=True, speech=speech, is_action=True, data={"for_model": speech})

    if kind == "overlay_toggle":
        enabled = bool(info["enabled"])
        _save_setting("NIKKI_OVERLAY_ENABLED", enabled)
        if bus is not None:
            bus.publish("coaching_overlay_config", enabled=enabled)
            if not enabled:
                bus.publish("coaching_overlay_clear")
        speech = "Overlay enabled." if enabled else "Overlay disabled."
        if speak:
            from nikki.interaction import tts

            tts.say(speech)
        return ActionResult(intent="OVERLAY_TOGGLE", ok=True, speech=speech, detail="on" if enabled else "off",
                            is_action=True, data={"enabled": enabled, "for_model": speech})

    if kind == "overlay_color":
        slot = info["slot"]
        color = info["color"]
        if slot == "bg":
            _save_setting("NIKKI_OVERLAY_BG_COLOR", color)
            if bus is not None:
                bus.publish("coaching_overlay_config", bg_color=color)
            speech = f"Overlay background color set to {info.get('color_name') or color}."
        else:
            _save_setting("NIKKI_OVERLAY_TEXT_COLOR", color)
            if bus is not None:
                bus.publish("coaching_overlay_config", text_color=color)
            speech = f"Overlay text color set to {info.get('color_name') or color}."
        if speak:
            from nikki.interaction import tts

            tts.say(speech)
        return ActionResult(intent="OVERLAY_STYLE", ok=True, speech=speech, detail=color, is_action=True,
                            data={"slot": slot, "color": color, "for_model": speech})

    if kind == "mic_mute":
        action = info["action"]
        cur = bool(getattr(state, "muted", False)) if state is not None else False
        new_muted = (not cur) if action == "toggle" else (action == "mute")
        if state is not None:
            state.muted = new_muted
            if not new_muted and hasattr(state, "focus_until"):
                state.focus_until = None
        if bus is not None:
            bus.publish("mute_changed", muted=new_muted)
        speech = "Microphone muted." if new_muted else "Microphone unmuted."
        if speak:
            from nikki.interaction import tts

            tts.say(speech)
        return ActionResult(intent="MIC_MUTE_TOGGLE", ok=True, speech=speech, detail="muted" if new_muted else "unmuted",
                            is_action=True, data={"muted": new_muted, "for_model": speech})

    return None


def _call_control_undo(state: Any) -> tuple[bool, str]:
    fn = getattr(control, "undo_last", None)
    if callable(fn):
        try:
            params = inspect.signature(fn).parameters
            if "state" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                return fn(state=state)
            if params:
                return fn(state)
            return fn()
        except TypeError:
            try:
                return fn()
            except Exception as exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.intents:575", exc)
                return False, f"Couldn't undo ({type(exc).__name__})."
    from nikki.agent import files

    return files.undo_last()


def _call_control_steer(state: Any, what: str, mode: str) -> tuple[bool, str]:
    fn = control.steer
    try:
        params = inspect.signature(fn).parameters
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        kw: dict[str, Any] = {}
        if has_varkw or "state" in params:
            kw["state"] = state
        if has_varkw or "mode" in params:
            kw["mode"] = mode
        return fn(what, **kw)
    except TypeError:
        return fn(what)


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
        if not ok and not control.paint_request(goal) and control._perm_granted(control.FILES_PERMISSION) and files_tidy.can_handle(goal):
            ok, speech, _data = files_tidy.run_goal(goal, check_permission=True)
        if ok:
            cmd_mod._action_done(state, "agent_task", goal)
        return _reply("AGENT_TASK", ok, speech, action=ok)

    def _handle_file_tidy(state, text, match_info=None, **_kw):
        from nikki.agent.skills import files_tidy

        info = match_info or match_file_tidy(text) or {}
        if (
            info.get("kind") == "undo"
            and "file" not in (text or "").lower()
            and (control.active_runner() is not None or control.recent_runner() is not None)
        ):
            ok, speech = _call_control_undo(state)
            if ok:
                cmd_mod._action_done(state, "agent_undo", text)
            return _reply("FILE_TIDY", ok, speech, action=ok)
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
        from nikki.agent import everyday
        everyday.cancel()
        fn = control.stop_everything
        try:
            params = inspect.signature(fn).parameters
            has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            if has_varkw or "state" in params:
                ok, speech = fn(state=state, via="voice")
            else:
                ok, speech = fn(via="voice")
        except TypeError:
            ok, speech = fn(via="voice")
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

    def _handle_go_back(state, text, match_info=None, **_kw):
        info = match_info if isinstance(match_info, dict) else {}
        if info.get("mode") == "undo" or match_undo(text):
            ok, speech = _call_control_undo(state)
        else:
            ok, speech = control.go_back(state)
        return _reply("AGENT_GO_BACK", ok, speech, action=ok)

    def _handle_next_task(state, text, match_info=None, **_kw):
        info = match_info or match_next_task(text) or {}
        ok, speech = control.research_next(state, info.get("goal") or text, info.get("mode") or "after")
        return _reply("AGENT_NEXT_TASK", ok, speech, action=ok)

    def _handle_steer(state, text, **_kw):
        what, mode = _parse_steer(text)
        ok, speech = _call_control_steer(state, what, mode)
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
    REGISTRY.register(Intent(name="AGENT_TASK", description="Research, compare or do a task on the web in the browser you have open",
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
