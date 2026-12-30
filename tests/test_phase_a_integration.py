"""Phase A integration tests: batching (A1), event launch (A2), modal recovery (A3), routing (A4)."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nikki.agent import control, dialog_guard, nuace, task_runner
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.agent_common import AgentError
from nikki.agent.schemas import ToolOutcome


# ---------------------------------------------------------------------------
# A1 — Batching prompts and safety caps
# ---------------------------------------------------------------------------


def test_a1_prompts_allow_bounded_batching_and_guide_run_steps():
    prompts = (
        task_runner.SYSTEM_PROMPT,
        task_runner.APPS_SYSTEM_PROMPT,
        task_runner.FILES_SYSTEM_PROMPT,
        task_runner.HYBRID_SYSTEM_PROMPT,
        task_runner.OPEN_BROWSER_SYSTEM_PROMPT,
    )
    assert task_runner._MAX_BATCH_CALLS == 6
    for prompt in prompts:
        assert "exactly one tool call per reply" not in prompt.lower()
        assert "6" in prompt
    for desktop_prompt in (task_runner.APPS_SYSTEM_PROMPT, task_runner.HYBRID_SYSTEM_PROMPT):
        assert "run_steps" in desktop_prompt
        assert "paste_text" in desktop_prompt


def test_a1_run_steps_and_paste_text_not_auto_batched_or_once_safe():
    assert "run_steps" not in task_runner._SAFE_BATCH_TOOLS
    assert "paste_text" not in task_runner._SAFE_BATCH_TOOLS
    assert "run_steps" not in task_runner._ONCE_SAFE_TOOLS
    assert "paste_text" not in task_runner._ONCE_SAFE_TOOLS


def test_a1_pending_batch_cleared_on_cancel_and_reject(tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.schemas import TaskStatus

    calls: list[str] = []

    class FakeWin:
        name = "windows"
        local = frozenset({"app_click"})

        def tool_schemas(self):
            return [
                {
                    "type": "function",
                    "function": {
                        "name": "app_click",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "window": {"type": "string"},
                                "control": {"type": "string"},
                            },
                            "required": ["window", "control"],
                        },
                    },
                }
            ]

        def inspect(self, window):
            return [{"hwnd": 100, "pid": 200, "title": window, "process": "notepad.exe", "is_foreground": True}]

        def call(self, action):
            calls.append(action.args["control"])
            return ToolOutcome(True, f"Clicked {action.args['control']}", {"verified": True})

    def reject_all(req):
        broker.decide(req.approval_id, False, "dialog")

    store = AgentStore(tmp_path / "batch_reject.db", key=b"b" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(reject_all)
    replies = iter([
        task_runner.StepChoice(
            tool="app_click",
            args={"window": "Notepad", "control": "A"},
            extra_calls=(
                ("app_click", {"window": "Notepad", "control": "B"}),
                ("app_click", {"window": "Notepad", "control": "C"}),
            ),
        ),
        task_runner.StepChoice(final="Stopped after rejection.", success=False),
    ])
    runner = task_runner.TaskRunner(
        step_model=lambda *_: next(replies),
        adapters={"windows": FakeWin()},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=True, ask_once_per_task=False),
    )
    try:
        runner.start("click A then B in Notepad")
        assert runner.join(8)
        assert calls == []
        assert len(runner._pending_batch) == 0
        assert runner.status in (TaskStatus.FAILED, TaskStatus.CANCELLED)
    finally:
        store.close()


# ---------------------------------------------------------------------------
# A2 — Event-driven app launch verification
# ---------------------------------------------------------------------------


def test_a2_verify_app_launch_uses_wait_window_event_and_wakes_fast():
    class EventDriver:
        def __init__(self):
            self.list_calls = 0
            self.wait_calls = 0

        def list_windows(self, limit=100):
            self.list_calls += 1
            if self.list_calls == 1:
                return {"windows": []}
            return {
                "windows": [
                    {
                        "hwnd": 77,
                        "pid": 88,
                        "title": "Untitled - Notepad",
                        "process": "notepad.exe",
                        "is_foreground": True,
                    }
                ]
            }

        def wait_window_event(self, window="", *, timeout_ms=None, poll_ms=None):
            self.wait_calls += 1
            assert 100 <= timeout_ms <= 5000
            return {"changed": True, "event": "foreground_changed", "hwnd": 77, "elapsed_ms": 12}

    drv = EventDriver()
    t0 = time.monotonic()
    res = WindowsAdapter._verify_app_launch(
        drv, "Notepad", {"app": "Notepad", "sent": True}, {}, timeout_s=3.0, poll_s=0.25
    )
    elapsed = time.monotonic() - t0
    assert res["verified"] is True
    assert res["hwnd"] == 77 and res["pid"] == 88
    assert res["event_wait_used"] is True
    assert res["event_wake_count"] == 1
    assert drv.wait_calls == 1
    assert elapsed < 0.25


def test_a2_verify_app_launch_falls_back_on_event_error_and_propagates_cancel():
    class FailingEventDriver:
        def __init__(self, code):
            self.code = code
            self.list_calls = 0

        def list_windows(self, limit=100):
            self.list_calls += 1
            if self.list_calls >= 2:
                return {
                    "windows": [
                        {"hwnd": 9, "pid": 10, "title": "Calculator", "process": "calc.exe", "is_foreground": True}
                    ]
                }
            return {"windows": []}

        def wait_window_event(self, *args, **kwargs):
            raise AgentError(self.code, "event wait error")

    drv = FailingEventDriver("not_supported")
    res = WindowsAdapter._verify_app_launch(
        drv, "Calculator", {"app": "Calculator", "sent": True}, {}, timeout_s=2.0, poll_s=0.01
    )
    assert res["verified"] is True
    assert res["event_fallback_reason"] == "not_supported"

    cancel_drv = FailingEventDriver("cancelled")
    with pytest.raises(AgentError) as exc:
        WindowsAdapter._verify_app_launch(
            cancel_drv, "Calculator", {"app": "Calculator", "sent": True}, {}, timeout_s=2.0, poll_s=0.01
        )
    assert exc.value.code == "cancelled"


def test_a2_bring_launched_to_front_waits_on_event():
    waits = []
    focus_calls = []

    class FocusDriver:
        def wait_window_event(self, window="", *, timeout_ms=None, poll_ms=None):
            waits.append(timeout_ms)
            return {"changed": True, "event": "foreground_changed"}

        def focus(self, window, *, expected_hwnd=None, expected_pid=None):
            focus_calls.append((expected_hwnd, expected_pid))
            return {"verified": len(focus_calls) >= 2}

    res = WindowsAdapter._bring_launched_to_front(
        FocusDriver(),
        {"window_ready": True, "in_front": False, "hwnd": 11, "pid": 22, "window": "Paint"},
        attempts=3,
        wait_s=0.2,
    )
    assert res["in_front"] is True
    assert waits == [200]


# ---------------------------------------------------------------------------
# A3 — Safe modal recovery in dialog_guard + nuace
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("title,body", [
    ("Windows Security", "Enter your password"),
    ("User Account Control", "Do you want to allow this app?"),
    ("Certificate Warning", "Untrusted certificate"),
    ("SmartScreen", "Unrecognized app"),
    ("Confirm Delete", "Delete this file?"),
    ("Payment Checkout", "Complete purchase"),
    ("Unsaved Changes", "Save changes before closing?"),
])
def test_a3_dialog_guard_blocks_sensitive_titles_even_with_cancel_only(title, body):
    scene = {
        "active_window": {"title": title, "class_name": "#32770", "hwnd": 1, "pid": 2},
        "elements": [
            {"control_type": "Text", "name": body},
            {"control_type": "Button", "name": "Cancel", "automation_id": "2", "enabled": True},
        ],
    }
    info = dialog_guard.detect_dialog(scene)
    assert info["is_modal"] is True
    assert info["auto_dismiss_allowed"] is False
    assert dialog_guard.modal_recovery_decision(info) == "ask_user"


def test_a3_nuace_blocks_unexpected_security_modal_without_clicking():
    events = []
    skill = SimpleNamespace(
        goal=nuace.Goal("draw", "done", (), (), (), (), "low", ("Paint",)),
        graph=(nuace.Subgoal("draw", (), "", "Draw", 1),),
        started=True,
        process="mspaint.exe",
        dialog=None,
        mode="draw",
        choose=lambda _data: pytest.fail("skill.choose should not run behind security modal"),
    )
    scene = {
        "captured_at": time.time(),
        "active_window": {"title": "Windows Security", "class_name": "#32770", "hwnd": 55, "pid": 66, "process": "mspaint.exe"},
        "elements": [
            {"control_type": "Text", "name": "Enter your password"},
            {"control_type": "Button", "name": "Cancel", "automation_id": "2", "enabled": True},
        ],
    }
    drv = SimpleNamespace(name="rust", available=True, adaptive_scene=lambda _p: scene, check_target=lambda *a: None)
    task = nuace.AdaptiveTask(drv, lambda name, **kw: events.append((name, kw)))
    task.plan(skill)
    with pytest.raises(nuace.Blocked, match="security"):
        task.select()
    assert any(name == "modal_detected" and kw["decision"] == "ask_user" for name, kw in events)


def test_a3_nuace_auto_dismisses_unexpected_benign_modal_once_and_verifies_gone():
    base = time.time() - 1.0
    scenes = iter([
        {
            "captured_at": base + 0.1,
            "active_window": {"title": "What's new", "class_name": "#32770", "hwnd": 70, "pid": 80, "process": "mspaint.exe"},
            "elements": [{"control_type": "Button", "name": "Not now", "enabled": True}],
        },
        {
            "captured_at": base + 0.2,
            "active_window": {"title": "What's new", "class_name": "#32770", "hwnd": 70, "pid": 80, "process": "mspaint.exe"},
            "elements": [{"control_type": "Button", "name": "Not now", "enabled": True}],
        },
        {
            "captured_at": base + 0.3,
            "active_window": {"title": "Untitled - Paint", "hwnd": 71, "pid": 80, "process": "mspaint.exe"},
            "elements": [],
        },
    ])

    def skill_choose(_data):
        raise nuace.Pending("Unexpected dialog")

    skill = SimpleNamespace(
        goal=nuace.Goal("draw", "done", (), (), (), (), "low", ("Paint",)),
        graph=(nuace.Subgoal("draw", (), "", "Draw", 1),),
        started=True,
        process="mspaint.exe",
        dialog=None,
        mode="draw",
        hint="",
        choose=skill_choose,
        verify=lambda *_a: True,
    )
    drv = SimpleNamespace(name="rust", available=True, adaptive_scene=lambda _p: next(scenes), check_target=lambda *a: None)
    task = nuace.AdaptiveTask(drv, lambda *_a, **_kw: None)
    task.plan(skill)
    proposal = task.select()
    assert proposal.tool == "app_click"
    assert proposal.args == {"window": "What's new", "control": "Not now"}
    task.validate(proposal)
    task.move(nuace.Phase.EXECUTING)
    outcome = ToolOutcome(True, "Clicked Not now", {"delivered": True, "sent": True})
    task.compare(proposal, outcome, threading.Event())
    assert outcome.data["stage_complete"] is False
    assert outcome.data["verified"] is True
    assert task._active_modal_dismiss is None
    # If the exact same modal appeared again, refuse to loop.
    same_scene = {
        "captured_at": base + 0.4,
        "active_window": {"title": "What's new", "class_name": "#32770", "hwnd": 70, "pid": 80, "process": "mspaint.exe"},
        "elements": [{"control_type": "Button", "name": "Not now", "enabled": True}],
    }
    drv.adaptive_scene = lambda _p: same_scene
    with pytest.raises(nuace.Blocked, match="stayed open"):
        task.select()


# ---------------------------------------------------------------------------
# A4 — Routing guard rejects compound & URL requests before Start Menu lookup
# ---------------------------------------------------------------------------


def test_a4_whole_native_request_rejects_compound_and_urls_before_resolve(monkeypatch):
    from nikki.automation import app_launcher

    def fail_resolve(_name):
        raise AssertionError("resolve must not be called for compound or URL goals")

    monkeypatch.setattr(app_launcher, "resolve", fail_resolve)
    assert control._whole_native_request("open notepad and type hello") is None
    assert control._whole_native_request("open shop.example.test") is None
    assert control._whole_native_request("launch github.com") is None
