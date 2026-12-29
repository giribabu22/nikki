from __future__ import annotations


import pytest

from nikki.agent import files
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.agent_common import AgentError
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction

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
