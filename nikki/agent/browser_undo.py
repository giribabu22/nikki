from __future__ import annotations

import logging
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable, Optional

from nikki.agent import gateway
from nikki.agent.gateway import Step
from nikki.agent.mouse_motion import MouseOverrideError
from nikki.agent.schemas import ActionRequest, AgentAction, ToolOutcome, Verdict

log = logging.getLogger(__name__)

ASKING = "I need your OK first."
WAITING = "I'm still waiting for your OK to go back a page."
DONE = "Went back to the previous page."
FAILED = "I couldn't go back in the browser."
CLOSED = "That page isn't open any more, so there's nothing to go back from."
BUSY = "The task didn't pause in time, so I haven't gone back."
MOVED = "The page changed after I asked, so I left it alone."
UNCHANGED = "I tried to go back, but the page didn't change."
NO_REPLY = "I didn't hear back, so I haven't gone back."
TOO_LATE = "That OK came too late, so I haven't gone back."
HOLD_REASON = "Waiting for your OK to go back a page."
SETTLE_S = 20.0

_lock = threading.Lock()
_current: Optional["BrowserUndo"] = None


@dataclass(frozen=True)
class UndoResult:
    ok: bool
    message: str
    outcome: str
    attempted: bool = False


def waiting() -> bool:
    with _lock:
        return _current is not None


def cancel() -> bool:
    with _lock:
        undo = _current
    if undo is None:
        return False
    undo._cancel.set()
    undo._interrupt.set()
    return True


def keep_paused() -> None:
    with _lock:
        if _current is not None:
            _current.resume_later = False


def page_url(adapter: Any) -> str:
    try:
        context = getattr(adapter, "context", None)
        if callable(context) and not (context() or {}).get("alive"):
            return ""
        page = adapter.snapshot()
        url = str((page.data or {}).get("url") or "") if page.ok else ""
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.browser_undo:70", _nikki_exc)
        return ""
    return "" if url == "about:blank" else url


class BrowserUndo:
    def __init__(self, runner: Any, adapter: Any, tool: str,
                 settled: Callable[[UndoResult], None], say: Callable[[str], None]) -> None:
        self.runner, self.adapter, self.tool = runner, adapter, tool
        self.adapters = {getattr(adapter, "name", "browser"): adapter}
        self.task_id = str(runner.task_id)
        self.store, self.broker, self.verifier = runner.store, runner.broker, runner.verifier
        self.pending_approval: Optional[str] = None
        self.resume_later = False
        self._cancel, self._pause, self._interrupt = threading.Event(), threading.Event(), threading.Event()
        self._settled, self._say = settled, say
        self._asked_url = ""
        self._attempted = False

    def _set(self, status: Any, reason: str = "") -> None:
        return None

    def _emit(self, kind: str, **data: Any) -> None:
        return None

    def run(self) -> None:
        global _current
        result = UndoResult(False, FAILED, "failed")
        try:
            result = self._ask_and_go_back()
        except Exception as exc:
            log.warning("Browser undo failed (%s)", type(exc).__name__)
            result = UndoResult(False, FAILED, "failed", self._attempted)
        finally:
            try:
                self._settled(result)
                self._release_task(result.ok)
            finally:
                with _lock:
                    if _current is self:
                        _current = None
        if result.message:
            self._say(result.message)

    def _ask_and_go_back(self) -> UndoResult:
        from nikki.agent import policy_file

        if not self._hold_task():
            stopped = self._cancel.is_set()
            return UndoResult(False, "" if stopped else BUSY, "cancelled" if stopped else "failed")
        self._asked_url = page_url(self.adapter)
        if not self._asked_url:
            return UndoResult(False, CLOSED, "failed")
        host = urllib.parse.urlsplit(self._asked_url).hostname or "this page"
        place = "your browser" if self.tool.startswith("mybrowser_") else "my browser"
        done = gateway.run_action(
            ActionRequest(self.tool, {}, "user", task_id=self.task_id), self,
            policy=policy_file.load(), page_url=self._asked_url, invoke=self._invoke,
            interrupt=MouseOverrideError, ask=f"Go back one page from {host} in {place}.",
        )
        return self._read(done)

    def _invoke(self, adapter: Any, action: AgentAction) -> ToolOutcome:
        if str(self.runner.task_id or "") != self.task_id or page_url(adapter) != self._asked_url:
            return ToolOutcome(False, MOVED, {}, "stale_target")
        self._attempted = True
        outcome = adapter.call(action)
        if not outcome.ok:
            return outcome
        now = str((outcome.data or {}).get("url") or "") or page_url(adapter)
        if not now or now == self._asked_url:
            return ToolOutcome(False, UNCHANGED, dict(outcome.data or {}), "no_change")
        return outcome

    def _read(self, done: gateway.GatewayResult) -> UndoResult:
        if done.step == Step.EXECUTED:
            error = str(getattr(done.outcome, "error", "") or "")
            if getattr(done.outcome, "ok", False) and getattr(done.verification, "verdict", None) == Verdict.VERIFIED:
                return UndoResult(True, DONE, "undone", True)
            if error == "stale_target":
                return UndoResult(False, MOVED, "changed")
            return UndoResult(False, UNCHANGED if error == "no_change" else FAILED, "failed", self._attempted)
        if done.step in (Step.REJECTED, Step.ALREADY_REJECTED):
            return UndoResult(False, "", "rejected")
        if done.step == Step.NO_ANSWER and done.code == "expired":
            return UndoResult(False, NO_REPLY, "expired")
        if done.step == Step.CHANGED:
            return UndoResult(False, TOO_LATE, "expired")
        if done.step == Step.REFUSED:
            return UndoResult(False, done.reason or FAILED, "refused")
        if done.step in (Step.NO_ANSWER, Step.CANCELLED, Step.PAUSED, Step.PAUSED_BEFORE_APPROVAL):
            return UndoResult(False, "", "cancelled")
        return UndoResult(False, FAILED, "failed")

    def _held(self) -> bool:
        return not getattr(self.runner, "active", False) or self.runner.view().get("status") == "paused"

    def _hold_task(self) -> bool:
        if not self._held():
            self.resume_later = bool(self.runner.pause(HOLD_REASON))
        deadline = time.monotonic() + SETTLE_S
        while not self._held():
            if self._cancel.is_set() or time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return not self._cancel.is_set()

    def _release_task(self, went_back: bool) -> None:
        if not self.resume_later or not getattr(self.runner, "active", False):
            return
        if went_back:
            self.runner.steer("User undid the last step; went back one page.", mode="append")
        self.runner.resume()


def ask(runner: Any, adapter: Any, tool: str,
        settled: Callable[[UndoResult], None], say: Callable[[str], None]) -> str:
    global _current
    if any(getattr(runner, name, None) is None for name in ("store", "broker", "verifier", "task_id")):
        return FAILED
    undo = BrowserUndo(runner, adapter, tool, settled, say)
    with _lock:
        if _current is not None:
            return WAITING
        _current = undo
    threading.Thread(target=undo.run, name="nikki-browser-undo", daemon=True).start()
    return ASKING
