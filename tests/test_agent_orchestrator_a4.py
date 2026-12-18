from __future__ import annotations

from pathlib import Path

import pytest

from nikki.agent import files as agent_files
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ToolOutcome
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from test_agent_task_runner import FakeBrowser, Script, call, finish, run

pytestmark = pytest.mark.usefixtures("web_task_permission")


class FakeFilesAdapter:
    name = "windows"

    def __init__(self):
        self.calls = []

    def handles(self, tool: str) -> bool:
        return tool == "move_file"

    def tool_schemas(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "move_file",
                    "description": "Move or rename a file",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "source": {"type": "string"},
                            "destination": {"type": "string"},
                        },
                        "required": ["source", "destination"],
                    },
                },
            },
        ]

    def call(self, action):
        args = dict(action.args or {})
        self.calls.append((action.tool, args))
        Path(args["source"]).rename(args["destination"])
        return ToolOutcome(ok=True, for_model="Moved a.pdf", data={"source": args["source"], "destination": args["destination"]})


def test_file_goal_only_sees_file_tools_and_runs_through_same_loop(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_files, "resolve_move", lambda s, d: (Path(s), Path(d)))
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    files = FakeFilesAdapter()
    src = tmp_path / "a.pdf"
    src.write_bytes(b"%PDF")
    dst = tmp_path / "2026-12-06_a.pdf"
    script = Script(
        call("move_file", source=str(src), destination=str(dst)),
        finish("Renamed the PDFs in Downloads by date."),
    )
    seen_tools = []

    def model(msgs, tools):
        seen_tools.append({t["function"]["name"] for t in tools})
        return script(msgs, tools)

    runner = TaskRunner(
        step_model=model,
        adapters={"browser": FakeBrowser(), "files": files},
        store=store,
        broker=ApprovalBroker(store),
        policy_loader=lambda: AgentPolicy(),
        max_steps=6,
    )
    view = run(runner, goal="rename the PDFs in Downloads by date")
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert seen_tools[0] == {"move_file", "finish"}
    assert len(files.calls) == 1 and dst.exists() and not src.exists()
    store.close()


def test_web_goal_only_sees_browser_tools_when_multiple_adapters_exist(tmp_path, network_lookup_permission):
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    files = FakeFilesAdapter()
    script = Script(
        call("browser_open", url="https://www.flipkart.com"),
        call("browser_search", query="cheapest iPhone 15"),
        finish("Cheapest iPhone 15 on Flipkart is ₹59,999."),
    )
    seen_tools = []

    def model(msgs, tools):
        seen_tools.append({t["function"]["name"] for t in tools})
        return script(msgs, tools)

    runner = TaskRunner(
        step_model=model,
        adapters={"browser": FakeBrowser(), "files": files},
        store=store,
        broker=ApprovalBroker(store),
        policy_loader=lambda: AgentPolicy(),
        max_steps=6,
    )
    view = run(runner, goal="find the cheapest iPhone 15 on Flipkart and tell me the price")
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert "move_file" not in seen_tools[0] and "browser_open" in seen_tools[0]
    store.close()


def test_invalid_arguments_get_one_retry_before_failing(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_files, "resolve_move", lambda s, d: (Path(s), Path(d)))
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    files = FakeFilesAdapter()
    src = tmp_path / "a.pdf"
    src.write_bytes(b"%PDF")
    dst = tmp_path / "b.pdf"
    script = Script(
        call("move_file", source=str(src)),  # missing required 'destination'
        call("move_file", source=str(src), destination=str(dst)),
        finish("Renamed file."),
    )
    runner = TaskRunner(
        step_model=script,
        adapters={"files": files},
        store=store,
        broker=ApprovalBroker(store),
        policy_loader=lambda: AgentPolicy(),
        max_steps=6,
    )
    view = run(runner, goal="rename the PDFs in Downloads by date")
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert "missing required parameter 'destination'" in script.messages[1][-1]["content"]
    assert files.calls == [("move_file", {"source": str(src), "destination": str(dst)})]
    store.close()


def test_apps_and_hybrid_goals_select_domain_tools_and_prompts(tmp_path):
    from nikki.agent.task_runner import APPS_SYSTEM_PROMPT, FILES_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT, _shared_adapters
    from nikki.agent.adapters import WindowsAdapter

    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    files = FakeFilesAdapter()

    seen_tools = []
    app_script = Script(finish("Typed into Notepad."))

    def app_model(msgs, tools):
        seen_tools.append({t["function"]["name"] for t in tools})
        return app_script(msgs, tools)

    runner = TaskRunner(
        step_model=app_model,
        adapters={"browser": FakeBrowser(), "windows": files},
        store=store,
        broker=ApprovalBroker(store),
        policy_loader=lambda: AgentPolicy(),
        max_steps=6,
    )
    view_app = run(runner, goal="open Notepad and type hello")
    assert view_app["status"] == "failed"
    assert view_app["verdict"] == "uncertain"
    assert view_app["summary"] != "Typed into Notepad."
    assert seen_tools[0] == {"move_file", "finish"}
    assert app_script.messages[0][0]["content"] == APPS_SYSTEM_PROMPT
    assert "No page is open yet." not in app_script.messages[0][1]["content"]

    file_script = Script(finish("Done files."))
    runner._base_step_model = file_script
    run(runner, goal="rename the PDFs in Downloads by date")
    assert file_script.messages[0][0]["content"] == FILES_SYSTEM_PROMPT

    hybrid_tools = []
    hybrid_script = Script(finish("Downloaded and moved."))

    def hybrid_model(msgs, tools):
        hybrid_tools.append({t["function"]["name"] for t in tools})
        return hybrid_script(msgs, tools)

    runner._base_step_model = hybrid_model
    run(runner, goal="download the invoice from amazon and move it to Documents/Invoices")
    assert "browser_open" in hybrid_tools[0] and "move_file" in hybrid_tools[0]
    assert hybrid_script.messages[0][0]["content"] == HYBRID_SYSTEM_PROMPT

    shared = _shared_adapters(FakeBrowser, WindowsAdapter)
    assert "search_files" in shared["windows"].tools and "read_file" in shared["windows"].tools
    assert "get_open_browser_tabs" not in shared["windows"].tools
    store.close()


def test_task_runner_inspects_windows_target_for_approval(tmp_path):
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    inspected = []

    class FakeAppWin:
        name = "windows"
        element_tools = frozenset({"app_send_keys"})

        def handles(self, tool):
            return tool == "app_send_keys"

        def tool_schemas(self):
            return [{
                "type": "function",
                "function": {
                    "name": "app_send_keys",
                    "description": "Send keys",
                    "parameters": {"type": "object", "properties": {"window": {"type": "string"}, "text": {"type": "string"}},
                                   "required": ["window", "text"]},
                },
            }]

        def inspect(self, window):
            inspected.append(window)
            return {"hwnd": 7, "title": "Notepad", "process": "notepad", "tag": "window", "type": "notepad",
                    "role": "window", "name": "Notepad#7"}, ToolOutcome(True, "Notepad", {"hwnd": 7})

        def call(self, action):
            return ToolOutcome(True, "Sent", {"verified": True})

    script = Script(call("app_send_keys", window="Notepad", text="hello"), finish("Sent keys."))
    runner = TaskRunner(
        step_model=script,
        adapters={"windows": FakeAppWin()},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(),
        max_steps=4,
    )
    view = run(runner, goal="open Notepad and type hello")
    assert view["status"] == "completed"
    assert inspected == ["Notepad", "Notepad"]
    store.close()


def test_hybrid_missing_window_preserves_browser_page_snapshot(tmp_path):
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    broker = ApprovalBroker(store)

    class MissingWin:
        name = "windows"
        element_tools = frozenset({"app_focus"})

        def handles(self, tool):
            return tool == "app_focus"

        def tool_schemas(self):
            return [{
                "type": "function",
                "function": {
                    "name": "app_focus",
                    "description": "Focus",
                    "parameters": {"type": "object", "properties": {"app": {"type": "string"}}, "required": ["app"]},
                },
            }]

        def inspect(self, window):
            return None, ToolOutcome(False, f"No open window for '{window}'.", {}, "window_not_found")

        def call(self, action):
            return ToolOutcome(True, "ok", {})

    script = Script(
        call("browser_open", url="https://shop.example.test"),
        call("app_focus", app="MissingApp"),
        finish("Done."),
    )
    runner = TaskRunner(
        step_model=script,
        adapters={"browser": FakeBrowser(), "windows": MissingWin()},
        store=store,
        broker=broker,
        policy_loader=lambda: AgentPolicy(),
        max_steps=6,
    )
    view = run(runner, goal="open shop.example.test and paste into Notepad")
    assert view["status"] == "completed"
    assert "Current page:\n" in script.messages[-1][1]["content"]
    store.close()
