from __future__ import annotations

import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.milestones import MilestoneSpeaker, chip_text, finish_line
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from nikki.ui.ui_task_chip import TaskChip
from test_agent_task_runner import FakeBrowser, Script, call, finish

pytestmark = pytest.mark.usefixtures("web_task_permission")

SHOP = "https://shop.example.test"


def _app():
    return QApplication.instance() or QApplication([])


def _pump(seconds=0.2):
    app = _app()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def feed(speaker, *events):
    for e in events:
        speaker({"task_id": "t1", **e})


def test_research_says_only_the_count_and_the_result():
    said = []
    s = MilestoneSpeaker(said.append)
    feed(s, {"type": "progress", "text": "Planning the search."}, {"type": "progress", "text": "Searching the web."},
         {"type": "step", "tool": "browser_search", "verdict": "verified"},
         {"type": "progress", "text": "I found 3 results."}, {"type": "progress", "text": "Reading 1 of 3 pages…"},
         {"type": "step", "tool": "browser_open", "verdict": "verified"},
         {"type": "finished", "status": "completed", "verdict": "verified", "summary": "Beta is cheapest."})
    assert said[0] == "I found three results."
    assert said[-1] == "That's done and I checked it. Beta is cheapest."
    assert s.progress == "Reading 1 of 3 pages…"


def test_form_flow_milestones_and_no_done_when_unconfirmed():
    said = []
    s = MilestoneSpeaker(said.append)
    feed(s, {"type": "step", "tool": "browser_open", "verdict": "verified"},
         {"type": "step", "tool": "browser_open", "verdict": "verified"},
         {"type": "step", "tool": "browser_fill", "verdict": "verified"},
         {"type": "step", "tool": "browser_select", "verdict": "verified"},
         {"type": "approval", "approval_id": "a1", "summary": "Submit?"},
         {"type": "step", "tool": "browser_click", "verdict": "uncertain"},
         {"type": "finished", "status": "completed", "verdict": "uncertain", "summary": "Order sent"})
    assert said[:2] == ["Opening the site.", "I filled the form; have a look."]
    assert said[2].startswith("I did it but couldn't confirm it worked.")
    assert not any("done" in line.lower() for line in said)
    assert len(said) == 3


def test_takeover_failure_and_new_task_reset():
    said = []
    s = MilestoneSpeaker(said.append)
    feed(s, {"type": "step", "tool": "browser_open", "verdict": "verified"}, {"type": "takeover", "reason": "captcha"},
         {"type": "finished", "status": "failed", "verdict": "failed", "summary": "I ran out of steps (8) before finishing."})
    assert "CAPTCHA" in said[1] and said[2] == "I stopped: I ran out of steps (8) before finishing."
    s({"task_id": "t2", "type": "step", "tool": "browser_open", "verdict": "verified"})
    assert said[-1] == "Opening the site."


def test_finish_line_shortens_long_reports():
    line = finish_line({"status": "completed", "verdict": "verified", "summary": "word " * 200})
    assert len(line) < 360 and line.endswith("…")
    assert finish_line({"status": "cancelled"}) == "Okay, I stopped the task."


@pytest.mark.parametrize("view,progress,expected", [
    (None, "", ""),
    ({"status": "waiting_approval"}, "", "Waiting for your OK"),
    ({"status": "paused", "reason": "You took over the browser."}, "", "Paused — You took over the browser."),
    ({"status": "running", "steps": []}, "Reading 2 of 3 pages…", "Reading 2 of 3 pages…"),
    ({"status": "running", "steps": [{"summary": "Typed into 'Full name'."}], "step_count": 2, "budget": 8}, "",
     "Step 2 of 8: Typed into 'Full name'."),
    ({"status": "completed"}, "", "Done"),
])
def test_chip_text(view, progress, expected):
    assert chip_text(view, progress) == expected


class FakeControl:
    def __init__(self, runner):
        self.runner = runner
        self.calls = []

    def pause(self):
        self.calls.append("pause")
        self.runner.pause()
        return True, ""

    def resume(self):
        self.calls.append("resume")
        self.runner.resume()
        return True, ""

    def stop(self):
        self.calls.append("stop")
        self.runner.cancel()
        return True, ""


@pytest.fixture
def runner(tmp_path):
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    made = {}

    def build(script):
        made["r"] = TaskRunner(step_model=script, text_model=lambda m, n: None, adapters={"browser": FakeBrowser()},
                               store=store, broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(), max_steps=10)
        return made["r"]

    yield build
    r = made.get("r")
    if r is not None and r.active:
        r.cancel()
        r.join(5)
    store.close()


def test_runner_events_make_the_right_lines(runner):
    said = []
    r = runner(Script(call("browser_open", url=SHOP), call("browser_fill", ref="e1", text="Prem"),
                      call("browser_fill", ref="e1", text="Prem K"), call("browser_click", ref="e4"), finish("Saved.")))
    r.add_listener(MilestoneSpeaker(said.append))
    r.start("fill my name on shop.example.test")
    assert r.join(10)
    assert said == ["Opening the site.", "I filled the form; have a look.", "That's done and I checked it. Saved."]


def test_chip_follows_the_task_and_its_buttons_control_it(runner):
    _app()
    gate = threading.Event()
    release = threading.Event()

    def hold(n):
        if n == 2:
            gate.set()
            release.wait(5)

    r = runner(Script(call("browser_open", url=SHOP), call("browser_click", ref="e4"), finish(), gate=hold))
    control = FakeControl(r)
    chip = TaskChip(r, control=control)
    try:
        assert not chip.isVisible()
        r.start("click around shop.example.test")
        assert gate.wait(5)
        _pump(0.3)
        assert chip.isVisible()
        assert chip.label.text().startswith("Step 1 of 10")
        chip.pause_btn.click()
        release.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and r.view()["status"] != "paused":
            _pump(0.05)
        _pump(0.2)
        assert chip.pause_btn.text() == "Resume" and chip.label.text().startswith("Paused")
        chip.pause_btn.click()
        assert r.join(5)
        _pump(0.3)
        assert chip.label.text() == "Done" and not chip.stop_btn.isVisible()
        assert control.calls == ["pause", "resume"]
    finally:
        chip.close()
        chip.deleteLater()



def test_what_the_agent_shows_on_screen_is_read_aloud_once():
    said = []
    s = MilestoneSpeaker(said.append)
    feed(s, {"type": "step", "tool": "overlay_checklist", "verdict": "verified", "say": "Steps: Open Settings. Click Wi-Fi."},
         {"type": "step", "tool": "overlay_checklist", "verdict": "verified", "say": "Steps: Open Settings. Click Wi-Fi."},
         {"type": "step", "tool": "overlay_text", "verdict": "failed", "say": "Not shown"},
         {"type": "step", "tool": "overlay_pointer", "verdict": "verified"},
         {"type": "step", "tool": "overlay_text", "verdict": "verified", "say": "Click here"})
    assert said == ["Steps: Open Settings. Click Wi-Fi.", "Click here"]


def _overlay_runner(tmp_path, script, max_steps=12):
    from nikki.agent.overlay_tools import OverlayAdapter

    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    r = TaskRunner(step_model=script, text_model=lambda m, n: None,
                   adapters={"browser": FakeBrowser(), "overlay": OverlayAdapter(bus_publisher=lambda *a, **k: None)},
                   store=store, broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(), max_steps=max_steps)
    return r, store


def test_runner_reads_the_checklist_it_shows(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "true")
    said = []
    r, store = _overlay_runner(tmp_path, Script(
        call("overlay_checklist", title="Steps", items=["Open Settings", {"label": "Pick Wi-Fi", "done": False}]),
        finish("Shown.")))
    r.add_listener(MilestoneSpeaker(said.append))
    try:
        r.start("show me where the wifi settings are")
        assert r.join(10)
    finally:
        store.close()
    assert said[0] == "Steps: Open Settings. Pick Wi-Fi."
    step = r.view()["steps"][0]
    assert step["summary"].startswith("Showed a 2-step checklist on screen")


def test_runner_stops_an_agent_that_only_draws_on_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "true")
    said = []
    r, store = _overlay_runner(tmp_path, Script(*[call("overlay_text", text=f"hint {i}") for i in range(10)]))
    r.add_listener(MilestoneSpeaker(said.append))
    try:
        r.start("show me where the task manager is")
        assert r.join(10)
    finally:
        store.close()
    view = r.view()
    assert view["status"] == "failed"
    assert len([s for s in view["steps"] if s["tool"] == "overlay_text"]) == 6
    assert said[:2] == ["hint 0", "hint 1"]
    assert "drawing on the screen" in said[-1]


def test_runner_draws_nothing_when_no_guidance_was_asked_for(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "true")
    shown = []
    r, store = _overlay_runner(tmp_path, Script(call("overlay_text", text="hint"), finish("Checked.")))
    r.adapters["overlay"]._bus_publisher = lambda *a, **k: shown.append(a)
    try:
        r.start("check the task manager")
        assert r.join(10)
    finally:
        store.close()
    assert not [event for event in shown if event[0] == "coaching_overlay_show"]
    assert not [s for s in r.view()["steps"] if s["tool"] == "overlay_text"]


def test_finish_line_does_not_read_citations_or_the_source_list_aloud():
    summary = "Alpha costs 49 dollars [1] and Beta 29 [2, 3].\n\nSources:\n[1] Alpha — https://alpha.example.test/"
    line = finish_line({"status": "completed", "verdict": "verified", "summary": summary})
    assert "Alpha costs 49 dollars and Beta 29." in line
    assert "[" not in line and "https://" not in line and "Sources" not in line
