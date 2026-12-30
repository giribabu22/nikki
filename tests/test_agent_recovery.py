from __future__ import annotations


import psutil



def _browser_processes(since: float) -> list[psutil.Process]:
    procs = []
    for p in psutil.Process().children(recursive=True):
        try:
            name = p.name().lower()
            if ("chrome" in name or "headless_shell" in name) and p.create_time() >= since - 1:
                procs.append(p)
        except psutil.Error:
            continue
    return procs


def test_replan_triggered_after_two_step_failures_and_recovers(tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    store = AgentStore(tmp_path / "replan.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    desktop = FakeDesktop()
    desktop.fail_tools = {"app_click"}
    desktop.ocr_boxes = [{"label": "Save", "x": 420, "y": 310}]
    events = []
    script = Script(
        call("app_click", window="CustomApp", control="Save"),
        call("app_click", window="CustomApp", control="Save"),
        call("mouse_click", x=420, y=310, window="CustomApp"),
        finish("Saved via fallback."),
    )
    runner = TaskRunner(
        step_model=script,
        adapters={"windows": desktop},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=False),
        max_steps=8,
    )
    runner.add_listener(events.append)
    try:
        tid = runner.start("open CustomApp and click Save")
        assert runner.join(10)
        view = runner.view()
        assert view["status"] == "completed"
        assert any(s["tool"] == "mouse_click" and s["verdict"] == "verified" for s in view["steps"])
        replan_events = [e for e in events if e["type"] == "replan"]
        assert len(replan_events) == 1
        assert replan_events[0]["failed_step"]["attempts"] == 2
        assert replan_events[0]["failed_step"]["status"] == "failed"
        assert "Re-planned" in script.messages[2][1]["content"]
        assert "mouse_click(x=420, y=310" in script.messages[2][1]["content"]

        saved = store.load_plan(tid)
        steps = saved["plan_steps"]
        assert steps[0]["status"] == "failed" and steps[0]["attempts"] == 2 and steps[0]["error"] == "click_failed"
        replan_step = next(s for s in steps if s["id"].startswith("replan_"))
        assert replan_step["status"] == "done" and replan_step["attempts"] >= 1
    finally:
        store.close()


def test_replan_exhaustion_escalates_to_cloud_or_fails_cleanly(tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    store = AgentStore(tmp_path / "escalate.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    desktop = FakeDesktop()
    desktop.fail_tools = {"app_click"}

    # With escalate_model: 2 failures -> replan -> 2 more failures -> escalates to cloud
    events = []
    local = Script(
        call("app_click", window="CustomApp", control="Save"),
        call("app_click", window="CustomApp", control="Save"),
        call("app_click", window="CustomApp", control="Save"),
        call("app_click", window="CustomApp", control="Save"),
    )
    cloud = Script(call("mouse_click", x=420, y=310, window="CustomApp"), finish("Cloud recovered."))
    runner = TaskRunner(
        step_model=local,
        escalate_model=cloud,
        adapters={"windows": desktop},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=False),
        max_steps=10,
    )
    runner.add_listener(events.append)
    try:
        runner.start("open CustomApp and click Save")
        assert runner.join(10)
        view = runner.view()
        assert view["status"] == "completed"
        assert any(s["tool"] == "mouse_click" and s["verdict"] == "verified" for s in view["steps"])
        assert any(e["type"] == "replan" for e in events)
        assert any(e["type"] == "escalated" for e in events)
        assert len(cloud.messages) == 2

        # Without escalate_model: 2 failures -> replan -> 2 more failures -> fails cleanly
        desktop2 = FakeDesktop()
        desktop2.fail_tools = {"app_click"}
        runner2 = TaskRunner(
            step_model=Script(
                call("app_click", window="CustomApp", control="Save"),
                call("app_click", window="CustomApp", control="Save"),
                call("app_click", window="CustomApp", control="Save"),
                call("app_click", window="CustomApp", control="Save"),
            ),
            adapters={"windows": desktop2},
            store=store,
            broker=broker,
            policy_loader=lambda: AgentPolicy(desktop_needs_approval=False),
            max_steps=10,
        )
        tid2 = runner2.start("open CustomApp and click Save")
        assert runner2.join(10)
        view2 = runner2.view()
        reason2 = view2["reason"].lower()
        assert view2["status"] == "failed" and (
            "re-planning" in reason2 or "failed twice in a row" in reason2
        )
        if "re-planning" in reason2:
            saved2 = store.load_plan(tid2)
            assert any(s["id"].startswith("replan_") and s["status"] == "failed" for s in saved2["plan_steps"])
    finally:
        store.close()


def test_uia_click_miss_triggers_vision_and_coordinate_recovery(tmp_path, monkeypatch):
    import base64
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from nikki.ai import llm
    from test_agent_task_runner import FakeDesktop, Script, call, finish

    b64 = base64.b64encode(b"desktop-bytes").decode("ascii")
    monkeypatch.setattr(llm, "vision_available", lambda: True)
    monkeypatch.setattr(llm, "query_vision", lambda *a, **k: "The Save button is at (350, 240).")

    store = AgentStore(tmp_path / "vision_recover.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    approvals = []
    broker.add_presenter(lambda req: (approvals.append(req.summary), broker.decide(req.approval_id, True, "dialog")))
    desktop = FakeDesktop()
    desktop.controls = [{"name": "File"}, {"name": "Edit"}]
    desktop.screenshot_b64 = b64
    desktop.fail_tools = {"app_click"}

    script = Script(
        call("app_click", window="CustomApp", control="Save"),
        call("app_click", window="CustomApp", control="Save"),
        call("mouse_click", x=350, y=240, window="CustomApp"),
        finish("Recovered with vision coordinates."),
    )
    runner = TaskRunner(
        step_model=script,
        adapters={"windows": desktop},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=True),
        max_steps=8,
    )
    try:
        runner.start("click Save in CustomApp")
        assert runner.join(10)
        view = runner.view()
        assert view["status"] == "completed"
        assert any(s["tool"] == "mouse_click" and s["verdict"] == "verified" for s in view["steps"])
        assert desktop.screenshot_calls == 1
        step3_prompt = script.messages[2][1]["content"]
        assert "Vision hint (from screenshot):" in step3_prompt
        assert "mouse_click(x=350, y=240" in step3_prompt
        assert ("mouse_click", {"x": 350, "y": 240, "window": "CustomApp"}) in desktop.calls
        assert any("Perform mouse click on CustomApp" in s for s in approvals)
    finally:
        store.close()
