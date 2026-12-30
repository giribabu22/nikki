"""Contextual open-window / open-tab search and suggested actions (daily tools)."""
from __future__ import annotations

import os
import re
import time
from typing import Any, Optional

_BROWSER_PROCS = frozenset({"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"})
_CODE_PROCS = frozenset({"code.exe", "cursor.exe", "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "pycharm64.exe"})
_DOCS_PROCS = frozenset({"notepad.exe", "winword.exe", "excel.exe", "powerpnt.exe", "acrobat.exe", "acrord32.exe", "wordpad.exe"})

_KNOWN_SITES = (
    ("youtube music", "YouTube Music"),
    ("youtube", "YouTube"),
    ("amazon", "Amazon"),
    ("flipkart", "Flipkart"),
    ("github", "GitHub"),
    ("gmail", "Gmail"),
    ("stack overflow", "Stack Overflow"),
    ("linkedin", "LinkedIn"),
    ("spotify", "Spotify"),
    ("netflix", "Netflix"),
    ("wikipedia", "Wikipedia"),
)

_FIND_HERE_RE = re.compile(
    r"^(?:please\s+)?(?:search|find|look for)\s+"
    r"(?:(?:(?:in|on)\s+)?(?:this|the|current)\s+(?:page|tab|window|site|website|screen|app)\s+(?:for\s+)?(?P<q1>.+)"
    r"|(?P<q2>.+?)\s+(?:in|on)\s+(?:this|the|current)\s+(?:page|tab|window|site|website|screen|app))$",
    re.IGNORECASE,
)

_WHAT_HERE_RE = re.compile(
    r"^(?:nikki[,!]?\s+)?what\s+can\s+(?:we|you|i)\s+do\s+(?:here|in\s+this\s+(?:window|app|software)|on\s+this\s+(?:page|tab|site|website))\??$",
    re.IGNORECASE,
)


def _foreground_window() -> tuple[int, str, str]:
    try:
        from nikki.perception import win32_windows

        my_pid = os.getpid()
        for win in win32_windows.list_windows(include_minimized=False):
            if getattr(win, "pid", None) == my_pid:
                continue
            proc = (win.process or "").lower()
            title = (win.title or "").strip()
            if not title or title in ("Nikki", "Nikki Hub"):
                continue
            return int(win.hwnd), proc, title
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.active_context:53", _nikki_exc)
    return 0, "", ""


def detect_active(process: str = "", title: str = "") -> tuple[str, str, str]:
    """Return (kind, label, title) for the current non-Nikki window."""
    if not process and not title:
        _hwnd, process, title = _foreground_window()
    proc = (process or "").lower()
    raw_title = (title or "").strip()
    low_title = raw_title.lower()

    if proc in _BROWSER_PROCS:
        for needle, site_name in _KNOWN_SITES:
            if needle in low_title:
                return "browser", site_name, raw_title
        return "browser", "Browser", raw_title
    if proc in _CODE_PROCS:
        name = proc.removesuffix(".exe").replace("windowsterminal", "Terminal").title()
        return "code", name, raw_title
    if proc == "explorer.exe":
        return "files", "File Explorer", raw_title
    if proc in _DOCS_PROCS or low_title.endswith(".pdf"):
        name = proc.removesuffix(".exe").title() if proc else "Document"
        return "docs", name, raw_title
    label = proc.removesuffix(".exe").title() if proc else "Desktop"
    return "app", label, raw_title


def suggest_actions(kind: str, label: str, title: str = "") -> list[tuple[str, str]]:
    """Return [(menu_label, command_or_prefill), ...] for the active window."""
    if kind == "browser":
        items = [
            ("🔍 Search this page…", "prefill:search this page for "),
            ("📄 Summarize this tab", "look at my screen"),
            ("📑 List open tabs", "list browser tabs"),
        ]
        low = label.lower()
        if "youtube" in low:
            items.append(("▶ Pause / Play video", "stop music"))
            items.append(("🔍 Search YouTube…", "prefill:search youtube for "))
        elif "amazon" in low or "flipkart" in low:
            items.append((f"💰 Find cheapest on {label}…", f"prefill:on {low} find the cheapest "))
        elif "github" in low:
            items.append(("🔍 Search GitHub…", "prefill:search github for "))
        return items

    if kind == "code":
        return [
            ("🐛 Explain error on screen", "what is this error?"),
            ("🔍 Search in this window…", "prefill:search this window for "),
            ("📊 Git status", "git status"),
        ]

    if kind == "files":
        return [
            ("🗂 Tidy Downloads", "tidy my downloads"),
            ("📄 Rename PDFs in Downloads by date", "rename the PDFs in Downloads by date"),
            ("🖼 Move screenshots into a folder", "move my screenshots into a folder"),
        ]

    if kind == "docs":
        return [
            (f"📖 Read {label}", f"read {label}"),
            ("🔍 Find in this window…", "prefill:search this window for "),
            (f"⌨️ Type into {label}…", f"prefill:in {label} type "),
        ]

    return [
        ("🔍 Search in this window…", "prefill:search this window for "),
        ("👀 Look at my screen", "look at my screen"),
        ("📋 Read clipboard", "read my clipboard"),
    ]


def suggest_for_current() -> tuple[str, list[tuple[str, str]]]:
    kind, label, title = detect_active()
    return label, suggest_actions(kind, label, title)


def parse_find_query(text: str) -> Optional[str]:
    m = _FIND_HERE_RE.match((text or "").strip())
    if not m:
        return None
    q = (m.group("q1") or m.group("q2") or "").strip(" .?!\"'")
    return q or None


def find_in_active_window(query: str, *, focus_hwnd: Optional[int] = None) -> tuple[bool, str]:
    q = str(query or "").strip()
    if not q:
        return False, "What should I search for in this window?"
    hwnd = focus_hwnd
    if hwnd is None:
        hwnd, _proc, _title = _foreground_window()
    from nikki.agent import drivers

    if drivers.native_selected():
        from nikki.automation import window_controller

        return window_controller.find_in_window(int(hwnd or 0), q)
    if hwnd:
        try:
            from nikki.perception import win32_windows

            win32_windows.focus_window(hwnd)
            time.sleep(0.12)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.active_context:161", _nikki_exc)
    try:
        import pyautogui

        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.15)
        pyautogui.write(q, interval=0.01)
        pyautogui.press("enter")
        return True, f"Searching for {q} in this window."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.active_context:171", exc)
        return False, f"Couldn't search in this window ({type(exc).__name__})."


def register(cmd_mod: Any) -> None:
    from nikki.core.intents import ActionResult, Intent, REGISTRY, Risk
    from nikki.interaction import tts

    def _say(text: str) -> None:
        tts.say(text)

    def match_find(text: str):
        q = parse_find_query(text)
        return {"query": q} if q else None

    def handle_find(state, text, match_info=None, **_kw):
        q = (match_info or {}).get("query") or parse_find_query(text) or ""
        ok, msg = find_in_active_window(q)
        _say(msg)
        if ok:
            cmd_mod._action_done(state, "active_find", q)
        return ActionResult(intent="ACTIVE_FIND", ok=ok, speech=msg, data={"for_model": msg})

    def match_what_here(text: str):
        return {} if _WHAT_HERE_RE.match((text or "").strip()) else None

    def handle_what_here(state, text, **_kw):
        label, actions = suggest_for_current()
        names = ", ".join(a[0].split(" ", 1)[-1].rstrip("…") for a in actions[:4])
        msg = f"In {label}, I can: {names}."
        _say(msg)
        return ActionResult(intent="WHAT_CAN_WE_DO_HERE", ok=True, speech=msg, data={"for_model": msg, "actions": actions})

    REGISTRY.register(Intent(
        name="ACTIVE_FIND",
        description="Search or find text inside the currently open browser tab or window",
        risk=Risk.LOW,
        priority=90,
        category="Info & Web",
        matcher=match_find,
        handler=handle_find,
    ))
    REGISTRY.register(Intent(
        name="WHAT_CAN_WE_DO_HERE",
        description="List what Nikki can do in the currently open window, app, or website",
        risk=Risk.LOW,
        priority=90,
        category="Info & Web",
        matcher=match_what_here,
        handler=handle_what_here,
    ))
