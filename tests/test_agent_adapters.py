from __future__ import annotations

from types import SimpleNamespace

from nikki.agent.adapters import BROWSER_SCHEMAS, BrowserAdapter, WindowsAdapter, to_outcome
from nikki.agent.schemas import AgentAction


class FakeLink:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []
        self.closed = False

    def call(self, tool, args, timeout_s=45.0):
        self.calls.append((tool, args))
        return self.replies.get(tool, {"ok": True, "for_model": f"{tool} ok"})

    def close(self):
        self.closed = True


def test_to_outcome_splits_model_text_from_data():
    out = to_outcome({"ok": True, "for_model": "Shop — https://x", "url": "https://x", "title": "Shop"})
    assert out.ok and out.for_model == "Shop — https://x" and out.data == {"url": "https://x", "title": "Shop"}
    bad = to_outcome({"ok": False, "for_model": "gone", "error": "browser_gone"})
    assert not bad.ok and bad.error == "browser_gone"
    assert to_outcome("garbage").error == "bad_reply"


def test_browser_adapter_inspect_and_context():
    link = FakeLink({
        "browser_inspect": {"ok": True, "for_model": "e3: Place order", "name": "Place order", "origin": "https://x"},
        "browser_status": {"ok": True, "for_model": "", "alive": True, "url": "https://x", "tabs": 1},
    })
    adapter = BrowserAdapter(link)
    element, _ = adapter.inspect("e3")
    assert element["name"] == "Place order"
    assert adapter.context()["alive"] is True
    assert adapter.handles("browser_click") and not adapter.handles("kill_process")
    adapter.close()
    assert link.calls[-1][0] == "browser_close" and link.closed


def test_browser_adapter_reports_missing_elements():
    link = FakeLink({"browser_inspect": {"ok": False, "for_model": "There is no element e9.", "error": "unknown_ref"}})
    element, outcome = BrowserAdapter(link).inspect("e9")
    assert element is None and outcome.error == "unknown_ref"


def test_browser_schemas_never_offer_scripts_or_inspection():
    names = set(BROWSER_SCHEMAS)
    assert "browser_inspect" not in names and "browser_status" not in names
    assert not any("eval" in n or "script" in n for n in names)


def test_windows_adapter_runs_only_its_tools_and_reads_failures():
    calls = []

    def call_tool_sync(name, args, confirmed=False):
        calls.append((name, confirmed))
        if name == "read_file":
            return "Error executing 'read_file': nope"
        return '<tool_output name="search_files" untrusted="true">\nfound 2\n</tool_output>'

    client = SimpleNamespace(call_tool_sync=call_tool_sync, registry=None)
    adapter = WindowsAdapter(client, tools=("search_files", "read_file"))
    assert adapter.call(AgentAction("windows", "search_files", {"query": "x"})).ok
    failed = adapter.call(AgentAction("windows", "read_file", {"path": "x"}))
    assert not failed.ok and failed.error == "failed"
    refused = adapter.call(AgentAction("windows", "kill_process", {"pid": 4}))
    assert not refused.ok and refused.error == "not_available"
    assert calls == [("search_files", True), ("read_file", True)]
    names = [s["function"]["name"] for s in adapter.tool_schemas()]
    assert "move_file" in names and "find_files" in names and "app_open" in names


def test_default_windows_adapter_offers_local_file_and_app_tools():
    adapter = WindowsAdapter()
    assert adapter.tools == ()
    assert not adapter.handles("read_file") and adapter.handles("move_file") and adapter.handles("app_open")
    names = [s["function"]["name"] for s in adapter.tool_schemas()]
    assert "move_file" in names and "recycle_file" in names and "app_click" in names
