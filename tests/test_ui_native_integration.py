"""UI submission, native dispatch, backend isolation and honest-result regression."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.agent import control, drivers, everyday
from nikki.automation import commands, native_dispatch, ui_intents, window_controller
from nikki.core.intents import ActionResult, Intent, IntentRegistry, Risk
from nikki.ui.ui_agent_tasks import TASK_CATEGORIES


@pytest.mark.parametrize("category", TASK_CATEGORIES)
def test_category_examples_have_registered_commands(category):
    for prompt in TASK_CATEGORIES[category][1]:
        matched = commands.REGISTRY.match(prompt)
        assert matched is not None, prompt
        if prompt.startswith(("Agent task:", "Web task:", "Web research:")):
            assert matched[0].name == "AGENT_TASK", (prompt, matched[0].name)


@pytest.mark.parametrize("source", ["voice", "typed", "text"])
@pytest.mark.parametrize("name", sorted(native_dispatch.DESKTOP_INTENTS))
def test_native_handlers_submit_task_without_legacy_execution(monkeypatch, source, name):
    monkeypatch.setenv("NIKKI_COMPUTER_BACKEND", "native")
    original = Mock(side_effect=AssertionError("legacy handler called"))
    registry = IntentRegistry()
    registry.register(Intent(name=name, description=name, risk=Risk.LOW, handler=original))
    native_dispatch.register(registry)
    start = Mock(return_value=(True, "Started"))
    monkeypatch.setattr(control, "start", start)
    state = SimpleNamespace()
    result = registry.get(name).handler(state, "Open Calculator", source=source)
    start.assert_called_once_with(state, "Open Calculator", kind="desktop")
    assert result.data == {"task_started": True, "executed": False, "verified": False, "backend": "native"}
    assert result.is_action is False
    original.assert_not_called()


def test_python_default_and_handler_are_preserved(monkeypatch):
    monkeypatch.delenv("NIKKI_COMPUTER_BACKEND", raising=False)
    assert drivers.selected_backend() == "python"
    registry = IntentRegistry()
    original = Mock(return_value=ActionResult(intent="OPEN_APP"))
    registry.register(Intent(name="OPEN_APP", description="Open", risk=Risk.LOW, handler=original))
    native_dispatch.register(registry)
    native_dispatch.register(registry)
    registry.get("OPEN_APP").handler(None, "Open Calculator", source="voice")
    original.assert_called_once_with(None, "Open Calculator", source="voice")


@pytest.mark.parametrize("module", [ui_intents, window_controller])
def test_driver_initialization_error_cannot_select_python(monkeypatch, module):
    monkeypatch.setattr(drivers, "get_driver", Mock(side_effect=RuntimeError("native unavailable")))
    with pytest.raises(RuntimeError, match="native unavailable"):
        module._rust_driver()


@pytest.mark.parametrize("accepted", [True, False])
def test_native_submission_never_triggers_legacy_verification_or_rescue(monkeypatch, accepted):
    monkeypatch.setattr(everyday, "enabled", lambda: True)
    monkeypatch.setattr(everyday, "snapshot", lambda *a, **k: {})
    monkeypatch.setattr(everyday, "verify", Mock(side_effect=AssertionError("premature verification")))
    monkeypatch.setattr(everyday, "_rescue", Mock(side_effect=AssertionError("legacy rescue")))
    result = ActionResult(intent="OPEN_APP", ok=accepted, data={"backend": "native", "task_started": accepted})
    out = everyday.dispatch_checked(None, "Open Calculator", dispatch=lambda *a, **k: result)
    assert out.status == ("started" if accepted else "failed")


def test_uncertain_results_do_not_claim_completion():
    assert "done" not in everyday.summary([everyday.StepResult("x", "test", "unknown")])
    assert "done" not in everyday.summary([everyday.StepResult("x", "test", "unchecked")])


def test_native_dispatch_keeps_registry_permission_and_confirmation(monkeypatch):
    from nikki.core import intents

    monkeypatch.setenv("NIKKI_COMPUTER_BACKEND", "native")
    start = Mock(side_effect=AssertionError("must not submit before permission/confirmation"))
    monkeypatch.setattr(control, "start", start)
    monkeypatch.setattr(intents, "respond", lambda *a, **k: None)
    monkeypatch.setattr(intents, "audit_intent", lambda *a, **k: None)
    registry = IntentRegistry()
    registry.register(Intent(name="OPEN_APP", description="Open", risk=Risk.MEDIUM,
                             matcher=lambda _: True, handler=Mock()))
    native_dispatch.register(registry)
    denied = ActionResult(intent="OPEN_APP", ok=False)
    monkeypatch.setattr(intents, "permission_refusal", lambda *a, **k: denied)
    assert registry.dispatch(None, "Open Calculator", source="typed") is denied
    monkeypatch.setattr(intents, "permission_refusal", lambda *a, **k: None)
    assert registry.dispatch(None, "Open Calculator", source="typed").intent == "CONFIRM_REQUIRED"
    start.assert_not_called()


def test_task_category_submission_uses_command_dispatcher(tmp_path):
    from test_agent_tasks_page import FakeControl, _app
    from nikki.ui.ui_agent_tasks import AgentTasksPage

    _app()
    sent = []
    old_control = FakeControl()
    page = AgentTasksPage(control=old_control, command_submit=sent.append,
                          policy_path=tmp_path / "policy.json", runner_getter=lambda: None)
    try:
        for category, (_, examples) in TASK_CATEGORIES.items():
            page.task_category_combo.setCurrentText(category)
            for index, prompt in enumerate(examples):
                page.task_examples_list.setCurrentRow(index)
                page.run_example_btn.click()
                assert sent[-1] == prompt
        assert not old_control.calls
        assert "Request sent" in page.action_label.text()
    finally:
        page.close()


def test_missing_desktop_adapter_does_not_offer_browser():
    from nikki.agent.task_runner import TaskRunner

    runner = object.__new__(TaskRunner)
    runner.adapters = {"browser": SimpleNamespace(name="browser")}
    runner.goal = "Open Calculator"
    assert runner._active_adapters("apps") == []
    assert runner._active_adapters("files") == []
    assert runner._active_adapters("dev") == []


def test_developer_work_in_terminal_remains_developer_work():
    from nikki.agent.task_runner import _classify_plan_domain

    assert _classify_plan_domain("Run git status in terminal", "apps", "interactive", True) == "dev"
    assert _classify_plan_domain("Open Calculator", "apps", "interactive", True) == "apps"
