from __future__ import annotations

import threading

import pytest

from nikki.ai import planner
from nikki.ai import request_router as rr


class _Resp:
    status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {}


@pytest.fixture
def posts(monkeypatch):
    calls: list[dict] = []
    done = threading.Event()

    def fake_post(url, json=None, timeout=None, **_kw):
        calls.append({"url": url, "json": json})
        done.set()
        return _Resp()

    monkeypatch.setattr(rr.requests, "post", fake_post)
    monkeypatch.setattr(rr, "router_model", lambda refresh=False: "qwen2.5:7b-instruct")
    with rr._lock:
        rr._warming.clear()
    calls_done = (calls, done)
    yield calls_done
    with rr._lock:
        rr._warming.clear()


def _wait(done):
    assert done.wait(5.0), "no warm-up request reached Ollama"


@pytest.mark.parametrize("profile", ["low", "balanced", "high"])
def test_r5_startup_warm_loads_the_router_model(monkeypatch, posts, profile):
    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", profile)
    calls, done = posts
    ev = rr.warm()
    assert ev is not None
    _wait(done)
    assert calls[0]["url"].endswith("/api/generate")
    assert calls[0]["json"]["model"] == "qwen2.5:7b-instruct"


def test_r5_hub_load_now_button_loads_the_router_model(monkeypatch, posts):
    from nikki.ui import ui_hub_routing

    monkeypatch.setenv("NIKKI_PERFORMANCE_PROFILE", "high")
    calls, done = posts
    ui_hub_routing._default_warm()
    _wait(done)
    assert calls and calls[0]["json"]["model"] == "qwen2.5:7b-instruct"


def _full_and_short(text: str, monkeypatch) -> tuple[set[str], set[str]]:
    monkeypatch.setenv("NIKKI_PLANNER_SHORTLIST", "false")
    full = {t["function"]["name"] for t in planner.tool_definitions(text)}
    monkeypatch.delenv("NIKKI_PLANNER_SHORTLIST")
    short = {t["function"]["name"] for t in planner.tool_definitions(text)}
    return full, short


PLANNER_CASES = [
    ("app_launch_paraphrase", "get me into excel", {"open_app"}),
    ("app_launch_paraphrase", "pull up file explorer", {"open_app"}),
    ("app_launch_paraphrase", "get powerpoint running", {"open_app"}),
    ("reminder_paraphrase", "tell me at 4 to join the client call", {"set_reminder"}),
    ("reminder_paraphrase", "make sure i remember to pay rent on friday", {"set_reminder"}),
    ("note_memory_paraphrase", "jot down that the wifi password is on the fridge", {"add_note", "remember_fact"}),
    ("note_memory_paraphrase", "jot down that my locker code is 4417", {"add_note", "remember_fact"}),
    ("system_health_paraphrase", "my laptop is so slow these days", {"system_status"}),
    ("catch_all_task", "rename all screenshots on my desktop by date", {"run_task"}),
]


@pytest.mark.parametrize("category,text,needed", PLANNER_CASES, ids=[c[1] for c in PLANNER_CASES])
def test_r6_planner_shortlist_keeps_a_tool_the_full_list_offers(monkeypatch, category, text, needed):
    full, short = _full_and_short(text, monkeypatch)
    offered = needed & full
    if not offered:
        pytest.skip(f"{sorted(needed)} not offered by the full permitted list here")
    assert offered & short, f"{category}: shortlist {sorted(short)} dropped {sorted(offered)}"


ROUTER_CASES = [
    "rename all screenshots on my desktop by date",
    "find a good dentist near me with high ratings",
]


@pytest.mark.parametrize("text", ROUTER_CASES)
def test_r6_router_shortlist_keeps_the_run_task_catch_all(text):
    tools = rr.route_tools()
    names = {t["function"]["name"] for t in tools}
    if "run_task" not in names:
        pytest.skip("run_task not permitted here")
    shortlist = getattr(rr, "shortlist_tools", None)
    short = tools if shortlist is None else shortlist(text, tools)
    assert "run_task" in {t["function"]["name"] for t in short}
