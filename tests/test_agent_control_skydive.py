from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from nikki.agent import approvals, browser_undo, control, files, task_runner
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.mouse_motion import MouseOverrideError
from nikki.agent.overlay_tools import OverlayAdapter
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ToolOutcome
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner, UndoEntry
from nikki.agent.window_guard import SensitiveStatus
from nikki.core import permissions
from nikki.core.bus import EventBus
from test_agent_task_runner import FakeBrowser, FakeDesktop, Script, call, finish, wait_for

pytestmark = pytest.mark.usefixtures("web_task_permission")


def _flush_bus() -> None:
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        if app is not None:
            app.processEvents()
    except Exception:
        pass


@pytest.fixture
def skydive_env(tmp_path, monkeypatch):
    try:
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])
    except Exception:
        pass
    store = AgentStore(tmp_path / "skydive.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    approvals.reset_shared_for_tests(broker)
    bus = EventBus()
    bus_events: list[tuple[str, dict]] = []
    for name in (
        "agent_task",
        "coaching_overlay_show",
        "coaching_overlay_clear",
        "coaching_overlay_config",
        "mouse_override",
        "sensitive_window",
        "kill_switch_triggered",
        "screen_visibility_changed",
        "agent_undo",
        "early_clause",
    ):
        bus.subscribe(name, lambda ev_name=name, **kw: bus_events.append((ev_name, kw)))

    monkeypatch.setattr(control, "_wired_state", None)
    monkeypatch.setattr(control, "_speech_listener", None)
    monkeypatch.setattr(control, "_dialog_presenter", lambda b: (lambda req: None))
    monkeypatch.setattr(control, "_install_chip", lambda runner, speaker: None)
    monkeypatch.setattr(control, "_brain_can_act", lambda: True)
    monkeypatch.setattr(control, "_say", lambda text: None)
    monkeypatch.setattr(permissions, "is_granted", lambda k: True)
    monkeypatch.setattr(control, "enabled", lambda: True)

    state = SimpleNamespace(bus=bus, threads=None, muted=False)
    browser = FakeBrowser()
    desktop = FakeDesktop()

    def make_runner(script, *, adapters=None, **kw):
        adps = adapters if adapters is not None else {"browser": browser, "windows": desktop}
        runner = TaskRunner(
            step_model=script,
            text_model=kw.pop("text_model", lambda m, n: "{}"),
            adapters=adps,
            store=store,
            broker=broker,
            policy_loader=kw.pop("policy_loader", lambda: AgentPolicy(desktop_needs_approval=False)),
            max_steps=kw.pop("max_steps", 8),
            **kw,
        )
        task_runner.reset_shared_for_tests(runner)
        return runner

    yield SimpleNamespace(
        tmp_path=tmp_path,
        store=store,
        broker=broker,
        bus=bus,
        bus_events=bus_events,
        state=state,
        browser=browser,
        desktop=desktop,
        make_runner=make_runner,
    )
    runner = task_runner.peek()
    if runner is not None and runner.active:
        runner.cancel()
        runner.join(5)
    task_runner.reset_shared_for_tests(None)
    approvals.reset_shared_for_tests(None)
    with control._queue_lock:
        control._queue.clear()
    with control._undo_lock:
        control._undo_stack.clear()
    store.close()


def test_overlay_adapter_included_across_domains_and_cleared_on_finish(skydive_env, monkeypatch):
    ov = OverlayAdapter()
    runner = skydive_env.make_runner(
        Script(
            call("overlay_circle", x=120, y=140, label="Here"),
            finish("Pointed it out."),
        ),
        adapters={"browser": skydive_env.browser, "windows": skydive_env.desktop, "overlay": ov},
        bus_publisher=skydive_env.bus.publish,
    )
    ov._bus_publisher = runner._publish_bus

    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "true")
    for goal, offered in (("show me where to click", True), ("open notepad and type hello", False)):
        runner.goal = goal
        for domain in ("web", "files", "apps", "dev", "hybrid", "general"):
            assert (ov in runner._active_adapters(domain)) is offered, (goal, domain)

    runner.start("show me where to click on shop.example.test")
    assert runner.join(5)
    _flush_bus()
    view = runner.view()
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert any(ev == "coaching_overlay_show" and kw.get("kind") == "circle" for ev, kw in skydive_env.bus_events)
    assert any(ev == "coaching_overlay_clear" for ev, _kw in skydive_env.bus_events)

    monkeypatch.setenv("NIKKI_OVERLAY_ENABLED", "false")
    for domain in ("web", "files", "apps", "dev", "hybrid", "general"):
        active = runner._active_adapters(domain)
        assert ov not in active, domain


def test_mouse_override_pauses_publishes_and_waits_for_explicit_resume(skydive_env, monkeypatch):
    monkeypatch.setenv("NIKKI_AGENT_MOUSE_OVERRIDE_PAUSE_S", "0.08")
    monkeypatch.setenv("NIKKI_SENSITIVE_WINDOW_PREFLIGHT", "false")

    class OverrideDesktop(FakeDesktop):
        def __init__(self):
            super().__init__()
            self.click_attempts = 0

        def call(self, action):
            if action.tool == "mouse_click":
                self.click_attempts += 1
                if self.click_attempts == 1:
                    raise MouseOverrideError(x=444, y=333, delta_px=80.0)
            return super().call(action)

    ov_desktop = OverrideDesktop()
    script = Script(
        call("mouse_click", x=200, y=200, window="CustomApp"),
        call("mouse_click", x=200, y=200, window="CustomApp"),
        finish("Clicked after user resumed."),
    )
    runner = skydive_env.make_runner(
        script,
        adapters={"windows": ov_desktop},
        bus_publisher=skydive_env.bus.publish,
    )
    events = []
    runner.add_listener(events.append)
    runner.start("click Save in CustomApp")
    assert wait_for(lambda: runner.view()["status"] == "paused")
    time.sleep(0.18)
    assert runner.view()["status"] == "paused"
    assert runner.resume() is True
    assert runner.join(5)
    _flush_bus()
    view = runner.view()
    assert view["status"] == "completed" and view["verdict"] == "verified"
    assert ov_desktop.click_attempts == 2
    paused_evs = [kw for ev, kw in skydive_env.bus_events if ev == "mouse_override" and kw.get("paused") is True]
    resumed_evs = [kw for ev, kw in skydive_env.bus_events if ev == "mouse_override" and kw.get("paused") is False]
    assert paused_evs and paused_evs[0]["x"] == 444 and paused_evs[0]["y"] == 333
    assert paused_evs[0].get("await_resume") is True
    assert resumed_evs
    assert "paused" in [e["status"] for e in events if e["type"] == "status"]


def test_mouse_override_supports_early_resume_and_cancel(skydive_env, monkeypatch):
    monkeypatch.setenv("NIKKI_AGENT_MOUSE_OVERRIDE_PAUSE_S", "5.0")
    monkeypatch.setenv("NIKKI_SENSITIVE_WINDOW_PREFLIGHT", "false")

    class AlwaysOverrideDesktop(FakeDesktop):
        def call(self, action):
            if action.tool == "mouse_click":
                raise MouseOverrideError(x=100, y=100, delta_px=50.0)
            return super().call(action)

    runner = skydive_env.make_runner(
        Script(call("mouse_click", x=50, y=50, window="CustomApp"), finish("Done")),
        adapters={"windows": AlwaysOverrideDesktop()},
        bus_publisher=skydive_env.bus.publish,
    )
    runner.start("click CustomApp")
    assert wait_for(lambda: runner.view()["status"] == "paused")
    assert runner.resume() is True
    assert runner.join(5)
    assert runner.view()["status"] == "failed"
    assert runner.view()["verdict"] == "uncertain"
    assert runner.view()["summary"] != "Done"

    runner2 = skydive_env.make_runner(
        Script(call("mouse_click", x=50, y=50, window="CustomApp"), finish("Done")),
        adapters={"windows": AlwaysOverrideDesktop()},
        bus_publisher=skydive_env.bus.publish,
    )
    runner2.start("click CustomApp")
    assert wait_for(lambda: runner2.view()["status"] == "paused")
    assert runner2.cancel() is True
    assert runner2.join(5)
    assert runner2.view()["status"] == "cancelled"


def test_sensitive_window_preflight_publishes_and_blocks_password_manager(skydive_env, monkeypatch):
    from nikki.agent import window_guard

    monkeypatch.setenv("NIKKI_SENSITIVE_WINDOW_PREFLIGHT", "true")
    monkeypatch.setattr(
        window_guard,
        "inspect_foreground",
        lambda: SensitiveStatus(
            sensitive=True,
            category="password_manager",
            app="1Password",
            reason="A password manager window is in the foreground.",
            blocked=True,
        ),
    )

    script = Script(
        call("mouse_click", x=200, y=200, window="CustomApp"),
        finish("Stopped because password manager is active."),
    )
    runner = skydive_env.make_runner(
        script,
        adapters={"windows": skydive_env.desktop},
        bus_publisher=skydive_env.bus.publish,
    )
    runner.start("click CustomApp")
    assert runner.join(5)
    _flush_bus()
    assert skydive_env.desktop.calls == []
    assert any(
        ev == "sensitive_window" and kw.get("blocked") is True and kw.get("category") == "password_manager"
        for ev, kw in skydive_env.bus_events
    )
    assert "Refused mouse_click" in script.messages[1][1]["content"]


def test_undo_last_supports_file_browser_desktop_and_blocks_unsafe(skydive_env, monkeypatch):
    from nikki.agent import drivers
    from nikki.agent.adapters import WindowsAdapter

    home = skydive_env.tmp_path / "home"
    docs = home / "Documents"
    docs.mkdir(parents=True)
    target = docs / "note.txt"
    target.write_text("before", encoding="utf-8")
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: skydive_env.tmp_path / "file_undo.json")
    skydive_env.broker.add_presenter(lambda req: skydive_env.broker.decide(req.approval_id, True, "dialog"))

    # 1. File mutation recorded automatically by TaskRunner -> undone by control.undo_last
    runner = skydive_env.make_runner(
        Script(
            call("edit_file", path="Documents/note.txt", old_text="before", new_text="after"),
            finish("Edited note."),
        ),
        adapters={"windows": WindowsAdapter()},
    )
    control._wire(skydive_env.state, runner)
    runner.start("edit Documents/note.txt")
    assert runner.join(5)
    assert target.read_text(encoding="utf-8") == "after"
    assert runner.undo_stack and runner.undo_stack[-1].kind == "file"
    ok_file, _ = control.undo_last(skydive_env.state)
    assert ok_file is True
    assert target.read_text(encoding="utf-8") == "before"

    # 2. Browser navigation recorded automatically by TaskRunner -> undone via browser_back
    runner_br = skydive_env.make_runner(
        Script(
            call("browser_open", url="https://shop.example.test/page1"),
            call("browser_read"),
            finish("Opened page."),
        ),
        adapters={"browser": skydive_env.browser},
    )
    runner_br.start("open shop.example.test")
    assert runner_br.join(5)
    assert runner_br.undo_stack and runner_br.undo_stack[-1].kind == "browser"
    plain_call = skydive_env.browser.call

    def go_back(action):
        if action.tool == "browser_back":
            skydive_env.browser.url = "https://shop.example.test/start"
        return plain_call(action)

    monkeypatch.setattr(skydive_env.browser, "call", go_back)
    assert control.undo_last(skydive_env.state) == (False, browser_undo.ASKING)
    deadline = time.monotonic() + 10
    while browser_undo.waiting() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert skydive_env.browser.ran("browser_back") == [{}]
    _flush_bus()
    assert [kw["ok"] for name, kw in skydive_env.bus_events if name == "agent_undo" and kw["kind"] == "browser"] == [True]

    # 3. Desktop app_type followed by read-only app_snapshot -> still undoes app_type via ctrl+z
    monkeypatch.setenv("NIKKI_SENSITIVE_WINDOW_PREFLIGHT", "false")
    hotkeys = []
    drivers.set_driver(SimpleNamespace(
        hotkey=lambda win, keys: hotkeys.append((win, keys)) or {"sent": True, "verified": True}))
    runner_dt = skydive_env.make_runner(
        Script(
            call("app_type", window="Notepad", control="Edit", text="hello"),
            call("app_snapshot", window="Notepad"),
            finish("Typed and inspected."),
        ),
        adapters={"windows": skydive_env.desktop},
    )
    runner_dt.start("type hello in Notepad")
    assert runner_dt.join(5)
    assert runner_dt.undo_stack and runner_dt.undo_stack[-1].kind == "desktop"
    ok_dt, _ = control.undo_last(skydive_env.state)
    assert ok_dt is True
    assert hotkeys == [("Notepad", ["ctrl", "z"])]

    # 4. Non-reversible action refuses automatic undo
    runner_dt.push_undo(UndoEntry(kind="other", tool="shell_exec", reversible=False, description="shell_exec cannot be undone"))
    ok_no, msg_no = control.undo_last(skydive_env.state)
    assert ok_no is False and "cannot be undone" in msg_no


@pytest.mark.parametrize("answer", [True, False])
def test_val2_undo_during_a_task_pauses_it_asks_and_then_carries_on(skydive_env, monkeypatch, answer):
    url, ran = {"now": "https://shop.example.test/page1"}, []
    plain_call = skydive_env.browser.call

    def go_back(action):
        if action.tool == "browser_back":
            ran.append(runner.view()["status"])
            skydive_env.browser.url = "https://shop.example.test/start"
        return plain_call(action)

    monkeypatch.setattr(skydive_env.browser, "call", go_back)
    opened, prompts = threading.Event(), []

    def gate(turn):
        if turn == 2:
            opened.set()
            time.sleep(0.6)

    script = Script(call("browser_open", url=url["now"]), call("browser_read"), call("browser_read"), finish("Done."), gate=gate)
    asked = threading.Event()
    skydive_env.broker.add_presenter(lambda req: (prompts.append(req), asked.set()))
    runner = skydive_env.make_runner(script, adapters={"browser": skydive_env.browser})
    control._wire(skydive_env.state, runner)
    runner.start("open shop.example.test")
    assert opened.wait(10)
    assert control.undo_last(skydive_env.state) == (False, browser_undo.ASKING)
    assert asked.wait(10) and runner.view()["status"] == "paused" and ran == []
    skydive_env.broker.decide(prompts[0].approval_id, answer, "dialog")
    assert runner.join(15)
    assert ran == (["paused"] if answer else []) and runner.view()["status"] == "completed"
    told = "User undid the last step" in json.dumps(script.messages, default=str)
    assert told is answer


def test_steer_works_on_research_and_supports_redirect_mode(skydive_env):
    reached = threading.Event()
    release = threading.Event()
    prompts_seen: list[str] = []

    class ResearchBrowser(FakeBrowser):
        def call(self, action):
            if action.tool == "browser_search":
                self.calls.append((action.tool, dict(action.args)))
                return ToolOutcome(
                    True,
                    "Search results",
                    {
                        "results": [
                            {"url": "https://alpha.example.test/a", "title": "Alpha", "snippet": "A"},
                            {"url": "https://beta.example.test/b", "title": "Beta", "snippet": "B"},
                        ]
                    },
                )
            if action.tool == "browser_read":
                self.calls.append((action.tool, dict(action.args)))
                return ToolOutcome(True, "Alpha enterprise plan costs $99.", {"url": self.url, "title": "Alpha"})
            return super().call(action)

    def research_text_model(messages, max_tokens):
        prompts_seen.append(messages[-1]["content"])
        sys_msg = messages[0]["content"]
        if sys_msg.startswith("Turn the user's research request"):
            reached.set()
            release.wait(5)
            return '{"query": "event platforms", "sites": [], "points": ["pricing"]}'
        if sys_msg.startswith("You summarize one web page"):
            return "Costs $99."
        return "Summary [1]."

    r_browser = ResearchBrowser()
    runner = skydive_env.make_runner(
        Script(),
        adapters={"browser": r_browser},
        text_model=research_text_model,
        research_pages=2,
    )
    runner.start("compare prices", task_type="research")
    assert reached.wait(5)
    ok_res, _ = control.steer("focus on enterprise pricing", skydive_env.state, mode="redirect")
    assert ok_res is True
    assert list(runner._steer) == ["focus on enterprise pricing"]
    release.set()
    assert runner.join(5)
    assert any("focus on enterprise pricing" in p for p in prompts_seen)

    # Interactive redirect replaces prior pending steers and marks redirect
    r2_reached = threading.Event()
    r2_release = threading.Event()

    def gate2(n):
        if n == 2:
            r2_reached.set()
            r2_release.wait(5)

    script2 = Script(
        call("browser_open", url="https://shop.example.test"),
        call("browser_click", ref="e4"),
        finish("Redirected."),
        gate=gate2,
    )
    runner2 = skydive_env.make_runner(script2, adapters={"browser": skydive_env.browser})
    runner2.start("browse shop.example.test")
    assert r2_reached.wait(5)
    control.steer("first instruction", skydive_env.state, mode="append")
    ok_red, msg_red = control.steer("search for keyboards instead", skydive_env.state, mode="redirect")
    assert ok_red is True and "redirect" in msg_red.lower()
    r2_release.set()
    assert runner2.join(5)
    assert any("The user redirected the task" in m[-1]["content"] for m in script2.messages[2:])


def test_prewarm_early_start_or_append_and_visibility_kill_events(skydive_env):
    reached = threading.Event()
    release = threading.Event()

    def gate(n):
        if n == 1:
            reached.set()
            release.wait(5)

    script = Script(
        call("browser_open", url="https://shop.example.test"),
        call("browser_click", ref="e4"),
        finish("Finished both clauses."),
        gate=gate,
    )
    runner = skydive_env.make_runner(script, adapters={"browser": skydive_env.browser})
    control.prewarm(skydive_env.state)

    ok1, _ = control.early_start_or_append(skydive_env.state, "open shop.example.test", finalize=False)
    assert ok1 is True
    assert reached.wait(5)

    ok2, _ = control.early_start_or_append(skydive_env.state, "and click more details", finalize=True)
    assert ok2 is True
    assert any(ev == "screen_visibility_changed" and kw.get("live") is True for ev, kw in skydive_env.bus_events)

    ok_stop, _ = control.stop_everything(skydive_env.state, via="double_esc")
    assert ok_stop is True
    release.set()
    assert runner.join(5)
    _flush_bus()
    assert any(ev == "kill_switch_triggered" and kw.get("via") == "double_esc" for ev, kw in skydive_env.bus_events)
    assert any(ev == "coaching_overlay_clear" for ev, _kw in skydive_env.bus_events)
    assert any(ev == "screen_visibility_changed" and kw.get("live") is False for ev, kw in skydive_env.bus_events)

def test_research_queue_refuses_a_fourth_goal_instead_of_dropping_one(monkeypatch):
    runner = SimpleNamespace(goal="compare laptops", active=True)
    monkeypatch.setattr(control, "active_runner", lambda: runner)
    with control._queue_lock:
        control._queue.clear()
    try:
        for goal in ("first", "second", "third"):
            ok, _speech = control.research_next(None, goal)
            assert ok
        ok, speech = control.research_next(None, "fourth")
        assert not ok and "3 tasks waiting" in speech
        assert control.queued_goals() == ["first", "second", "third"]
    finally:
        with control._queue_lock:
            control._queue.clear()
