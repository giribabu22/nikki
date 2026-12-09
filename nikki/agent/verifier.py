"""Checks whether each agent action did what it was meant to, from what the
browser or the file system shows afterwards, never from what the model
says. Nikki says "done" only when every step that changed something was
VERIFIED."""
from __future__ import annotations

import re
import urllib.parse
from pathlib import Path
from typing import Any, Mapping, Optional

from nikki.agent.schemas import ActionClass, AgentAction, TaskStatus, ToolOutcome, Verdict, Verification

_SUCCESS_URL = re.compile(r"(thank|confirm|success|complete|receipt|order-received|submitted|/sent\b|/done\b)", re.IGNORECASE)
_SUCCESS_TEXT = re.compile(
    r"\b(thank you|thanks|confirmed|confirmation|successful(?:ly)?|success|order (?:is |was )?(?:placed|received|confirmed)|"
    r"has been (?:sent|submitted|received|booked|saved|scheduled)|message sent|submitted|booked|all set|"
    r"registration complete|we(?:'ve| have) received)\b",
    re.IGNORECASE,
)
_ERROR_TEXT = re.compile(
    r"\b(error|invalid|is required|required field|failed|try again|declined|incorrect|not valid|"
    r"there was a problem|unable to|could not|couldn't)\b",
    re.IGNORECASE,
)
_NAV_TOOLS = frozenset({"browser_back", "browser_tabs", "browser_close"})
_LOOK_TOOLS = frozenset({"browser_snapshot", "browser_read", "browser_status", "browser_inspect"})
_BLOCKED = ("Not allowed:", "You said no:")
_CHANGE_CLASSES = (
    ActionClass.INPUT.value, ActionClass.CONSEQUENTIAL.value, ActionClass.DESTRUCTIVE.value, ActionClass.SYSTEM.value,
)


def _host(url: str) -> str:
    try:
        host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def same_site(target: str, final: str) -> bool:
    a, b = _host(target), _host(final)
    if not a or not b:
        return False
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def page_signals(page: Optional[Mapping[str, Any]]) -> tuple[list[str], list[str]]:
    if not page:
        return [], []
    good: list[str] = []
    bad: list[str] = []
    url = str(page.get("url") or "")
    if _SUCCESS_URL.search(urllib.parse.urlsplit(url).path if url else ""):
        good.append(f"the address ({urllib.parse.urlsplit(url).path})")
    texts = [str(page.get("title") or "")] + [str(h) for h in page.get("headings") or []]
    alerts = [str(a) for a in page.get("alerts") or []]
    for text in texts + alerts:
        m = _SUCCESS_TEXT.search(text)
        if m:
            good.append(f"'{text[:80]}'")
            break
    for text in alerts:
        if _ERROR_TEXT.search(text):
            bad.append(f"'{text[:80]}'")
            break
    if int(page.get("invalid") or 0) > 0:
        bad.append(f"{int(page['invalid'])} field(s) marked invalid")
    return good, bad


class Verifier:
    def __init__(self, downloads: Optional[Path] = None) -> None:
        self._downloads = downloads

    def downloads(self) -> Path:
        if self._downloads is None:
            from nikki.agent.browser_session import downloads_dir

            self._downloads = downloads_dir()
        return Path(self._downloads)

    def before(self, action: AgentAction) -> dict:
        if action.adapter == "windows" and action.tool == "move_file":
            from nikki.agent import files

            args = action.args or {}
            try:
                src, _target = files.resolve_move(str(args.get("source") or ""), str(args.get("destination") or ""))
                return {"size": src.stat().st_size}
            except Exception:
                return {"size": None}
        return {}

    def step(
        self,
        action: AgentAction,
        outcome: ToolOutcome,
        decision_class: ActionClass,
        page: Optional[Mapping[str, Any]] = None,
        before: Optional[Mapping[str, Any]] = None,
    ) -> Verification:
        if not outcome.ok:
            return Verification(Verdict.FAILED, outcome.error or "the action failed")
        if action.adapter == "windows":
            return self._windows(action, outcome, decision_class, before or {})
        if action.adapter in ("files", "apps"):
            return self._local_adapter(action, outcome, decision_class)
        tool, args, data = action.tool, action.args or {}, outcome.data

        if tool in _LOOK_TOOLS:
            return Verification(Verdict.VERIFIED, "read the page")
        if tool == "browser_open":
            final = str(data.get("url") or "")
            target = str(args.get("url") or "")
            target = target if "://" in target else f"https://{target}"
            if same_site(target, final):
                return Verification(Verdict.VERIFIED, f"on {_host(final)}")
            return Verification(Verdict.FAILED, f"ended on {_host(final) or 'no page'} instead of {_host(target)}")
        if tool == "browser_search":
            results = data.get("results") or []
            if results:
                return Verification(Verdict.VERIFIED, f"{len(results)} results")
            return Verification(Verdict.UNCERTAIN, "no results")
        if tool in _NAV_TOOLS:
            return Verification(Verdict.VERIFIED, f"on {_host(str(data.get('url') or '')) or 'the page'}")
        if tool in ("browser_fill", "browser_select"):
            if data.get("verified") is True:
                return Verification(Verdict.VERIFIED, "the field shows it")
            return Verification(Verdict.FAILED, "the field doesn't show what I entered")
        if tool == "browser_download":
            return self._download(data)
        if tool == "browser_upload":
            if data.get("file"):
                return Verification(Verdict.VERIFIED, f"attached {data['file']}")
            return Verification(Verdict.UNCERTAIN, "no file name came back")
        if decision_class == ActionClass.CONSEQUENTIAL and tool in ("browser_click", "browser_press"):
            good, bad = page_signals(page)
            if good and not bad:
                return Verification(Verdict.VERIFIED, "the page confirms it: " + good[0])
            if bad:
                return Verification(Verdict.UNCERTAIN, "the page shows a problem: " + bad[0])
            return Verification(Verdict.UNCERTAIN, "the page doesn't confirm it")
        if tool in ("browser_click", "browser_press"):
            if data.get("changed"):
                return Verification(Verdict.VERIFIED, "the page changed")
            return Verification(Verdict.UNCERTAIN, "nothing visible changed")
        return Verification(Verdict.UNCERTAIN, "no check for this step")

    def _download(self, data: Mapping[str, Any]) -> Verification:
        from nikki.agent.browser_session import safe_filename

        raw = str(data.get("path") or "")
        if not raw:
            return Verification(Verdict.FAILED, "no file was saved")
        path = Path(raw)
        try:
            inside = path.resolve().parent == self.downloads().resolve()
            size = path.stat().st_size
        except OSError:
            return Verification(Verdict.FAILED, "the file isn't there")
        if not inside:
            return Verification(Verdict.FAILED, "the file landed outside NikkiDownloads")
        if size <= 0:
            return Verification(Verdict.FAILED, "the file is empty")
        if safe_filename(path.name) != path.name:
            return Verification(Verdict.FAILED, "the file name wasn't cleaned")
        return Verification(Verdict.VERIFIED, f"saved {path.name} ({size} bytes)")

    def _windows(
        self,
        action: AgentAction,
        outcome: ToolOutcome,
        decision_class: ActionClass,
        before: Mapping[str, Any],
    ) -> Verification:
        if action.tool == "move_file":
            args = action.args or {}
            src = Path(str(outcome.data.get("source") or args.get("source") or ""))
            dest = Path(str(outcome.data.get("destination") or args.get("destination") or ""))
            if dest.is_dir() and src.name:
                dest = dest / src.name
            if not dest.exists():
                return Verification(Verdict.FAILED, "the file isn't at the destination")
            if src.exists():
                return Verification(Verdict.FAILED, "the original is still there")
            if before.get("size") is not None and dest.stat().st_size != before["size"]:
                return Verification(Verdict.FAILED, "the moved file's size changed")
            return Verification(Verdict.VERIFIED, f"moved to {dest}")
        if (outcome.data or {}).get("verified") is not None or action.tool in (
            "find_files", "copy_file", "move_any", "rename_file", "recycle_file",
            "app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type",
            "clipboard_read", "clipboard_write",
        ):
            return self._local_adapter(action, outcome, decision_class)
        from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode

        if RiskEngine.evaluate(action.tool, dict(action.args or {})) == RiskMode.READ_ONLY:
            return Verification(Verdict.VERIFIED, "read")
        return Verification(Verdict.UNCERTAIN, "no check for this step")

    def _local_adapter(self, action: AgentAction, outcome: ToolOutcome, decision_class: ActionClass) -> Verification:
        data = outcome.data or {}
        if data.get("verified") is True:
            return Verification(Verdict.VERIFIED, str(data.get("evidence") or "verified"))
        if decision_class == ActionClass.READ:
            if any(data.get(k) is not None for k in ("items", "files", "text", "content", "output", "windows")):
                return Verification(Verdict.VERIFIED, "read target")
            return Verification(Verdict.UNCERTAIN, "empty read result")
        if decision_class == ActionClass.NAVIGATE:
            target = data.get("window") or data.get("app") or data.get("focused")
            if target:
                return Verification(Verdict.VERIFIED, f"focused {target}")
            return Verification(Verdict.UNCERTAIN, "window focus not confirmed")
        if decision_class == ActionClass.DESTRUCTIVE and (
            data.get("recycled") or data.get("undo_id") or data.get("deleted")
        ):
            return Verification(Verdict.VERIFIED, "moved to Recycle Bin")
        return Verification(Verdict.UNCERTAIN, "no check for this step")

    def task(self, steps: list[dict], success: bool) -> Verification:
        if not success:
            return Verification(Verdict.FAILED, "the agent said it couldn't finish")
        for i, s in enumerate(steps):
            if not str(s.get("summary") or "").startswith(_BLOCKED):
                continue
            later = steps[i + 1:]
            if not any(t.get("tool") == s.get("tool") and t.get("verdict") == Verdict.VERIFIED.value for t in later):
                what = str(s.get("summary") or "").rstrip(".")
                return Verification(Verdict.UNCERTAIN, f"step {s.get('index', i + 1)} didn't run: {what}")
        last: dict[str, dict] = {}
        for s in steps:
            if s.get("class") in _CHANGE_CLASSES and s.get("verdict") is not None:
                last[s.get("brief") or s.get("tool", "")] = s
        weak = [s for s in last.values() if s.get("verdict") != Verdict.VERIFIED.value]
        if weak:
            first = min(weak, key=lambda s: s.get("index", 0))
            what = str(first.get("summary") or first.get("brief") or "").rstrip(".")
            return Verification(Verdict.UNCERTAIN, f"I couldn't confirm step {first['index']}: {what}")
        return Verification(Verdict.VERIFIED, "every step checked out")


def speech_for(status: str, verdict: Optional[str], reason: str = "") -> str:
    if status == TaskStatus.COMPLETED.value and verdict == Verdict.VERIFIED.value:
        return "That's done and I checked it."
    if status == TaskStatus.COMPLETED.value:
        tail = f" {reason.rstrip('.')}." if reason else ""
        return f"I did it but couldn't confirm it worked.{tail}"
    if status == TaskStatus.CANCELLED.value:
        return "Okay, I stopped the task."
    return f"I stopped: {reason.rstrip('.') or 'something went wrong'}."
