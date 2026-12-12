from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from nikki.core import audit, debug_log, settings

WINDOW_WAIT_S = 10.0
RETRY_PAUSE_S = 1.0
MAX_STEPS = 3

RETRY = frozenset({"PLAY_MUSIC", "WINDOW_SNAP", "WINDOW_FOCUS", "WINDOW_MAXIMIZE", "WINDOW_MINIMIZE",
                   "WINDOW_RESTORE"})
REMINDER_INTENTS = frozenset({"REMIND_ONESHOT", "REMIND_RECURRING", "TIMER_SET"})
LIST_INTENTS = {"NOTE_ADD": "notes", "TODO_ADD": "todos"}
VOLUME_INTENTS = {"SYSTEM_VOLUME_UP": 1, "SYSTEM_VOLUME_DOWN": -1}
WINDOW_STEPS = frozenset({"WINDOW_SNAP", "WINDOW_FOCUS", "WINDOW_MAXIMIZE", "WINDOW_MINIMIZE", "WINDOW_RESTORE",
                          "WINDOW_CLOSE", "WINDOW_SAVE"})


@dataclass
class StepResult:
    intent: str
    command: str
    status: str
    detail: str = ""


_lock = threading.Lock()
_cancel = threading.Event()
_current: dict = {}


def enabled() -> bool:
    return settings.get_bool("NIKKI_ACTION_CHECKS")


def _say(text: str) -> None:
    from nikki.interaction import tts

    tts.say(text)


def _publish(state: Any, **payload) -> None:
    bus = getattr(state, "bus", None)
    if bus is not None:
        try:
            bus.publish("everyday_steps", **payload)
        except Exception:
            debug_log.log("everyday", action="publish_failed")


def _toast(title: str, text: str = "", tone: str = "purple") -> None:
    try:
        from nikki.ui import ui_toast

        ui_toast.post(title, text, icon="info", tone=tone, ms=5000)
    except Exception:
        pass


_STATUS_WORDS = {"ok": "done", "retried": "done on the second try", "unknown": "done", "unchecked": "done",
                 "asked": "waiting for you", "failed": "didn't work", "rescued": "handed to my browser agent"}


def summary(results: list[StepResult]) -> str:
    return "; ".join(f"{r.command}: {_STATUS_WORDS.get(r.status, r.status)}" for r in results)


def master_volume() -> Optional[float]:
    try:
        from ctypes import POINTER, cast

        import comtypes
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        comtypes.CoInitialize()
        try:
            device = AudioUtilities.GetSpeakers()
            volume = cast(device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
            level = float(volume.GetMasterVolumeLevelScalar())
            del volume, device
            return level
        finally:
            comtypes.CoUninitialize()
    except Exception:
        return None


def _count(state: Any, kind: str) -> Optional[int]:
    try:
        if kind == "reminders":
            return len(state.reminders.pending())
        if kind == "notes":
            return len(state.notes.notes())
        if kind == "todos":
            return len(state.notes.pending_todos())
    except Exception:
        return None
    return None


def _open_question(state: Any) -> bool:
    store = getattr(state, "threads", None)
    try:
        return store is not None and store.active() is not None
    except Exception:
        return False


def snapshot(intent: str, state: Any) -> dict:
    before: dict = {"question": _open_question(state)}
    if intent in REMINDER_INTENTS:
        before["count"] = _count(state, "reminders")
    elif intent in LIST_INTENTS:
        before["count"] = _count(state, LIST_INTENTS[intent])
    elif intent in VOLUME_INTENTS:
        before["volume"] = master_volume()
    elif intent == "BOOK_SEARCH":
        from nikki.automation import web_actions

        web_actions._book_opened = None
    elif intent == "PLAY_MUSIC":
        from nikki.automation import web_actions

        web_actions._play_result = None
    return before


def _wait_for_window(target: str, timeout: float) -> bool:
    from nikki.perception import win32_windows

    deadline = time.monotonic() + timeout
    while True:
        try:
            if win32_windows.find_windows(target):
                return True
        except Exception:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.4)


def verify(intent: str, before: dict, res: Any, state: Any, wait_s: float = WINDOW_WAIT_S) -> tuple[str, str]:
    if res is None:
        return "failed", "no command matched"
    if getattr(res, "intent", "") in ("CONFIRM_REQUIRED", "ASK_USER"):
        return "asked", "waiting for your answer"
    if not before.get("question") and _open_question(state):
        return "asked", "waiting for your answer"
    if getattr(res, "ok", True) is False:
        return "failed", "the action reported a failure"
    if intent == "OPEN_APP":
        target = str(getattr(res, "detail", "") or "").strip()
        if target and not _wait_for_window(target, wait_s):
            return "failed", f"no {target} window appeared"
        return "ok", ""
    if intent == "PLAY_MUSIC":
        from nikki.automation import web_actions

        if web_actions.last_play_result() is False:
            return "failed", ""
        playing = web_actions.music_playing()
        if playing is False:
            return "failed", "the music didn't start"
        return ("ok" if playing else "unknown"), ""
    if intent == "BOOK_SEARCH":
        from nikki.automation import web_actions

        return ("failed", "") if web_actions.last_book_opened() is False else ("ok", "")
    if intent in REMINDER_INTENTS or intent in LIST_INTENTS:
        kind = "reminders" if intent in REMINDER_INTENTS else LIST_INTENTS[intent]
        after = _count(state, kind)
        if before.get("count") is None or after is None:
            return "unknown", ""
        return ("ok", "") if after > before["count"] else ("failed", f"nothing was added to your {kind}")
    if intent in VOLUME_INTENTS:
        time.sleep(0.3)
        start, end = before.get("volume"), master_volume()
        if start is None or end is None:
            return "unknown", ""
        direction = VOLUME_INTENTS[intent]
        at_limit = start >= 0.999 if direction > 0 else start <= 0.001
        if at_limit or (end - start) * direction > 0.001:
            return "ok", ""
        return "failed", "the volume didn't change"
    return "ok", ""


def _rescue_goal(intent: str, command: str) -> Optional[str]:
    if intent == "BOOK_SEARCH":
        at = command.lower().find("book")
        book = command[at + 5:].strip() if at >= 0 else ""
        return f"open the Google Books page for the book {book}" if book else None
    if intent in ("WEB_GOAL", "WEB_SEARCH"):
        cleaned = command.strip()
        return cleaned or None
    return None


def _rescue_file(state: Any, intent: str, command: str, *, goal: str = "") -> tuple[bool, str]:
    from nikki.agent.skills import files_tidy

    target = (goal or "").strip() or ("organize downloads" if intent == "MCP_ORGANIZE_DOWNLOADS" else command.strip())
    if not target or not files_tidy.can_handle(target):
        return False, ""
    ok, msg, _data = files_tidy.run_goal(target, check_permission=True)
    if ok:
        _say(msg)
        return True, msg
    return False, ""


def _rescue(state: Any, intent: str, command: str, *, goal: str = "") -> bool:
    rescued_file, _ = _rescue_file(state, intent, command, goal=goal)
    if rescued_file:
        return True
    goal_text = _rescue_goal(intent, command)
    if goal_text is None:
        return False
    from nikki.agent import control

    if not control.enabled() or control.active_runner() is not None:
        return False
    ok, line = control.start(state, goal_text, kind="interactive")
    if ok:
        _say("That didn't open, so my browser agent will finish it. " + line)
    return ok


def run_task_step(
    state: Any,
    goal: str,
    kind: Optional[str] = None,
    urls: Optional[list[str]] = None,
    *,
    source: str = "voice",
    command: str = "",
) -> StepResult:
    from nikki.agent import control

    goal_text = str(goal or "").strip()
    label = command or goal_text
    if not goal_text:
        return StepResult("AGENT_TASK", label, "failed", "missing task goal")
    ok, line = control.start(state, goal_text, kind=kind or None, urls=urls or None)
    if ok:
        _say(line)
        audit.record("check", "AGENT_TASK", actor=source, risk="low", args={"goal": goal_text[:160]}, outcome="ok")
        debug_log.log("everyday", action="task_started", goal=goal_text[:120], kind=kind or "auto")
        return StepResult("AGENT_TASK", label, "ok", line)
    rescued_file, msg = _rescue_file(state, "AGENT_TASK", label, goal=goal_text)
    if rescued_file:
        audit.record("check", "AGENT_TASK", actor=source, risk="low", args={"goal": goal_text[:160]}, outcome="rescued",
                     detail=msg[:160])
        debug_log.log("everyday", action="file_rescued", goal=goal_text[:120])
        return StepResult("AGENT_TASK", label, "rescued", msg)
    _say(line)
    audit.record("check", "AGENT_TASK", actor=source, risk="low", args={"goal": goal_text[:160]}, outcome="failed",
                 detail=line[:160])
    debug_log.log("everyday", action="task_failed", goal=goal_text[:120], detail=line)
    return StepResult("AGENT_TASK", label, "failed", line)


def _run_file_tidy_step(state: Any, command: str, args: Optional[dict] = None, *, source: str = "voice") -> StepResult:
    from nikki.agent.skills import files_tidy

    target = str((args or {}).get("goal") or command or "").strip()
    ok, msg, _data = files_tidy.run_goal(target, check_permission=True)
    _say(msg)
    status = "ok" if ok else "failed"
    audit.record("check", "FILE_TIDY", actor=source, risk="low", args={"command": target[:160]}, outcome=status,
                 detail=msg[:160])
    debug_log.log("everyday", action="file_tidy", status=status, detail=msg)
    return StepResult("FILE_TIDY", command or target, status, msg)


def dispatch_checked(state: Any, command: str, browser: Any = None, source: str = "voice",
                     dispatch: Optional[Callable[..., Any]] = None, *,
                     intent: str = "", tool: str = "", args: Optional[dict] = None) -> Optional[StepResult]:
    if dispatch is None:
        if tool in ("run_task", "run_web_task") or (intent == "AGENT_TASK" and args and args.get("goal")):
            payload = dict(args or {})
            return run_task_step(
                state,
                str(payload.get("goal") or command),
                kind=str(payload.get("kind") or "").strip().lower() or None,
                urls=payload.get("urls") or None,
                source=source,
                command=command,
            )
        if intent == "FILE_TIDY":
            return _run_file_tidy_step(state, command, args, source=source)

    from nikki.core.intents import REGISTRY

    matched = REGISTRY.match(command)
    if matched is None:
        return None
    intent_name = matched[0].name
    run = dispatch or REGISTRY.dispatch
    if not enabled():
        res = run(state, command, browser=browser, source=source)
        return None if res is None else StepResult(intent_name, command, "unchecked")
    before = snapshot(intent_name, state)
    res = run(state, command, browser=browser, source=source)
    if res is None:
        return None
    status, detail = verify(intent_name, before, res, state)
    handler_thought_ok = getattr(res, "ok", True) is not False
    if status == "failed" and intent_name in RETRY and detail:
        time.sleep(RETRY_PAUSE_S)
        before = snapshot(intent_name, state)
        res = run(state, command, browser=browser, source=source)
        status, detail = verify(intent_name, before, res, state)
        handler_thought_ok = res is not None and getattr(res, "ok", True) is not False
        if status != "failed":
            status = "retried"
    if status == "failed" and _rescue(state, intent_name, command):
        status = "rescued"
    elif status == "failed" and handler_thought_ok and detail:
        _say(f"That didn't work: {detail}.")
    audit.record("check", intent_name, actor=source, risk="low", args={"command": command[:160]}, outcome=status,
                 detail=detail or None)
    debug_log.log("everyday", action="checked", intent=intent_name, status=status, detail=detail)
    return StepResult(intent_name, command, status, detail)


def cancel() -> bool:
    with _lock:
        running = bool(_current)
    if running:
        _cancel.set()
    return running


def status_line() -> Optional[str]:
    with _lock:
        if not _current:
            return None
        steps, index = _current["steps"], _current["index"]
    return f"I'm on step {index + 1} of {len(steps)}: {steps[index]}."


def _normalize_step(step: Any) -> tuple[str, str, str, dict]:
    if isinstance(step, dict):
        args = dict(step.get("args") or {})
        intent = str(step.get("intent") or "")
        command = str(step.get("command") or args.get("goal") or "")
        tool = str(step.get("tool") or "")
        if tool in ("run_task", "run_web_task") and not intent:
            intent = "AGENT_TASK"
        return intent, command, tool, args
    if isinstance(step, (tuple, list)):
        intent = str(step[0]) if len(step) > 0 else ""
        command = str(step[1]) if len(step) > 1 else ""
        payload = step[2] if len(step) > 2 and isinstance(step[2], dict) else {}
        return intent, command, str(payload.get("tool") or ""), dict(payload.get("args") or {})
    intent = str(getattr(step, "intent", "") or "")
    command = str(getattr(step, "command", "") or "")
    tool = str(getattr(step, "tool", "") or "")
    args = dict(getattr(step, "args", None) or {})
    return intent, command, tool, args


def _step_payload(intent: str, command: str, tool: str, args: dict) -> dict[str, Any]:
    return {
        "action": "run",
        "intent": intent,
        "command": command,
        "tool": tool,
        "args": dict(args or {}),
    }


def _attach_remaining_to_confirm(state: Any, remaining: list[tuple[str, str, str, dict]]) -> bool:
    store = getattr(state, "threads", None)
    if store is None or not hasattr(store, "active"):
        return False
    try:
        active = store.active()
    except Exception:
        return False
    if active is None or getattr(active, "kind", "") != "confirm":
        return False
    ctx = getattr(active, "context", None)
    if not isinstance(ctx, dict):
        return False
    ctx.setdefault("remaining_steps", [_step_payload(*s) for s in remaining])
    return True


_RESCUABLE_DOMAINS = frozenset({"web", "files", "apps", "hybrid"})
_RESCUABLE_INTENTS = frozenset({"BOOK_SEARCH", "WEB_GOAL", "WEB_SEARCH", "AGENT_TASK", "MCP_ORGANIZE_DOWNLOADS", "FILE_TIDY"})


def _step_goal_text(intent: str, command: str, tool: str, args: dict) -> str:
    if tool in ("run_task", "run_web_task") and args.get("goal"):
        return str(args["goal"]).strip()
    return command.strip()


def _escalate_workflow(
    state: Any,
    remaining: list[tuple[str, str, str, dict]],
    failed_result: StepResult,
    source: str,
) -> bool:
    if len(remaining) < 2 or failed_result.status != "failed":
        return False
    from nikki.agent import control, goals

    failed_intent, failed_cmd, failed_tool, failed_args = remaining[0]
    failed_text = _step_goal_text(failed_intent, failed_cmd, failed_tool, failed_args)
    failed_domain = goals.parse(failed_text).domain
    if failed_domain not in _RESCUABLE_DOMAINS and failed_intent not in (_RESCUABLE_INTENTS | WINDOW_STEPS | {"OPEN_APP"}):
        return False

    parts = [_step_goal_text(i, c, t, a) for i, c, t, a in remaining]
    parts = [p for p in parts if p]
    if not parts:
        return False
    combined_goal = "; then ".join(parts)

    if control.active_runner() is not None:
        return False
    ok_perm, _perm, _refusal = control._check_permission(combined_goal)
    if not ok_perm:
        return False
    ok, line = control.start(state, combined_goal)
    if not ok:
        return False
    failed_result.status = "rescued"
    failed_result.detail = line
    _say(f"That step didn't finish, so my task runner will handle the rest. {line}")
    audit.record("check", failed_intent or "WORKFLOW", actor=source, risk="low",
                 args={"goal": combined_goal[:160]}, outcome="rescued")
    debug_log.log("everyday", action="workflow_escalated", goal=combined_goal[:120])
    return True


def run_steps(state: Any, steps: list[Any], browser: Any = None, source: str = "voice",
              dispatch: Optional[Callable[..., Any]] = None) -> list[StepResult]:
    global _current
    normalized = [_normalize_step(s) for s in steps[:MAX_STEPS]]
    commands_only = [command for _intent, command, _tool, _args in normalized]
    results: list[StepResult] = []
    _cancel.clear()
    with _lock:
        _current = {"steps": commands_only, "index": 0}
    many = len(normalized) > 1
    if many:
        _publish(state, type="started", steps=commands_only)
    try:
        for i, (intent, command, tool, args) in enumerate(normalized):
            with _lock:
                _current["index"] = i
            rest = commands_only[i + 1:]
            if _cancel.is_set():
                _say(f"Stopped before: {', '.join(commands_only[i:])}.")
                break
            if many:
                _publish(state, type="step", index=i, total=len(normalized), command=command)
                _toast(f"Step {i + 1} of {len(normalized)}", command)
            if i > 0 and intent in WINDOW_STEPS and normalized[i - 1][0] == "OPEN_APP":
                _wait_for_window(_window_target(command), WINDOW_WAIT_S)
            result = dispatch_checked(
                state, command, browser=browser, source=source, dispatch=dispatch,
                intent=intent, tool=tool, args=args,
            )
            if result is None:
                result = StepResult(intent, command, "failed", "no command matched")
            results.append(result)
            if result.status == "failed" and rest:
                if _escalate_workflow(state, normalized[i:], result, source):
                    break
                _say(f"So I stopped before: {', '.join(rest)}.")
                break
            if result.status == "asked" and rest:
                if not _attach_remaining_to_confirm(state, normalized[i + 1:]):
                    _say(f"After you answer, ask me again for: {', '.join(rest)}.")
                break
    finally:
        with _lock:
            _current = {}
        if many:
            _publish(state, type="finished", results=[r.status for r in results])
            if results:
                failed = any(r.status == "failed" for r in results)
                _toast("Some steps didn't work" if failed else "All steps done", summary(results),
                       tone="red" if failed else "green")
    return results


def _window_target(command: str) -> str:
    words = command.lower().split()
    for verb in ("snap", "maximize", "minimize", "restore", "switch", "close", "save", "focus"):
        if words and words[0] == verb:
            words = words[1:]
    if words and words[0] == "to":
        words = words[1:]
    stop = {"to", "in", "the"}
    picked = []
    for w in words:
        if w in stop:
            break
        picked.append(w)
    return " ".join(picked)
