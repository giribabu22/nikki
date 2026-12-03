from __future__ import annotations

import json
import time

import psutil
import pytest

from agent_harness import BASE, Harness
from nikki.agent.browser_session import BrowserGone
from nikki.core.mcp.servers import agent_browser_server as srv


@pytest.fixture
def h(tmp_path):
    harness = Harness(tmp_path)
    yield harness
    harness.close()


def _browser_processes(since: float) -> list[psutil.Process]:
    procs = []
    for p in psutil.Process().children(recursive=True):
        try:
            name = p.name().lower()
            if ("chrome" in name or "headless_shell" in name) and p.create_time() >= since - 1:
                procs.append(p)
        except psutil.Error:
            continue
    return procs


def test_user_closing_the_window_reports_gone_then_relaunches(h):
    h.run(h.browser.open(f"{BASE}/index.html"))
    h.run(h.browser.context.close())
    with pytest.raises(BrowserGone):
        h.run(h.browser.snapshot())
    assert h.run(h.browser.status())["alive"] is False
    where = h.run(h.browser.open(f"{BASE}/about.html"))
    assert where["title"] == "About Example Shop"
    assert h.browser.launches == 2


def test_killed_browser_process_reports_gone_then_recovers(h):
    started = time.time() - 120
    h.run(h.browser.open(f"{BASE}/index.html"))
    snap = h.run(h.browser.snapshot())
    ref = snap["refs"][0]["ref"]
    procs = _browser_processes(started)
    assert procs
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    deadline = time.time() + 15
    while time.time() < deadline and not h.browser._gone:
        time.sleep(0.2)
    with pytest.raises(BrowserGone):
        h.run(h.browser.click(ref))
    where = h.run(h.browser.open(f"{BASE}/about.html"))
    assert where["title"] == "About Example Shop"


def test_server_layer_turns_a_closed_window_into_browser_gone(h, monkeypatch):
    monkeypatch.setattr(srv, "_browser", h.browser)
    h.run(h.browser.open(f"{BASE}/index.html"))
    h.run(h.browser.context.close())
    reply = json.loads(h.run(srv.browser_snapshot()))
    assert reply["ok"] is False and reply["error"] == "browser_gone"
    again = json.loads(h.run(srv.browser_open(f"{BASE}/about.html")))
    assert again["ok"] is True and again["title"] == "About Example Shop"
