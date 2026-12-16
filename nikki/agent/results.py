"""Action receipts for the existing agent event log and runner."""
from dataclasses import asdict, dataclass
from enum import Enum
from time import time

from nikki.agent.schemas import COMMITTING, ToolOutcome, Verdict, Verification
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
    "denied": "permission_denied",
    "refused": "permission_denied",
    "approval": "approval_required",
    "open_failed": "application_unavailable",
    "unavailable": "dependency_unavailable",
    "timeout": "timeout",
    "timed_out": "timeout",
    "cancel": "cancelled",
    "duplicate": "duplicate",
    "unknown": "unknown_error",
}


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

    def finish(self, outcome, check):
        self.completed_at = time()
        self.evidence = redact_text(check.evidence or "")[:300]
        self.verification = check.verdict.value
        error = str(outcome.error or "").lower()
        code = next((v for k, v in _ERRORS.items() if k in error), "execution_failure")
        if outcome.data.get("timed_out") or code == "timeout":
            self.status, self.error_code = Status.TIMED_OUT, "timeout"
            self.summary = "The action timed out. I couldn't confirm its final state."
        elif code == "cancelled":
            self.status, self.error_code = Status.CANCELLED, code
            self.summary = "The action was cancelled."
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
            }.get(code, "The action failed. I couldn't confirm completion.")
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
            self.verification = (Verdict.UNCERTAIN if self.status in (Status.PARTIAL, Status.UNVERIFIED) else Verdict.FAILED).value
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
        if guarded:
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
