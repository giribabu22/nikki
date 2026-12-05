from __future__ import annotations

import time

import pytest
from PySide6.QtWidgets import QApplication

from nikki.agent import approvals
from nikki.agent.approvals import ApprovalBroker, Outcome, mask_details, mask_value
from nikki.agent.schemas import AgentAction
from nikki.agent.store import AgentStore
from nikki.ui import ui_agent_approval
from nikki.ui.ui_agent_approval import AgentApprovalDialog

ORIGIN = "https://shop.example.test"


def _app():
    return QApplication.instance() or QApplication([])


def _pump(seconds=0.3):
    app = _app()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


@pytest.mark.parametrize("value,labels,shown,hidden", [
    ("4111 1111 1111 1111", (), "11", "4111"),
    ("hunter2", ("value", "Password"), "••••", "hunter2"),
    ("824613", ("value", "One-time code"), "••••", "824613"),
    ("+91 98765 43210", (), "10", "98765"),
    ("Prem Kumar", ("value", "Full name"), "Prem Kumar", None),
    ("Order 42", (), "Order 42", None),
    ("4321", ("value", "PIN"), "••••", "4321"),
    ("ABCDE1234F", ("value", "PAN"), "••••", "ABCDE1234F"),
    ("Spinach", ("value", "Grocery item"), "Spinach", None),
])
def test_mask_value(value, labels, shown, hidden):
    out = mask_value(value, *labels)
    assert shown in out
    if hidden:
        assert hidden not in out


def test_mask_details_uses_the_field_name_for_values():
    out = mask_details({"site": "shop.example.test", "action": "fill", "element": "CVV", "value": "123"})
    assert out["value"].startswith("••••") and "123" not in out["value"]
    long = mask_details({"site": "x", "action": "fill", "element": "Notes", "value": "a" * 400})
    assert len(long["value"]) <= 120


def test_request_details_are_masked_before_any_presenter_sees_them(tmp_path):
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    seen = []
    broker.add_presenter(seen.append)
    task = store.create_task("x", "form")
    element = {"name": "Card number", "origin": ORIGIN, "form_action": f"{ORIGIN}/pay"}
    broker.request(task, AgentAction("browser", "browser_fill", {"ref": "e4", "text": "4111111111111111"}), ORIGIN, element,
                   "Type into 'Card number'")
    details = seen[0].details
    assert "4111" not in details["value"] and details["sends to"] == "shop.example.test"
    store.close()


def _req(**over):
    base = dict(approval_id="a1", task_id="t1", action_id="x", summary="Clicking 'Place order' on shop.example.test may buy something.",
                site="shop.example.test", expires_at=time.time() + 120,
                details={"site": "shop.example.test", "action": "click", "element": "Place order", "value": "••••••11"})
    base.update(over)
    return approvals.ApprovalRequest(**base)


def test_dialog_shows_masked_details_and_answers_once():
    _app()
    answers = []
    dialog = AgentApprovalDialog(_req(), answers.append)
    dialog.show()
    assert dialog.rows["element"].text() == "Place order"
    assert dialog.rows["value"].text() == "••••••11"
    assert dialog.countdown.text().startswith("Expires in 1")
    dialog.yes_button.click()
    dialog.no_button.click()
    assert answers == [True]
    assert dialog.dismissed


def test_dialog_closes_itself_when_time_runs_out():
    _app()
    answers = []
    dialog = AgentApprovalDialog(_req(expires_at=time.time() + 1.2), answers.append)
    dialog.show()
    assert dialog.isVisible()
    _pump(3.0)
    assert dialog.dismissed and answers == []


def test_voice_answer_closes_the_open_dialog(tmp_path):
    _app()
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(ui_agent_approval.presenter(broker))
    task = store.create_task("x", "form")
    element = {"name": "Place order", "type": "submit", "submit": True, "origin": ORIGIN}
    req = broker.request(task, AgentAction("browser", "browser_click", {"ref": "e3"}), ORIGIN, element, "Place the order?")
    _pump()
    bridge = ui_agent_approval._bridges[id(broker)]
    dialog = bridge.open[req.approval_id]
    assert dialog.isVisible()
    broker.decide(req.approval_id, True, "voice")
    _pump()
    assert req.approval_id not in bridge.open
    assert broker.wait(req.approval_id) == Outcome.APPROVED
    store.close()


def test_dialog_click_decides_through_the_broker(tmp_path):
    _app()
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(ui_agent_approval.presenter(broker))
    task = store.create_task("x", "form")
    req = broker.request(task, AgentAction("browser", "browser_click", {"ref": "e3"}), ORIGIN,
                         {"name": "Delete account", "origin": ORIGIN}, "Delete the account?")
    _pump()
    ui_agent_approval._bridges[id(broker)].open[req.approval_id].no_button.click()
    _pump()
    assert store.get_approval(req.approval_id)["decided_via"] == "dialog"
    assert broker.wait(req.approval_id) == Outcome.REJECTED
    store.close()
