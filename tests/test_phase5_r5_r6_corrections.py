from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
import requests

from nikki.ai import capabilities, planner, request_router as rr
from nikki.core import resources


@pytest.fixture
def ollama(monkeypatch):
    for key in ("NIKKI_ROUTER_KEEP_ALIVE", "NIKKI_LOW_MEMORY", "NIKKI_PLANNER_SHORTLIST", "NIKKI_ROUTER_SHORTLIST",
                "NIKKI_PLANNER_SHORTLIST_LIMIT", "NIKKI_ROUTER_SHORTLIST_LIMIT"):
        monkeypatch.delenv(key, raising=False)
    from nikki.automation import ui_automation
    from nikki.core import permissions
    from nikki.core.mcp.client import MCPClient

    monkeypatch.setattr(permissions, "get_all_permissions", lambda: dict(permissions.DEFAULT_PERMISSIONS))
    fresh_mcp = MCPClient()
    monkeypatch.setattr(MCPClient, "get_instance", classmethod(lambda cls: fresh_mcp))
    monkeypatch.setattr(ui_automation, "enabled", lambda: True)
    monkeypatch.delenv("NIKKI_GOLD_FEATURES", raising=False)
    monkeypatch.setattr(resources, "_cached_gpu_memory_mb", lambda: (0, 0))
    monkeypatch.setattr(capabilities, "warm", lambda block=False: None)
    state = {"posts": [], "loaded": [], "gpu_free": 8000, "fail": None, "gate": None}

    def post(url, json=None, timeout=None):
        if state["gate"] is not None:
            state["gate"].wait(5)
        state["posts"].append((url, dict(json or {}), timeout))
        if state["fail"] is not None:
            raise state["fail"]
        state["loaded"].append((json or {}).get("model", ""))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"done": True, "done_reason": "load"})

    monkeypatch.setattr(rr.requests, "post", post)
    monkeypatch.setattr(rr, "loaded_models", lambda: list(state["loaded"]))
    monkeypatch.setattr(rr, "gpu_free_mb", lambda: state["gpu_free"])
    monkeypatch.setattr(rr, "router_model", lambda refresh=False: "qwen2.5:7b-instruct")
    monkeypatch.setattr(rr, "_seen_loaded", (0.0, None))
    with rr._lock:
        rr._warming.clear()
    return state


def _use_profile(monkeypatch, name):
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", name)
    assert resources.execution_profile().name == name


def _finished(job):
    assert job is not None
    assert job.wait(5)
    return job


def _seen(monkeypatch, *loaded):
    monkeypatch.setattr(rr, "_seen_loaded", (time.monotonic(), list(loaded)))


def test_r5_low_profile_warms_only_when_the_router_fits_and_holds_it_briefly(monkeypatch, ollama):
    _use_profile(monkeypatch, "low")
    job = _finished(rr.warm())
    assert job.ok is True and job.model == "qwen2.5:7b-instruct"
    assert ollama["posts"][0][0].endswith("/api/generate")
    assert ollama["posts"][0][1] == {"model": "qwen2.5:7b-instruct", "keep_alive": rr.MIN_WARM_HOLD}
    assert job.keep_alive == rr.MIN_WARM_HOLD != "0"

    ollama["posts"].clear()
    monkeypatch.setattr(rr, "router_model", lambda refresh=False: "qwen2.5:3b")
    job = _finished(rr.warm())
    assert job.ok is False and "first use" in job.reason and ollama["posts"] == []
    job = _finished(rr.warm(force=True))
    assert job.ok is True and ollama["posts"][0][1]["model"] == "qwen2.5:3b"


def test_r5_balanced_profile_warms_at_startup_and_reports_failures_honestly(monkeypatch, ollama):
    _use_profile(monkeypatch, "balanced")
    job = _finished(rr.warm())
    assert (job.ok, ollama["posts"][-1][1]["keep_alive"]) == (True, "3m")

    ollama["fail"] = requests.exceptions.ConnectionError("refused")
    job = _finished(rr.warm("qwen2.5:7b-instruct", force=True))
    assert (job.ok, job.reason) == (False, "Ollama is not running")

    ollama["fail"] = requests.exceptions.ReadTimeout("slow")
    job = _finished(rr.warm("qwen2.5:7b-instruct", force=True))
    assert job.ok is False and "did not finish loading" in job.reason

    missing = requests.exceptions.HTTPError("404")
    missing.response = SimpleNamespace(status_code=404)
    ollama["fail"] = missing
    job = _finished(rr.warm("qwen2.5:7b-instruct", force=True))
    assert (job.ok, job.reason) == (False, "the model is not installed in Ollama")


def test_r5_high_profile_startup_warm_never_unloads_another_model(monkeypatch, ollama):
    monkeypatch.setattr(resources, "available_ram_gb", lambda: 6.0)
    _use_profile(monkeypatch, "high")
    job = _finished(rr.warm())
    assert job.ok is True and ollama["posts"][-1][1]["keep_alive"] == "5m"

    ollama["posts"].clear()
    _seen(monkeypatch, "gemma3:4b")
    job = _finished(rr.warm())
    assert job.ok is False and job.reason == "would unload gemma3:4b"
    assert ollama["posts"] == []

    _seen(monkeypatch, "qwen2.5:7b-instruct")
    job = _finished(rr.warm())
    assert (job.ok, job.reason, ollama["posts"]) == (True, "already loaded", [])

    _seen(monkeypatch, "gemma3:4b")
    job = _finished(rr.warm(force=True))
    assert job.ok is True and len(ollama["posts"]) == 1


def test_r5_hub_load_now_forces_a_real_load_without_blocking_the_ui(monkeypatch, ollama):
    from PySide6.QtWidgets import QApplication

    from nikki.ui import ui_hub_routing as hr

    app = QApplication.instance() or QApplication([])
    _use_profile(monkeypatch, "low")
    def status():
        return {"on": True, "model": "qwen2.5:7b-instruct", "loaded": "qwen2.5:7b-instruct" in ollama["loaded"]}

    def section(background):
        ollama["loaded"].clear()
        return hr.DecideSection(status=status, recent=lambda: [], save_env=lambda k, v: None,
                                feedback=lambda e: None, background=background)

    s = section(False)
    assert not s.warm_btn.isHidden()
    s.warm_btn.click()
    assert len(ollama["posts"]) == 1
    assert s.model_row.sub.text().startswith("qwen2.5:7b-instruct is ready")
    assert s.warm_btn.isHidden()

    ollama["fail"] = requests.exceptions.ConnectionError("refused")
    s = section(False)
    s.warm_btn.click()
    assert "Couldn't load qwen2.5:7b-instruct: Ollama is not running" in s.model_row.sub.text()
    assert s.warm_btn.isEnabled()

    ollama["fail"] = None
    before = len(ollama["posts"])
    ollama["gate"] = threading.Event()
    s = section(True)
    started = time.monotonic()
    s.warm_btn.click()
    assert time.monotonic() - started < 0.5
    assert s.model_row.sub.text() == "Loading the model…" and not s.warm_btn.isEnabled()
    s.warm_btn.click()
    ollama["gate"].set()
    deadline = time.monotonic() + 5
    while s.model_row.sub.text() == "Loading the model…" and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert s.model_row.sub.text().startswith(("qwen2.5:7b-instruct is loaded", "qwen2.5:7b-instruct is ready"))
    assert len(ollama["posts"]) == before + 1


def _offered(query):
    return {t["function"]["name"] for t in planner.tool_definitions(query)}


@pytest.mark.parametrize(
    "query,needed",
    [
        ("get me into excel", {"open_app"}),
        ("tell me at 4 to join the client call", {"set_reminder"}),
        ("make sure i remember to pay rent on friday", {"set_reminder"}),
        ("pull up file explorer", {"open_app"}),
        ("get powerpoint running", {"open_app"}),
        ("jot down that the wifi password is on the fridge", {"add_note"}),
        ("my laptop is so slow these days", {"system_status"}),
        ("hide spotify and bring up notepad", {"minimize_window", "open_app"}),
    ],
)
def test_r6_planner_keeps_every_tool_the_request_needs(monkeypatch, ollama, query, needed):
    offered = _offered(query)
    assert needed <= offered, f"{query!r} lost {needed - offered}"


@pytest.mark.usefixtures("network_lookup_permission")
def test_r6_router_keeps_run_task_for_a_multi_step_file_job(ollama):
    full = rr.route_tools()
    short = rr.shortlist_tools("rename all screenshots on my desktop by date", full)
    names = [t["function"]["name"] for t in short]
    assert "run_task" in names
    assert len(short) < len(full)


@pytest.mark.usefixtures("network_lookup_permission")
def test_r6_router_keeps_run_task_and_every_ask_in_order(ollama):
    full = rr.route_tools()
    order = [t["function"]["name"] for t in full]
    for text in ("find a good dentist near me with high ratings", "google the best laptop under 60000"):
        assert "run_task" in [t["function"]["name"] for t in rr.shortlist_tools(text, full)]
    for text, needed in (("play arijit singh and turn it up", {"control_volume"}),
                         ("hide spotify and bring up notepad", {"minimize_window", "open_app"}),
                         ("open chrome and maximize it", {"open_app", "maximize_window"})):
        names = [t["function"]["name"] for t in rr.shortlist_tools(text, full)]
        assert needed <= set(names), f"{text!r} lost {needed - set(names)}"
        assert names == [n for n in order if n in names]


@pytest.mark.usefixtures("network_lookup_permission")
def test_r6_decide_keeps_a_permitted_step_the_shortlist_left_out(monkeypatch, ollama):
    monkeypatch.setattr(rr, "_skill_tool", lambda text, context="": None)
    text = "open spotify"
    offered = {t["function"]["name"] for t in rr.shortlist_tools(text, rr.route_tools())}
    hidden = next(t["function"]["name"] for t in rr.route_tools() if t["function"]["name"] not in offered)
    reply = {"tool_calls": [{"function": {"name": "open_app", "arguments": {"app_name": "spotify"}}},
                            {"function": {"name": hidden, "arguments": {}}},
                            {"function": {"name": "format_disk", "arguments": {}}}]}
    d = rr.decide(text, model="fake", chat_fn=lambda *a: reply)
    assert d is not None and d.kind == "tool"
    assert [tool for tool, _args in d.steps()] == ["open_app", hidden]
