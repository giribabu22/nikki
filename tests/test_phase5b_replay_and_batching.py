"""Phase 5B tests: zero-LLM parameterized procedure replay and hardened general batch guards."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy import AgentPolicy
from nikki.agent.schemas import TaskStatus, ToolOutcome
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import StepChoice, TaskRunner
from nikki.agent.workflow_procedures import (
    ExecutableStep,
    WorkflowProcedure,
    extract_template_params,
    instantiate_procedure,
    parameterize_goal_and_steps,
    sanitize_args_for_recording,
)
from nikki.agent.workflow_store import WorkflowStore


def test_parameterization_sanitizes_volatile_keys_and_fails_closed_on_secrets():
    raw = {
        "window": "Notepad",
        "control": "Edit",
        "text": "weekly status",
        "hwnd": 12345,
        "expected_hwnd": 12345,
        "pid": 999,
        "element_id": "uia-42",
        "step": 2,
    }
    clean = sanitize_args_for_recording(raw)
    assert clean == {"window": "Notepad", "control": "Edit", "text": "weekly status"}

    steps = (
        ExecutableStep(id="s1", tool="app_open", args={"app": "Notepad"}, expected_app="notepad"),
        ExecutableStep(id="s2", tool="app_type", args=clean, expected_app="notepad", expected_label="Edit"),
    )
    tmpl, param_steps = parameterize_goal_and_steps("open notepad and type 'weekly status'", steps)
    assert tmpl == "open notepad and type {param_1}"
    assert param_steps[1].args["text"] == "{param_1}"

    params = extract_template_params(tmpl, "open notepad and type 'monthly report'")
    assert params == {"param_1": "monthly report"}
    proc = WorkflowProcedure(
        id="wp-test-1",
        name="auto:test",
        app="notepad",
        context_version="auto_verified_v1",
        steps=param_steps,
        user_reviewed=True,
    )
    bound = instantiate_procedure(proc, params)
    assert bound is not None
    assert bound[1].args["text"] == "monthly report"

    # Missing parameter or secret substitution must fail closed.
    assert instantiate_procedure(proc, {}) is None
    assert instantiate_procedure(proc, {"param_1": "sk-1234567890abcdef"}) is None


def test_task_runner_records_parameterized_procedure_and_replays_with_zero_llm(tmp_path: Path):
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    wf_store = WorkflowStore(path=tmp_path / "wf.db")
    broker = ApprovalBroker(store)
    approvals_seen: list[Any] = []

    def approve_all(req: Any) -> None:
        approvals_seen.append(req)
        broker.decide(req.approval_id, True, "test")

    broker.add_presenter(approve_all)
    policy_loader = lambda: AgentPolicy(desktop_needs_approval=True)

    try:
        # Run 1: planned via LLM, verified multi-step run auto-recorded as procedure_v2.
        desktop1 = FakeDesktop()
        runner1 = TaskRunner(
            step_model=Script(
                call("app_open", app="Notepad"),
                call("app_type", window="Notepad", control="Edit", text="weekly status"),
                finish("Done."),
            ),
            adapters={"windows": desktop1},
            store=store,
            broker=broker,
            policy_loader=policy_loader,
            max_steps=8,
            workflow_store=wf_store,
        )
        runner1.start("open notepad and type 'weekly status'")
        assert runner1.join(10)
        assert runner1.view()["status"] == TaskStatus.COMPLETED.value
        assert runner1.view()["verdict"] == "verified"

        procs = wf_store.list_procedures(enabled_only=True)
        assert len(procs) == 1
        assert procs[0].steps[1].args["text"] == "{param_1}"

        # Run 2: new parameter value replays deterministically with ZERO LLM calls,
        # while still going through Gateway and ApprovalBroker.
        approvals_seen.clear()
        desktop2 = FakeDesktop()
        events2: list[dict[str, Any]] = []

        def forbid_llm(_messages: list, _tools: list) -> None:
            raise AssertionError("step_model must NOT be called during zero-LLM procedure replay!")

        runner2 = TaskRunner(
            step_model=forbid_llm,
            text_model=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("text_model must NOT be called!")),
            adapters={"windows": desktop2},
            store=store,
            broker=broker,
            policy_loader=policy_loader,
            max_steps=8,
            workflow_store=wf_store,
        )
        runner2.add_listener(events2.append)
        runner2.start("open notepad and type 'monthly report'")
        assert runner2.join(10)
        view2 = runner2.view()
        assert view2["status"] == TaskStatus.COMPLETED.value
        assert view2["verdict"] == "verified"
        assert runner2._task_perf["n_llm_calls"] == 0
        assert len(approvals_seen) >= 1
        typed = [args for name, args in desktop2.calls if name == "app_type"]
        assert typed and typed[-1]["text"] == "monthly report"
        plan_events = [e for e in events2 if e["type"] == "plan"]
        assert plan_events and plan_events[0].get("replayed") is True and plan_events[0].get("zero_llm") is True

        updated = wf_store.get_workflow(procs[0].id)
        assert updated is not None and updated["success_count"] == 2
    finally:
        wf_store.close()
        store.close()


def test_task_runner_replay_falls_back_to_llm_on_step_failure(tmp_path: Path):
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    wf_store = WorkflowStore(path=tmp_path / "wf.db")
    broker = ApprovalBroker(store)
    policy_loader = lambda: AgentPolicy(desktop_needs_approval=False)

    try:
        proc = WorkflowProcedure(
            id="wp-notepad-fallback",
            name="auto:open-notepad-fallback",
            app="notepad",
            context_version="auto_verified_v1",
            steps=(
                ExecutableStep(id="s1", tool="app_open", args={"app": "Notepad"}, expected_app="notepad"),
                ExecutableStep(
                    id="s2",
                    tool="app_type",
                    args={"window": "Notepad", "control": "Edit", "text": "hello"},
                    expected_app="notepad",
                    expected_label="Edit",
                ),
            ),
            user_reviewed=True,
        )
        wf = wf_store.save_procedure(
            proc,
            goal_template="open notepad and type hello",
            trigger="open notepad and type hello",
            tags=["apps", "auto"],
        )
        wf_store.record_run(wf["id"], "completed", verdict="verified")

        class FlakyOnceDesktop(FakeDesktop):
            def __init__(self) -> None:
                super().__init__()
                self.type_attempts = 0

            def call(self, action):
                if action.tool == "app_type":
                    self.type_attempts += 1
                    if self.type_attempts == 1:
                        return ToolOutcome(False, "Target Edit missing", {}, "element_not_found")
                return super().call(action)

        llm_calls = 0
        fallback_script = Script(
            call("app_type", window="Notepad", control="Edit", text="hello"),
            finish("Recovered via LLM."),
        )

        def fallback_llm(messages: list, tools: list):
            nonlocal llm_calls
            llm_calls += 1
            return fallback_script(messages, tools)

        desktop = FlakyOnceDesktop()
        runner = TaskRunner(
            step_model=fallback_llm,
            adapters={"windows": desktop},
            store=store,
            broker=broker,
            policy_loader=policy_loader,
            max_steps=8,
            workflow_store=wf_store,
        )
        runner.start("open notepad and type hello")
        assert runner.join(10)
        view = runner.view()
        assert view["status"] == TaskStatus.COMPLETED.value
        assert llm_calls >= 1
        updated = wf_store.get_workflow(wf["id"])
        assert updated is not None and updated["failure_count"] == 1
    finally:
        wf_store.close()
        store.close()


def test_task_runner_batch_stops_on_focus_shift_dialog_and_approval(tmp_path: Path):
    from test_agent_task_runner import FakeDesktop, finish

    class DynamicDesktop(FakeDesktop):
        def __init__(self, scenes: list[dict[str, Any]]) -> None:
            super().__init__()
            self._scenes = scenes
            self._idx = 0

        def snapshot(self) -> ToolOutcome:
            data = self._scenes[min(self._idx, len(self._scenes) - 1)]
            self._idx += 1
            return ToolOutcome(True, "ok", data)

    def _run_batch(scenes: list[dict[str, Any]], batch_calls: list[tuple[str, dict[str, Any]]], *, policy: AgentPolicy):
        store = AgentStore(tmp_path / f"agent-{len(scenes)}-{hash(str(batch_calls)) & 0xFFFF}.db", key=b"k" * 32)
        broker = ApprovalBroker(store)
        llm_turns = 0
        desktop = DynamicDesktop(scenes)

        def step_model(_messages: list, _tools: list):
            nonlocal llm_turns
            llm_turns += 1
            if llm_turns == 1:
                first_t, first_a = batch_calls[0]
                return StepChoice(tool=first_t, args=first_a, extra_calls=tuple(batch_calls[1:]))
            return finish("Re-observed after batch stopped.")

        runner = TaskRunner(
            step_model=step_model,
            adapters={"windows": desktop},
            store=store,
            broker=broker,
            policy_loader=lambda: policy,
            max_steps=8,
            workflow_store=False,
        )
        try:
            runner.start("click controls in notepad")
            assert runner.join(10)
            return desktop.calls, llm_turns, runner.view()
        finally:
            store.close()

    base_scene = {"active_window": {"hwnd": 100, "title": "Notepad"}, "elements": []}
    shifted_scene = {"active_window": {"hwnd": 200, "title": "Explorer"}, "elements": []}
    modal_scene = {"active_window": {"hwnd": 100, "title": "Save As", "class_name": "#32770", "is_modal": True}, "elements": []}

    # 1. Focus shift stops queued batch before second click.
    calls, turns, view = _run_batch(
        [base_scene, shifted_scene],
        [
            ("app_click", {"window": "Notepad", "control": "A"}),
            ("app_click", {"window": "Notepad", "control": "B"}),
        ],
        policy=AgentPolicy(desktop_needs_approval=False),
    )
    assert view["status"] == TaskStatus.COMPLETED.value
    assert [n for n, _ in calls] == ["app_click"]
    assert turns == 2

    # 2. Modal dialog opened stops queued batch before second click.
    calls, turns, view = _run_batch(
        [base_scene, modal_scene],
        [
            ("app_click", {"window": "Notepad", "control": "A"}),
            ("app_click", {"window": "Notepad", "control": "B"}),
        ],
        policy=AgentPolicy(desktop_needs_approval=False),
    )
    assert view["status"] == TaskStatus.COMPLETED.value
    assert [n for n, _ in calls] == ["app_click"]
    assert turns == 2

    # 3. Queued step requiring approval stops batch before dispatching step 2.
    store = AgentStore(tmp_path / "approval-batch.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    approvals_seen: list[Any] = []
    broker.add_presenter(lambda req: (approvals_seen.append(req), broker.decide(req.approval_id, True, "ok")))
    desktop = DynamicDesktop([base_scene, base_scene])
    turns = 0

    def approval_model(_m: list, _t: list):
        nonlocal turns
        turns += 1
        if turns == 1:
            return StepChoice(
                tool="app_focus",
                args={"app": "Notepad"},
                extra_calls=(("app_type", {"window": "Notepad", "control": "Edit", "text": "hi"}),),
            )
        return finish("Stopped before approval.")

    runner = TaskRunner(
        step_model=approval_model,
        adapters={"windows": desktop},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=True, ask_once_per_task=False),
        max_steps=8,
        workflow_store=False,
    )
    try:
        runner.start("focus and type in notepad")
        assert runner.join(10)
        assert [n for n, _ in desktop.calls] == ["app_focus"]
        assert all(r.details.get("action") != "type" for r in approvals_seen)
        assert turns == 2
    finally:
        store.close()


def test_task_runner_replay_rejects_secret_parameter_injection(tmp_path: Path):
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    wf_store = WorkflowStore(path=tmp_path / "wf.db")
    broker = ApprovalBroker(store)
    policy_loader = lambda: AgentPolicy(desktop_needs_approval=False)

    try:
        proc = WorkflowProcedure(
            id="wp-secret-guard",
            name="auto:open-notepad-param",
            app="notepad",
            context_version="auto_verified_v1",
            steps=(
                ExecutableStep(id="s1", tool="app_open", args={"app": "Notepad"}, expected_app="notepad"),
                ExecutableStep(
                    id="s2",
                    tool="app_type",
                    args={"window": "Notepad", "control": "Edit", "text": "{param_1}"},
                    expected_app="notepad",
                    expected_label="Edit",
                ),
            ),
            user_reviewed=True,
        )
        wf = wf_store.save_procedure(
            proc,
            goal_template="open notepad and type {param_1}",
            trigger="open notepad and type {param_1}",
            tags=["apps", "auto"],
        )
        wf_store.record_run(wf["id"], "completed", verdict="verified")

        desktop = FakeDesktop()
        events: list[dict[str, Any]] = []
        runner = TaskRunner(
            step_model=Script(finish("Refused to replay secret.")),
            adapters={"windows": desktop},
            store=store,
            broker=broker,
            policy_loader=policy_loader,
            max_steps=4,
            workflow_store=wf_store,
        )
        runner.add_listener(events.append)
        runner.start("open notepad and type 'sk-1234567890abcdef'")
        assert runner.join(10)
        assert desktop.calls == []
        plan_events = [e for e in events if e["type"] == "plan"]
        assert not any(e.get("zero_llm") for e in plan_events)
    finally:
        wf_store.close()
        store.close()

