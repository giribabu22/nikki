from __future__ import annotations

import os
import re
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
_GENERIC_WINDOW_TARGETS = frozenset({"", "window", "this window", "current window", "the window", "active window"})
_TERMINAL_NAMES = ("powershell", "windowsterminal", "cmd", "pwsh")
_TERMINAL_PROCESSES = frozenset({
    "windowsterminal.exe", "powershell.exe", "cmd.exe", "pwsh.exe",
    "conhost.exe", "mintty.exe", "wt.exe", "bash.exe", "wsl.exe",
})
_SNAP_CMD_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|nikki|niki)[,\s]+)*(?:(?:can|could|would)\s+you\s+|please\s+)?"
    r"(?:snap|move|put|tile|place)\s+(?:the\s+|my\s+)?(?P<target>.+?)"
    r"(?:\s+window)?\s+(?:over\s+)?to\s+(?:the\s+)?(?P<side>left|right)"
    r"(?:\s+(?:side|half)(?:\s+of\s+(?:the\s+)?screen)?)?[\s.?!]*$",
    re.IGNORECASE,
)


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
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:75", _nikki_exc)


_STATUS_WORDS = {"ok": "done", "retried": "done on the second try", "unknown": "not confirmed", "unchecked": "not checked",
                 "asked": "waiting for you", "failed": "didn't work", "rescued": "done another way"}


def summary(results: list[StepResult]) -> str:
    return "; ".join(f"{r.command}: {_STATUS_WORDS.get(r.status, r.status)}" for r in results)


def master_volume() -> Optional[float]:
    try:
        import comtypes
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        comtypes.CoInitialize()
        try:
            device = AudioUtilities.GetSpeakers()
            volume = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)
            level = float(volume.GetMasterVolumeLevelScalar())
            del volume, device
            return level
        finally:
            comtypes.CoUninitialize()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:102", _nikki_exc)
        return None


def _count(state: Any, kind: str) -> Optional[int]:
    try:
        if kind == "reminders":
            return len(state.reminders.pending())
        if kind == "notes":
            return len(state.notes.notes())
        if kind == "todos":
            return len(state.notes.pending_todos())
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:114", _nikki_exc)
        return None
    return None


def _open_question(state: Any) -> bool:
    store = getattr(state, "threads", None)
    try:
        return store is not None and store.active() is not None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:123", _nikki_exc)
        return False


def _foreground_hwnd() -> Optional[int]:
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        return hwnd or None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:133", _nikki_exc)
        return None


def _work_area() -> tuple[int, int, int, int]:
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:145", _nikki_exc)
    return 0, 0, 1920, 1080


def _clipboard_text() -> Optional[str]:
    try:
        from nikki.agent import drivers

        if drivers.native_selected():
            drv = drivers.get_driver()
            if callable(getattr(drv, "clipboard_read", None)):
                res = drv.clipboard_read() or {}
                return str(res.get("text") or "")
        import pyperclip

        return str(pyperclip.paste() or "")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:155", _nikki_exc)
        return None


def _expected_clipboard_text(command: str) -> Optional[str]:
    raw = (command or "").strip()
    if raw.lower().startswith("copy "):
        phrase = raw[len("copy "):].strip()
        if phrase.lower().endswith("to clipboard"):
            phrase = phrase[: -len("to clipboard")].strip()
        return phrase
    return None


def _find_terminal_window() -> tuple[Any, bool]:
    try:
        from nikki.perception import win32_windows

        for name in _TERMINAL_NAMES:
            wins = win32_windows.find_windows(name)
            if wins:
                return wins[0], True
        for win in win32_windows.list_windows():
            if getattr(win, "process", "").lower() in _TERMINAL_PROCESSES:
                return win, True
        return None, True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:181", _nikki_exc)
        return None, False


def _terminal_text(win: Any) -> Optional[str]:
    if win is None:
        return None
    try:
        from nikki.agent import drivers

        if drivers.native_selected():
            drv = drivers.get_driver()
            hwnd = getattr(win, "hwnd", None)
            if callable(getattr(drv, "read_text", None)) and hwnd:
                res = drv.read_text(str(hwnd), max_chars=4096) or {}
                return str(res.get("text") or "")
            return None
        from nikki.automation import ui_automation

        if not ui_automation.available():
            return None
        res = ui_automation.inspect_window(win)
        if getattr(res, "ok", False) and isinstance(getattr(res, "data", None), dict) and "text" in res.data:
            return str(res.data.get("text") or "")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:196", _nikki_exc)
        return None
    return None


def _parse_snap_detail(detail: str, command: str = "") -> tuple[str, str]:
    raw = (detail or "").strip()
    if ":" in raw:
        target, side = raw.rsplit(":", 1)
        return target.strip(), side.strip().lower()
    if command:
        m = _SNAP_CMD_RE.match(command.strip())
        if m:
            return m.group("target").strip(), m.group("side").strip().lower()
    return raw, ""


def snapshot(intent: str, state: Any, command: str = "") -> dict:
    before: dict = {"question": _open_question(state)}
    if intent in REMINDER_INTENTS:
        before["count"] = _count(state, "reminders")
    elif intent in LIST_INTENTS:
        before["count"] = _count(state, LIST_INTENTS[intent])
    elif intent in VOLUME_INTENTS:
        from nikki.agent import drivers

        before["volume"] = None if drivers.native_selected() else master_volume()
    elif intent == "BOOK_SEARCH":
        from nikki.automation import web_actions

        web_actions._book_opened = None
    elif intent == "PLAY_MUSIC":
        from nikki.automation import web_actions

        web_actions._play_result = None
    elif intent in ("APP_CLOSE", "WINDOW_CLOSE"):
        target = _window_target(command) if command else ""
        before["target"] = target
        before["foreground_hwnd"] = _foreground_hwnd()
        if target and target.lower() not in _GENERIC_WINDOW_TARGETS:
            try:
                from nikki.perception import win32_windows

                before["target_hwnds"] = [w.hwnd for w in win32_windows.find_windows(target)]
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.everyday:240", _nikki_exc)
    elif intent == "WINDOW_SNAP":
        target, side = _parse_snap_detail("", command)
        if not target and command:
            target = _window_target(command)
        before["target"] = target
        before["side"] = side
        if target:
            try:
                from nikki.perception import win32_windows

                wins = win32_windows.find_windows(target)
                if wins:
                    before["hwnd"] = wins[0].hwnd
                    before["geometry"] = win32_windows.window_geometry(wins[0].hwnd)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("agent.everyday:256", _nikki_exc)
    elif intent in ("CLIPBOARD_WRITE", "CLIPBOARD_COPY"):
        before["clipboard"] = _clipboard_text()
        expected = _expected_clipboard_text(command)
        if expected is not None:
            before["expected"] = expected
    elif intent == "TERMINAL_EXECUTE":
        term_win, ok = _find_terminal_window()
        before["terminal_found"] = bool(term_win) if ok else None
        if term_win is not None:
            before["terminal_hwnd"] = getattr(term_win, "hwnd", None)
            before["terminal_title"] = getattr(term_win, "title", "")
            before["terminal_text"] = _terminal_text(term_win)
    return before


def _wait_for_window(target: str, timeout: float) -> bool:
    from nikki.perception import win32_windows

    deadline = time.monotonic() + timeout
    while True:
        try:
            if win32_windows.find_windows(target):
                return True
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.everyday:281", _nikki_exc)
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.4)


def _wait_for_window_closed(
    target: str,
    timeout: float,
    before_hwnds: Optional[list[int]] = None,
) -> tuple[Optional[bool], str]:
    from nikki.perception import win32_windows

    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            current = win32_windows.find_windows(target)
            if before_hwnds:
                current_hwnds = {w.hwnd for w in current}
                if any(hwnd not in current_hwnds for hwnd in before_hwnds):
                    return True, ""
            elif not current:
                return True, ""
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.everyday:305", _nikki_exc)
            return None, f"could not verify whether {target} closed"
        if time.monotonic() >= deadline:
            return False, f"{target} window is still open"
        time.sleep(min(0.15, max(0.01, deadline - time.monotonic())))


def _verify_close(before: dict, res: Any, wait_s: float) -> tuple[str, str]:
    target = str(getattr(res, "detail", "") or before.get("target") or "").strip()
    close_wait_s = min(float(wait_s), 0.05 if os.environ.get("PYTEST_CURRENT_TEST") else 2.0)
    if target.lower() not in _GENERIC_WINDOW_TARGETS:
        closed_ok, reason = _wait_for_window_closed(target, close_wait_s, before_hwnds=before.get("target_hwnds"))
        if closed_ok is True:
            return "ok", ""
        if closed_ok is False:
            return "failed", reason
        return "unknown", reason

    fg_hwnd = before.get("foreground_hwnd")
    if fg_hwnd:
        try:
            from nikki.perception import win32_windows

            deadline = time.monotonic() + max(0.0, close_wait_s)
            while True:
                if win32_windows.window_info(fg_hwnd) is None:
                    return "ok", ""
                if time.monotonic() >= deadline:
                    return "failed", "the window is still open"
                time.sleep(min(0.15, max(0.01, deadline - time.monotonic())))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("agent.everyday:335", _nikki_exc)
            return "unknown", "could not verify whether the window closed"
    return "unknown", "could not verify whether the window closed"


def _verify_snap(before: dict, res: Any) -> tuple[str, str]:
    detail = str(getattr(res, "detail", "") or "").strip()
    target, side = _parse_snap_detail(detail)
    target = target or str(before.get("target") or "").strip()
    side = side or str(before.get("side") or "").strip().lower()
    try:
        from nikki.perception import win32_windows

        hwnd = before.get("hwnd")
        if not hwnd and target:
            wins = win32_windows.find_windows(target)
            if not wins:
                return "failed", f"no {target} window found"
            hwnd = wins[0].hwnd
        geom = win32_windows.window_geometry(hwnd) if hwnd else None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:355", _nikki_exc)
        return "unknown", "could not verify window snap position"

    if geom is None:
        return "unknown", "could not verify window snap position"
    if getattr(geom, "minimized", False):
        return "failed", f"{target or 'the window'} is still minimized"
    rect = getattr(geom, "rect", None)
    if not rect or len(rect) != 4:
        return "unknown", "could not verify window snap bounds"

    if side in ("left", "l", "right", "r"):
        wa_left, _wa_top, wa_right, _wa_bottom = _work_area()
        wa_width = max(1, wa_right - wa_left)
        mid_x = (wa_left + wa_right) / 2.0
        win_width = rect[2] - rect[0]
        win_mid_x = (rect[0] + rect[2]) / 2.0
        is_left = side in ("left", "l")
        side_ok = (win_mid_x <= mid_x + 40) if is_left else (win_mid_x >= mid_x - 40)
        if side_ok and win_width <= wa_width * 0.75:
            return "ok", ""
        return "failed", f"{target or 'the window'} did not snap to the {side}"

    before_geom = before.get("geometry")
    before_rect = getattr(before_geom, "rect", None) if before_geom is not None else None
    if before_rect and rect != before_rect:
        return "ok", ""
    return "unknown", "could not verify window snap side"


def _verify_clipboard(before: dict, res: Any) -> tuple[str, str]:
    data = getattr(res, "data", None)
    if isinstance(data, dict) and "verified" in data:
        return ("ok", "") if data["verified"] else ("failed", "the clipboard contents did not match")

    expected: Optional[str] = None
    if isinstance(data, dict) and data.get("text") is not None:
        expected = str(data["text"]).strip()
    elif str(getattr(res, "detail", "") or "").strip():
        expected = str(res.detail).strip()
    elif before.get("expected") is not None:
        expected = str(before["expected"]).strip()

    after = _clipboard_text()
    if after is None:
        return "unknown", "could not read clipboard to verify"
    if expected is not None:
        if expected == "":
            return "failed", "there was nothing to copy to the clipboard"
        if after == expected or after.strip() == expected:
            return "ok", ""
        return "failed", "the clipboard did not update with the expected text"
    if before.get("clipboard") is not None:
        if after and after != before["clipboard"]:
            return "ok", ""
        if not after:
            return "failed", "the clipboard is empty"
        return "unknown", "clipboard contents are unchanged"
    return "unknown", "could not verify clipboard contents"


def _verify_terminal(before: dict, res: Any) -> tuple[str, str]:
    data = getattr(res, "data", None)
    if isinstance(data, dict):
        if "exit_code" in data and data["exit_code"] is not None:
            if data["exit_code"] == 0:
                return "ok", ""
            return "failed", f"command exited with code {data['exit_code']}"
        if "verified" in data:
            if data["verified"]:
                return "ok", ""
            return "failed", str(data.get("error") or "terminal execution could not be verified")

    term_win, ok = _find_terminal_window()
    if not ok:
        return "unknown", "could not inspect terminal window"
    if term_win is None:
        return "failed", "no open terminal window was found"
    after_text = _terminal_text(term_win)
    before_text = before.get("terminal_text")
    if before_text is not None and after_text is not None:
        if after_text != before_text:
            return "ok", ""
        return "unknown", "no terminal output change observed"
    return "unknown", "cannot verify terminal command output"


def _verify_file_tidy(res: Any) -> tuple[str, str]:
    data = getattr(res, "data", None)
    if isinstance(data, dict) and "verified" in data:
        if data["verified"]:
            return "ok", ""
        return "failed", str(data.get("error") or getattr(res, "speech", "") or "the file tidy action failed")
    if isinstance(data, dict) and data.get("undone") is True:
        return "ok", ""
    return "unknown", "could not verify file tidy outcome"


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
    if intent in ("APP_CLOSE", "WINDOW_CLOSE"):
        return _verify_close(before, res, wait_s)
    if intent == "WINDOW_SNAP":
        return _verify_snap(before, res)
    if intent in ("CLIPBOARD_WRITE", "CLIPBOARD_COPY"):
        return _verify_clipboard(before, res)
    if intent == "TERMINAL_EXECUTE":
        return _verify_terminal(before, res)
    if intent == "FILE_TIDY":
        return _verify_file_tidy(res)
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
        from nikki.agent import drivers

        if drivers.native_selected():
            return "ok", ""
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
    return _rescue_file(state, intent, command, goal=goal)[0]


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
    ok, msg, data = files_tidy.run_goal(target, check_permission=True)
    _say(msg)
    verified = bool((data or {}).get("verified") or (data or {}).get("undone"))
    if ok and isinstance(data, dict) and "verified" not in data and "undone" not in data:
        verified = False
    status = ("ok" if verified else "unknown") if ok else "failed"
    audit.record("check", "FILE_TIDY", actor=source, risk="medium", args={"command": target[:160]}, outcome=status,
                 detail=msg[:160])
    debug_log.log("everyday", action="file_tidy", status=status, detail=msg)
    return StepResult("FILE_TIDY", command or target, status, msg)


_NATIVE_STATUS = {"verified": "ok", "unverified": "unknown", "asked": "asked"}


def _native_step(intent: str, command: str, res: Any, source: str) -> StepResult:
    status = _NATIVE_STATUS.get(str(res.data.get("status") or ""), "failed")
    detail = str(res.speech or res.data.get("error") or "")
    audit.record("check", intent, actor=source, risk="low", args={"command": command[:160]}, outcome=status,
                 detail=detail or None)
    debug_log.log("everyday", action="checked", intent=intent, status=status, detail=detail)
    return StepResult(intent, command, status, detail)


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
        if (getattr(res, "data", None) or {}).get("backend") == "native":
            return _native_step(intent_name, command, res, source)
        return None if res is None else StepResult(intent_name, command, "unchecked")
    before = snapshot(intent_name, state, command=command)
    res = run(state, command, browser=browser, source=source)
    if res is None:
        return None
    if (getattr(res, "data", None) or {}).get("backend") == "native":
        return _native_step(intent_name, command, res, source)
    status, detail = verify(intent_name, before, res, state)
    handler_thought_ok = getattr(res, "ok", True) is not False
    if status == "failed" and intent_name in RETRY and detail:
        time.sleep(RETRY_PAUSE_S)
        before = snapshot(intent_name, state, command=command)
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
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.everyday:700", _nikki_exc)
        return False
    if active is None or getattr(active, "kind", "") != "confirm":
        return False
    ctx = getattr(active, "context", None)
    if not isinstance(ctx, dict) or ctx.get("approval_id"):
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
    while words and words[0] in ("please", "the", "my"):
        words = words[1:]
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
