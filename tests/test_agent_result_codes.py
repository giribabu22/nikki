import pytest

from nikki.agent.results import Receipt, Status
from nikki.agent.schemas import ToolOutcome, Verdict, Verification


@pytest.mark.parametrize(("error", "expected"), [
    ("invalid_args", "validation_error"), ("permission_denied", "permission_denied"),
    ("refused", "permission_denied"), ("approval_required", "approval_required"),
    ("open_failed", "application_unavailable"), ("dependency_unavailable", "dependency_unavailable"),
    ("timed_out", "timeout"), ("cancelled", "cancelled"), ("duplicate", "duplicate"),
    ("unknown_tool", "unknown_error"), ("search_refused", "execution_failure"),
    ("not_cancelled", "execution_failure"), ("timeout_hint", "execution_failure"),
    ("request denied by remote", "execution_failure"),
])
def test_receipt_code_is_not_a_substring(error, expected):
    receipt = Receipt("event", "task", "browser_search")
    receipt.finish(ToolOutcome(False, "Search site refused the request.", error=error),
                   Verification(Verdict.FAILED, ""))
    assert receipt.error_code == expected
    if error == "search_refused":
        assert receipt.status == Status.FAILED
        assert receipt.summary == "Search site refused the request."
