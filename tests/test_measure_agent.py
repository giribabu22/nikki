from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


from nikki.agent.task_runner import _model_brief

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "measure_agent.py"
_spec = importlib.util.spec_from_file_location("measure_agent", _PATH)
measure = importlib.util.module_from_spec(_spec)
sys.modules["measure_agent"] = measure
_spec.loader.exec_module(measure)


def row(pid, ppid, name, *cmd):
    return {"pid": pid, "ppid": ppid, "name": name, "cmdline": list(cmd)}


def test_groups_nikki_and_its_helpers():
    rows = [
        row(10, 1, "python.exe", "python", "-m", "nikki.main"),
        row(11, 10, "python.exe", "python", "-m", "nikki.ai.local_llm_server", "--port", "9379"),
        row(12, 10, "python.exe", "python", "-m", "nikki.core.mcp.servers.dev_tools_server"),
        row(13, 10, "nikki-ctl.exe", "nikki-ctl.exe", "--stdio"),
        row(14, 11, "conhost.exe", "conhost.exe"),
        row(19, 1, "Nikki.exe", "Nikki.exe", "--mcp-server", "nikki.core.mcp.servers.windows_automation_server"),
        row(20, 1, "explorer.exe", "explorer.exe"),
        row(21, 1, "python.exe", "python", "-m", "nikki.core.mcp.servers.dev_tools_server"),
    ]
    groups = measure.classify(rows, self_pid=999)
    assert groups[10] == "nikki"
    assert groups[11] == groups[14] == "local_llm_server"
    assert groups[12] == groups[21] == "mcp: dev_tools_server"
    assert groups[13] == "nikki-ctl (Rust engine)"
    assert groups[19] == "mcp: windows_automation_server"
    assert 20 not in groups


def test_parent_loops_do_not_hang():
    rows = [row(1, 2, "a.exe"), row(2, 1, "b.exe")]
    assert measure.classify(rows, self_pid=99) == {}


def test_report_renders_groups_llm_and_steps():
    stats = {"nikki-ctl (Rust engine)": measure.GroupStats(), "nikki": measure.GroupStats()}
    stats["nikki-ctl (Rust engine)"].add(200 * 1024 * 1024, 30.0, 4)
    stats["nikki"].add(300 * 1024 * 1024, 10.0, 1)
    view = {"goal": "g", "status": "completed", "verdict": "verified", "step_count": 2, "budget": 8,
            "steps": [{"index": 1, "brief": "open(url=x)", "class": "navigate", "verdict": "verified"},
                      {"index": 2, "brief": "click(ref=e1)", "class": "input", "verdict": "verified"}]}
    llm = [{"seconds": 1.0, "prompt_chars": 400, "ok": True}, {"seconds": 3.0, "prompt_chars": 800, "ok": True}]
    text = measure.render(measure.Report("t", 4.0, stats, llm, view, [1.5, 2.5], 1))
    assert text.index("| nikki |") < text.index("| nikki-ctl (Rust engine) |")
    assert "**500**" in text
    assert "2 call(s), 1.0 per step; latency mean 2.0 s, max 3.0 s" in text
    assert "| 2 | `click(ref=e1)` | input | verified | 2.5 |" in text


def test_model_sees_what_it_typed_but_history_does_not():
    assert _model_brief("browser_fill", {"ref": "e1", "text": "Sam"}) == 'fill(ref=e1, text="Sam")'
    assert _model_brief("browser_click", {"ref": "e2"}) == "click(ref=e2)"
    assert _model_brief("browser_fill", {"ref": "e1", "text": "y" * 60}).endswith('..."' + ")")


def test_ollama_is_its_own_group():
    assert measure.own_group("ollama.exe", ["ollama.exe", "runner", "--model", "x"], 7, 1) == "ollama (models)"
