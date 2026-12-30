"""Phase G unit tests: safe early-step streaming, cancellation-safe control, and isolated PiP policy."""
from __future__ import annotations

import pytest

from nikki.agent.early_execution import (
    EarlyStepStream,
    IsolatedDesktopPolicy,
    LongRunController,
)


def test_g1_early_step_stream_emits_only_complete_safe_allowlisted_steps():
    stream = EarlyStepStream(max_early=2)
    assert stream.feed('{"steps": [{"tool": "app_op') == []
    first = stream.feed('en", "args": {"app": "Paint"}}, {"tool": "app_click", "args": {"control": "Delete"}},')
    assert len(first) == 1
    assert first[0].tool == "app_open"
    assert first[0].args == {"app": "Paint"}
    assert first[0].requires_gateway is True

    # Malicious / side-effecting steps never emit early; second safe step does.
    second = stream.feed(
        ' {"tool": "shell_exec", "args": {"command": "whoami"}},'
        ' {"tool": "list_windows", "args": {}},'
        ' {"tool": "screen_info", "args": {}}]}'
    )
    assert [s.tool for s in second] == ["list_windows"]  # capped at max_early=2


def test_g1_early_step_stream_rejects_oversized_buffer():
    stream = EarlyStepStream()
    with pytest.raises(ValueError, match="maximum safe size"):
        stream.feed("x" * 70_000)


def test_g2_long_run_controller_pause_user_yield_resume_and_cancel():
    ctrl = LongRunController(total_steps=3)
    ctrl.start()
    assert ctrl.checkpoint() == "continue"
    ctrl.advance()
    ctrl.pause(for_user=True)
    snap_p = ctrl.snapshot()
    assert snap_p["status"] == "paused_for_user" and snap_p["can_resume"] is True
    assert ctrl.checkpoint() == "paused"
    assert ctrl.resume() is True
    assert ctrl.checkpoint() == "continue"
    ctrl.cancel("mouse_override")
    assert ctrl.checkpoint() == "cancelled"
    assert ctrl.resume() is False
    snap_c = ctrl.snapshot()
    assert snap_c["status"] == "cancelled" and snap_c["cancelled_reason"] == "mouse_override"
    assert snap_c["can_resume"] is False


def test_g3_isolated_desktop_policy_enforces_safety_invariants():
    assert IsolatedDesktopPolicy().validate()[0] is False  # disabled by default
    assert IsolatedDesktopPolicy(enabled=True, self_exclude_capture=False).validate()[0] is False
    assert IsolatedDesktopPolicy(enabled=True, share_clipboard_secrets=True).validate()[0] is False
    assert IsolatedDesktopPolicy(enabled=True, allow_unapproved_admin=True).validate()[0] is False
    assert IsolatedDesktopPolicy(enabled=True, require_handoff_for_primary=False).validate()[0] is False
    assert IsolatedDesktopPolicy(enabled=True).validate()[0] is True
