"""What Nikki says while a web task runs: milestones only, never a
running commentary, plus whatever the agent puts on screen as guidance,
read once. The approval question is spoken by the voice presenter
(approvals.py), so it isn't repeated here; "done" is said only for a
VERIFIED task (verifier.speech_for)."""
from __future__ import annotations

import re
import threading
from typing import Callable, Optional

from nikki.agent.verifier import speech_for

_NUMBERS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}
_FOUND = re.compile(r"I found (\d+) results?")
_FILL_TOOLS = ("browser_fill", "browser_select")


_CITATION = re.compile(r"\s*\[\d+(?:,\s*\d+)*\]")


def for_speech(summary: str) -> str:
    text = str(summary or "").split("\n\nSources:", 1)[0]
    return _CITATION.sub("", text).strip()


def finish_line(event: dict) -> str:
    status = str(event.get("status") or "")
    verdict = event.get("verdict")
    summary = for_speech(str(event.get("summary") or ""))
    line = speech_for(status, verdict, "" if status == "completed" else summary)
    if status == "completed" and summary:
        short = summary if len(summary) <= 300 else summary[:297].rsplit(" ", 1)[0] + "…"
        return f"{line} {short}"
    return line


def chip_text(view: Optional[dict], progress: str = "") -> str:
    if not view or not view.get("status"):
        return ""
    status = view["status"]
    if status == "waiting_approval":
        return "Waiting for your OK"
    if status == "paused":
        reason = str(view.get("reason") or "").strip()
        return f"Paused — {reason}" if reason else "Paused"
    if status in ("planning", "created"):
        return "Getting started…"
    if status == "verifying":
        return "Checking the result…"
    if status == "cancelled" and view.get("verdict") == "asked":
        return "Waiting for your answer"
    if status in ("completed", "failed", "cancelled"):
        return {"completed": "Done", "failed": "Stopped", "cancelled": "Cancelled"}[status]
    if progress:
        return progress
    steps = view.get("steps") or []
    if not steps:
        return "Working…"
    last = str(steps[-1].get("summary") or "").strip()
    text = f"Step {view.get('step_count', len(steps))} of {view.get('budget') or '?'}: {last}"
    return text if len(text) <= 70 else text[:69] + "…"


class MilestoneSpeaker:
    def __init__(self, say: Callable[[str], object]) -> None:
        self._say = say
        self._lock = threading.Lock()
        self._task: Optional[str] = None
        self._opened = False
        self._fills = 0
        self._told_fill = False
        self._shown: set[str] = set()
        self.progress = ""

    def _reset(self, task_id: Optional[str]) -> None:
        self._task = task_id
        self._opened = False
        self._fills = 0
        self._told_fill = False
        self._shown = set()
        self.progress = ""

    def __call__(self, event: dict) -> None:
        with self._lock:
            line = self._line_for(event)
        if line:
            self._say(line)

    def _line_for(self, event: dict) -> str:
        if event.get("task_id") != self._task:
            self._reset(event.get("task_id"))
        kind = event.get("type")
        if kind == "progress":
            self.progress = str(event.get("text") or "")
            m = _FOUND.search(self.progress)
            if m:
                n = int(m.group(1))
                return f"I found {_NUMBERS.get(n, str(n))} result{'s' if n != 1 else ''}."
            return ""
        if kind == "step":
            tool = event.get("tool")
            ok = event.get("verdict") in ("verified", "uncertain")
            shown = str(event.get("say") or "").strip()
            if shown and ok:
                key = shown.casefold()
                if key in self._shown:
                    return ""
                self._shown.add(key)
                return shown
            if tool == "browser_open" and ok and not self._opened:
                self._opened = True
                return "Opening the site."
            if tool in _FILL_TOOLS and ok:
                self._fills += 1
                return ""
            if self._fills >= 2 and not self._told_fill and tool not in _FILL_TOOLS:
                self._told_fill = True
                return "I filled the form; have a look."
            return ""
        if kind == "approval":
            if self._fills >= 2 and not self._told_fill:
                self._told_fill = True
                return "I filled the form; have a look."
            return ""
        if kind == "takeover":
            what = "a CAPTCHA check" if event.get("reason") == "captcha" else "you to sign in"
            return f"The site wants {what}. Take over in the browser, then tell me to resume."
        if kind == "finished":
            return finish_line(event)
        return ""
