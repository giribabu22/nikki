from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from nikki.agent.task_runner import _model_brief

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "measure_agent.py"
_spec = importlib.util.spec_from_file_location("measure_agent", _PATH)
measure = importlib.util.module_from_spec(_spec)
sys.modules["measure_agent"] = measure
_spec.loader.exec_module(measure)


def row(pid, ppid, name, *cmd):
    return {"pid": pid, "ppid": ppid, "name": name, "cmdline": list(cmd)}


def test_groups_nikki_its_servers_and_both_browsers():
    rows = [
        row(10, 1, "python.exe", "python", "-m", "nikki.main"),
        row(11, 10, "python.exe", "python", "-m", "nikki.ai.local_llm_server", "--port", "9379"),
        row(12, 10, "python.exe", "python", "-m", "nikki.core.mcp.servers.dev_tools_server"),
        row(13, 10, "python.exe", "python", "-m", "nikki.core.mcp.servers.agent_browser_server"),
        row(14, 13, "node.exe", "node", "cli.js", "run-driver"),
        row(15, 14, "msedge.exe", "msedge", "--user-data-dir=C:\\x\\tmp-profile", "--headless"),
        row(16, 15, "msedge.exe", "msedge", "--type=renderer"),
        row(17, 10, "msedge.exe", "msedge", "--user-data-dir=C:\\nikki\\.browser_profile"),
        row(18, 1, "msedge.exe", "msedge", "--user-data-dir=C:\\nikki\\.browser_profile-agent"),
        row(19, 1, "Nikki.exe", "Nikki.exe", "--mcp-server", "nikki.core.mcp.servers.windows_automation_server"),
        row(20, 1, "explorer.exe", "explorer.exe"),
        row(21, 1, "python.exe", "python", "-m", "nikki.core.mcp.servers.dev_tools_server"),
    ]
    groups = measure.classify(rows, self_pid=999)
    assert groups[10] == "nikki"
    assert groups[11] == "local_llm_server"
    assert groups[12] == groups[21] == "mcp: dev_tools_server"
    assert groups[13] == "mcp: agent_browser_server"
    assert groups[14] == measure.DRIVER
    assert groups[15] == groups[16] == groups[18] == measure.AGENT_BROWSER
    assert groups[17] == measure.NIKKI_BROWSER
    assert groups[19] == "mcp: windows_automation_server"
    assert 20 not in groups


def test_children_of_this_script_count_as_the_agent_browser():
    rows = [row(5, 1, "python.exe", "python", "scripts/measure_agent.py"), row(6, 5, "chrome.exe", "chrome", "--type=gpu")]
    assert measure.classify(rows, self_pid=5) == {5: measure.SELF, 6: measure.AGENT_BROWSER}


def test_parent_loops_do_not_hang():
    rows = [row(1, 2, "a.exe"), row(2, 1, "b.exe")]
    assert measure.classify(rows, self_pid=99) == {}


def test_timed_records_latency_and_prompt_size():
    calls = []
    timed = measure.Timed(lambda messages, tools: None, "step", calls)
    assert timed([{"role": "user", "content": "x" * 40}], []) is None
    assert calls[0]["prompt_chars"] == 40 and calls[0]["ok"] is False and calls[0]["seconds"] >= 0


def test_report_renders_groups_llm_and_steps():
    stats = {"agent browser": measure.GroupStats(), "nikki": measure.GroupStats()}
    stats["agent browser"].add(200 * 1024 * 1024, 30.0, 4)
    stats["nikki"].add(300 * 1024 * 1024, 10.0, 1)
    view = {"goal": "g", "status": "completed", "verdict": "verified", "step_count": 2, "budget": 8,
            "steps": [{"index": 1, "brief": "open(url=x)", "class": "navigate", "verdict": "verified"},
                      {"index": 2, "brief": "click(ref=e1)", "class": "input", "verdict": "verified"}]}
    llm = [{"seconds": 1.0, "prompt_chars": 400, "ok": True}, {"seconds": 3.0, "prompt_chars": 800, "ok": True}]
    text = measure.render(measure.Report("t", 4.0, stats, llm, view, [1.5, 2.5], 1))
    assert text.index("| nikki |") < text.index("| agent browser |")
    assert "**500**" in text
    assert "2 call(s), 1.0 per step; latency mean 2.0 s, max 3.0 s" in text
    assert "| 2 | `click(ref=e1)` | input | verified | 2.5 |" in text


def test_model_sees_what_it_typed_but_history_does_not():
    assert _model_brief("browser_fill", {"ref": "e1", "text": "Sam"}) == 'fill(ref=e1, text="Sam")'
    assert _model_brief("browser_click", {"ref": "e2"}) == "click(ref=e2)"
    assert _model_brief("browser_fill", {"ref": "e1", "text": "y" * 60}).endswith('..."' + ")")


@pytest.mark.usefixtures("web_task_permission")
def test_scripted_fixture_run_is_measured():
    report = measure.run_task("fixture", "scripted", None, 8, False)
    assert report.view["status"] == "completed" and report.view["verdict"] == "verified"
    assert report.approvals == 1 and len(report.step_seconds) == 4
    assert measure.AGENT_BROWSER in report.stats and report.stats[measure.AGENT_BROWSER].peak_rss > 0


def test_ollama_is_its_own_group():
    assert measure.own_group("ollama.exe", ["ollama.exe", "runner", "--model", "x"], 7, 1) == "ollama (models)"


def test_cpu_only_makes_a_no_gpu_copy_of_the_tools_model(monkeypatch):
    from nikki.ai import ollama_manager

    made = []
    monkeypatch.setattr(ollama_manager, "create_model", lambda name, tag, params: made.append((name, tag, params)) or (True, "ok"))
    monkeypatch.setattr(ollama_manager, "prepare_brain", lambda: "brain: ready")
    monkeypatch.delenv("NIKKI_TOOLS_MODEL", raising=False)
    monkeypatch.setenv("NIKKI_LOW_MEMORY", "false")
    note = measure.prepare_tools_model("qwen2.5:1.5b-instruct", cpu_only=True)
    assert measure.os.environ["NIKKI_LOW_MEMORY"] == "true"
    assert made == [("nikki-cpu-qwen2.5-1.5b-instruct", "qwen2.5:1.5b-instruct", {"num_gpu": 0})]
    assert measure.os.environ["NIKKI_TOOLS_MODEL"] == "nikki-cpu-qwen2.5-1.5b-instruct"
    assert note.startswith("Tools model: nikki-cpu-qwen2.5-1.5b-instruct (CPU only)")
    monkeypatch.delenv("NIKKI_TOOLS_MODEL", raising=False)
