from __future__ import annotations

import pytest

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import StepChoice, TaskRunner
from test_agent_task_runner import FakeBrowser, Script, call, finish, run

pytestmark = pytest.mark.usefixtures("web_task_permission")


@pytest.fixture
def store(tmp_path):
    s = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    yield s
    s.close()


def _runner(store, script, escalate=None, events=None):
    r = TaskRunner(step_model=script, adapters={"browser": FakeBrowser()}, store=store,
                   broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(), max_steps=10,
                   escalate_model=escalate)
    if events is not None:
        r.add_listener(events.append)
    return r


def test_a_stuck_local_model_hands_the_task_to_the_cloud_once(store):
    local = Script(None, None)
    cloud = Script(call("browser_open", url="shop.example.test/checkout.html"), finish("Opened the page."))
    events = []
    view = run(_runner(store, local, cloud, events))
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert len(local.messages) == 2 and len(cloud.messages) == 2
    assert any(e["type"] == "escalated" and "stopped answering" in e["reason"] for e in events)


def test_a_repeating_model_escalates_instead_of_failing(store):
    step = call("browser_open", url="shop.example.test/checkout.html")
    local = Script(step, step, step)
    cloud = Script(finish("Done."))
    view = run(_runner(store, local, cloud))
    assert view["status"] == "completed"
    assert "repeated without progress" in cloud.messages[0][-1]["content"]


def test_without_consent_the_task_fails_as_before(store, monkeypatch):
    monkeypatch.delenv("NIKKI_AGENT_CLOUD_ESCALATE", raising=False)
    view = run(_runner(store, Script(None, None)))
    assert view["status"] == "failed" and "stopped answering" in view["reason"]


def test_the_cloud_gets_one_chance_only(store):
    cloud = Script(None, None)
    view = run(_runner(store, Script(None, None), cloud))
    assert view["status"] == "failed" and len(cloud.messages) == 2


def test_each_task_starts_on_the_local_model_again(store):
    local = Script(None, None, finish("Second task done."))
    cloud = Script(finish("First task done."))
    runner = _runner(store, local, cloud)
    run(runner)
    assert runner.escalated
    view = run(runner, goal="open the shop page")
    assert view["status"] == "completed" and not runner.escalated
    assert len(local.messages) == 3


def test_consent_and_a_cloud_brain_turn_on_the_default_escalation(monkeypatch, store):
    from nikki.ai import llm

    monkeypatch.setenv("NIKKI_AGENT_CLOUD_ESCALATE", "true")
    monkeypatch.setattr(llm, "cloud_available_for_tasks", lambda: True)
    assert _runner(store, Script())._escalation_model() is not None
    monkeypatch.setattr(llm, "cloud_available_for_tasks", lambda: False)
    assert _runner(store, Script())._escalation_model() is None


def test_the_cloud_role_only_reaches_cloud_endpoints(monkeypatch):
    from nikki.ai import llm

    seen = []
    cloud = llm._Endpoint("https://cloud.example/v1", "c", "k", False)
    local = llm._Endpoint("http://127.0.0.1:9379/v1", "l", "local", True)
    monkeypatch.setattr(llm, "_other_endpoints", lambda: [local, cloud])
    monkeypatch.setattr(llm, "_complete_message_at", lambda e, p, t, a: seen.append((e.model, a)) or None)
    llm.chat_with_tools([{"role": "user", "content": "x"}], [], role="cloud")
    assert seen == [("c", "cloud")]


def test_the_hub_switch_saves_the_consent():
    from PySide6.QtWidgets import QApplication

    from nikki.ui import ui_hub_runtime as rt

    QApplication.instance() or QApplication([])
    saved = []
    s = rt.RuntimeSection(summary=lambda: {"cloud_escalate": False}, servers=dict,
                          save_env=lambda k, v: saved.append((k, v)), repick=lambda: None, background=False)
    assert not s.cloud_chk.isChecked() and saved == []
    s.cloud_chk.setChecked(True)
    assert saved == [("NIKKI_AGENT_CLOUD_ESCALATE", "true")]
    s._timer.stop()
    s.deleteLater()
