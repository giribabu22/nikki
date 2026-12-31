"""Focused unit tests for P2.3 (universal dialog_guard) and P2.5 (workflow_store replay)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from nikki.agent import dialog_guard, nuace, workflow_store
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.dialog_guard import detect_dialog
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import PlanStep, TaskStatus, ToolOutcome
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import StepChoice, TaskRunner
from nikki.agent.workflow_store import WorkflowStore, args_contain_secret, contains_secret, is_safe_to_store
from nikki.core.db import Database


def _btn(name: str, aid: str = "", **extra: Any) -> dict[str, Any]:
    d: dict[str, Any] = {"name": name, "control_type": "Button", "automation_id": aid, "enabled": True}
    d.update(extra)
    return d


# ---------------------------------------------------------------------------
# P2.3: Universal Modal / Dialog Detector
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title,proc,cls_name",
    [
        ("Untitled - Notepad", "notepad.exe", "Notepad"),
        ("Budget.xlsx - Excel", "excel.exe", "XLMAIN"),
        ("Report.docx - Word", "winword.exe", "OpusApp"),
        ("Docs - Google Chrome", "chrome.exe", "Chrome_WidgetWin_1"),
        ("Untitled", "customapp.exe", "CustomMainWindow"),
    ],
)
def test_regular_app_windows_are_not_modal(title: str, proc: str, cls_name: str):
    scene = {
        "active_window": {"title": title, "process": proc, "class_name": cls_name},
        "elements": [_btn("Save"), _btn("Close"), {"name": "Document", "control_type": "Document"}],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is False
    assert info["kind"] == "none"
    assert info["safe_dismiss"] == []
    assert info["risky_buttons"] == []
    assert info["auto_dismiss_allowed"] is False
    assert info["auto_dismiss"] is None


def test_win32_save_dialog_never_auto_dismissed():
    scene = {
        "active_window": {"title": "Enregistrer sous", "process": "notepad.exe", "class_name": "#32770"},
        "elements": [
            {"name": "File name:", "control_type": "Edit", "automation_id": "1001"},
            _btn("Save", "1"),
            _btn("Cancel", "2"),
        ],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is True
    assert info["kind"] == "save"
    assert info["dialog_name"] == "Enregistrer sous"
    assert [b["name"] for b in info["risky_buttons"]] == ["Save"]
    assert [b["name"] for b in info["safe_dismiss"]] == ["Cancel"]
    assert info["auto_dismiss_allowed"] is False
    assert info["auto_dismiss"] is None


def test_destructive_delete_dialog_blocks_auto_dismiss():
    scene = {
        "active_window": {"title": "Confirm", "process": "explorer.exe", "class_name": "#32770"},
        "elements": [_btn("Delete"), _btn("Cancel", "2")],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is True
    assert info["kind"] == "destructive"
    assert [b["name"] for b in info["risky_buttons"]] == ["Delete"]
    assert [b["name"] for b in info["safe_dismiss"]] == ["Cancel"]
    assert info["auto_dismiss_allowed"] is False
    assert info["auto_dismiss"] is None


def test_excel_dont_save_dialog_is_destructive_not_safe():
    scene = {
        "active_window": {"title": "Excel", "process": "excel.exe", "class_name": "XLMAIN"},
        "elements": [
            {
                "name": "Want to save your changes?",
                "control_type": "Dialog",
                "is_modal": True,
                "children": [_btn("Save"), _btn("Don't Save"), _btn("Cancel")],
            },
            # Unrelated outer toolbar button must be ignored when dialog children are present.
            _btn("Dismiss banner"),
        ],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is True
    assert info["kind"] == "destructive"
    risky_names = {b["name"] for b in info["risky_buttons"]}
    assert risky_names == {"Save", "Don't Save"}
    assert [b["name"] for b in info["safe_dismiss"]] == ["Cancel"]
    assert info["auto_dismiss_allowed"] is False
    assert info["auto_dismiss"] is None


@pytest.mark.parametrize(
    "label",
    ["Allow", "Install", "Grant", "Permit", "Trust", "Run", "Authorize", "Approve"],
)
def test_permission_and_installer_prompts_never_auto_dismiss(label: str):
    scene = {
        "active_window": {"title": "System Prompt", "process": "setup.exe", "class_name": "#32770"},
        "elements": [_btn(label), _btn("Not now")],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is True
    assert info["kind"] == "permission"
    assert [b["name"] for b in info["risky_buttons"]] == [label]
    assert info["auto_dismiss_allowed"] is False
    assert info["auto_dismiss"] is None


def test_payment_dialog_blocks_auto_dismiss():
    scene = {
        "active_window": {"title": "Browser", "process": "chrome.exe", "is_modal": True},
        "elements": [_btn("Pay now"), _btn("Cancel")],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is True
    assert info["kind"] == "payment"
    assert info["auto_dismiss_allowed"] is False
    assert info["auto_dismiss"] is None


def test_ok_is_always_risky_never_safe():
    scene = {
        "active_window": {"title": "Notice", "process": "app.exe", "class_name": "#32770"},
        "elements": [_btn("OK", "1"), _btn("Cancel", "2")],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is True
    assert [b["name"] for b in info["risky_buttons"]] == ["OK"]
    assert all(b["name"].lower() != "ok" for b in info["safe_dismiss"])
    assert info["auto_dismiss_allowed"] is False
    assert info["auto_dismiss"] is None


def test_spoofed_cancel_automation_id_on_delete_stays_risky():
    scene = {
        "active_window": {"title": "Dialog", "process": "app.exe", "class_name": "#32770"},
        "elements": [_btn("Delete permanently", aid="cancel")],
    }
    info = detect_dialog(scene)
    assert info["kind"] == "destructive"
    assert [b["name"] for b in info["risky_buttons"]] == ["Delete permanently"]
    assert info["safe_dismiss"] == []
    assert info["auto_dismiss_allowed"] is False


def test_benign_onboarding_dialog_allows_safe_dismiss():
    scene = {
        "active_window": {"title": "Word", "process": "winword.exe", "class_name": "OpusApp"},
        "elements": [
            {
                "name": "What's new",
                "control_type": "Dialog",
                "children": [_btn("Not now", "not_now")],
            }
        ],
    }
    info = detect_dialog(scene)
    assert info["is_modal"] is True
    assert info["dialog_name"] == "What's new"
    assert info["kind"] == "modal_dialog"
    assert info["risky_buttons"] == []
    assert info["auto_dismiss_allowed"] is True
    assert info["auto_dismiss"] == {"name": "Not now", "automation_id": "not_now", "control_type": "Button"}


def test_nuace_integration_exposes_detect_dialog_without_leaking_text():
    assert nuace.detect_dialog is detect_dialog
    scene = {
        "active_window": {"title": "Secret token 12345", "process": "notepad.exe", "class_name": "#32770"},
        "elements": [_btn("Delete secret", "1"), _btn("Cancel", "2")],
        "monitors": [],
    }
    view = nuace.structural_view(scene)
    assert view["is_modal"] is True
    assert view["modal_kind"] == "destructive"
    dumped = json.dumps(view)
    assert "Secret token" not in dumped
    assert "Delete secret" not in dumped


def test_detect_dialog_handles_invalid_inputs():
    assert detect_dialog(None)["is_modal"] is False
    assert detect_dialog({})["is_modal"] is False


# ---------------------------------------------------------------------------
# P2.5: WorkflowStore helpers & TaskRunner replay/recording
# ---------------------------------------------------------------------------


def test_secret_detection_helpers():
    assert contains_secret("type my password into app") is True
    assert contains_secret("paste sk-1234567890abcdef1234") is True
    assert contains_secret("enter card 4111 1111 1111 1111") is True
    assert contains_secret("open notepad and write meeting notes") is False
    assert args_contain_secret({"window": "App", "text": "ghp_abcdefghijklmnopqrstuvwxyz"}) is True
    assert args_contain_secret({"window": "Notepad", "text": "hello world"}) is False
    assert is_safe_to_store("open notepad and type hello", [PlanStep("s1", "Open Notepad", "windows")]) is True
    assert is_safe_to_store("login with password", [PlanStep("s1", "Enter password", "windows")]) is False
    assert (
        is_safe_to_store(
            "open app and confirm",
            [PlanStep("s1", "Open app", "windows")],
            executed_steps=[{"class": "destructive", "brief": "delete", "summary": "ok"}],
        )
        is False
    )


def test_workflow_store_survives_corrupt_row_and_skips_unreliable(tmp_path: Path):
    wf_store = WorkflowStore(path=tmp_path / "wf.db")
    try:
        good = wf_store.save_workflow(
            "good-wf",
            "open notepad and write summary",
            [PlanStep("s1", "Open Notepad", "windows"), PlanStep("s2", "Type summary", "windows")],
            trigger="open notepad and write summary",
        )
        bad = wf_store.save_workflow(
            "bad-wf",
            "open calc and add numbers",
            [PlanStep("s1", "Open Calc", "windows")],
            trigger="open calc and add numbers",
        )
        wf_store.record_run(bad["id"], "failed", verdict="failed")
        wf_store.record_run(bad["id"], "failed", verdict="failed")
        wf_store.record_run(good["id"], "completed", verdict="verified")

        # Inject a corrupt JSON row directly into SQLite.
        with wf_store.db.transaction() as conn:
            conn.execute(
                "INSERT INTO workflows (id, name, goal_template, steps_json, trigger_phrase, tags_json, "
                "enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 1, 1.0, 1.0)",
                ("corrupt1", "corrupt", "open notepad", "{not valid json", "open notepad", "[]"),
            )

        listed = wf_store.list_workflows(enabled_only=True)
        assert {w["id"] for w in listed} == {good["id"], bad["id"]}
        assert wf_store.find_matching_workflow("open calc and add numbers", require_reliable=True) is None
        matched = wf_store.find_matching_workflow("open notepad and write summary", require_reliable=True)
        assert matched is not None and matched["id"] == good["id"]
    finally:
        wf_store.close()


def test_task_runner_replays_workflow_with_zero_planner_llm_and_keeps_gateway(tmp_path: Path):
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    wf_store = WorkflowStore(path=tmp_path / "wf.db")
    broker = ApprovalBroker(store)
    approvals_seen: list[Any] = []

    def approve_all(req: Any) -> None:
        approvals_seen.append(req)
        broker.decide(req.approval_id, True, "test")

    broker.add_presenter(approve_all)
    wf = wf_store.save_workflow(
        "notepad-note",
        "open notepad and type weekly status",
        [
            PlanStep("wf_1", "Open Notepad window", "windows"),
            PlanStep("wf_2", "Type weekly status note", "windows"),
        ],
        trigger="open notepad and type weekly status",
    )
    wf_store.record_run(wf["id"], "completed", verdict="verified")

    desktop = FakeDesktop()
    planner_calls = 0

    def forbid_planner(messages: list, max_tokens: int) -> str:
        nonlocal planner_calls
        planner_calls += 1
        raise AssertionError("Upfront planner LLM must NOT be called on a workflow match!")

    script = Script(
        call("app_open", app="Notepad"),
        call("app_type", window="Notepad", control="Edit", text="weekly status"),
        finish("Done."),
    )
    events: list[dict[str, Any]] = []
    runner = TaskRunner(
        step_model=script,
        text_model=forbid_planner,
        adapters={"windows": desktop},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=True),
        max_steps=8,
        workflow_store=wf_store,
    )
    runner.add_listener(events.append)
    try:
        runner.start("open notepad and type weekly status")
        assert runner.join(10)
        view = runner.view()
        assert view["status"] == TaskStatus.COMPLETED.value
        assert view["verdict"] == "verified"
        # 0 upfront planner LLM call!
        assert planner_calls == 0
        # Plan seeded from workflow store and emitted as replayed.
        plan_events = [e for e in events if e["type"] == "plan"]
        assert plan_events and plan_events[0].get("replayed") is True
        assert plan_events[0].get("workflow_id") == wf["id"]
        assert [s["id"] for s in plan_events[0]["steps"]] == ["wf_1", "wf_2"]
        # Gateway + approvals STILL enforced on desktop actions!
        assert len(approvals_seen) >= 1
        # Workflow run count incremented.
        updated = wf_store.get_workflow(wf["id"])
        assert updated is not None and updated["success_count"] == 2
    finally:
        wf_store.close()
        store.close()


def test_task_runner_records_only_verified_non_secret_multistep_runs(tmp_path: Path):
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    wf_store = WorkflowStore(path=tmp_path / "wf.db")
    broker = ApprovalBroker(store)
    policy_loader = lambda: AgentPolicy(desktop_needs_approval=False)

    def run_once(goal: str, script: Script, fail_tools: set[str] | None = None) -> dict[str, Any]:
        desktop = FakeDesktop()
        if fail_tools:
            desktop.fail_tools = fail_tools
        runner = TaskRunner(
            step_model=script,
            adapters={"windows": desktop},
            store=store,
            broker=broker,
            policy_loader=policy_loader,
            max_steps=8,
            workflow_store=wf_store,
        )
        runner.start(goal)
        assert runner.join(10)
        return runner.view()

    try:
        # 1. Secret in tool args -> MUST NOT record.
        v1 = run_once(
            "open notepad and paste meeting code",
            Script(
                call("app_open", app="Notepad"),
                call("app_type", window="Notepad", control="Edit", text="sk-supersecretvalue123456"),
                finish("Done."),
            ),
        )
        assert v1["status"] == "completed"
        assert wf_store.list_workflows() == []

        # 2. Failed run -> MUST NOT record.
        v2 = run_once(
            "open notepad and type draft",
            Script(
                call("app_open", app="Notepad"),
                call("app_type", window="Notepad", control="Edit", text="draft"),
                finish("Failed.", success=False),
            ),
        )
        assert v2["status"] == "failed"
        assert wf_store.list_workflows() == []

        # 3. Single verified step -> MUST NOT record.
        v3 = run_once(
            "open notepad",
            Script(call("app_open", app="Notepad"), finish("Opened.")),
        )
        assert v3["status"] == "completed"
        assert wf_store.list_workflows() == []

        # 4. Verified non-secret multi-step desktop run -> SHOULD record.
        v4 = run_once(
            "open notepad and type morning checklist",
            Script(
                call("app_open", app="Notepad"),
                call("app_type", window="Notepad", control="Edit", text="morning checklist"),
                finish("Done."),
            ),
        )
        assert v4["status"] == "completed" and v4["verdict"] == "verified"
        saved = wf_store.list_workflows()
        assert len(saved) == 1
        assert saved[0]["success_count"] == 1
        assert "morning checklist" in saved[0]["goal_template"].lower()
    finally:
        wf_store.close()
        store.close()


def test_task_runner_survives_broken_workflow_store(tmp_path: Path):
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    class BrokenStore:
        def find_matching_workflow(self, *a: Any, **k: Any) -> Any:
            raise sqlite3.DatabaseError("database disk image is malformed")

        def save_workflow(self, *a: Any, **k: Any) -> Any:
            raise sqlite3.DatabaseError("corrupt")

        def record_run(self, *a: Any, **k: Any) -> Any:
            raise sqlite3.DatabaseError("corrupt")

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    desktop = FakeDesktop()
    runner = TaskRunner(
        step_model=Script(
            call("app_open", app="Notepad"),
            call("app_type", window="Notepad", control="Edit", text="hello"),
            finish("Done."),
        ),
        adapters={"windows": desktop},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=False),
        max_steps=8,
        workflow_store=BrokenStore(),
    )
    try:
        runner.start("open notepad and type hello")
        assert runner.join(10)
        assert runner.view()["status"] == "completed"
    finally:
        store.close()


# ---------------------------------------------------------------------------
# Freeform Paint stroke_planner wiring (#42 / #43)
# ---------------------------------------------------------------------------


def test_task_runner_wires_text_model_as_paint_stroke_planner_for_freeform_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from nikki.agent import drivers
    from nikki.agent.nuace import AdaptiveTask
    from test_nuace import Desktop

    monkeypatch.setattr(AdaptiveTask, "delay", 0.001)
    monkeypatch.setattr("nikki.core.permissions.is_granted", lambda key: True)

    seen_prompts: list[str] = []

    def fake_text_model(messages: list, max_tokens: int) -> str:
        seen_prompts.append(str(messages[0]["content"]))
        return json.dumps({
            "strokes": [
                {"colour": "black", "points": [[0.1, 0.8], [0.1, 0.3], [0.3, 0.3], [0.3, 0.8]]},
                {"colour": "black", "points": [[0.4, 0.8], [0.4, 0.2], [0.65, 0.2], [0.65, 0.8]]},
            ]
        })

    # 1. Freeform prompt ("draw a city") calls text_model once and passes through approvals.
    screen = Desktop()
    screen.tool = "Pencil"
    monkeypatch.setattr(drivers, "get_driver", lambda: screen)
    store = AgentStore(tmp_path / "paint_freeform.db", key=b"p" * 32)
    broker = ApprovalBroker(store)
    approvals: list[Any] = []

    def approve(req: Any) -> None:
        approvals.append(req)
        broker.decide(req.approval_id, True, "dialog")

    broker.add_presenter(approve)
    runner = TaskRunner(
        step_model=lambda *_: pytest.fail("unexpected step model"),
        text_model=fake_text_model,
        adapters={"windows": screen},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=True),
    )
    monkeypatch.setattr(runner, "_preflight_sensitive_window", lambda: None)
    try:
        runner.start("Open Paint and draw a city", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary
        assert runner.verdict == "verified"
        assert len(seen_prompts) == 1
        assert "city" in seen_prompts[0].lower()
        assert len(approvals) >= 1

        # 2. Built-in preset ("draw a house") makes ZERO planner LLM calls.
        seen_prompts.clear()
        screen2 = Desktop()
        screen2.tool = "Pencil"
        monkeypatch.setattr(drivers, "get_driver", lambda: screen2)
        runner2 = TaskRunner(
            step_model=lambda *_: pytest.fail("unexpected step model"),
            text_model=fake_text_model,
            adapters={"windows": screen2},
            store=store,
            broker=broker,
            policy_loader=AgentPolicy,
        )
        monkeypatch.setattr(runner2, "_preflight_sensitive_window", lambda: None)
        runner2.start("Open Paint and draw a house", task_type="nuace")
        assert runner2.join(8)
        assert runner2.status == TaskStatus.COMPLETED, runner2.summary
        assert seen_prompts == []

        # 3. Freeform prompt with NO model available fails honestly (no 9-shape refusal).
        screen3 = Desktop()
        monkeypatch.setattr(drivers, "get_driver", lambda: screen3)
        runner3 = TaskRunner(
            step_model=lambda *_: pytest.fail("unexpected step model"),
            adapters={"windows": screen3},
            store=store,
            broker=broker,
            policy_loader=AgentPolicy,
        )
        monkeypatch.setattr(runner3, "_preflight_sensitive_window", lambda: None)
        runner3.start("Open Paint and draw a city", task_type="nuace")
        assert runner3.join(8)
        assert runner3.status == TaskStatus.FAILED
        assert "ai model" in runner3.summary.lower()
        assert "try 'draw a red circle" not in runner3.summary.lower()
    finally:
        store.close()
