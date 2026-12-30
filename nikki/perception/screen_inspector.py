"""Structural screen inspection using Windows APIs and UI Automation.

Inspects:
  - Active foreground window (title, process, class, state)
  - Readable text / buffer from active window (editor code, documents, terminal buffer)
  - Open tabs in active window and open browsers/editors (Chrome, Edge, VS Code, Terminal)
  - All visible top-level windows currently open
  - Terminal-specific content when a terminal is running
  - Actionable UI controls (buttons, inputs, menus)

Provides rich structural screen context so local text-only LLMs (or Nikki's spoken
summarizer) can accurately describe what is on screen when vision models are not
configured or fail.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from nikki.automation import ui_automation, ui_policy
from nikki.automation.ui_automation import UIElementNode
from nikki.core import debug_log
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

TERMINAL_PROCESSES = frozenset({
    "windowsterminal.exe", "powershell.exe", "cmd.exe", "pwsh.exe",
    "conhost.exe", "mintty.exe", "wt.exe", "bash.exe", "wsl.exe",
})

BROWSER_PROCESSES = frozenset({
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
})

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
_ERROR_PATTERNS = [
    re.compile(r"traceback\s+\(most recent call last\):[^\n]*", re.IGNORECASE),
    re.compile(r"(?:syntaxerror|importerror|nameerror|typeerror|valueerror|indexerror|keyerror|filenotfounderror):[^\n]*", re.IGNORECASE),
    re.compile(r"(?:error|failed|exception|fatal|panic):\s+[^\n]*", re.IGNORECASE),
    re.compile(r"exit code [1-9]\d*", re.IGNORECASE),
    re.compile(r"npm err![^\n]*", re.IGNORECASE),
]


def _clean_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text).strip()


def _find_errors(text: str) -> list[str]:
    if not text:
        return []
    errors = []
    for pat in _ERROR_PATTERNS:
        for match in pat.finditer(text):
            line = match.group(0).strip()
            if line and line not in errors:
                errors.append(line[:100])
            if len(errors) >= 3:
                break
    return errors


@dataclass
class ScreenInspection:
    active_window: WindowInfo | None = None
    active_title: str = ""
    active_process: str = ""
    active_app: str = ""
    active_text: str = ""
    active_tabs: list[str] = field(default_factory=list)
    open_windows: list[tuple[str, str]] = field(default_factory=list)
    terminal_info: tuple[str, str] | None = None
    browser_tabs: list[str] = field(default_factory=list)
    controls: list[str] = field(default_factory=list)
    elements: list[UIElementNode] = field(default_factory=list)
    detected_errors: list[str] = field(default_factory=list)
    ocr_text: str = ""

    def find_element(self, name: str, control_type: str | None = None) -> UIElementNode | None:
        """Resolve a structured UI element node by name (and optional control_type)."""
        query = (name or "").strip().lower()
        if not query:
            return None
        want_type = (control_type or "").strip().lower().removesuffix("control")
        exact: list[UIElementNode] = []
        partial: list[UIElementNode] = []
        for el in self.elements:
            if want_type and el.control_type.lower() != want_type:
                continue
            label = (el.name or "").strip().lower()
            if label == query:
                exact.append(el)
            elif query in label:
                partial.append(el)
        for pool in (exact, partial):
            if not pool:
                continue
            with_rect = [el for el in pool if el.rect is not None]
            return with_rect[0] if with_rect else pool[0]
        return None

    def to_model_elements(self) -> list[dict[str, Any]]:
        """Scrubbed structured elements safe to pass to an AI model."""
        out: list[dict[str, Any]] = []
        for el in self.elements:
            safe_name = ui_policy.visible_name(
                {"name": el.name, "control_type": el.control_type},
                self.active_title,
                self.active_process,
            )
            if safe_name is None:
                continue
            out.append({
                "name": safe_name,
                "control_type": el.control_type,
                "automation_id": el.automation_id,
                "rect": list(el.rect) if el.rect is not None else None,
                "enabled": el.enabled,
                "patterns": list(el.patterns),
            })
        return out

    def to_prompt(self, user_question: str) -> str:
        """Structured text prompt for local or cloud LLMs."""
        parts = [
            f'The user asked: "{user_question}".',
            "Here is the current state of their Windows screen detected via Windows controls and UI automation:",
            f'- Active Application: {self.active_app} ({self.active_process})' if self.active_app else "- Active Application: None",
            f'- Active Window Title: "{self.active_title}"' if self.active_title else "",
        ]
        if self.active_tabs:
            parts.append(f'- Open Tabs in Active App: {", ".join(self.active_tabs[:8])}')
        if self.active_text:
            preview = self.active_text[:800].strip()
            parts.append(f'- Visible Text / Editor Content:\n```\n{preview}\n```')
        if self.ocr_text:
            parts.append(f'- On-Screen OCR Text (Offline):\n```\n{self.ocr_text[:700].strip()}\n```')
        if self.terminal_info:
            title, text = self.terminal_info
            parts.append(f'- Terminal ({title}):\n```\n{text[:600]}\n```')
        if self.browser_tabs:
            parts.append(f'- Open Browser Tabs: {", ".join(self.browser_tabs[:6])}')
        if self.open_windows:
            win_list = [f"{app}: {title}" for app, title in self.open_windows[:6]]
            parts.append(f'- Other Open Windows: {"; ".join(win_list)}')
        if self.controls:
            parts.append(f'- Visible Controls: {", ".join(self.controls[:10])}')
        elif self.elements:
            el_labels = [f"{el.control_type}: {el.name}" for el in self.elements[:10] if el.name]
            if el_labels:
                parts.append(f'- Visible Controls: {", ".join(el_labels)}')
        if self.detected_errors:
            parts.append(f'- Potential Errors Detected on Screen: {"; ".join(self.detected_errors)}')
        parts.append(
            "Instructions: Answer the user's question directly, accurately, and naturally in 1-3 spoken sentences as Nikki. "
            "Mention the specific active window, open tabs, or terminal content that answers their question. "
            "Do not read raw code or unformatted text blocks aloud."
        )
        return "\n".join(p for p in parts if p)

    def to_spoken_summary(self, user_question: str) -> str:
        """Deterministic spoken fallback when LLM is unavailable or offline."""
        q = user_question.lower()

        if any(w in q for w in ("terminal", "console", "powershell", "cmd")):
            if self.terminal_info:
                title, text = self.terminal_info
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                last_line = lines[-1] if lines else "waiting for input"
                return f"In your terminal ({title}), the latest output shows: {last_line[:80]}."
            return "I don't see any open terminal windows right now."

        if "tab" in q:
            all_tabs = list(dict.fromkeys(self.active_tabs + self.browser_tabs))
            if all_tabs:
                return f"You have tabs open for: {', '.join(all_tabs[:5])}."
            return "I don't see any open tabs in your active window or browser right now."

        if any(w in q for w in ("error", "bug", "traceback", "issue", "fail", "wrong")):
            if self.detected_errors:
                return f"I see an error on your screen: {self.detected_errors[0]}."
            if self.terminal_info:
                return f"Checking your terminal ({self.terminal_info[0]}): the latest output is {self.terminal_info[1][:100]}."

        if not self.active_app and not self.open_windows:
            return "I looked at your screen, but I don't see any active application windows in front right now."

        app_desc = self.active_app or "your application"
        title_desc = f" ({self.active_title})" if self.active_title else ""
        summary = f"You're currently in {app_desc}{title_desc}."

        if self.active_tabs and len(self.active_tabs) > 1:
            summary += f" You have tabs open including {', '.join(self.active_tabs[:3])}."
        elif self.browser_tabs:
            summary += f" You also have browser tabs open for {', '.join(self.browser_tabs[:3])}."
        elif self.terminal_info:
            summary += f" Your terminal ({self.terminal_info[0]}) is open in the background."
        elif self.open_windows:
            other_apps = list(dict.fromkeys(app for app, _ in self.open_windows if app != self.active_app))[:3]
            if other_apps:
                summary += f" In the background, you have {', '.join(other_apps)} open."

        return summary


def get_foreground_window() -> WindowInfo | None:
    """The focused window, or the topmost work window if Nikki or Shell has focus."""
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            win = win32_windows.window_info(hwnd)
            if win and win.pid != os.getpid() and win.class_name not in win32_windows._SHELL_CLASSES:
                return win
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("perception.screen_inspector:217", _nikki_exc)

    all_wins = win32_windows.list_windows(include_minimized=False)
    return all_wins[0] if all_wins else None


def inspect_screen() -> ScreenInspection:
    """Inspects the desktop state: active window, tabs, terminal, and controls."""
    try:
        all_wins = win32_windows.list_windows(include_minimized=False)
    except Exception as exc:
        debug_log.log("screen_inspector", action="list_windows", error=type(exc).__name__)
        all_wins = []

    active_win = get_foreground_window()
    active_title = active_win.title if active_win else ""
    active_proc = active_win.process if active_win else ""
    active_app = ui_policy.app_label(active_win) if active_win else ""

    open_windows = [
        (ui_policy.app_label(w), w.title)
        for w in all_wins
        if w.hwnd != (active_win.hwnd if active_win else 0) and w.title.strip()
    ]

    active_text = ""
    active_tabs: list[str] = []
    controls: list[str] = []
    elements: list[UIElementNode] = []
    terminal_info: tuple[str, str] | None = None
    browser_tabs: list[str] = []
    all_text_for_errors = [active_title]

    if active_win and ui_automation.available():
        try:
            res = ui_automation.inspect_window(active_win)
            if res.ok and res.data:
                active_tabs = res.data.get("tabs", [])
                active_text = res.data.get("text", "")
                controls = res.data.get("controls", [])
                for raw_el in res.data.get("elements", []) or []:
                    if isinstance(raw_el, UIElementNode):
                        elements.append(raw_el)
                    elif isinstance(raw_el, dict):
                        raw_rect = raw_el.get("rect")
                        rect = (
                            (int(raw_rect[0]), int(raw_rect[1]), int(raw_rect[2]), int(raw_rect[3]))
                            if isinstance(raw_rect, (list, tuple)) and len(raw_rect) == 4
                            else None
                        )
                        elements.append(
                            UIElementNode(
                                name=str(raw_el.get("name") or ""),
                                control_type=str(raw_el.get("control_type") or ""),
                                automation_id=str(raw_el.get("automation_id") or ""),
                                rect=rect,
                                enabled=bool(raw_el.get("enabled", True)),
                                patterns=tuple(str(p) for p in (raw_el.get("patterns") or ())),
                            )
                        )
                if active_text:
                    all_text_for_errors.append(active_text)
        except Exception as exc:
            debug_log.log("screen_inspector", action="inspect_active", error=type(exc).__name__)

    terminal_win = None
    if active_win and active_win.process in TERMINAL_PROCESSES:
        terminal_win = active_win
    else:
        for w in all_wins:
            if w.process in TERMINAL_PROCESSES:
                terminal_win = w
                break

    if terminal_win and ui_automation.available():
        try:
            term_text = active_text if terminal_win == active_win else ""
            if not term_text:
                res = ui_automation.inspect_window(terminal_win)
                if res.ok and res.data:
                    term_text = res.data.get("text", "")

            term_clean = _clean_ansi(term_text)
            lines = [line.strip() for line in term_clean.splitlines() if line.strip()]
            recent_lines = "\n".join(lines[-10:]) if lines else "No output recorded."
            terminal_info = (terminal_win.title or "Terminal", recent_lines)
            all_text_for_errors.append(recent_lines)
        except Exception as exc:
            debug_log.log("screen_inspector", action="inspect_terminal", error=type(exc).__name__)

    browser_win = None
    if active_win and active_win.process in BROWSER_PROCESSES:
        browser_win = active_win
    else:
        for w in all_wins:
            if w.process in BROWSER_PROCESSES:
                browser_win = w
                break

    if browser_win and ui_automation.available():
        try:
            if browser_win == active_win and active_tabs:
                browser_tabs = active_tabs
            else:
                res = ui_automation.inspect_window(browser_win)
                if res.ok and res.data:
                    browser_tabs = res.data.get("tabs", [])
        except Exception as exc:
            debug_log.log("screen_inspector", action="inspect_browser", error=type(exc).__name__)

    combined_text = "\n".join(all_text_for_errors)
    detected_errors = _find_errors(combined_text)

    return ScreenInspection(
        active_window=active_win,
        active_title=active_title,
        active_process=active_proc,
        active_app=active_app,
        active_text=active_text,
        active_tabs=active_tabs,
        open_windows=open_windows,
        terminal_info=terminal_info,
        browser_tabs=browser_tabs,
        controls=controls,
        elements=elements,
        detected_errors=detected_errors,
    )
