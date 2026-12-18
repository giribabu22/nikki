from __future__ import annotations

import json
import re

import pytest

from agent_harness import BASE, Harness
from nikki.agent import files
from nikki.agent.adapters import BrowserAdapter, WindowsAdapter, to_outcome
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.browser_session import AgentError
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import StepChoice, TaskRunner
from nikki.core.mcp.servers import agent_browser_server as srv

pytestmark = pytest.mark.usefixtures("web_task_permission")


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    downloads = home / "Downloads" / "NikkiDownloads"
    downloads.mkdir(parents=True)
    monkeypatch.setenv("NIKKI_AGENT_DOWNLOADS_DIR", str(downloads))
    monkeypatch.setattr(files, "home", lambda: home)
    return home


def _downloads(home):
    return home / "Downloads" / "NikkiDownloads"


def test_moves_a_download_into_a_new_folder_under_documents(home):
    (_downloads(home) / "invoice.pdf").write_bytes(b"pdf")
    data = files.move_file("invoice.pdf", "Documents/Invoices")
    target = home / "Documents" / "Invoices" / "invoice.pdf"
    assert target.read_bytes() == b"pdf" and not (_downloads(home) / "invoice.pdf").exists()
    assert data["folder"].replace("\\", "/") == "Documents/Invoices" and data["size"] == 3


def test_never_overwrites(home):
    (home / "Documents").mkdir()
    (home / "Documents" / "invoice.pdf").write_bytes(b"old")
    (_downloads(home) / "invoice.pdf").write_bytes(b"new")
    data = files.move_file("invoice.pdf", "Documents")
    assert (home / "Documents" / "invoice.pdf").read_bytes() == b"old"
    assert data["file"] != "invoice.pdf" and (home / "Documents" / data["file"]).read_bytes() == b"new"


def test_rename_when_destination_names_a_file(home):
    (_downloads(home) / "dl.pdf").write_bytes(b"x")
    data = files.move_file("dl.pdf", "Documents/Invoices/march.pdf")
    assert data["file"] == "march.pdf"


@pytest.mark.parametrize("source,destination,code", [
    ("missing.pdf", "Documents", "no_file"),
    ("invoice.pdf", "C:/Windows/System32", "destination_not_allowed"),
    ("invoice.pdf", "../../etc", "destination_not_allowed"),
    ("invoice.pdf", "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup", "destination_not_allowed"),
    ("invoice.pdf", "Downloads/NikkiDownloads", "destination_not_allowed"),
    ("invoice.pdf", "", "no_destination"),
])
def test_refuses_unsafe_moves(home, source, destination, code):
    (_downloads(home) / "invoice.pdf").write_bytes(b"x")
    with pytest.raises(AgentError) as err:
        files.move_file(source, destination)
    assert err.value.code == code


def test_refuses_files_outside_nikki_downloads(home):
    (home / "Documents").mkdir()
    secret = home / "Documents" / "taxes.pdf"
    secret.write_bytes(b"x")
    with pytest.raises(AgentError) as err:
        files.move_file(str(secret), "Desktop")
    assert err.value.code == "outside_downloads"
    assert secret.exists()


def test_policy_allows_safe_moves_and_forbids_unsafe_ones(home):
    (_downloads(home) / "invoice.pdf").write_bytes(b"x")
    ok = classify(AgentAction("windows", "move_file", {"source": "invoice.pdf", "destination": "Documents"}), policy=AgentPolicy())
    assert ok.allowed and not ok.needs_approval and ok.action_class == ActionClass.INPUT
    bad = classify(AgentAction("windows", "move_file", {"source": "invoice.pdf", "destination": "C:/Windows"}), policy=AgentPolicy())
    assert not bad.allowed and bad.category == "destination_not_allowed"


def test_adapter_reports_refusals_as_outcomes(home):
    out = WindowsAdapter().call(AgentAction("windows", "move_file", {"source": "nope.pdf", "destination": "Documents"}))
    assert not out.ok and out.error == "no_file"


class ServerAdapter(BrowserAdapter):
    def __init__(self, harness):
        self.h = harness

    def call(self, action):
        return to_outcome(json.loads(self.h.run(getattr(srv, action.tool)(**dict(action.args)))))


def test_download_then_move_flow_is_verified_end_to_end(home, tmp_path, monkeypatch):
    h = Harness(tmp_path)
    h.browser.downloads = _downloads(home)
    monkeypatch.setattr(srv, "_browser", h.browser)
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    messages = []

    def ref_of(name):
        page = messages[-1][1]["content"]
        return re.search(rf'(e\d+) \w+ "{re.escape(name)}"', page).group(1)

    plan = [
        lambda: StepChoice(tool="browser_open", args={"url": f"{BASE}/invoices.html"}),
        lambda: StepChoice(tool="browser_download", args={"ref": ref_of("Download sample invoice")}),
        lambda: StepChoice(tool="move_file", args={"source": "sample-invoice.pdf", "destination": "Documents/Invoices"}),
        lambda: StepChoice(final="Saved the invoice in Documents/Invoices.", success=True),
    ]

    def model(msgs, tools):
        messages.append(msgs)
        return plan.pop(0)()

    runner = TaskRunner(step_model=model, text_model=lambda m, n: None,
                        adapters={"browser": ServerAdapter(h), "windows": WindowsAdapter()}, store=store, broker=broker,
                        policy_loader=lambda: AgentPolicy(), max_steps=8)
    try:
        runner.start("download the sample PDF from shop.example.test and put it in Documents/Invoices")
        assert runner.join(120)
        view = runner.view()
        verdicts = {s["tool"]: s["verdict"] for s in view["steps"]}
        assert verdicts["browser_download"] == "verified" and verdicts["move_file"] == "verified", view["steps"]
        assert view["status"] == "completed" and view["verdict"] == "verified"
        assert (home / "Documents" / "Invoices" / "sample-invoice.pdf").read_bytes().startswith(b"%PDF")
        assert not (_downloads(home) / "sample-invoice.pdf").exists()
    finally:
        h.close()
        store.close()
