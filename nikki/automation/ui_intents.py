"""Voice intents for working inside app windows (M9 Phases 3-5,
docs/NIKKI_UI_AUTOMATION_PLAN.md): "what can I click in notepad", "read the
address bar in explorer", "click save in notepad", "type hello into notepad".

Everything goes through the one intent pipeline: REGISTRY.dispatch, the
confirm thread, respond(), action_done on the bus. Clicking and typing are
MEDIUM with confirm_voice, so Nikki asks first even when spoken to -- a
misheard command would otherwise act on someone's work. The confirm
question is skipped only when nothing would happen anyway (feature off, app
not allowed), and the handler explains instead.

Handlers parse the original text, not match_info: the registry lowercases
before matching (which would lowercase what you asked her to type), and
the planner's confirm path stores only the text.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from nikki.ai import ui_report
from nikki.automation import ui_automation, ui_policy
from nikki.core import debug_log
from nikki.core.intents import REGISTRY, ActionResult, Intent, Risk
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

PRIORITY = 77

OFF_MESSAGE = ("Working inside apps is turned off. "
               "Set NIKKI_UI_AUTOMATION to true in your .env to turn it on.")
MISSING_MESSAGE = "Working inside apps needs the uiautomation package: pip install uiautomation."

_END = r"[\s.?!]*$"
_LIST_RE = re.compile(
    r"\b(?:what can i (?:click|press|use)|what(?:'s| is) clickable"
    r"|(?:list|show|inspect) (?:me )?(?:all )?(?:the )?(?:controls|buttons)"
    r"|what (?:buttons|controls) are there|what (?:buttons|controls) are)"
    r"\s+(?:in|on|of)\s+(?P<window>.+?)" + _END, re.IGNORECASE)
_READ_RE = re.compile(r"\bread (?:out )?(?P<target>.+)\s+(?:in|from)\s+(?P<window>.+?)" + _END, re.IGNORECASE)
_CLICK_RE = re.compile(r"\b(?:click|press|tap|hit)\s+(?:on\s+)?(?P<target>.+)\s+(?:in|on)\s+(?P<window>.+?)" + _END,
                       re.IGNORECASE)
_TYPE_INTO_RE = re.compile(r"\btype\s+(?P<text>.+)\s+into\s+(?P<rest>.+?)" + _END, re.IGNORECASE | re.DOTALL)
_TYPE_IN_RE = re.compile(r"\btype\s+(?P<text>.+)\s+in\s+(?P<rest>.+?)" + _END, re.IGNORECASE | re.DOTALL)
_REPLACE_RE = re.compile(
    r"\breplace\s+(?:all\s+)?(?:the\s+)?(?:text\s+|everything\s+)?in\s+(?P<rest>.+?)\s+with\s+(?P<text>.+)$",
    re.IGNORECASE | re.DOTALL)

_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.IGNORECASE)
_MAIN_TEXT = {"text", "it", "everything", "all", "what's", "what is", "the text", "all the text"}
_DEICTIC = {"this", "that", "here", "there", "it"}
_QUOTES = "\"'“”‘’"


def _clean(phrase: str) -> str:
    return _ARTICLE.sub("", phrase.strip().strip(".,?!").strip()).strip()


def _unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] in _QUOTES and text[-1] in _QUOTES:
        return text[1:-1]
    return text


def _split_target(rest: str) -> tuple[str | None, str]:
    """"the search box in explorer" -> ("search box", "explorer");
    "notepad" -> (None, "notepad")."""
    if re.search(r"\s+in\s+", rest, re.IGNORECASE):
        control, window = re.split(r"\s+in\s+(?!.*\s+in\s+)", rest, maxsplit=1, flags=re.IGNORECASE)
        return _clean(control) or None, _clean(window)
    return None, _clean(rest)


def parse_list(text: str) -> dict[str, Any] | None:
    m = _LIST_RE.search(text)
    return {"window": _clean(m["window"])} if m else None


def parse_read(text: str) -> dict[str, Any] | None:
    m = _READ_RE.search(text)
    if not m:
        return None
    target = _clean(m["target"])
    return {"target": None if target.lower() in _MAIN_TEXT else target, "window": _clean(m["window"])}


def parse_click(text: str) -> dict[str, Any] | None:
    m = _CLICK_RE.search(text)
    if not m:
        return None
    target = re.sub(r"\s+button$", "", _clean(m["target"]), flags=re.IGNORECASE)
    if not target or target.lower() in _DEICTIC:
        return None
    return {"target": target, "window": _clean(m["window"])}


def parse_type(text: str) -> dict[str, Any] | None:
    m = _REPLACE_RE.search(text)
    replace = m is not None
    m = m or _TYPE_INTO_RE.search(text) or _TYPE_IN_RE.search(text)
    if not m:
        return None
    control, window = _split_target(m["rest"])
    body = _unquote(m["text"].rstrip(".?!") if not replace else m["text"])
    if not body:
        return None
    return {"text": body, "target": control, "window": window, "replace": replace}


def _matcher(parse: Callable[[str], dict[str, Any] | None]) -> Callable[[str], dict[str, Any] | None]:
    """Claims the utterance only when it names a known app, and pins the
    window it meant at that moment (handle + title) into match_info, which
    the confirm thread carries to the handler: a "yes" then acts on that
    window as it was when Nikki asked, or not at all."""
    def match(cleaned: str) -> dict[str, Any] | None:
        parsed = parse(cleaned)
        if parsed is None or not ui_policy.names_app(parsed["window"]):
            return None
        matches = win32_windows.find_windows(parsed["window"])
        if matches:
            parsed.update(hwnd=matches[0].hwnd, title=matches[0].title,
                          same_app=sum(w.process == matches[0].process for w in matches))
        return parsed

    return match


def _rust_driver():
    """Return the active RustControlDriver when NIKKI_COMPUTER_BACKEND=native, else None."""
    from nikki.agent import drivers

    drv = drivers.get_driver()
    if getattr(drv, "name", "") == "rust":
        return drv
    return None


def _not_ready() -> str | None:
    if not ui_automation.enabled():
        return OFF_MESSAGE
    drv = _rust_driver()
    if drv is not None:
        if not getattr(drv, "available", False):
            return "The native Rust desktop engine (nikki-ctl.exe) is not available."
        return None
    if not ui_automation.available():
        return MISSING_MESSAGE
    return None


def _window(phrase: str) -> WindowInfo | None:
    matches = win32_windows.find_windows(phrase)
    return matches[0] if matches else None


def _ready_window(parsed: dict[str, Any] | None) -> WindowInfo | None:
    """The window a confirm question would be about, or None when the action
    can't happen anyway (so there's nothing to confirm)."""
    if parsed is None or _not_ready() is not None:
        return None
    win = _window(parsed["window"])
    if win is None or ui_policy.check(win) is not None:
        return None
    return win


def _preview(text: str) -> str:
    return text if len(text) <= 60 else text[:57] + "..."


def _record(state: Any, intent: str, win: WindowInfo, res: ui_automation.UIResult,
            started: float, source: str, **fields: Any) -> None:
    """Audit trail: one journal action and one debug_log line per UI action.
    Typed text is recorded as a length, never as text."""
    entry = {"intent": intent, "app": win.process, "ok": res.ok, "verified": res.verified,
             "ms": int((time.monotonic() - started) * 1000), "source": source,
             "error": res.data.get("error"), **fields}
    journal = getattr(state, "journal", None)
    if journal is not None:
        journal.record("action", f"{intent.lower()} in {ui_policy.app_label(win)}", entry)
    debug_log.log("ui_automation", **entry)


def _control_name(res: ui_automation.UIResult) -> str:
    return ui_automation.spoken_name(res.data.get("control", {}).get("name", ""))


def _pinned_window(match_info: dict[str, Any]) -> tuple[WindowInfo | None, str | None]:
    """The window pinned when Nikki asked, if it's unchanged: (window, None),
    or (None, why not). (None, None) when nothing was pinned."""
    hwnd = (match_info or {}).get("hwnd")
    if hwnd is None:
        return None, None
    current = win32_windows.window_info(hwnd)
    if current is None:
        return None, "That window closed since I asked, so I didn't do anything."
    if current.title != match_info.get("title"):
        return None, (f"{ui_policy.app_label(current)} changed since I asked -- a different tab, file or "
                      f"folder -- so I didn't do it. Ask me again if you still want it.")
    return current, None


def _run(intent: str, state: Any, text: str, source: str,
         parse: Callable[[str], dict[str, Any] | None],
         act: Callable[[WindowInfo, dict[str, Any]], tuple[ui_automation.UIResult, str, dict[str, Any]]],
         action_name: str | None = None, match_info: dict[str, Any] | None = None) -> ActionResult:
    """Parse, check the feature is on, find the window, act, audit, answer.
    `act` returns (result, speech, extra audit fields). An action
    (`action_name` set) uses the window pinned at question time, and only
    counts as done -- ok, action_done on the bus -- once its effect was seen."""
    parsed = parse(text)
    if parsed is None:
        return ActionResult(intent=intent, ok=False, speech="I didn't catch which app you meant.")
    problem = _not_ready()
    if problem is not None:
        return ActionResult(intent=intent, ok=False, speech=problem)
    win = None
    if action_name:
        win, changed = _pinned_window(match_info or {})
        if changed is not None:
            return ActionResult(intent=intent, ok=False, speech=changed,
                                data={"for_model": {"error": "window_changed"}})
    win = win or _window(parsed["window"])
    if win is None:
        return ActionResult(intent=intent, ok=False, speech=f"I don't see {parsed['window']} open.")
    started = time.monotonic()
    res, speech, extra = act(win, parsed)
    record_as = extra.pop("_record_as", None)
    _record(state, intent, win, res, started, source, **extra)
    data = dict(res.data, verified=res.verified, executed=res.ok, process=win.process)
    data["for_model"] = ui_policy.for_model(data, win.process)
    ok = res.ok and (res.verified or not action_name)
    is_action = bool(action_name) and ok
    detail = f"{_control_name(res) or 'text'} in {ui_policy.app_label(win)}" if is_action else ""
    return ActionResult(intent=action_name if is_action else intent, ok=ok, speech=speech,
                        data=data, detail=detail, is_action=is_action, record_as=record_as)


_SUMMARY_TYPES = ("Button", "MenuItem", "SplitButton", "CheckBox", "Hyperlink", "TabItem", "ListItem")


def _list_speech(win: WindowInfo, res: ui_automation.UIResult) -> str:
    if not res.ok:
        return res.message
    controls = res.data.get("controls", [])
    shown = ui_policy.visible_controls(controls, res.data.get("window", win.title), win.process)
    names = []
    for kind in _SUMMARY_TYPES:
        names += [ui_automation.spoken_name(c["name"]) for c in shown
                  if c["control_type"] == kind and c["name"] != "(a tab)"]
    names = list(dict.fromkeys(n for n in names if n))[:6]
    count = len(controls) if not res.data.get("truncated") else f"at least {len(controls)}"
    lead = f"I can see {count} things in {ui_policy.app_label(win)}"
    return f"{lead}, like {', '.join(names)}." if names else f"{lead}."


def _handle_list(state, text, source="voice", **_kw):
    def act(win, parsed):
        drv = _rust_driver()
        if drv is not None:
            blocked = ui_policy.check(win, read_only=True)
            if blocked is not None:
                res = ui_automation.UIResult(False, blocked[1], False, {"error": blocked[0], "controls": []})
                return res, res.message, {"count": 0}
            try:
                obs = drv.observe(str(win.hwnd))
                controls = [
                    {
                        "name": str(el.get("name") or ""),
                        "control_type": str(el.get("role") or ""),
                        "automation_id": str(el.get("automation_id") or ""),
                        "is_protected": bool(el.get("is_protected")),
                    }
                    for el in (obs.elements or [])
                ]
                res = ui_automation.UIResult(
                    True, "Listed controls.", True, {"window": obs.window or win.title, "controls": controls}
                )
            except Exception as exc:
                res = ui_automation.UIResult(
                    False, f"I couldn't inspect {ui_policy.app_label(win)} ({exc}).", False,
                    {"error": getattr(exc, "code", type(exc).__name__), "controls": []},
                )
            return res, _list_speech(win, res), {"count": len(res.data.get("controls", []))}
        res = ui_automation.list_controls(win)
        return res, _list_speech(win, res), {"count": len(res.data.get("controls", []))}

    return _run("UI_LIST_CONTROLS", state, text, source, parse_list, act)


def _handle_read(state, text, source="voice", **_kw):
    def act(win, parsed):
        drv = _rust_driver()
        if drv is not None:
            blocked = ui_policy.check(win, read_only=True)
            if blocked is not None:
                res = ui_automation.UIResult(False, blocked[1], False, {"error": blocked[0]})
                return res, res.message, {"control": "", "chars": 0}
            res = ui_automation.UIResult(
                False,
                "Reading raw field text isn't exposed by the privacy-hardened native Rust engine.",
                False,
                {"error": "not_supported"},
            )
            return res, res.message, {"control": "", "chars": 0}
        res = ui_automation.read_control(win, parsed["target"])
        value = res.data.get("value", "")
        if not res.ok or not value:
            speech = res.message
        else:
            label = parsed["target"] or ui_policy.app_label(win)
            more = " ...and there's more." if len(value) > 300 or res.data.get("truncated") else ""
            speech = f"{label} says: {value[:300]}{more}"
        recorded = f"(read {parsed['target'] or 'the text'} in {ui_policy.app_label(win)} aloud)"
        return res, speech, {"control": _control_name(res), "chars": len(value), "_record_as": recorded}

    return _run("UI_READ_CONTROL", state, text, source, parse_read, act)


def _handle_click(state, text, source="voice", match_info=None, **_kw):
    def act(win, parsed):
        target = parsed["target"]
        drv = _rust_driver()
        if drv is not None:
            blocked = ui_policy.check(win)
            if blocked is not None:
                res = ui_automation.UIResult(False, blocked[1], False, {"error": blocked[0]})
                return res, res.message, {"control": ""}
            try:
                out = drv.click_control(str(win.hwnd), target)
                ctrl_name = str(out.get("control") or target)
                verified = out.get("verified") is True
                res = ui_automation.UIResult(
                    True, f"Clicked {ctrl_name} in {ui_policy.app_label(win)}.", verified,
                    {"control": {"name": ctrl_name}, "window": out.get("window", win.title)},
                )
            except Exception as exc:
                res = ui_automation.UIResult(
                    False, f"I couldn't click {target} in {ui_policy.app_label(win)} ({exc}).", False,
                    {"error": getattr(exc, "code", type(exc).__name__)},
                )
            return res, res.message, {"control": _control_name(res)}
        res = ui_automation.click_control(win, target, allow_destructive=ui_policy.is_destructive(target))
        return res, res.message, {"control": _control_name(res)}

    return _run("UI_CLICK_CONTROL", state, text, source, parse_click, act, action_name="ui_click",
                match_info=match_info)


def _handle_type(state, text, source="voice", match_info=None, **_kw):
    def act(win, parsed):
        drv = _rust_driver()
        if drv is not None:
            blocked = ui_policy.check(win)
            if blocked is not None:
                res = ui_automation.UIResult(False, blocked[1], False, {"error": blocked[0]})
                return res, res.message, {"control": "", "chars": len(parsed["text"]), "replace": parsed["replace"]}
            try:
                out = drv.type_into(str(win.hwnd), parsed["target"] or "", parsed["text"], replace=parsed["replace"])
                ctrl_name = str(out.get("control") or parsed["target"] or "")
                verified = out.get("verified") is True
                res = ui_automation.UIResult(
                    True, f"Typed into {ctrl_name or ui_policy.app_label(win)}.", verified,
                    {"control": {"name": ctrl_name}},
                )
            except Exception as exc:
                code = getattr(exc, "code", type(exc).__name__)
                err_key = "has_text" if code == "value_exists" else code
                res = ui_automation.UIResult(
                    False, f"I couldn't type into {ui_policy.app_label(win)} ({exc}).", False,
                    {"error": err_key},
                )
            speech = res.message
            if res.data.get("error") == "has_text":
                speech += f' Say "replace the text in {parsed["window"]} with ..." if that\'s what you want.'
            return res, speech, {"control": _control_name(res), "chars": len(parsed["text"]),
                                 "replace": parsed["replace"]}
        res = ui_automation.type_into_control(win, parsed["target"], parsed["text"], replace=parsed["replace"])
        speech = res.message
        if res.data.get("error") == "has_text":
            speech += f' Say "replace the text in {parsed["window"]} with ..." if that\'s what you want.'
        return res, speech, {"control": _control_name(res), "chars": len(parsed["text"]),
                             "replace": parsed["replace"]}

    return _run("UI_TYPE_INTO", state, text, source, parse_type, act, action_name="ui_type",
                match_info=match_info)


def _where(win: WindowInfo, match_info: dict[str, Any]) -> str:
    """How the question names the window: "the File Explorer window in
    front" when several are open, since only the front one is acted on."""
    label = ui_policy.app_label(win)
    return f"the {label} window in front" if (match_info or {}).get("same_app", 1) > 1 else label


def _click_prompt(text: str, _match_info: dict[str, Any]) -> str | None:
    parsed = parse_click(text)
    win = _ready_window(parsed)
    if win is None:
        return None
    question = f"Should I click {parsed['target']} in {_where(win, _match_info)}?"
    if ui_policy.is_destructive(parsed["target"]):
        question += " That one might not be undoable."
    return question


def _type_prompt(text: str, _match_info: dict[str, Any]) -> str | None:
    parsed = parse_type(text)
    win = _ready_window(parsed)
    if win is None:
        return None
    app = _where(win, _match_info)
    where = f"the {parsed['target']} in {app}" if parsed["target"] else app
    if parsed["replace"]:
        return f'Should I replace everything in {where} with "{_preview(parsed["text"])}"?'
    return f'Should I type "{_preview(parsed["text"])}" into {where}?'


def _handle_report(state, text, **_kw):
    journal = getattr(state, "journal", None)
    rows = ui_report.report(journal) if journal is not None else []
    return ActionResult(intent="UI_REPORT", speech=ui_report.describe(rows))


def register_ui_intents() -> None:
    REGISTRY.register(Intent(
        name="UI_REPORT", description="How working inside your apps has gone lately",
        risk=Risk.LOW, priority=PRIORITY, category="Inside Apps",
        matcher=lambda t: any(p in t for p in ("inside apps report", "ui report", "how have you done inside",
                                               "how did you do inside")),
        handler=_handle_report))
    REGISTRY.register(Intent(
        name="UI_LIST_CONTROLS", description="List what you can click in an app window",
        risk=Risk.LOW, priority=PRIORITY, category="Inside Apps",
        matcher=_matcher(parse_list), handler=_handle_list))
    REGISTRY.register(Intent(
        name="UI_READ_CONTROL", description="Read a field or the text in an app window",
        risk=Risk.LOW, priority=PRIORITY, category="Inside Apps",
        matcher=_matcher(parse_read), handler=_handle_read))
    REGISTRY.register(Intent(
        name="UI_CLICK_CONTROL", description="Click a button or item inside an app window",
        risk=Risk.MEDIUM, priority=PRIORITY, category="Inside Apps",
        matcher=_matcher(parse_click), handler=_handle_click,
        confirm_voice=True, confirm_prompt=_click_prompt))
    REGISTRY.register(Intent(
        name="UI_TYPE_INTO", description="Type text into an app window",
        risk=Risk.MEDIUM, priority=PRIORITY, category="Inside Apps",
        matcher=_matcher(parse_type), handler=_handle_type,
        confirm_voice=True, confirm_prompt=_type_prompt))
