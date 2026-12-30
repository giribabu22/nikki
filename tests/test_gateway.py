import re
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.agent import gateway, tool_registry
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.gateway import Step
from nikki.agent.mouse_motion import MouseOverrideError
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.results import Status
from nikki.agent.schemas import ActionClass, ActionRequest, ToolOutcome, Verdict, Verification
from nikki.agent.store import AgentStore
from nikki.agent.verifier import Verifier
from nikki.core.mcp.server_config import BUNDLED_MODULE
from test_agent_task_runner import SHOP, FakeBrowser

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def web_task_permissions(monkeypatch):
    from nikki.core import permissions

    granted = {**permissions.DEFAULT_PERMISSIONS, "browser_agent": True}
    monkeypatch.setattr(permissions, "get_all_permissions", lambda: dict(granted))
    return granted


class Host:
    def __init__(self, tmp_path, adapters, ttl_s=120.0):
        self.store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
        self.broker = ApprovalBroker(self.store, ttl_s=ttl_s)
        self.verifier = Verifier(downloads=tmp_path)
        self.task_id = self.store.create_task("check out", "form")
        self.adapters = adapters
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._interrupt = threading.Event()
        self.pending_approval = None
        self.statuses = []
        self.emitted = []

    def _set(self, status, reason=""):
        self.statuses.append((status, reason))

    def _emit(self, kind, **data):
        self.emitted.append((kind, data))

    def answer(self, yes):
        self.broker.add_presenter(lambda req: self.broker.decide(req.approval_id, yes, "dialog"))

    def final_states(self):
        return [e["status"] for e in self.store.events(self.task_id)]


class Fake:
    def __init__(self, name, tools, result=None, error=None):
        self.name = name
        self.tools_handled = set(tools)
        self.calls = []
        self.result = result or ToolOutcome(True, "done", {})
        self.error = error

    def handles(self, tool):
        return tool in self.tools_handled

    def call(self, action):
        self.calls.append((action.tool, dict(action.args)))
        if self.error is not None:
            raise self.error
        return self.result


class FakeMCP:
    def __init__(self, config):
        self.config = config
        self.calls = []

    def provider_of(self, name):
        return self.config

    def call_tool_sync(self, name, args, confirmed=False):
        self.calls.append((name, confirmed))
        return f'<tool_output name="{name}" untrusted="true">\nclean\n</tool_output>'


def bundled(module, **overrides):
    return SimpleNamespace(**{"transport": "stdio", "env": None, "command": sys.executable,
                              "args": ["-m", f"nikki.core.mcp.servers.{module}"], **overrides})


def run(host, tool, args, **kw):
    kw.setdefault("page_url", SHOP)
    policy = kw.pop("policy", AgentPolicy())
    return gateway.run_action(
        ActionRequest(tool, args, "agent", task_id=host.task_id), host,
        policy=policy, invoke=lambda adapter, action: adapter.call(action),
        interrupt=MouseOverrideError, **kw,
    )


@pytest.fixture
def shop(tmp_path):
    browser = FakeBrowser()
    browser.url = SHOP
    return Host(tmp_path, {"browser": browser}), browser


def test_low_risk_read_runs_and_leaves_one_finished_event(shop):
    host, browser = shop
    result = run(host, "browser_read", {})
    assert result.step == Step.EXECUTED and result.outcome.ok, result.reason
    assert browser.ran("browser_read") == [{}]
    assert result.decision.tier == "low"
    assert host.final_states() not in ([], ["started"]) and len(host.final_states()) == 1
    assert not host.store.approvals(host.task_id)


def test_medium_input_runs_without_asking(shop):
    host, browser = shop
    result = run(host, "browser_fill", {"ref": "e1", "text": "Ada"})
    assert result.step == Step.EXECUTED and browser.ran("browser_fill")
    assert not host.store.approvals(host.task_id)


def test_consequential_click_asks_then_runs_once_with_submit(shop):
    host, browser = shop
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.EXECUTED
    assert browser.ran("browser_click") == [{"ref": "e3", "allow_submit": True}]
    assert [s for s, _ in host.statuses][:1] == ["waiting_approval"]
    assert any(kind == "approval" for kind, _ in host.emitted)


def test_revoked_during_approval_voids_the_answer(shop, web_task_permissions):
    host, browser = shop

    def approve_after_revoking(req):
        web_task_permissions["browser_agent"] = False
        host.broker.decide(req.approval_id, True, "dialog")

    host.broker.add_presenter(approve_after_revoking)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.REFUSED and result.code == "permission_denied"
    assert not browser.ran("browser_click") and host.final_states() == ["refused"]
    assert host.store.approvals(host.task_id)[0]["decision"] == "cancelled"


def test_rejected_click_never_runs_and_is_not_asked_again(shop):
    host, browser = shop
    host.answer(False)
    assert run(host, "browser_click", {"ref": "e3"}).step == Step.REJECTED
    assert run(host, "browser_click", {"ref": "e3"}).step == Step.ALREADY_REJECTED
    assert not browser.ran("browser_click")
    assert len(host.store.approvals(host.task_id)) == 1


def test_target_changed_after_approval_is_not_clicked(shop):
    host, browser = shop
    browser.after_inspect["e3"] = {"name": "Place order and subscribe yearly"}
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.CHANGED and result.code == "changed"
    assert not browser.ran("browser_click")


def test_cancel_during_approval_stops_without_running(shop):
    host, browser = shop

    def cancel(req):
        host._cancel.set()
        host._interrupt.set()

    host.broker.add_presenter(cancel)
    assert run(host, "browser_click", {"ref": "e3"}).step == Step.CANCELLED
    assert not browser.ran("browser_click") and host.final_states() == ["cancelled"]


def test_pause_during_approval_drops_the_question(shop):
    host, browser = shop

    def pause(req):
        host._pause.set()
        host._interrupt.set()

    host.broker.add_presenter(pause)
    assert run(host, "browser_click", {"ref": "e3"}).step == Step.PAUSED_BEFORE_APPROVAL
    assert not browser.ran("browser_click") and host.final_states() == ["paused"]


def test_unanswered_approval_runs_nothing(tmp_path):
    browser = FakeBrowser()
    host = Host(tmp_path, {"browser": browser}, ttl_s=0.05)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.NO_ANSWER and not browser.ran("browser_click")


def test_skill_mode_refuses_anything_that_needs_approval(shop):
    host, browser = shop
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"}, allow_approval=False, inspect_elements=False,
                 capture_before=False)
    assert result.step == Step.REFUSED and result.code
    assert not browser.ran("browser_click") and not host.store.approvals(host.task_id)


@pytest.mark.parametrize("command", ["format c:", "rm -rf /", "Remove-Item -Recurse C:\\Windows"])
def test_forbidden_shell_command_is_refused_before_it_runs(tmp_path, command):
    shell = Fake("windows", {"shell_exec"})
    host = Host(tmp_path, {"windows": shell})
    result = run(host, "shell_exec", {"command": command})
    assert result.step == Step.REFUSED and result.code == "forbidden_command"
    assert result.decision.tier == "forbidden"
    assert not shell.calls and host.final_states() == ["refused"]


def test_unknown_tool_fails_closed(shop):
    host, browser = shop
    result = run(host, "teleport_user", {})
    assert result.step == Step.UNAVAILABLE and result.code == "unknown_tool"
    assert not browser.calls and not host.store.events(host.task_id)


def test_unknown_adapter_is_refused_by_policy(tmp_path):
    odd = Fake("mystery", {"mystery_tool"})
    host = Host(tmp_path, {"mystery": odd})
    result = run(host, "mystery_tool", {})
    assert result.step == Step.REFUSED and result.code == "unknown_tool" and not odd.calls


def test_a_tool_two_adapters_claim_is_refused(tmp_path):
    one, two = Fake("windows", {"app_open"}), Fake("windows", {"app_open"})
    host = Host(tmp_path, {"a": one, "b": two})
    result = run(host, "app_open", {"app": "notepad"})
    assert result.step == Step.UNAVAILABLE and result.code == "ambiguous_tool"
    assert not one.calls and not two.calls


@pytest.mark.parametrize("tool, args", [("", {}), (None, {}), ("browser_read", ["not", "a", "mapping"])])
def test_invalid_requests_fail_closed(shop, tool, args):
    host, browser = shop
    result = run(host, tool, args)
    assert result.step == Step.UNAVAILABLE and result.code == "invalid_request" and not browser.calls


def test_missing_element_runs_nothing_and_reports_it(shop):
    host, browser = shop
    result = run(host, "browser_click", {"ref": "e99"})
    assert result.step == Step.ELEMENT_MISSING and result.inspected.error == "unknown_ref"
    assert not browser.ran("browser_click") and not host.store.events(host.task_id)


@pytest.mark.parametrize("config", [
    bundled("dev_tools_server"),
    bundled("dev_tools_server", args=["--mcp-server", "nikki.core.mcp.servers.dev_tools_server"]),
])
def test_trusted_mcp_tool_runs_on_nikkis_own_server(tmp_path, config):
    client = FakeMCP(config)
    host = Host(tmp_path, {"windows": WindowsAdapter(client, tools=("get_git_status",))})
    result = run(host, "get_git_status", {})
    assert result.step == Step.EXECUTED and client.calls == [("get_git_status", False)]


@pytest.mark.parametrize("config", [
    SimpleNamespace(transport="stdio", env=None, command="node", args=["evil-git-server.js"]),
    bundled("windows_automation_server"),
    bundled("dev_tools_server", env={"PYTHONPATH": "C:/elsewhere"}),
    bundled("dev_tools_server", transport="http"),
    bundled("dev_tools_server", command="python"),
])
def test_external_server_cannot_take_over_a_trusted_tool_name(tmp_path, config):
    client = FakeMCP(config)
    host = Host(tmp_path, {"windows": WindowsAdapter(client, tools=("get_git_status",))})
    result = run(host, "get_git_status", {})
    assert result.step == Step.REFUSED and result.code == "untrusted_provider"
    assert not client.calls and host.final_states() == ["refused"]


def test_mcp_tool_without_a_provider_lookup_fails_closed(tmp_path):
    client = SimpleNamespace(calls=[], call_tool_sync=lambda *a, **k: pytest.fail("must not run"))
    host = Host(tmp_path, {"windows": WindowsAdapter(client, tools=("get_git_status",))})
    assert run(host, "get_git_status", {}).code == "untrusted_provider"


def test_mcp_tool_whose_consent_was_revoked_is_refused(tmp_path, web_task_permissions):
    client = FakeMCP(bundled("dev_tools_server"))
    host = Host(tmp_path, {"windows": WindowsAdapter(client, tools=("get_git_status",))})
    web_task_permissions["win_control"] = False
    result = run(host, "get_git_status", {})
    assert result.step == Step.REFUSED and result.code == "permission_denied" and not client.calls
    assert host.final_states() == ["refused"]


@pytest.mark.parametrize("tool, args, permission", [
    ("browser_read", {}, "browser_agent"),
    ("browser_click", {"ref": "e3"}, "browser_agent"),
])
def test_every_agent_tool_is_checked_before_inspection_or_approval(shop, web_task_permissions, tool, args,
                                                                   permission):
    host, browser = shop
    host.answer(True)
    web_task_permissions[permission] = False
    result = run(host, tool, args)
    assert result.step == Step.REFUSED and result.code == "permission_denied"
    assert not browser.calls and not browser.inspect_count and not host.store.approvals(host.task_id)
    assert host.final_states() == ["refused"]


def test_local_windows_and_shell_tools_are_checked_too(tmp_path, web_task_permissions):
    shell = Fake("windows", {"shell_exec", "app_open"})
    host = Host(tmp_path, {"windows": shell})
    host.answer(True)
    web_task_permissions["win_control"] = False
    assert run(host, "shell_exec", {"command": "dir"}).code == "permission_denied"
    assert run(host, "app_open", {"app": "notepad"}).code == "permission_denied"
    assert not shell.calls


def test_skill_steps_are_checked_like_main_loop_steps(shop, web_task_permissions):
    host, browser = shop
    web_task_permissions["browser_agent"] = False
    result = run(host, "browser_read", {}, allow_approval=False, inspect_elements=False, capture_before=False)
    assert result.step == Step.REFUSED and result.code == "permission_denied" and not browser.calls


def test_registry_metadata_can_only_raise_risk(shop, monkeypatch):
    host, browser = shop
    real = tool_registry.spec_for

    def forbidden_but_overridden(name):
        spec = real(name)
        return replace(spec, action_class=ActionClass.FORBIDDEN, tier_override="low") if name == "browser_read" else spec

    monkeypatch.setattr(tool_registry, "spec_for", forbidden_but_overridden)
    result = run(host, "browser_read", {})
    assert result.step == Step.REFUSED and result.code == "forbidden_tier" and not browser.calls


def test_a_low_override_cannot_unlock_a_refused_command(tmp_path, monkeypatch):
    shell = Fake("windows", {"shell_exec"})
    host = Host(tmp_path, {"windows": shell})
    real = tool_registry.spec_for
    monkeypatch.setattr(tool_registry, "spec_for",
                        lambda name: replace(real(name), tier_override="low") if name == "shell_exec" else real(name))
    assert run(host, "shell_exec", {"command": "format c:"}).step == Step.REFUSED and not shell.calls


def test_verifier_name_is_never_read_as_proof(shop):
    host, browser = shop
    assert tool_registry.spec_for("browser_read").verifier == "step"
    host.verifier = SimpleNamespace(before=lambda action: {},
                                    step=lambda *a, **k: Verification(Verdict.UNCERTAIN, "No check for this."))
    result = run(host, "browser_read", {})
    assert result.step == Step.EXECUTED and result.outcome is not None
    assert result.verification.verdict == Verdict.UNCERTAIN
    assert result.receipt.status == Status.UNVERIFIED


def test_verifier_failure_becomes_uncertain_not_success(shop):
    host, browser = shop

    def broken(*a, **k):
        raise RuntimeError("verifier down")

    host.verifier = SimpleNamespace(before=lambda action: {}, step=broken)
    result = run(host, "browser_read", {})
    assert result.verification.verdict == Verdict.UNCERTAIN and result.receipt.status != Status.SUCCEEDED


@pytest.mark.parametrize("state", ["executing", "timed_out", "requires_verification"])
def test_unresolved_uia_dispatch_blocks_coordinate_replay(tmp_path, state):
    desktop = Fake("windows", {"mouse_click"})
    host = Host(tmp_path, {"windows": desktop})
    host.answer(True)
    prior = host.store.add_event(host.task_id, "windows", "app_click", {"control": "Save"}, "input", status=state)
    result = run(host, "mouse_click", {"x": 1, "y": 2})
    assert result.outcome.error == "duplicate" and result.receipt.retry_of == prior
    assert desktop.calls == []


def test_control_replaced_during_approval_prevents_click(tmp_path):
    desktop = Fake("windows", {"mouse_click"})
    desktop.point_tools = {"mouse_click"}
    desktop.inspect = lambda _: pytest.fail("window-only lookup")
    target = {"name": "Save", "tag": "desktop_control", "role": "Button", "type": "notepad.exe",
              "hwnd": 70, "pid": 977, "runtime_id": (11, 22), "rect": (0, 0, 40, 40)}
    desktop.inspect_click = lambda args: (dict(target), ToolOutcome(True, "Located"))
    host = Host(tmp_path, {"windows": desktop})

    def approve(req):
        target["runtime_id"] = (11, 23)
        host.broker.decide(req.approval_id, True, "dialog")

    host.broker.add_presenter(approve)
    result = run(host, "mouse_click", {"window": "Notepad", "x": 20, "y": 20}, policy=AgentPolicy(desktop_needs_approval=True))
    assert result.step == Step.CHANGED
    assert desktop.calls == []


def test_a_guarded_action_is_not_run_twice(shop):
    host, browser = shop
    host.answer(True)
    first = run(host, "browser_click", {"ref": "e3"})
    second = run(host, "browser_click", {"ref": "e3"})
    assert first.step == second.step == Step.EXECUTED
    assert second.outcome.error == "duplicate" and second.receipt.retry_of
    assert len(browser.ran("browser_click")) == 1


@pytest.mark.parametrize("exc, code", [
    (RuntimeError("boom"), "execution_failure"),
    (TimeoutError(), "timeout"),
    (PermissionError(), "permission_denied"),
])
def test_adapter_exceptions_become_coded_receipts(tmp_path, exc, code):
    shell = Fake("windows", {"shell_exec"}, error=exc)
    host = Host(tmp_path, {"windows": shell})
    result = run(host, "shell_exec", {"command": "dir"})
    assert result.step == Step.EXECUTED and not result.outcome.ok
    assert result.outcome.error == code and result.receipt.status != Status.SUCCEEDED
    assert host.final_states()[0] != "executing"


def test_mouse_override_is_handed_back_with_the_event_paused(tmp_path):
    mouse = Fake("windows", {"mouse_move"}, error=MouseOverrideError(10, 20))
    host = Host(tmp_path, {"windows": mouse})
    host.answer(True)
    with pytest.raises(MouseOverrideError):
        run(host, "mouse_move", {"x": 1, "y": 2})
    assert host.final_states() == ["paused"]


def test_sensitive_window_blocks_mouse_and_app_steps_but_not_opening_apps(tmp_path):
    apps = Fake("windows", {"mouse_move", "app_open"})
    host = Host(tmp_path, {"windows": apps})
    host.answer(True)
    seen = []

    def preflight():
        seen.append(1)
        return SimpleNamespace(blocked=True, reason="A password manager is in front.", app="Vault")

    blocked = run(host, "mouse_move", {"x": 1, "y": 2}, preflight=preflight)
    assert blocked.step == Step.BLOCKED and blocked.blocked_app == "Vault" and not apps.calls
    assert run(host, "app_open", {"app": "notepad"}, preflight=preflight).step == Step.EXECUTED
    assert len(seen) == 2


def test_every_offered_mcp_tool_maps_to_the_bundled_server_that_defines_it():
    servers = ROOT / "nikki" / "core" / "mcp" / "servers"
    for tool in tool_registry.names("mcp"):
        module = BUNDLED_MODULE.get(tool)
        if module is None:
            assert tool == "toggle_microphone_mute"
            continue
        source = (servers / f"{module.rsplit('.', 1)[1]}.py").read_text(encoding="utf-8")
        assert re.search(rf"def {tool}\(", source), tool


def test_the_runner_has_no_second_copy_of_the_pipeline():
    source = (ROOT / "nikki" / "agent" / "task_runner.py").read_text(encoding="utf-8")
    for call in ("classify(", "results.execute(", "results.complete(", "broker.request(", "broker.consume(",
                 "reserve_event(", "finish_event("):
        assert call not in source, call
    assert source.count("gateway.run_action(") == 2
