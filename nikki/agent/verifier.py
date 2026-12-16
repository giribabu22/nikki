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
_NAV_TOOLS = frozenset({"browser_back", "browser_tabs", "browser_close", "mybrowser_back", "mybrowser_tabs"})
_LOOK_TOOLS = frozenset({"browser_snapshot", "browser_read", "browser_status", "browser_inspect", "mybrowser_snapshot"})
_CLICK_TOOLS = frozenset({
    "browser_click", "browser_click_at", "browser_double_click", "browser_right_click", "browser_press",
})
_NON_SUBMIT_KEYS = frozenset({"Tab", "Escape", "ArrowDown", "ArrowUp", "PageDown", "PageUp", "Home", "End"})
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
        if action.adapter == "overlay" or action.tool.startswith("overlay_"):
            return self._overlay(action, outcome)
        if action.adapter == "windows":
            return self._windows(action, outcome, decision_class, before or {})
        if action.adapter in ("files", "apps", "shell"):
            if action.tool == "move_file":
                return self._windows(action, outcome, decision_class, before or {})
            return self._local_adapter(action, outcome, decision_class)
        if action.adapter == "user_browser" or action.tool.startswith("mybrowser_"):
            return self._user_browser(action, outcome, decision_class, page)
        tool, args, data = action.tool, action.args or {}, outcome.data

        if tool in _LOOK_TOOLS:
            return Verification(Verdict.VERIFIED, "read the page")
        if tool == "browser_screenshot":
            if "image_b64" in data and not data.get("image_b64"):
                return Verification(Verdict.FAILED, "empty screenshot")
            return Verification(Verdict.VERIFIED, "captured screenshot")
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
        if tool == "browser_scroll":
            if data.get("changed") is False:
                return Verification(Verdict.UNCERTAIN, "the page didn't scroll")
            direction = data.get("direction") or args.get("direction") or "page"
            return Verification(Verdict.VERIFIED, f"scrolled {direction}")
        if tool == "browser_hover":
            if data.get("changed") is False:
                return Verification(Verdict.UNCERTAIN, "nothing visible changed")
            return Verification(Verdict.VERIFIED, "hovered over element")
        if tool == "browser_wait":
            if data.get("matched") is False:
                return Verification(Verdict.FAILED, "wait condition not met")
            return Verification(Verdict.VERIFIED, f"ready ({data.get('waited_for') or 'page'})")
        if tool == "browser_drag":
            if data.get("changed"):
                return Verification(
                    Verdict.VERIFIED,
                    f"dragged from ({data.get('x1')}, {data.get('y1')}) to ({data.get('x2')}, {data.get('y2')})",
                )
            return Verification(Verdict.UNCERTAIN, "nothing visible changed")
        if decision_class == ActionClass.CONSEQUENTIAL and tool in _CLICK_TOOLS:
            good, bad = page_signals(page)
            if good and not bad:
                return Verification(Verdict.VERIFIED, "the page confirms it: " + good[0])
            if bad:
                return Verification(Verdict.UNCERTAIN, "the page shows a problem: " + bad[0])
            return Verification(Verdict.UNCERTAIN, "the page doesn't confirm it")
        if tool in _CLICK_TOOLS:
            if data.get("changed"):
                return Verification(Verdict.VERIFIED, "the page changed")
            return Verification(Verdict.UNCERTAIN, "nothing visible changed")
        return Verification(Verdict.UNCERTAIN, "no check for this step")

    def _user_browser(
        self,
        action: AgentAction,
        outcome: ToolOutcome,
        decision_class: ActionClass,
        page: Optional[Mapping[str, Any]] = None,
    ) -> Verification:
        tool, args, data = action.tool, action.args or {}, outcome.data or {}
        if tool in _LOOK_TOOLS:
            return Verification(Verdict.VERIFIED, "read your browser tab")
        if tool == "mybrowser_screenshot":
            if "image_b64" in data and not data.get("image_b64"):
                return Verification(Verdict.FAILED, "empty screenshot")
            return Verification(Verdict.VERIFIED, "captured screenshot")
        if tool == "mybrowser_navigate":
            final = str(data.get("url") or "")
            target = str(args.get("url") or "")
            target = target if "://" in target else f"https://{target}"
            if same_site(target, final):
                return Verification(Verdict.VERIFIED, f"on {_host(final)}")
            return Verification(Verdict.FAILED, f"ended on {_host(final) or 'no page'} instead of {_host(target)}")
        if tool == "mybrowser_tabs":
            if str(args.get("action") or "list") == "list":
                return Verification(Verdict.VERIFIED, "listed your browser tabs")
            return Verification(Verdict.VERIFIED, f"on {_host(str(data.get('url') or '')) or 'your browser tab'}")
        if tool == "mybrowser_back":
            return Verification(Verdict.VERIFIED, f"on {_host(str(data.get('url') or '')) or 'your browser tab'}")
        if tool == "mybrowser_type":
            if data.get("verified") is False:
                return Verification(Verdict.FAILED, "the field doesn't show what I entered")
            return Verification(Verdict.VERIFIED, "typed into your browser")
        if tool == "mybrowser_select":
            if data.get("verified") is False:
                return Verification(Verdict.FAILED, "the field doesn't show what I selected")
            if data.get("verified") is True or data.get("selected"):
                return Verification(Verdict.VERIFIED, f"selected {data.get('selected') or 'option'}")
            return Verification(Verdict.UNCERTAIN, "selection not confirmed")
        if tool == "mybrowser_scroll":
            if data.get("changed") is False:
                return Verification(Verdict.UNCERTAIN, "the page didn't scroll")
            direction = data.get("direction") or args.get("direction") or "page"
            return Verification(Verdict.VERIFIED, f"scrolled {direction}")
        if tool == "mybrowser_hover":
            if data.get("changed") is False:
                return Verification(Verdict.UNCERTAIN, "nothing visible changed")
            return Verification(Verdict.VERIFIED, "hovered over element")
        if tool == "mybrowser_wait":
            if data.get("matched") is False:
                return Verification(Verdict.FAILED, "wait condition not met")
            return Verification(Verdict.VERIFIED, f"ready ({data.get('waited_for') or 'page'})")
        if decision_class == ActionClass.CONSEQUENTIAL and tool in ("mybrowser_click", "mybrowser_press"):
            good, bad = page_signals(page or data)
            if good and not bad:
                return Verification(Verdict.VERIFIED, "the page confirms it: " + good[0])
            if bad:
                return Verification(Verdict.UNCERTAIN, "the page shows a problem: " + bad[0])
            return Verification(Verdict.UNCERTAIN, "the page doesn't confirm it")
        if tool in ("mybrowser_click", "mybrowser_press"):
            if data.get("changed") or data.get("url_changed"):
                return Verification(Verdict.VERIFIED, "the page changed")
            if tool == "mybrowser_press":
                key = str(args.get("key") or "")
                if key in _NON_SUBMIT_KEYS or (key and key not in ("Enter", "Space", "Control+Enter", "Shift+Enter")):
                    return Verification(Verdict.VERIFIED, f"pressed {key}")
            return Verification(Verdict.UNCERTAIN, "nothing visible changed")
        return Verification(Verdict.UNCERTAIN, "no check for this step")

    def _overlay(self, action: AgentAction, outcome: ToolOutcome) -> Verification:
        data = outcome.data or {}
        if data.get("verified") is False:
            return Verification(Verdict.FAILED, str(data.get("evidence") or "overlay update failed"))
        return Verification(Verdict.VERIFIED, str(outcome.for_model or f"{action.tool} applied"))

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
            "write_file", "edit_file",
            "app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type",
            "list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys",
            "app_snapshot", "app_screenshot",
            "mouse_click", "mouse_double_click", "mouse_drag", "mouse_scroll",
            "mouse_move", "mouse_right_click", "mouse_triple_click", "app_scroll",
            "app_wait", "screen_info",
            "clipboard_read", "clipboard_write",
            "shell_exec", "package_install",
        ):
            return self._local_adapter(action, outcome, decision_class)
        from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode

        if RiskEngine.evaluate(action.tool, dict(action.args or {})) == RiskMode.READ_ONLY:
            return Verification(Verdict.VERIFIED, "read")
        return Verification(Verdict.UNCERTAIN, "no check for this step")

    def _local_adapter(self, action: AgentAction, outcome: ToolOutcome, decision_class: ActionClass) -> Verification:
        data = outcome.data or {}
        if action.tool in ("app_hotkey", "app_send_keys"):
            if data.get("sent") is False:
                return Verification(Verdict.FAILED, str(data.get("evidence") or "keys were not delivered"))
            if data.get("verified") is True:
                return Verification(
                    Verdict.VERIFIED,
                    str(data.get("evidence") or f"sent input to {data.get('window') or 'window'}"),
                )
            if data.get("verified") is False:
                return Verification(
                    Verdict.UNCERTAIN,
                    str(data.get("evidence") or "input delivery could not be confirmed"),
                )
            if data.get("sent") is True:
                return Verification(Verdict.UNCERTAIN, str(data.get("evidence") or "input sent but UI state change not confirmed"))
            return Verification(Verdict.UNCERTAIN, str(data.get("evidence") or "input delivery not confirmed"))
        if action.tool == "shell_exec":
            if data.get("timed_out"):
                return Verification(Verdict.FAILED, str(data.get("error") or "shell command timed out"))
            exit_code = data.get("exit_code")
            if isinstance(exit_code, bool) or exit_code is None:
                return Verification(Verdict.UNCERTAIN, "shell command exit code missing")
            if int(exit_code) != 0:
                return Verification(Verdict.FAILED, str(data.get("error") or f"command exited with code {exit_code}"))
            if data.get("verified") is True:
                return Verification(Verdict.VERIFIED, "command exited with code 0")
            return Verification(
                Verdict.UNCERTAIN,
                str(data.get("error") or data.get("evidence") or "command was not verified"),
            )
        if action.tool == "package_install":
            if data.get("timed_out"):
                return Verification(Verdict.FAILED, str(data.get("error") or "package install timed out"))
            if data.get("dry_run"):
                if data.get("verified") is True or data.get("ok") is True:
                    return Verification(
                        Verdict.VERIFIED,
                        f"dry run preview for {data.get('manager') or ''} {data.get('package') or ''}".strip(),
                    )
                return Verification(Verdict.UNCERTAIN, "package install dry run was not confirmed")
            exit_code = data.get("exit_code")
            if isinstance(exit_code, bool) or exit_code is None:
                if data.get("verified") is True:
                    return Verification(Verdict.VERIFIED, f"installed {data.get('package') or 'package'}")
                return Verification(Verdict.UNCERTAIN, "package install exit code missing")
            if int(exit_code) != 0:
                return Verification(
                    Verdict.FAILED,
                    str(data.get("error") or f"package install exited with code {exit_code}"),
                )
            if data.get("verified") is True:
                return Verification(
                    Verdict.VERIFIED,
                    f"installed {data.get('package') or 'package'} via {data.get('manager') or 'manager'}",
                )
            return Verification(
                Verdict.UNCERTAIN,
                str(data.get("error") or data.get("evidence") or "package install was not verified"),
            )
        if action.tool in ("app_wait", "screen_info", "mouse_move", "mouse_right_click",
                           "mouse_triple_click", "app_scroll"):
            confirmed = data.get("verified") is True
            if action.tool in ("mouse_right_click", "mouse_triple_click", "app_scroll"):
                confirmed = data.get("changed") is True
            return Verification(
                Verdict.VERIFIED if confirmed else Verdict.UNCERTAIN,
                "observed expected result" if confirmed else "expected result was not observed",
            )
        if action.tool in ("mouse_click", "mouse_double_click", "mouse_drag", "mouse_scroll"):
            if data.get("verified") is True:
                if action.tool == "mouse_drag":
                    return Verification(
                        Verdict.VERIFIED,
                        f"dragged from ({data.get('x1')}, {data.get('y1')}) to ({data.get('x2')}, {data.get('y2')})",
                    )
                if action.tool == "mouse_scroll":
                    return Verification(
                        Verdict.VERIFIED,
                        f"scrolled {data.get('delta')} at ({data.get('x')}, {data.get('y')})",
                    )
                verb = "double-clicked" if action.tool == "mouse_double_click" else "clicked"
                return Verification(Verdict.VERIFIED, f"{verb} at ({data.get('x')}, {data.get('y')})")
            if data.get("verified") is False:
                return Verification(Verdict.UNCERTAIN, str(data.get("evidence") or "mouse action was not confirmed"))
            return Verification(Verdict.UNCERTAIN, "mouse action not confirmed")
        if action.tool in ("write_file", "edit_file"):
            if action.tool == "edit_file" and data.get("replacements") == 0:
                return Verification(Verdict.FAILED, "no replacements were applied")
            if data.get("verified") is True:
                verb = "edited" if action.tool == "edit_file" else "wrote"
                return Verification(Verdict.VERIFIED, f"{verb} {data.get('file') or data.get('path') or 'file'}")
            if data.get("verified") is False:
                return Verification(Verdict.FAILED, str(data.get("evidence") or "file change check failed"))
            return Verification(Verdict.UNCERTAIN, "file change not confirmed")
        if action.tool == "app_screenshot":
            if data.get("verified") is False or (
                ("screenshot_b64" in data or "image_b64" in data)
                and not (data.get("screenshot_b64") or data.get("image_b64"))
            ):
                return Verification(Verdict.FAILED, str(data.get("evidence") or "empty screenshot"))
            if data.get("screenshot_b64") or data.get("image_b64") or data.get("verified") is True:
                return Verification(Verdict.VERIFIED, "captured window screenshot")
            return Verification(Verdict.UNCERTAIN, "screenshot not confirmed")
        if action.tool == "app_snapshot":
            if data.get("verified") is False:
                return Verification(
                    Verdict.UNCERTAIN,
                    str(data.get("evidence") or "window snapshot was not confirmed"),
                )
            if data.get("verified") is True or any(
                data.get(k) not in (None, "", [])
                for k in ("controls_summary", "controls", "ocr_text", "screenshot_b64", "image_b64", "summary", "foreground_app")
            ):
                return Verification(Verdict.VERIFIED, "captured window snapshot")
            return Verification(Verdict.UNCERTAIN, "empty window snapshot")
        if data.get("verified") is True:
            return Verification(Verdict.VERIFIED, str(data.get("evidence") or "verified"))
        if data.get("verified") is False:
            return Verification(Verdict.FAILED, str(data.get("evidence") or "action was not confirmed"))
        if action.tool == "window_manage":
            target = data.get("window") or data.get("app") or data.get("focused")
            if target or data.get("action"):
                return Verification(Verdict.VERIFIED, f"{data.get('action') or 'managed'} {target or 'window'}")
            return Verification(Verdict.UNCERTAIN, "window action not confirmed")
        if decision_class == ActionClass.READ:
            if any(
                data.get(k) is not None
                for k in ("items", "files", "text", "content", "output", "windows", "controls", "summary", "ocr_text")
            ):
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
