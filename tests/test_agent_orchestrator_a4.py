from __future__ import annotations

from pathlib import Path

from nikki.agent import files as agent_files
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ToolOutcome
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from test_agent_task_runner import FakeBrowser, Script, call, finish, run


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


def test_web_goal_only_sees_browser_tools_when_multiple_adapters_exist(tmp_path):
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
