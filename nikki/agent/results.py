"""Action receipts for the existing agent event log and runner."""
from dataclasses import asdict, dataclass
from enum import Enum
from time import time

from nikki.agent.schemas import COMMITTING, DESKTOP_EFFECTS, ToolOutcome, Verdict, Verification
from nikki.core.lifecycle import State, lifecycle
from nikki.core.redact import redact_text


class Status(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIAL = "partially_succeeded"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    UNVERIFIED = "requires_verification"


_ERRORS = {
    "invalid": "validation_error",
    "validation_error": "validation_error",
    "denied": "permission_denied",
    "refused": "permission_denied",
    "permission_denied": "permission_denied",
    "approval": "approval_required",
    "approval_required": "approval_required",
    "needs_approval": "approval_required",
    "open_failed": "application_unavailable",
    "application_unavailable": "application_unavailable",
    "unavailable": "dependency_unavailable",
    "dependency_unavailable": "dependency_unavailable",
    "proxy_unavailable": "dependency_unavailable",
    "timeout": "timeout",
    "timed_out": "timeout",
    "window_timeout": "timeout",
    "wait_timeout": "timeout",
    "sidecar_timeout": "timeout",
    "cancel": "cancelled",
    "cancelled": "cancelled",
    "ui_cancelled": "cancelled",
    "duplicate": "duplicate",
    "stale_target": "stale_target",
    "ambiguous": "ambiguous",
    "ambiguous_control": "ambiguous",
    "not_found": "not_found",
    "target_not_found": "target_not_found",
    "window_not_found": "window_not_found",
    "control_not_found": "control_not_found",
    "tab_not_found": "tab_not_found",
    "blocked_window": "blocked_window",
    "protected_field": "protected_field",
    "target_not_cached": "target_not_cached",
    "control_disabled": "control_disabled",
    "disabled_control": "control_disabled",
    "control_covered": "control_covered",
    "pattern_unavailable": "pattern_unavailable",
    "value_exists": "value_exists",
    "not_a_browser": "not_a_browser",
    "not_supported": "not_supported",
    "no_foreground_window": "no_foreground_window",
    "cv_error": "cv_error",
    "uia_error": "uia_error",
    "capture_failed": "capture_failed",
    "request_too_large": "request_too_large",
    "response_too_large": "response_too_large",
    "sidecar_missing": "sidecar_missing",
    "sidecar_start_failed": "sidecar_start_failed",
    "sidecar_crashed": "sidecar_crashed",
    "sidecar_stopped": "sidecar_stopped",
    "sidecar_protocol_error": "sidecar_protocol_error",
    "sidecar_error": "sidecar_error",
    "unknown": "unknown_error",
    "element_unknown": "unknown_error",
}

# These browser search errors carry a user-facing explanation from the adapter.
_SEARCH_ERRORS = {
    "search_refused", "search_unreachable", "search_limited", "search_bad_reply",
    "no_key", "no_url", "not_api", "empty_query",
}


def _error_code(error: str) -> str:
    if error.startswith("invalid_"):
        return "validation_error"
    if error.startswith("unknown_"):
        return "unknown_error"
    return _ERRORS.get(error, "execution_failure")


@dataclass
class Receipt:
    action_id: str
    task_id: str
    name: str
    status: Status = Status.PENDING
    started_at: float | None = None
    completed_at: float | None = None
    summary: str = ""
    evidence: str = ""
    error_code: str = ""
    error_details: str = ""
    verification: str = "pending"
    attempt: int = 1
    retry_of: str = ""
    delivered: bool | None = None
    changed: bool | None = None

    def finish(self, outcome, check):
        self.completed_at = time()
        self.delivered = outcome.data.get("delivered", outcome.data.get("sent"))
        self.changed = outcome.data.get("changed")
        self.evidence = redact_text(check.evidence or "")[:300]
        self.verification = check.verdict.value
        error = str(outcome.error or "").strip().lower()
        code = _error_code(error)
        if outcome.data.get("timed_out") or code == "timeout":
            self.status, self.error_code = Status.TIMED_OUT, "timeout"
            self.summary = "The action timed out. I couldn't confirm its final state."
        elif code == "cancelled":
            self.status, self.error_code = Status.CANCELLED, code
            self.summary = "The action was cancelled."
        elif self.name in DESKTOP_EFFECTS and error in {"execution_failure", "mouse_failed", "hotkey_failed", "send_keys_failed", "unknown_delivery"}:
            self.status, self.error_code = Status.UNVERIFIED, "unknown_delivery"
            self.summary = "The action may have reached the app. I stopped to avoid repeating it."
        elif outcome.data.get("partial"):
            self.status, self.error_code = Status.PARTIAL, "verification_failure"
            self.summary = "Only part of the requested change was confirmed."
        elif not outcome.ok:
            self.status, self.error_code = Status.FAILED, code
            self.summary = {
                "approval_required": "I need your approval before I can do that.",
                "permission_denied": "I don't have permission to perform that action.",
                "application_unavailable": "I couldn't open the requested application.",
                "duplicate": "I stopped to avoid repeating an earlier action.",
                "stale_target": "The target changed. I didn't click it.",
                "ambiguous": "Several controls matched. I didn't choose between them.",
                "blocked_window": "I refused to act on a protected or private window.",
                "protected_field": "I refused to interact with a protected credential field.",
                "target_not_cached": "The target isn't in the current snapshot cache. Observe the window first.",
                "pattern_unavailable": "The target control doesn't support that native action.",
                "value_exists": "The field already contains text. Pass replace=True to overwrite it.",
                "window_not_found": "I couldn't find the requested window.",
                "control_not_found": "I couldn't find the requested control.",
                "control_disabled": "That control is greyed out right now.",
                "control_covered": "Something is covering that control, so I couldn't press it.",
                "tab_not_found": "I couldn't find the requested browser tab.",
                "not_a_browser": "The target window isn't a supported browser.",
                "not_supported": "That action isn't supported on the active backend.",
                "sidecar_missing": "The native automation sidecar isn't available.",
                "sidecar_start_failed": "I couldn't start the native automation sidecar.",
                "sidecar_crashed": "The native automation sidecar stopped unexpectedly.",
                "sidecar_stopped": "The native automation sidecar was stopped.",
                "sidecar_protocol_error": "The native automation sidecar returned an invalid response.",
                "cv_error": "Visual transition detection failed.",
                "uia_error": "UI Automation failed on the target window.",
                "capture_failed": "Screen capture failed for the target window.",
            }.get(code, "The action failed. I couldn't confirm completion.")
            if self.name == "browser_search" and error in _SEARCH_ERRORS and outcome.for_model:
                self.summary = redact_text(outcome.for_model)[:300]
            elif error == "wrong_tool" and "use app_open" in str(outcome.for_model or "").lower():
                self.summary = (
                    "That target is an application, not a file. "
                    "To start an app, use app_open with its display name (no '.exe')."
                )
        elif check.verdict == Verdict.VERIFIED and self.evidence.strip():
            self.status = Status.SUCCEEDED
            self.summary = self.evidence
        elif check.verdict == Verdict.FAILED:
            self.status, self.error_code = Status.FAILED, "verification_failure"
            self.summary = "The result didn't match the requested change."
        else:
            self.status, self.error_code = Status.UNVERIFIED, "verification_failure"
            self.summary = "I attempted the action but couldn't verify the result."
        if self.status != Status.SUCCEEDED:
            self.error_details = self.summary
            uncertain = self.status in (Status.PARTIAL, Status.UNVERIFIED) or (
                self.name in DESKTOP_EFFECTS and self.status == Status.TIMED_OUT
            )
            self.verification = (Verdict.UNCERTAIN if uncertain else Verdict.FAILED).value
        return Verification(Verdict(self.verification), self.evidence or self.summary)


def execute(runner, adapter, action, decision, event_id, invoke, interrupt):
    receipt = Receipt(event_id, runner.task_id, action.tool, Status.APPROVED)
    guarded = decision.action_class in COMMITTING or action.tool in {
        "browser_upload", "browser_press", "mybrowser_press", "app_send_keys", "app_hotkey",
        "write_file", "edit_file", "shell_exec", "package_install",
    }
    prior = runner.store.reserve_event(event_id, guarded)
    if prior:
        receipt.attempt = len(prior) + 1
        receipt.retry_of = prior[0]
        if guarded or action.tool in DESKTOP_EFFECTS:
            return receipt, ToolOutcome(False, "Already attempted", error="duplicate")
    if runner._cancel.is_set():
        return receipt, ToolOutcome(False, "Cancelled", error="cancelled")
    receipt.started_at = time()
    receipt.status = Status.RUNNING
    lifecycle.set("agent_action", State.BUSY, correlation=event_id)
    try:
        return receipt, invoke(adapter, action)
    except interrupt:
        lifecycle.set("agent_action", State.PAUSED, correlation=event_id)
        raise
    except Exception as exc:
        code = "execution_failure"
        if isinstance(exc, TimeoutError):
            code = "timeout"
        elif isinstance(exc, PermissionError):
            code = "permission_denied"
        elif isinstance(exc, (ImportError, FileNotFoundError)):
            code = "dependency_unavailable"
        return receipt, ToolOutcome(False, "The adapter failed.", error=code)


def complete(runner, receipt, action, decision, outcome, page=None, before=None):
    try:
        check = runner.verifier.step(action, outcome, decision.action_class, page, before)
    except Exception:
        check = Verification(Verdict.UNCERTAIN, "The verification service was unavailable.")
    check = receipt.finish(outcome, check)
    ok = receipt.status == Status.SUCCEEDED
    if not ok:
        outcome.for_model = receipt.summary
    state = State.IDLE if ok else State.DEGRADED if check.verdict == Verdict.UNCERTAIN else State.FAILED
    lifecycle.set("agent_action", state, correlation=receipt.action_id)
    runner.store.finish_event(
        receipt.action_id, "done" if ok else receipt.status.value, verdict=receipt.verification,
        result_summary=receipt.summary, error=receipt.error_code or None,
    )
    runner._emit("action_result", result=asdict(receipt))
    return check
