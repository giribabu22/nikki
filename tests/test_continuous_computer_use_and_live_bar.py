"""Comprehensive tests for continuous computer use, Paint session continuity,
browser/desktop routing separation, expanded 6-category UI Help, and the
Screen Live Bar (TaskChip) close/reopen/status improvements."""
from __future__ import annotations

import base64
import io
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication, QPushButton

from nikki.agent import control, drivers, files, session_tracker
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.nuace import AdaptiveTask
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import TaskStatus, ToolOutcome
from nikki.agent.skills.paint import understand
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from nikki.core.bus import EventBus
from nikki.ui import ui_hub_help, ui_task_chip
from nikki.ui.ui_agent_tasks import TASK_CATEGORIES, AgentTasksPage
from nikki.ui.ui_rows import ExpandRow
from nikki.ui.ui_task_chip import TaskChip


def _app():
    return QApplication.instance() or QApplication([])


def _pump(seconds: float = 0.06) -> None:
    app = _app()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture(autouse=True)
def _fresh_tracker():
    tracker = session_tracker.SessionTracker()
    session_tracker.reset_for_tests(tracker)
    yield tracker
    session_tracker.reset_for_tests(None)


def test_session_tracker_cross_app_switching_and_recovery(_fresh_tracker):
    t = _fresh_tracker
    t.record_window("Paint", hwnd=101, pid=11, title="Untitled - Paint", process="mspaint.exe", task="draw house", step="Opened Paint")
    t.record_window("Chrome", hwnd=202, pid=22, title="Example - Google Chrome", process="chrome.exe", task="search docs", step="Opened Chrome")
    assert t.active().app_key == "chrome"
    assert t.previous().app_key == "paint"

    # Switch to Notepad, then back to Paint.
    t.record_window("Notepad", hwnd=303, pid=33, title="notes.txt - Notepad", process="notepad.exe", task="write note")
    assert t.active().app_key == "notepad"
    assert t.previous().app_key == "chrome"

    # Resolve Paint with stale HWND -> rebound to new live handle.
    sess, status = t.resolve_window(
        "paint",
        verifier=lambda hwnd: None,
        finder=lambda name: [{"hwnd": 999, "pid": 44, "title": "*Untitled - Paint", "process": "mspaint.exe"}],
    )
    assert status == "rebound"
    assert sess.hwnd == 999
    assert t.active().app_key == "paint"
    assert t.previous().app_key == "notepad"

    # Unexpected close -> reports closed cleanly without hallucinating.
    sess2, status2 = t.resolve_window("paint", verifier=lambda hwnd: None, finder=lambda name: [])
    assert status2 == "closed"
    assert sess2.status == "stale"

    prompt_ctx = t.summary_for_prompt()
    assert "Paint" in prompt_ctx


def test_parse_return_requests():
    assert session_tracker.parse_return_request("Go back to Paint and add a sun") == {
        "kind": "app",
        "app_key": "paint",
        "display_name": "Paint",
        "followup": "add a sun",
    }
    assert session_tracker.parse_return_request("Return to the previous application") == {
        "kind": "previous",
        "app_key": "",
        "display_name": "",
        "followup": "",
    }
    assert session_tracker.parse_return_request("Switch back to Chrome")["app_key"] == "chrome"


def test_open_and_continue_session_recap_and_general_once_grant(_fresh_tracker):
    from nikki.agent.task_runner import _ONCE_SAFE_TOOLS
    from nikki.automation.commands import REGISTRY

    assert session_tracker.parse_open_and_continue("can you open Chrome and continue what we are doing?") == {
        "kind": "app",
        "app_key": "chrome",
        "display_name": "Chrome",
    }
    assert session_tracker.parse_open_and_continue("open the previous app and carry on")["kind"] == "previous"
    assert session_tracker.parse_open_and_continue("open browser and keep going")["kind"] == "browser"

    # Committing/destructive tools are NEVER covered by the safe once-per-task grant.
    for risky in ("app_close", "recycle_file", "write_file", "edit_file", "shell_exec", "package_install", "browser_upload", "browser_download"):
        assert risky not in _ONCE_SAFE_TOOLS

    # Automatic task step recording + honest recap.
    t = _fresh_tracker
    assert "haven't opened" in t.describe_history()
    t.record_task_step("app_open", {"app": "Paint"}, "Opened Paint", goal="Draw house")
    t.record_task_step("browser_open", {"url": "https://example.com"}, "Opened example.com", goal="Check example")
    recap = t.describe_history()
    assert "Paint" in recap and "Chrome" in recap and "Opened example.com" in recap

    # REGISTRY matches both new intents accurately.
    m_recap = REGISTRY.match("what did you open so far")
    assert m_recap is not None and m_recap[0].name == "SESSION_RECAP"
    m_cont = REGISTRY.match("can you open chrome and continue what we are doing")
    assert m_cont is not None and m_cont[0].name == "OPEN_AND_CONTINUE"


class _ContinuousPaintDesktop(WindowsAdapter):
    available = True
    title = "Untitled - Paint"
    pid = 88
    hwnd = 42
    has_window = False
    filename = ""
    tool = "Pencil"
    colour = "Black"

    def __init__(self):
        super().__init__()
        self.captured_at = time.time() - 1
        self.calls = []
        self.image = Image.new("RGB", (600, 520), "white")
        self._history = []

    def inspect(self, window):
        return {"name": window, "hwnd": self.hwnd, "process": "mspaint.exe"}, ToolOutcome(True, "")

    def inspect_click(self, args):
        return {
            "name": args.get("window", self.title),
            "hwnd": self.hwnd,
            "pid": self.pid,
            "process": "mspaint.exe",
            "control_type": "Canvas",
            "x": args.get("x"),
            "y": args.get("y"),
        }, ToolOutcome(True, "")

    def check_target(self, window, hwnd, points):
        assert self.hwnd == hwnd

    def windows_in_reach(self, action):
        return [{"title": self.title, "hwnd": self.hwnd, "process": "mspaint.exe"}]

    def verify_control_target(self, action, element=None):
        return {"status": "matched"}

    def adaptive_scene(self, process):
        self.captured_at += 0.001
        if not process:
            wins = [dict(process="mspaint", title=self.title, hwnd=self.hwnd)] if self.has_window else []
            return {"captured_at": self.captured_at, "windows": wins}
        buf = io.BytesIO()
        self.image.save(buf, format="PNG")
        elements = []

        def add(name, kind, aid=""):
            elements.append(dict(name=name, control_type=kind, automation_id=aid, enabled=True, rect=(0, 0, 100, 100)))

        if self.hwnd == 43:
            add("File name:", "Edit", "1001")
            add("Save", "Button", "1")
        for tool in ("Line", "Triangle", "Oval", "Rectangle", "Pencil", "Brushes", "Fill with color", "Text"):
            add(tool, "RadioButton" if tool == "Brushes" else "Button")
            elements[-1]["states"] = (
                ("selected" if tool == "Brushes" else "checked",) if tool == self.tool else ("unchecked",)
            )
        add("Colour 1: " + self.colour, "RadioButton")
        elements[-1]["states"] = ("selected",)
        for c in ("Red", "Green", "Indigo", "Yellow", "Orange", "Black", "Brown"):
            add(c, "ListItem")
        return dict(
            active_window=dict(pid=self.pid, hwnd=self.hwnd, title=self.title, process="mspaint.exe", rect=(0, 0, 600, 520)),
            captured_at=self.captured_at,
            uia=True,
            elements=elements,
            filename=self.filename,
            screenshot_size=self.image.size,
            screenshot_b64=base64.b64encode(buf.getvalue()).decode(),
            monitors=[dict(logical_rect=(0, 0, 1280, 720), native_rect=(0, 0, 1280, 720), scale=1)],
        )

    def call(self, action):
        tool, args = action.tool, action.args
        self.calls.append(tool)
        if tool == "app_open":
            self.has_window = True
        elif tool == "mouse_drag":
            self._history.append(self.image.copy())
            pen = ImageDraw.Draw(self.image)
            colour = self.colour.lower() if self.colour != "Indigo" else "blue"
            box = (args["x1"], args["y1"], args["x2"], args["y2"])
            if self.tool == "Oval":
                pen.ellipse(box, outline=colour, width=4)
            elif self.tool == "Rectangle":
                pen.rectangle(box, outline=colour, width=4)
            elif self.tool == "Triangle":
                x1, y1, x2, y2 = box
                pen.line([(x1, y2), ((x1 + x2) // 2, y1), (x2, y2), (x1, y2)], fill=colour, width=4)
            else:
                pen.line(box, fill=colour, width=4)
        elif tool == "mouse_click" and self.tool == "Fill with color":
            self._history.append(self.image.copy())
            pen = ImageDraw.Draw(self.image)
            cx, cy = args["x"], args["y"]
            fill_rgb = {"Red": (230, 20, 20), "Green": (20, 180, 40), "Indigo": (30, 60, 220)}.get(self.colour, (0, 0, 0))
            pen.rectangle((cx - 18, cy - 14, cx + 18, cy + 14), fill=fill_rgb)
        elif tool == "app_hotkey":
            if args["keys"] == "f12":
                self.title, self.hwnd = "Save As", 43
            elif args["keys"] == "ctrl+z" and self._history:
                self._redo_buf = self.image.copy()
                self.image = self._history.pop()
            elif args["keys"] == "ctrl+y" and getattr(self, "_redo_buf", None) is not None:
                self._history.append(self.image.copy())
                self.image = self._redo_buf
                self._redo_buf = None
        elif tool == "app_type":
            self.filename = args["text"]
        elif tool == "app_click" and self.hwnd != 43:
            if args["control"] in ("Red", "Green", "Indigo", "Yellow", "Orange", "Black", "Brown"):
                self.colour = args["control"]
            else:
                self.tool = args["control"]
        elif tool == "app_click" and self.hwnd == 43:
            self.title, self.hwnd = "house - Paint", 42
            self.image.save(self.filename)
        return ToolOutcome(True, "ok", dict(delivered=True, verified=None, hwnd=self.hwnd))


def test_continuous_paint_draw_add_recolour_switch_undo_save(tmp_path, monkeypatch, _fresh_tracker):
    (tmp_path / "Desktop").mkdir()
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "allowed_roots", lambda folders: [tmp_path / "Desktop"])
    monkeypatch.setattr("nikki.core.permissions.is_granted", lambda key: True)
    monkeypatch.setattr(AdaptiveTask, "delay", 0.001)

    screen = _ContinuousPaintDesktop()
    monkeypatch.setattr(drivers, "get_driver", lambda: screen)
    store = AgentStore(tmp_path / "agent.db", key=b"x" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    runner = TaskRunner(
        step_model=lambda *_: pytest.fail("unexpected model call"),
        adapters={"windows": screen},
        store=store,
        broker=broker,
        policy_loader=AgentPolicy,
    )
    monkeypatch.setattr(runner, "_preflight_sensitive_window", lambda: None)

    try:
        # 1. Open Paint and draw a house.
        runner.start("Open Paint and draw a house", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary
        assert screen.calls.count("app_open") == 1
        assert _fresh_tracker.active().app_key == "paint"
        assert "house" in _fresh_tracker.get("paint").artifacts["elements"]

        # 2. Add a tree beside it (reuses existing Paint window!).
        assert control.paint_request("Add a tree beside it") is True
        runner.start("Add a tree beside it", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary
        assert screen.calls.count("app_open") == 1
        assert "tree" in _fresh_tracker.get("paint").artifacts["elements"]

        # 3. Change the roof to red.
        assert control.paint_request("Change the roof to red") is True
        runner.start("Change the roof to red", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary
        assert _fresh_tracker.get("paint").artifacts["colours"]["roof"] == "red"

        # 4. Switch to Chrome, keep Paint session available, then go back to Paint and add a sun.
        _fresh_tracker.record_window("Chrome", hwnd=202, pid=22, title="Docs - Google Chrome", process="chrome.exe")
        assert _fresh_tracker.active().app_key == "chrome"
        assert _fresh_tracker.previous().app_key == "paint"
        assert control.paint_request("Go back to Paint and add a sun") is True
        runner.start("Go back to Paint and add a sun", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary
        assert screen.calls.count("app_open") == 1
        assert "sun" in _fresh_tracker.get("paint").artifacts["elements"]

        # 5. Undo the last change (verifies pixel delta!).
        runner.start("Undo the last change", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary

        # 6. Redo the last change (verifies pixel delta!).
        runner.start("Redo the last change", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary

        # 7. Save the drawing as house.png.
        assert understand("Save the drawing as house.png").mode == "save"
        runner.start("Save the drawing as house.png", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary
        assert (tmp_path / "Desktop" / "house.png").is_file()
        assert screen.title == "house - Paint"

        # 8. Post-save edit after switching to Chrome -> returns to 'house - Paint' cleanly!
        _fresh_tracker.record_window("Chrome", hwnd=202, pid=22, title="Docs - Google Chrome", process="chrome.exe")
        runner.start("Add a circle", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.COMPLETED, runner.summary
        assert screen.calls.count("app_open") == 1
        assert "circle" in _fresh_tracker.get("paint").artifacts["elements"]
    finally:
        runner.cancel()
        runner.join(3)
        store.close()


def test_acceptance_failure_recovery_and_help_routing(tmp_path, monkeypatch, _fresh_tracker):
    from pathlib import Path

    from nikki.agent import intents as agent_intents
    from nikki.agent.agent_common import AgentError
    from nikki.agent.drivers.rust_ctl import RustControlDriver
    from nikki.automation import route_preview
    from nikki.automation.commands import REGISTRY

    # 1. 'Go back to Paint and add a sun' works even with NO prior session.
    assert understand("Go back to Paint and add a sun", session=False).mode == "add"

    # 2. Missing native sidecar fails loudly (no silent Python fallback).
    missing_drv = RustControlDriver(exe_path=Path(r"C:\nonexistent\nikki-ctl.exe"))
    with pytest.raises(AgentError) as exc_info:
        missing_drv.ping()
    assert exc_info.value.code == "sidecar_missing"

    # 3. Every single example across all 6 Help categories routes cleanly without hijacks/fallbacks.
    fails = []
    for cat, (_desc, examples) in TASK_CATEGORIES.items():
        for ex in examples:
            quick = agent_intents.match_quick_control(ex.lower())
            match = REGISTRY.match(ex.lower())
            mname = match[0].name if match else None
            is_paint = control.paint_request(ex)
            paint_ok = None
            if is_paint:
                try:
                    understand(ex)
                    paint_ok = True
                except Exception as exc:
                    fails.append((cat, ex, str(exc)))
            else:
                try:
                    understand(ex, session=True)
                    paint_ok = True
                except Exception:
                    pass
            rp = route_preview.preview(ex, ai=False)
            if not quick and not paint_ok and not mname and rp.stage == "fallback":
                fails.append((cat, ex, f"UNROUTED:{rp.stage}"))
            if ex.startswith(("Web task:", "Web research:", "Agent task:")) and mname in (
                "AGENT_RESUME",
                "AGENT_STOP",
                "AGENT_PAUSE",
            ):
                fails.append((cat, ex, f"MISROUTED:{mname}"))
    assert fails == [], f"Help routing failures: {fails}"

    # 4. Untracked recolour refuses safely without clicking blindly.
    (tmp_path / "Desktop").mkdir()
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "allowed_roots", lambda folders: [tmp_path / "Desktop"])
    monkeypatch.setattr("nikki.core.permissions.is_granted", lambda key: True)
    monkeypatch.setattr(AdaptiveTask, "delay", 0.001)
    screen = _ContinuousPaintDesktop()
    screen.has_window = True
    _fresh_tracker.record_window("Paint", hwnd=42, pid=88, title="Untitled - Paint", process="mspaint.exe")
    monkeypatch.setattr(drivers, "get_driver", lambda: screen)
    store = AgentStore(tmp_path / "rec.db", key=b"x" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    runner = TaskRunner(
        step_model=lambda *_: pytest.fail("unexpected model"),
        adapters={"windows": screen},
        store=store,
        broker=broker,
        policy_loader=AgentPolicy,
    )
    monkeypatch.setattr(runner, "_preflight_sensitive_window", lambda: None)
    try:
        runner.start("Change the roof to red", task_type="nuace")
        assert runner.join(8)
        assert runner.status == TaskStatus.FAILED
        assert screen.calls.count("mouse_click") == 0
    finally:
        store.close()

    # 5. User rejecting approval cancels cleanly with zero mutating calls.
    screen2 = _ContinuousPaintDesktop()
    monkeypatch.setattr(drivers, "get_driver", lambda: screen2)
    store2 = AgentStore(tmp_path / "rej.db", key=b"x" * 32)
    broker2 = ApprovalBroker(store2)
    broker2.add_presenter(lambda req: broker2.decide(req.approval_id, False, "dialog"))
    runner2 = TaskRunner(
        step_model=lambda *_: pytest.fail("unexpected model"),
        adapters={"windows": screen2},
        store=store2,
        broker=broker2,
        policy_loader=lambda: AgentPolicy(desktop_needs_approval=True),
    )
    monkeypatch.setattr(runner2, "_preflight_sensitive_window", lambda: None)
    try:
        runner2.start("Open Paint and draw a house", task_type="nuace")
        assert runner2.join(8)
        assert runner2.status == TaskStatus.CANCELLED
        assert screen2.calls == []
    finally:
        store2.close()


def test_hub_live_bar_reopen_button():
    from nikki.ui.ui_app_window import NikkiAppWindow

    _app()
    bus = EventBus()
    worker = MagicMock()
    worker.bus = bus
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.conversation_mode = True
    ui_task_chip._installer = None
    win = NikkiAppWindow(worker=worker)
    try:
        assert hasattr(win, "_live_bar_btn") and win._live_bar_btn.text() == "Live bar"
        seen = []
        bus.subscribe("hud_show_requested", lambda **kw: seen.append(kw))
        win._live_bar_btn.click()
        _pump()
        assert len(seen) == 1
        assert ui_task_chip.is_live_bar_visible() is True
        first = ui_task_chip._installer.chip
        win._live_bar_btn.click()
        _pump()
        assert ui_task_chip._installer.chip is first
        assert ui_task_chip.hide_live_bar() is True
        assert ui_task_chip.is_live_bar_visible() is False
    finally:
        if ui_task_chip._installer and ui_task_chip._installer.chip:
            ui_task_chip._installer.chip.close()
            ui_task_chip._installer.chip.deleteLater()
        ui_task_chip._installer = None
        win.close()
        win.deleteLater()


def test_browser_and_desktop_adapter_separation(tmp_path):
    browser = SimpleNamespace(name="browser")
    windows = SimpleNamespace(name="windows")
    store = AgentStore(tmp_path / "sep.db", key=b"x" * 32)
    broker = ApprovalBroker(store)
    try:
        runner_web_only = TaskRunner(step_model=lambda *_: None, adapters={"browser": browser}, store=store, broker=broker)
        runner_win_only = TaskRunner(step_model=lambda *_: None, adapters={"windows": windows}, store=store, broker=broker)

        # Never fall back to desktop adapter for a web task, or browser adapter for a desktop/files/dev task.
        assert runner_win_only._active_adapters("web") == []
        assert runner_web_only._active_adapters("apps") == []
        assert runner_web_only._active_adapters("files") == []
        assert runner_web_only._active_adapters("dev") == []
    finally:
        store.close()


def test_all_six_help_categories_expanded_and_routed():
    expected = {
        "Website automation",
        "Desktop applications",
        "Files and folders",
        "Developer assistance",
        "Voice commands",
        "Multi-step automation",
    }
    assert set(TASK_CATEGORIES) == expected
    for cat, (desc, examples) in TASK_CATEGORIES.items():
        assert desc.strip(), cat
        assert len(examples) >= 5, f"{cat} should have expanded practical examples"

    _app()
    submitted = []
    page = AgentTasksPage(
        runner_getter=lambda: None,
        store_getter=lambda: SimpleNamespace(list_tasks=lambda _n: []),
        audit_getter=lambda: SimpleNamespace(recent=lambda _n: [], verify=lambda: (True, None), count=lambda: 0),
        command_submit=submitted.append,
    )
    try:
        idx = page.task_category_combo.findText("Voice commands")
        page.task_category_combo.setCurrentIndex(idx)
        items = [page.task_examples_list.item(i).text() for i in range(page.task_examples_list.count())]
        stop_row = items.index("Stop the current task")
        page.task_examples_list.setCurrentRow(stop_row)
        page._run_selected_example()
        assert submitted == ["Stop the current task"]
    finally:
        page.close()
        page.deleteLater()

    sent = []
    win = SimpleNamespace(
        run_onboarding=lambda: None,
        _talk_hotkey_label=lambda: "Ctrl+Space",
        _execute_guide_prompt=sent.append,
        tabs=SimpleNamespace(setCurrentIndex=lambda _i: None),
        _chat_input=MagicMock(),
    )
    help_page = ui_hub_help.build(win)
    try:
        for row in help_page.findChildren(ExpandRow):
            if row.title.text() == "Desktop applications":
                row.set_open(True)
                break
        btns = {b.accessibleName(): b for b in help_page.findChildren(QPushButton)}
        assert "Try: Open Paint and draw a house" in btns
        btns["Try: Open Paint and draw a house"].click()
        assert sent == ["Open Paint and draw a house"]
    finally:
        help_page.deleteLater()


def test_live_bar_close_reopen_status_app_and_no_duplicates(monkeypatch):
    _app()
    calls = []
    bus = EventBus()
    state = SimpleNamespace(muted=False, bus=bus)
    ctrl = SimpleNamespace(
        pause=lambda: calls.append("pause") or (True, "Paused"),
        resume=lambda: calls.append("resume") or (True, "Resumed"),
        stop=lambda: calls.append("stop") or (True, "Stopped"),
        steer=lambda text: calls.append(("steer", text)) or (True, "Steered"),
        stop_everything=lambda state=None, via="chip": calls.append(("stop_everything", via)) or (True, "Stopped all"),
    )
    view = {"task_id": "t1", "goal": "Draw a house", "status": "running", "step_count": 2, "budget": 6, "steps": []}
    runner = SimpleNamespace(task_id="t1", active=True, view=lambda: dict(view), add_listener=lambda _fn: None)

    dismissed_events = []
    bus.subscribe("hud_dismissed", lambda **kw: dismissed_events.append(kw))

    chip = TaskChip(runner=runner, control=ctrl, bus=bus, state=state)
    try:
        chip.refresh()
        _pump()
        assert chip.isVisible()
        assert chip.status_badge.text() == "Working"

        # Active app badge reacts to session_context_changed.
        bus.publish("session_context_changed", active_app="Paint")
        _pump()
        assert chip.app_badge.isVisible()
        assert chip.app_badge.text() == "Paint"

        # Approval badge shows when waiting_approval.
        view["status"] = "waiting_approval"
        view["reason"] = "Allow Paint click?"
        chip.refresh()
        _pump()
        assert chip.status_badge.text() == "Approval"
        assert chip.approval_badge.isVisible()

        # Close bar does NOT stop the task or exit Nikki!
        chip.close_btn.click()
        _pump()
        assert not chip.isVisible()
        assert calls == []
        assert dismissed_events == [{"task_id": "t1"}]

        # Subsequent refresh / screen events for the SAME task do NOT pop it back up.
        chip.refresh()
        bus.publish("screen_visibility_changed", live=True, source="desktop", detail="Paint")
        _pump()
        assert not chip.isVisible()

        # Reopen brings it right back!
        bus.publish("hud_show_requested")
        _pump()
        assert chip.isVisible()

        # Dismiss again, then a NEW task un-dismisses automatically.
        chip.close_btn.click()
        _pump()
        assert not chip.isVisible()
        view["task_id"] = "t2"
        view["status"] = "running"
        runner.task_id = "t2"
        chip.refresh()
        _pump()
        assert chip.isVisible()

        # Clear completion status.
        view["status"] = "completed"
        chip.refresh()
        _pump()
        assert chip.status_badge.text() == "Done"
        assert not chip.approval_badge.isVisible()
    finally:
        chip.close()
        chip.deleteLater()

    # Singleton check: repeated show_live_bar() never creates duplicates.
    monkeypatch.setattr(ui_task_chip, "_installer", None)
    assert ui_task_chip.show_live_bar(runner) is True
    first = ui_task_chip._installer.chip
    assert ui_task_chip.show_live_bar(runner) is True
    second = ui_task_chip._installer.chip
    assert first is second
    assert ui_task_chip.is_live_bar_visible() is True
    assert ui_task_chip.hide_live_bar() is True
    assert ui_task_chip.is_live_bar_visible() is False
    first.close()
    first.deleteLater()
    ui_task_chip._installer = None


def test_rust_driver_exposes_adaptive_methods_and_live_sidecar():
    from nikki.agent.drivers.rust_ctl import RustControlDriver, default_sidecar_path

    assert callable(getattr(RustControlDriver, "adaptive_scene", None))
    assert callable(getattr(RustControlDriver, "check_target", None))
    exe = default_sidecar_path()
    if not exe.is_file():
        pytest.skip("nikki-ctl.exe not built")
    drv = RustControlDriver(exe_path=exe)
    try:
        assert drv.ping().get("protocol_version") == "1"
        scene = drv.adaptive_scene("")
        assert "windows" in scene
        assert scene.get("captured_at", 0) > 0
        info = drv.screen_info()
        assert info.get("width", 0) >= 0
    finally:
        drv.shutdown()
