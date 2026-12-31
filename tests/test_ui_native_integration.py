import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.agent import approvals, control, drivers, everyday
from nikki.agent.agent_common import AgentError
from nikki.agent.drivers.rust_ctl import RustControlDriver, app_names, match_window
from nikki.agent.store import AgentStore
from nikki.agent.verifier import Verifier
from nikki.automation import app_launcher, commands, native_dispatch, ui_intents, window_controller
from nikki.core import permissions
from nikki.interaction import system_control, tts
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo
from nikki.ui.ui_agent_tasks import TASK_CATEGORIES
from nikki.ui.ui_hub_help import NEW_IN_NIKKI, TRY_SAYING, TRY_SKYDIVE

DIRECT = {
    "open calculator": ("launch", "calculator"),
    "switch to notepad": ("focus", "Untitled - Notepad"),
    "minimize notepad": ("manage", "Untitled - Notepad", "minimize", ""),
    "maximize notepad": ("manage", "Untitled - Notepad", "maximize", ""),
    "restore notepad": ("manage", "Untitled - Notepad", "restore", ""),
    "snap notepad to the left": ("manage", "Untitled - Notepad", "snap", "left"),
}


class FakeRust:
    name = "rust"
    platform = "Windows"
    available = True

    def __init__(self):
        self.calls = []
        self.verified = True
        self.opens = True
        self.client = SimpleNamespace(restart_epoch=0)
        self.windows = [self._win(11, "Untitled - Notepad", "notepad", True)]

    @staticmethod
    def _win(hwnd, title, process, front=False):
        return {"hwnd": hwnd, "pid": hwnd * 10, "title": title, "process": process, "process_name": process,
                "rect": [0, 0, 9, 9], "is_foreground": front}

    def list_windows(self, limit=50):
        return {"windows": [dict(w) for w in self.windows], "count": len(self.windows)}

    def _sent(self, app):
        return {"sent": True, "verified": self.verified, "app": app, "evidence": "Window state verified."}

    def open_app(self, app, **_kw):
        self.calls.append(("launch", app))
        if app.lower() == "nosuchapp":
            raise AgentError("target_not_found", "No exact installed application match.")
        if self.opens:
            self.windows.append(self._win(22, app.title(), app.lower()))
        return {"sent": True, "verified": False, "app": app}

    def focus(self, app, **_kw):
        self.calls.append(("focus", app))
        return self._sent(app)

    def manage_window(self, app, action, side="", **_kw):
        self.calls.append(("manage", app, action, side))
        return self._sent(app)

    def close_app(self, app, **_kw):
        self.calls.append(("close", app))
        return self._sent(app)

    def hotkey(self, window, keys, **_kw):
        self.calls.append(("hotkey", window, keys))
        return {"sent": True, "verified": False, "window": window}


class Env:
    def __init__(self, rust, store, broker, state, spoken):
        self.rust, self.store, self.broker, self.state, self.spoken = rust, store, broker, state, spoken

    def dispatch(self, text, source="voice"):
        return commands.REGISTRY.dispatch(self.state, text, source=source)

    def pending(self):
        for _ in range(100):
            rows = self.store.pending_approvals()
            if rows:
                return rows[0]
            time.sleep(0.02)
        raise AssertionError("no approval was requested")

    def settle(self, task_status):
        for _ in range(200):
            row = self.store.list_tasks()[0]
            if row["status"] == task_status:
                return row
            time.sleep(0.02)
        raise AssertionError(f"task stayed {self.store.list_tasks()[0]['status']}")


@pytest.fixture
def native(monkeypatch, tmp_path):
    from nikki.ai.threads import ThreadStore
    from nikki.core.config import DATA_DIR

    assert "nikki-test-data-" in str(DATA_DIR)
    monkeypatch.setattr(permissions, "is_granted", lambda name: True)
    rust = FakeRust()
    drivers.set_driver(rust)
    monkeypatch.setattr("nikki.agent.adapters.WindowsAdapter._verify_app_launch.__func__.__kwdefaults__",
                        {"timeout_s": 0.2, "poll_s": 0.05})
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    broker = approvals.ApprovalBroker(store)
    runner = SimpleNamespace(store=store, broker=broker, verifier=Verifier(), active=False, task_id=None)
    monkeypatch.setattr(control, "_runner", lambda create=True: runner)
    monkeypatch.setattr(control, "_wire", lambda state, r: None)
    monkeypatch.setattr(control, "start", Mock(side_effect=AssertionError("a direct command must not start an AI task")))

    def infos():
        return [WindowInfo(w["hwnd"], w["title"], w["process"], w["pid"], "Window", False) for w in rust.windows]

    monkeypatch.setattr(win32_windows, "find_windows",
                        lambda name: [w for w in infos() if name.lower() in f"{w.title} {w.process}".lower()])
    monkeypatch.setattr("nikki.agent.window_guard.foreground_window", lambda: infos()[0] if infos() else None)
    legacy = Mock(side_effect=AssertionError("legacy Python automation was called"))
    for module, name in (
        (app_launcher, "open_app"), (win32_windows, "focus_app"), (win32_windows, "minimize_window"),
        (win32_windows, "maximize_window"), (win32_windows, "focus_window"), (win32_windows, "close_window"),
        (system_control, "save_file"), (system_control, "send_hotkey"), (system_control, "send_keys_to_target"),
    ):
        monkeypatch.setattr(module, name, legacy)
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, **_kw: spoken.append(text))
    state = SimpleNamespace(bus=None, threads=ThreadStore(), mood=None, orchestrator=None)
    yield Env(rust, store, broker, state, spoken)
    drivers.set_driver(None)
    store.close()


@pytest.mark.parametrize("text", DIRECT)
def test_direct_commands_run_once_on_the_rust_engine_and_report_verified(native, text):
    result = native.dispatch(text)
    raised = [("focus", "Calculator")] if text.startswith("open") else []
    assert native.rust.calls == [DIRECT[text], *raised]
    assert result.ok and result.data["backend"] == "native"
    assert result.data["status"] == "verified" and result.data["verified"] is True
    task = native.store.list_tasks()[0]
    assert (task["status"], task["verdict"]) == ("completed", "verified")
    assert [e["tool_name"] for e in native.store.events(task["id"])]


@pytest.mark.parametrize("text", [t for t in DIRECT if not t.startswith("open")])
def test_voice_and_typed_window_commands_take_the_same_path(native, text):
    voice = native.dispatch(text, source="voice")
    typed = native.dispatch(text, source="typed")
    assert native.rust.calls == [DIRECT[text]] * 2
    assert (voice.speech, voice.data) == (typed.speech, typed.data)


def test_typed_open_app_still_asks_before_anything_is_sent(native):
    asked = native.dispatch("open calculator", source="typed")
    assert asked.intent == "CONFIRM_REQUIRED" and native.rust.calls == []
    thread = native.state.threads.active()
    assert commands._answer_confirm("yes", "yes", thread, native.state) == "yes"
    assert native.rust.calls == [("launch", "calculator"), ("focus", "Calculator")]


@pytest.mark.parametrize("source", ["voice", "typed"])
def test_closing_an_app_waits_for_a_gateway_approval(native, source):
    result = native.dispatch("close notepad", source=source)
    assert result.intent == "CONFIRM_REQUIRED" and result.data["status"] == "asked"
    assert native.rust.calls == []
    native.broker.decide(native.pending()["id"], True, "dialog")
    native.settle("completed")
    assert native.rust.calls == [("close", "Untitled - Notepad")]


def test_declined_close_never_reaches_the_engine(native):
    native.dispatch("close notepad")
    native.broker.decide(native.pending()["id"], False, "dialog")
    native.settle("cancelled")
    assert native.rust.calls == []


def test_save_asks_and_never_claims_the_file_was_saved(native):
    native.dispatch("save the file in notepad")
    assert native.rust.calls == []
    native.broker.decide(native.pending()["id"], True, "dialog")
    task = native.settle("failed")
    assert native.rust.calls == [("hotkey", "Untitled - Notepad", "ctrl+s")]
    assert task["verdict"] == "uncertain"
    for _ in range(100):
        if native.spoken:
            break
        time.sleep(0.02)
    assert "can't confirm the file was saved" in native.spoken[-1]


def test_an_ai_chosen_window_command_needs_approval(native, monkeypatch):
    from nikki.agent import policy_file

    monkeypatch.setattr(policy_file, "load", lambda *_a, **_kw: policy_file.AgentPolicy(desktop_needs_approval=True))
    result = native.dispatch("minimize notepad", source="ai_planner")
    assert result.data["status"] == "asked" and native.rust.calls == []
    native.broker.decide(native.pending()["id"], False, "dialog")
    native.settle("cancelled")


def test_unseen_launch_is_reported_as_unconfirmed(native):
    native.rust.opens = False
    result = native.dispatch("open calculator")
    assert result.data["status"] == "unverified" and result.is_action is False
    assert "haven't seen its window" in result.speech


def test_unverified_window_change_is_not_claimed(native):
    native.rust.verified = False
    result = native.dispatch("minimize notepad")
    assert result.data["status"] == "unverified" and "couldn't confirm" in result.speech


@pytest.mark.parametrize("text,words", [
    ("open regedit", "protected"),
    ("open powershell", "protected"),
    ("snap paint to the left", "couldn't find an open window for paint"),
])
def test_refused_and_missing_targets_say_why(native, text, words):
    result = native.dispatch(text)
    assert result.ok is False and words in result.speech
    assert native.rust.calls == []


def test_uninstalled_app_says_so(native, monkeypatch):
    from nikki.agent import policy_file

    monkeypatch.setattr(policy_file, "load", lambda *a: policy_file.AgentPolicy(launch_apps=("nosuchapp",)))
    result = native.dispatch("open nosuchapp")
    assert result.ok is False and "couldn't find an installed app called nosuchapp" in result.speech


def test_password_manager_windows_stay_blocked(native):
    native.rust.windows = [native.rust._win(9, "Bitwarden", "bitwarden")]
    result = native.dispatch("maximize bitwarden")
    assert result.ok is False and native.rust.calls == []


def test_missing_engine_is_reported_without_a_python_fallback(native):
    native.rust.available = False
    result = native.dispatch("open calculator")
    assert result.ok is False and result.speech == native_dispatch.ENGINE_MISSING
    assert native.rust.calls == []


def test_missing_permission_stops_before_the_engine(native, monkeypatch):
    monkeypatch.setattr(permissions, "is_granted", lambda name: False)
    result = native.dispatch("minimize notepad")
    assert result.ok is False and native.rust.calls == []


def test_open_then_snap_runs_both_steps(native):
    results = everyday.run_steps(native.state, [("OPEN_APP", "open calculator"),
                                                ("WINDOW_SNAP", "snap calculator to the right")])
    assert [r.status for r in results] == ["ok", "ok"]
    assert native.rust.calls == [("launch", "calculator"), ("focus", "Calculator"),
                                 ("manage", "Calculator", "snap", "right")]


def test_a_failed_step_stops_the_later_ones(native, monkeypatch):
    monkeypatch.setattr(everyday, "_escalate_workflow", lambda *a: False)
    results = everyday.run_steps(native.state, [("OPEN_APP", "open regedit"),
                                                ("WINDOW_SNAP", "snap notepad to the right")])
    assert [r.status for r in results] == ["failed"] and native.rust.calls == []


def test_steps_waiting_on_an_approval_are_not_silently_dropped(native):
    native.state.threads.open("confirm", "Close Notepad?", context={"approval_id": "a1"})
    results = everyday.run_steps(native.state, [("WINDOW_CLOSE", "close notepad"),
                                                ("WINDOW_SNAP", "snap notepad to the right")])
    assert [r.status for r in results] == ["asked"]
    assert any("ask me again for: snap notepad to the right" in line for line in native.spoken)
    native.broker.decide(native.pending()["id"], False, "dialog")
    native.settle("cancelled")


def test_common_folders_stay_on_the_folder_opener(native, monkeypatch):
    opened = []
    monkeypatch.setattr(app_launcher, "open_common_folder", lambda name: opened.append(name) or True)
    assert native.dispatch("open downloads").ok
    assert opened == ["downloads"] and native.rust.calls == []


def test_email_falls_back_to_the_web_only_when_outlook_is_missing(native, monkeypatch):
    monkeypatch.setattr(app_launcher, "resolve", lambda name: "outlook.lnk")
    native.dispatch("open my email")
    assert native.rust.calls == [("launch", "Outlook"), ("focus", "Outlook")]


@pytest.mark.parametrize("module", [ui_intents, window_controller])
def test_driver_initialization_error_cannot_select_python(monkeypatch, module):
    monkeypatch.setattr(drivers, "get_driver", Mock(side_effect=RuntimeError("native unavailable")))
    with pytest.raises(RuntimeError, match="native unavailable"):
        module._rust_driver()


def test_exact_window_beats_an_earlier_partial_match():
    windows = [FakeRust._win(1, "Calculator tricks - Google Chrome", "chrome", True),
               FakeRust._win(2, "Calculator", "applicationframehost")]
    assert match_window(windows, "Calculator")["hwnd"] == 2
    assert match_window(windows, "chrome")["hwnd"] == 1
    assert match_window(windows, "tricks")["hwnd"] == 1
    assert match_window(windows, "2")["hwnd"] == 2
    assert match_window(windows, "paint") is None


def test_spoken_app_names_reach_the_installed_display_name():
    assert app_names("Notepad") == ("Notepad",)
    assert app_names("vs code") == ("vs code", "Visual Studio Code")
    driver = RustControlDriver(client=Mock())
    tried = []

    def native_call(window, kind, **fields):
        tried.append(fields["app"])
        if fields["app"] != "Google Chrome":
            raise AgentError("target_not_found", "none")
        return {"sent": True, "app": fields["app"]}

    driver._native = native_call
    assert driver.open_app("chrome")["app"] == "Google Chrome"
    assert tried == ["chrome", "Google Chrome"]


def test_a_blocked_app_is_not_retried_under_another_name():
    driver = RustControlDriver(client=Mock())
    driver._native = Mock(side_effect=AgentError("blocked_window", "no"))
    with pytest.raises(AgentError):
        driver.open_app("chrome")
    assert driver._native.call_count == 1


def test_uncertain_results_do_not_claim_completion():
    assert "done" not in everyday.summary([everyday.StepResult("x", "test", "unknown")])
    assert "done" not in everyday.summary([everyday.StepResult("x", "test", "unchecked")])


def test_save_does_not_press_keys_in_the_wrong_window(monkeypatch):
    keys = Mock()
    monkeypatch.setattr(system_control, "pyautogui", keys)
    monkeypatch.setattr(win32_windows, "focus_app", lambda name: False)
    assert system_control.save_file("notepad") is False
    keys.hotkey.assert_not_called()


def test_failed_screenshot_is_reported_as_failed(monkeypatch):
    monkeypatch.setattr(system_control, "take_screenshot", lambda: False)
    assert commands.REGISTRY.get("SYSTEM_SCREENSHOT").handler(None, "take a screenshot").ok is False


MUST_REACH = {
    "Website automation": {"AGENT_TASK"},
    "Desktop applications": {"OPEN_APP", "WINDOW_SNAP", "WINDOW_CLOSE", "AGENT_TASK"},
    "Files and folders": {"AGENT_TASK"},
    "Developer assistance": {"MCP_GIT_STATUS", "MCP_RUN_TESTS", "AGENT_TASK"},
    "Voice commands": {"OPEN_APP", "STOP_EVERYTHING"},
    "Multi-step automation": {"AGENT_TASK"},
}


NEEDS_CONTEXT = {
    "Add a tree beside it", "Change the roof to red", "Add text Home to the drawing", "Undo the last change",
    "Save the drawing as house.png", "Stop the current task",
}


def test_every_category_example_reaches_a_handler():
    assert set(MUST_REACH) == set(TASK_CATEGORIES)
    for category, (_, examples) in TASK_CATEGORIES.items():
        matched = {prompt: commands.REGISTRY.match(prompt) for prompt in examples if prompt not in NEEDS_CONTEXT}
        assert not [prompt for prompt, match in matched.items() if match is None]
        found = {prompt: match[0] for prompt, match in matched.items()}
        assert MUST_REACH[category] <= {handler.name for handler in found.values()}, category


@pytest.mark.parametrize("prompt,domain", [
    ("Open https://example.com and read the page title", "web"),
    ("List open windows", "apps"),
    ("Find PDF files in my Downloads folder", "files"),
    ("Find PNG files in my Pictures folder", "files"),
    ("Run git diff in my configured project root", "dev"),
    ("Open Notepad, then snap Notepad to the right", "apps"),
])
def test_task_examples_are_offered_the_right_tools(prompt, domain):
    from nikki.agent import goals
    from nikki.agent.task_runner import _classify_plan_domain

    assert _classify_plan_domain(prompt, goals.parse(prompt).domain, "interactive", True) == domain


def test_help_desktop_examples_reach_native_handlers():
    prompts = [p for *_, p, _n in (*TRY_SKYDIVE, *TRY_SAYING, *NEW_IN_NIKKI)]
    routes = {p: commands.REGISTRY.match(p) for p in prompts}
    for prompt in ("Open Calculator", "Snap Calculator to the left", "Close Calculator"):
        intent = routes[prompt][0]
        assert intent.name in native_dispatch.DESKTOP_INTENTS and intent.handler._native_dispatch


def _page(tmp_path, sent):
    from test_agent_tasks_page import FakeControl, _app
    from nikki.ui.ui_agent_tasks import AgentTasksPage

    _app()
    fake = FakeControl()
    return fake, AgentTasksPage(control=fake, command_submit=sent.append,
                                policy_path=tmp_path / "policy.json", runner_getter=lambda: None)


def test_running_an_example_uses_the_command_dispatcher(tmp_path):
    sent = []
    fake, page = _page(tmp_path, sent)
    try:
        for category, (_, examples) in TASK_CATEGORIES.items():
            page.task_category_combo.setCurrentText(category)
            for index, prompt in enumerate(examples):
                page.task_examples_list.setCurrentRow(index)
                page.run_example_btn.click()
                assert sent[-1] == prompt
        assert not fake.calls and "Request sent" in page.action_label.text()
    finally:
        page.close()


def test_a_typed_goal_still_starts_a_task_but_stop_stops(tmp_path):
    sent = []
    fake, page = _page(tmp_path, sent)
    try:
        page.task_edit.setText("Search for AI tools and compare their features")
        page.start_typed_task()
        assert sent == [] and fake.calls
        page.task_edit.setText("Stop everything")
        page.start_typed_task()
        assert sent == ["Stop everything"]
    finally:
        page.close()


def test_desktop_category_names_the_engine_in_use(tmp_path, monkeypatch):
    _fake, page = _page(tmp_path, [])
    try:
        page._show_task_category("Desktop applications")
        assert "nikki-ctl" in page.task_category_description.text()
    finally:
        page.close()


def test_missing_desktop_adapter_does_not_offer_browser():
    from nikki.agent.task_runner import TaskRunner

    runner = object.__new__(TaskRunner)
    runner.adapters = {"browser": SimpleNamespace(name="browser")}
    runner.goal = "Open Calculator"
    for domain in ("apps", "files", "dev"):
        assert runner._active_adapters(domain) == []


def test_developer_work_in_terminal_remains_developer_work():
    from nikki.agent.task_runner import _classify_plan_domain

    assert _classify_plan_domain("Run git status in terminal", "apps", "interactive", True) == "dev"
    assert _classify_plan_domain("Open Calculator", "apps", "interactive", True) == "apps"


def test_find_and_gaze_focus_use_the_rust_engine(native, monkeypatch):
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: WindowInfo(11, "Untitled - Notepad", "notepad", 110, "", False))
    native.rust.find_text = lambda window, text: native.rust.calls.append(("find", window, text))
    from nikki.automation import active_context

    ok, _msg = active_context.find_in_active_window("hello", focus_hwnd=11)
    assert ok and native.rust.calls == [("find", "11", "hello")]
    assert window_controller.focus_handle(11) is True


def test_worker_threads_do_not_outlive_their_command(native):
    native.dispatch("minimize notepad")
    time.sleep(0.05)
    assert not [t for t in threading.enumerate() if t.name == "nikki-native-command"]


def test_the_approval_question_reaches_an_api_caller(native, monkeypatch):
    def speak(text, **_kw):
        tts._capture_line(text, None)

    monkeypatch.setattr(tts, "say", speak)
    native.broker.add_presenter(approvals.voice_presenter(native.state))
    with tts.capture_lines([]) as lines:
        native.dispatch("close notepad")
    assert lines and "Should I go ahead?" in lines[-1]
    native.broker.decide(native.pending()["id"], False, "dialog")
    native.settle("cancelled")


class _Client:
    def __init__(self, result=None):
        self.calls = []
        self.result = result or {"sent": True, "verified": True, "x": 3, "y": 4}

    def call(self, op, args=None, **options):
        from nikki.agent.drivers.rust_ctl import _validate_args

        clean = _validate_args(op, args or {})
        if op == "find_browser":
            return {"window": {"hwnd": 11, "pid": 110, "title": "Example - Google Chrome", "process_name": "chrome.exe",
                               "is_minimized": False}}
        self.calls.append((op, clean, options))
        return dict(self.result)


@pytest.fixture
def engine(monkeypatch):
    client = _Client()
    drivers.set_driver(RustControlDriver(client=client))
    window = WindowInfo(11, "Example - Google Chrome", "chrome.exe", 110, "Chrome_WidgetWin_1", False)
    monkeypatch.setattr(RustControlDriver, "available", True, raising=False)
    monkeypatch.setattr(window_controller, "_check_window_allowed", lambda win: None)
    monkeypatch.setattr(RustControlDriver, "_native", _pinned_native)
    monkeypatch.setattr(win32_windows, "find_windows", lambda name: [window])
    monkeypatch.setattr(tts, "say", lambda *a, **k: None)
    python_input = Mock(side_effect=AssertionError("Python sent the input"))
    monkeypatch.setattr(system_control, "pyautogui", python_input)
    for name in ("hotkey", "press", "write", "moveTo", "mouseDown", "mouseUp", "click", "scroll", "keyDown", "keyUp"):
        setattr(python_input, name, Mock(side_effect=AssertionError(f"Python sent {name}")))
    yield client
    drivers.set_driver(None)


_original_native = RustControlDriver._native


def _pinned_native(self, window, kind, **fields):
    fields.update(expected_hwnd=fields.get("expected_hwnd") or 11, expected_pid=fields.get("expected_pid") or 110)
    return _original_native(self, window, kind, **fields)


@pytest.mark.parametrize("run,command,text", [
    (lambda: window_controller.new_browser_tab("example.com"), "new_tab", "https://example.com"),
    (lambda: window_controller.new_browser_tab(), "new_tab", ""),
    (lambda: window_controller.close_browser_tab(), "close_tab", ""),
    (lambda: window_controller.reopen_browser_tab(), "reopen_tab", ""),
    (lambda: window_controller.next_browser_tab(), "next_tab", ""),
    (lambda: window_controller.previous_browser_tab(), "previous_tab", ""),
    (lambda: window_controller.refresh_browser(), "reload", ""),
    (lambda: window_controller.navigate_browser("example.com"), "navigate", "https://example.com"),
    (lambda: window_controller.zoom_browser("out"), "zoom_out", ""),
    (lambda: window_controller.browser_go_back(), "back", ""),
    (lambda: window_controller.browser_go_forward(), "forward", ""),
])
def test_each_browser_command_is_one_rust_action(engine, run, command, text):
    ok, _message = run()
    assert ok and len(engine.calls) == 1
    op, args, _options = engine.calls[0]
    assert (op, args["hwnd"], args["pid"]) == ("native_action", 11, 110)
    assert args["action"] == {"kind": "browser", "command": command, "text": text}


def test_an_unconfirmed_tab_change_is_not_claimed(engine):
    engine.result["verified"] = False
    ok, message = window_controller.close_browser_tab()
    assert ok and "can't confirm" in message


def test_keys_and_media_go_through_rust(engine):
    system_control.volume_up()
    system_control.media_next()
    system_control.send_hotkey("chrome", ["ctrl", "c"])
    system_control.send_keys_to_target("chrome", "hello", press_enter=False)
    assert [args["action"] for _op, args, _o in engine.calls] == [
        {"kind": "system_key", "key": "volume_up", "presses": 5},
        {"kind": "system_key", "key": "media_next", "presses": 1},
        {"kind": "hotkey", "keys": "ctrl+c"},
        {"kind": "type", "text": "hello", "press_enter": False},
    ]


def test_input_that_needs_the_front_window_asks_rust_to_bring_it_forward():
    client = _Client()
    driver = RustControlDriver(client=client)
    pin = {"expected_hwnd": 11, "expected_pid": 110}
    driver.close_app("Notepad", **pin)
    driver.hotkey("Notepad", "ctrl+s", **pin)
    driver.send_keys("Notepad", "hi", **pin)
    driver.click_point(1, 2, window="Notepad", **pin)
    driver.manage_window("Notepad", "minimize", **pin)
    assert [args.get("activate", False) for _op, args, _o in client.calls] == [True, True, True, True, False]


def test_gesture_mouse_uses_rust_and_keeps_the_stop_corner(engine, monkeypatch):
    from nikki.perception import os_pointer

    class FailSafe(Exception):
        pass

    monkeypatch.setattr(os_pointer, "pyautogui", SimpleNamespace(FailSafeException=FailSafe))
    os_pointer.move_to(5, 6)
    os_pointer.press()
    os_pointer.release()
    os_pointer.scroll(-120)
    os_pointer.hold_ctrl(True)
    os_pointer.hold_ctrl(False)
    assert [(a["event"], a["x"], a["y"]) for _op, a, _o in engine.calls] == [
        ("move", 5, 6), ("down", 0, 0), ("up", 0, 0), ("scroll", 0, -120), ("ctrl_down", 0, 0), ("ctrl_up", 0, 0),
    ]
    engine.call = Mock(side_effect=AgentError("failsafe", "stop corner"))
    with pytest.raises(FailSafe):
        os_pointer.move_to(1, 1)


def test_tasks_are_never_offered_the_raw_pointer():
    from nikki.agent.adapters import WindowsAdapter

    names = {s["function"]["name"] for s in WindowsAdapter().tool_schemas()}
    assert not names & {"pointer", "system_key", "browser_command"}


PAGE = "https://docs.example.com/start"


class _Browser:
    name = "rust"
    available = True

    def __init__(self):
        self.calls = []
        self.url, self.title = "https://mail.example.org/inbox", "Inbox"
        self.nodes = {
            "https://mail.example.org/inbox": [{"id": "e1", "role": "link", "name": "Private mail", "rect": [0, 0, 9, 9]}],
            PAGE: [
                {"id": "e1", "role": "link", "name": "Downloads", "rect": [10, 10, 90, 30], "href": "https://docs.example.com/dl"},
                {"id": "e2", "role": "edit", "name": "Search", "rect": [10, 40, 90, 60]},
                {"id": "e3", "role": "edit", "name": "[protected]", "is_protected": True, "rect": [10, 70, 90, 90]},
            ],
            "https://docs.example.com/dl": [{"id": "e1", "role": "text", "name": "Latest release", "rect": [0, 0, 9, 9]}],
        }

    def find_browser(self, browser=""):
        return {"hwnd": 11, "pid": 110, "title": f"{self.title} - Google Chrome", "process_name": "chrome.exe", "is_minimized": False}

    def list_windows(self, limit=50):
        return {"windows": [self.find_browser()]}

    def browser_command(self, window, command, text="", *, expected_hwnd, expected_pid):
        assert (window, expected_hwnd, expected_pid) == ("11", 11, 110)
        self.calls.append((command, text))
        if text:
            self.url, self.title = text, "Docs"
        elif command == "back":
            self.url = PAGE
        return {"sent": True, "verified": True}

    def read_page(self, hwnd, max_nodes=120):
        return {"url": self.url, "title": self.title, "rect": [0, 0, 100, 100], "nodes": self.nodes[self.url], "truncated": False}

    def page_input(self, node, event, text="", *, submit=False):
        self.calls.append((event, node["name"], text))
        if node.get("href"):
            self.url = node["href"]
        return {"sent": True, "verified": True if event == "type" else None}

    def activate_browser_tab(self, window, query):
        self.calls.append(("switch", query))


@pytest.fixture
def web(monkeypatch):
    from nikki.agent import open_browser

    fake = _Browser()
    drivers.set_driver(fake)
    now = [0.0]
    session = open_browser.OpenBrowser(fake, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(open_browser, "_shared", session)
    monkeypatch.setattr(tts, "say", Mock())
    yield SimpleNamespace(fake=fake, session=session)
    drivers.set_driver(None)


class _NoBrowser:
    def __getattr__(self, name):
        raise AssertionError(f"a separate browser was started ({name})")


def test_direct_web_commands_use_the_open_browser(web, monkeypatch):
    from nikki.automation import web_actions

    monkeypatch.setattr(web_actions, "search_allowed", lambda: True)
    assert web_actions.browse_open(PAGE) == "Docs"
    assert web_actions.browse_links() == ["Downloads"]
    assert web_actions.browse_click("downloads") == "Downloads"
    assert web.session.url == "https://docs.example.com/dl"
    assert web_actions.browse_back() is True
    assert "Docs" in web_actions.browse_read()
    assert web.fake.calls == [("new_tab", PAGE), ("click", "Downloads", ""), ("back", "")]


def test_the_first_page_opens_in_a_new_tab_and_the_next_reuses_it(web):
    web.session.open(PAGE)
    web.session.open("https://docs.example.com/dl")
    assert [c[0] for c in web.fake.calls] == ["new_tab", "navigate"]


def test_a_tab_the_user_moved_away_from_is_never_touched(web):
    web.session.open(PAGE)
    web.fake.url, web.fake.title = "https://mail.example.org/inbox", "Inbox"
    with pytest.raises(AgentError) as lost:
        web.session.read()
    assert lost.value.code == "tab_lost"
    with pytest.raises(AgentError):
        web.session.close_tab()
    assert ("close_tab", "") not in web.fake.calls


def test_an_unseen_page_is_not_claimed_as_open(web):
    web.fake.browser_command = lambda *a, **k: {"sent": True}
    with pytest.raises(AgentError) as unseen:
        web.session.open(PAGE)
    assert unseen.value.code == "not_confirmed" and web.session.owns_tab is False


def test_web_tasks_get_the_open_browser(web, monkeypatch):
    from nikki.agent import task_runner, user_browser

    mine = user_browser.UserBrowserAdapter(driver=web.fake)
    runner = SimpleNamespace(adapters={"browser": _NoBrowser(), "user_browser": mine, "windows": SimpleNamespace(name="windows")},
                             goal="", _should_offer_overlay=lambda domain: False)
    for domain, goal, current in (("web", f"open {PAGE}", False), ("general", "find the docs", False),
                                  ("web", "scroll down on this page", True)):
        runner.goal = goal
        chosen = task_runner.TaskRunner._active_adapters(runner, domain)
        assert mine in chosen and runner.adapters["browser"] not in chosen
        assert mine.use_current_tab is current


def test_a_task_reads_the_users_tab_only_when_asked(web):
    from nikki.agent import user_browser
    from nikki.agent.schemas import AgentAction

    mine = user_browser.UserBrowserAdapter(driver=web.fake)
    mine.browser = web.session
    hidden = mine.snapshot()
    assert (hidden.ok, hidden.error) == (False, "no_page") and "Private" not in hidden.for_model
    mine.use_current_tab = True
    assert "Private mail" in mine.snapshot().for_model
    mine.use_current_tab = False
    opened = mine.call(AgentAction("user_browser", "mybrowser_navigate", {"url": PAGE}))
    assert opened.ok and opened.data["url"] == PAGE and '- link "Downloads" [ref=e1]' in opened.for_model
    typed = mine.call(AgentAction("user_browser", "mybrowser_type", {"ref": "e2", "text": "asyncio"}))
    assert typed.ok and typed.data["verified"] is True


def test_page_actions_still_ask_and_secret_fields_are_refused(web):
    from nikki.agent import policy, user_browser
    from nikki.agent.schemas import AgentAction

    mine = user_browser.UserBrowserAdapter(driver=web.fake)
    mine.browser = web.session
    web.session.open(PAGE)
    ctx = policy.PolicyContext(PAGE, frozenset())
    rules = policy.AgentPolicy(desktop_needs_approval=True)

    def decide(tool, **args):
        element = mine.inspect(args["ref"])[0] if "ref" in args else None
        return policy.classify(AgentAction("user_browser", tool, args), element, ctx, rules)

    assert decide("mybrowser_type", ref="e2", text="x").needs_approval
    assert decide("mybrowser_navigate", url="https://example.com").needs_approval
    assert decide("mybrowser_tabs", action="new", url="https://example.com").needs_approval
    assert decide("mybrowser_tabs", action="close").needs_approval
    assert not decide("mybrowser_type", ref="e3", text="x").allowed


@pytest.mark.parametrize("text,handler", [
    ("go back", "BROWSE_BACK"),
    ("go back to the previous page", "BROWSE_BACK"),
    ("go back to Paint", "WINDOW_FOCUS"),
    ("return to the previous application", "WINDOW_FOCUS"),
])
def test_going_back_to_an_app_is_not_browser_back(text, handler):
    assert commands.REGISTRY.match(text)[0].name == handler


def test_the_users_own_page_is_never_taken_for_the_opened_one(web):
    from nikki.agent import user_browser
    from nikki.agent.schemas import AgentAction

    web.fake.browser_command = lambda *a, **k: {"sent": True, "verified": True}
    mine = user_browser.UserBrowserAdapter(driver=web.fake)
    mine.browser = web.session
    out = mine.call(AgentAction("user_browser", "mybrowser_navigate", {"url": PAGE}))
    assert (out.ok, out.error) == (False, "not_confirmed")
    assert "Private" not in out.for_model and "mail.example.org" not in str(out.data)
    assert web.session.page == {} and web.session.owns_tab is False


def test_redirects_within_one_site_are_accepted():
    from nikki.agent.open_browser import same_site

    assert same_site("https://accounts.google.com/x", "https://mail.google.com")
    assert same_site("https://www.example.co.uk/", "http://example.co.uk")
    assert not same_site("https://chatgpt.com/", "https://example.com")
    assert not same_site("", "https://example.com")


@pytest.mark.parametrize("shown", ["", "chrome-error://chromewebdata/"])
def test_a_page_that_does_not_load_is_reported_as_not_loaded(web, shown):
    web.fake.nodes[shown] = []

    def failed_load(*args, **kwargs):
        web.fake.url, web.fake.title = shown, "docs.example.com"
        return {"sent": True, "verified": True}

    web.fake.browser_command = failed_load
    with pytest.raises(AgentError) as failed:
        web.session.open(PAGE)
    assert failed.value.code == "load_failed" and web.session.owns_tab is False


def test_research_searches_and_reads_in_the_open_browser(web, monkeypatch):
    from nikki.agent import adapters, search
    from nikki.agent.schemas import AgentAction
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "lookup_allowed", lambda: True)
    monkeypatch.delenv("NIKKI_AGENT_SEARCH_URL", raising=False)
    monkeypatch.setattr(search, "load_config", lambda: SimpleNamespace(uses_api=lambda: False))
    results = "https://html.duckduckgo.com/html/?q=nikki+docs"
    web.fake.nodes[results] = [{"id": "e1", "role": "link", "name": "Nikki documentation", "rect": [0, 0, 9, 9], "href": PAGE}]
    monkeypatch.setattr(web.session, "scroll", lambda *a: {"changed": False})
    adapter = adapters.BrowserAdapter()

    found = adapter.call(AgentAction("browser", "browser_search", {"query": "nikki docs"}))
    assert found.ok and [r["url"] for r in found.data["results"]] == [PAGE]
    assert adapter.call(AgentAction("browser", "browser_open", {"url": PAGE})).data["url"] == PAGE
    read = adapter.call(AgentAction("browser", "browser_read", {"max_chars": 500}))
    assert read.ok and "Downloads" in read.data["text"] and "protected" not in read.data["text"]
    assert [c[0] for c in web.fake.calls] == ["new_tab", "navigate"]
    assert adapter.context() == {"alive": True, "url": PAGE, "title": web.session.title}


def test_research_never_reads_a_tab_nikki_did_not_open(web):
    from nikki.agent import adapters
    from nikki.agent.schemas import AgentAction

    out = adapters.BrowserAdapter().call(AgentAction("browser", "browser_read", {}))
    assert (out.ok, out.error) == (False, "not_supported") and "Private" not in out.for_model


@pytest.mark.parametrize("key,result,said,ok", [
    ("volume_up", {"verified": True, "volume": 40}, "Volume up, now 40 percent.", True),
    ("volume_up", {"verified": False, "volume": 40}, "I pressed the key, but I couldn't confirm it worked.", False),
    ("volume_mute_toggle", {"verified": True, "muted": True}, "Muted.", True),
    ("media_next", {"verified": True, "playing": True}, "Next track.", True),
    ("media_next", {"verified": False, "playing": True}, "I pressed the key, but I couldn't confirm it worked.", False),
    ("media_next", {"verified": False, "playing": None}, "I don't see anything playing that I can control.", False),
])
def test_system_keys_say_only_what_windows_confirms(monkeypatch, key, result, said, ok):
    from nikki.interaction import system_control

    drivers.set_driver(SimpleNamespace(name="rust", system_key=lambda *a: dict(result)))
    say = Mock()
    monkeypatch.setattr(system_control.tts, "say", say)
    try:
        assert getattr(system_control, key)() is ok
    finally:
        drivers.set_driver(None)
    say.assert_called_once_with(said)


@pytest.mark.parametrize("text,key", [
    ("pause the music", "media_pause"), ("stop the music", "media_pause"), ("play", "media_play"),
    ("resume the music", "media_play"), ("unpause", "media_play"), ("resume playback", "media_play"),
])
def test_pause_and_play_ask_for_the_state_they_name(web, monkeypatch, text, key):
    from nikki.interaction import system_control

    pressed = []
    monkeypatch.setattr(web.fake, "system_key", lambda k, n=1: pressed.append(k) or {"verified": True, "playing": k == "media_play"},
                        raising=False)
    monkeypatch.setattr(system_control.tts, "say", Mock())
    handler, _ = commands.REGISTRY.match(text)[:2]
    assert handler.name == "STOP_MUSIC"
    assert handler.handler(SimpleNamespace(), text, browser=None).ok is True
    assert pressed == [key]


def test_a_search_is_opened_and_checked_in_the_open_browser(web, monkeypatch):
    import webbrowser

    from nikki.core import permissions

    monkeypatch.setattr(webbrowser, "open", Mock(side_effect=AssertionError("unchecked browser open")))
    handler = commands.REGISTRY.match("search the web for ada lovelace")[0].handler
    monkeypatch.setattr(permissions, "lookup_allowed", lambda: False)
    refused = handler(SimpleNamespace(accessibility=None), "search the web for ada lovelace", browser=None)
    assert refused.ok is False and web.fake.calls == []
    monkeypatch.setattr(permissions, "lookup_allowed", lambda: True)
    web.fake.browser_command = lambda *a, **k: {"sent": True}
    unseen = handler(SimpleNamespace(accessibility=None), "search the web for ada lovelace", browser=None)
    assert unseen.ok is False


def test_a_failed_search_is_not_repeated_by_the_agent_in_the_same_browser(web, monkeypatch):
    from nikki.agent import control, everyday

    start = Mock(return_value=(True, "On it."))
    monkeypatch.setattr(control, "start", start)
    monkeypatch.setattr(control, "enabled", lambda: True)
    monkeypatch.setattr(control, "active_runner", lambda: None)
    assert everyday._rescue(SimpleNamespace(), "WEB_SEARCH", "search the web for cats") is False
    start.assert_not_called()


def test_nikkis_tab_is_still_hers_after_the_site_rewrites_its_query(web):
    web.session.open(PAGE)
    web.fake.url = PAGE + "?view=2"
    web.fake.nodes[web.fake.url] = web.fake.nodes[PAGE]
    web.session.close_tab()
    assert web.fake.calls[-1] == ("close_tab", "")
    web.fake.url, web.fake.title = "https://docs.example.com/start?mine=1", "My own notes"
    web.session.owns_tab, web.session.page = True, {"url": PAGE, "title": "Docs"}
    web.fake.nodes[web.fake.url] = []
    with pytest.raises(AgentError):
        web.session.close_tab()


def test_job_search_keeps_the_place_in_a_lowercased_request():
    from nikki.agent.skills import job_search

    assert job_search.parse_request("find python developer jobs in chennai").query == "python developer jobs Chennai"
    assert job_search.parse_request("find python jobs in navi mumbai for freshers").place == "Navi Mumbai"
    assert job_search.parse_request("find jobs in python").place == ""
    req = job_search.parse_request("find python developer jobs in bangalore")
    here = job_search.score(job_search.Job("Python Developer", location="Bengaluru, Karnataka"), req, None)
    away = job_search.score(job_search.Job("Python Developer", location="Hyderabad"), req, None)
    assert here.warning == "" and "not Bangalore" in away.warning and here.score > away.score


@pytest.mark.parametrize("text,mode", [
    ("Undo the last change", "undo"), ("undo that", "undo"), ("redo", "redo"), ("save it", "save"),
    ("save it as house.png", "save"), ("add the text Happy Birthday", "text"), ("draw a circle", "add"),
    ("Add a tree beside it", "add"), ("Change the roof to red", "recolour"), ("Save the drawing as house.png", "save"),
])
def test_paint_follow_ups_reach_the_open_drawing(monkeypatch, text, mode):
    from nikki.agent import control
    from nikki.agent.skills import paint

    monkeypatch.setattr(control, "_paint_session_active", lambda: True)
    assert commands.REGISTRY.match(text)[0].name == "AGENT_TASK"
    assert paint.understand(text, session=True).mode == mode


@pytest.mark.parametrize("text", ["undo", "redo", "save it", "draw a circle", "add the text Happy Birthday"])
def test_paint_follow_ups_do_nothing_without_a_drawing(monkeypatch, text):
    from nikki.agent import control

    monkeypatch.setattr(control, "_paint_session_active", lambda: False)
    assert control.paint_request(text) is False


class _LaunchedDriver:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def focus(self, window, *, expected_hwnd=None, expected_pid=None):
        self.calls.append((expected_hwnd, expected_pid))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return {"verified": result}


@pytest.mark.parametrize("results,in_front,calls", [
    ([True], True, 1),
    ([AgentError("focus_failed", "denied"), True], True, 2),
    ([False, False, False], False, 3),
])
def test_a_launched_app_is_brought_to_the_front(results, in_front, calls):
    from nikki.agent.adapters import WindowsAdapter

    driver = _LaunchedDriver(results)
    data = {"window_ready": True, "verified": True, "hwnd": 77, "pid": 88, "window": "Untitled - Paint"}
    out = WindowsAdapter._bring_launched_to_front(driver, data, wait_s=0)
    assert out["in_front"] is in_front
    assert driver.calls == [(77, 88)] * calls


def test_an_unidentified_launch_never_focuses_a_window():
    from nikki.agent.adapters import WindowsAdapter

    driver = _LaunchedDriver([])
    data = {"window_ready": False, "verified": False, "hwnd": 77, "pid": 88}
    assert WindowsAdapter._bring_launched_to_front(driver, data) == data
    assert driver.calls == []


def test_a_launched_app_already_in_front_is_left_as_it_is():
    from nikki.agent.adapters import WindowsAdapter

    driver = _LaunchedDriver([])
    data = {"window_ready": True, "in_front": True, "hwnd": 77, "pid": 88}
    assert WindowsAdapter._bring_launched_to_front(driver, data) == data
    assert driver.calls == []


@pytest.mark.parametrize("text,query", [
    ("search the web for ada lovelace biography", "ada lovelace biography"),
    ("Search the internet for train times", "train times"),
    ("search google for red shoes", "red shoes"),
    ("search online for red shoes", "red shoes"),
    ("search for red shoes", "red shoes"),
    ("search web development courses", "web development courses"),
    ("search google maps", "google maps"),
])
def test_web_search_uses_only_the_words_asked_for(monkeypatch, text, query):
    from nikki.automation import web_actions

    asked = []
    monkeypatch.setattr(web_actions, "in_open_browser", lambda: True)
    monkeypatch.setattr(web_actions, "browse_search", lambda words, **_kw: asked.append(words) or "")
    commands.REGISTRY.get("WEB_SEARCH").handler(Mock(accessibility=None), text)
    assert asked == [query]


def _node(name, role="btn", **extra):
    return {"id": f"{role}-{name}", "name": name, "role": role, "is_enabled": True, "is_protected": False, **extra}


def _scene_driver(monkeypatch, controls, *, front=(77, 88), age=0.0):
    from types import SimpleNamespace

    from nikki.agent import window_guard
    from nikki.agent.drivers import rust_ctl

    asked = []

    def call(op, args, **_kw):
        asked.append((op, args["hwnd"], args["name_hint"]))
        return {"controls": controls}

    driver = rust_ctl.RustControlDriver(client=SimpleNamespace(call=call))
    driver._scene = (77, 88, "Untitled - Paint", rust_ctl.time.monotonic() - age)
    monkeypatch.setattr(window_guard, "foreground_window", lambda: SimpleNamespace(hwnd=front[0], pid=front[1]))
    return driver, asked


@pytest.mark.parametrize("controls,wanted,found", [
    ([_node("Pencil")], "Pencil", "btn-Pencil"),
    ([_node("Rectangle", "item"), _node("Rectangle"), _node("Rounded rectangle")], "Rectangle", "btn-Rectangle"),
    ([_node("Dark red", "item"), _node("Red", "item")], "Red", "item-Red"),
    ([_node("Save"), {**_node("Save"), "id": "other"}], "Save", None),
    ([_node("Pencil", is_enabled=False)], "Pencil", None),
    ([_node("Password", is_protected=True)], "Password", None),
    ([], "Pencil", None),
])
def test_paint_buttons_are_found_by_their_exact_name(monkeypatch, controls, wanted, found):
    driver, asked = _scene_driver(monkeypatch, controls)
    node = driver.scene_control("Untitled - Paint", wanted)
    assert (node or {}).get("id") == found
    assert asked == [("query_controls", 77, wanted)]


@pytest.mark.parametrize("window,options", [
    ("Inbox - Outlook", {}),
    ("Untitled - Paint", {"front": (99, 88)}),
    ("Untitled - Paint", {"front": (77, 11)}),
    ("Untitled - Paint", {"age": 60.0}),
])
def test_button_lookup_is_refused_outside_the_checked_window(monkeypatch, window, options):
    driver, asked = _scene_driver(monkeypatch, [_node("Pencil")], **options)
    assert driver.scene_control(window, "Pencil") is None
    assert asked == []


def test_button_lookup_needs_a_checked_window_first(monkeypatch):
    driver, asked = _scene_driver(monkeypatch, [_node("Pencil")])
    driver._scene = None
    assert driver.scene_control("Untitled - Paint", "Pencil") is None and asked == []


def test_scene_control_prefers_cached_scene_nodes_without_requerying(monkeypatch):
    from nikki.agent.drivers import rust_ctl

    driver, asked = _scene_driver(monkeypatch, [])
    now = rust_ctl.time.monotonic()
    driver._scene = (77, 88, "Untitled - Paint", now)
    driver._scene_nodes = (77, 88, "Untitled - Paint", now, -1, [_node("Pencil", "btn"), _node("Pencil", "item")])
    node = driver.scene_control("Untitled - Paint", "Pencil")
    assert (node or {}).get("id") == "btn-Pencil"
    assert asked == []
    driver.query_controls("77", name_hint="Pencil")
    assert driver._scene_nodes is None


def test_rebind_scene_control_matches_strict_identity_after_validate(monkeypatch):
    from nikki.agent.drivers import rust_ctl

    driver, _ = _scene_driver(monkeypatch, [])
    now = rust_ctl.time.monotonic()
    pencil = {
        "id": "e23",
        "role": "btn",
        "name": "Pencil",
        "rect": {"left": 10, "top": 20, "right": 40, "bottom": 50},
        "runtime_id": [42, 7],
        "is_enabled": True,
        "is_protected": False,
    }
    driver._scene_nodes = (77, 88, "Untitled - Paint", now, -1, [pencil])
    target = {
        "hwnd": 77,
        "pid": 88,
        "element_id": "e1",
        "role": "btn",
        "name": "Pencil",
        "rect": [10, 20, 40, 50],
        "runtime_id": [42, 7],
    }
    assert driver.rebind_scene_control(target) == "e23"
    assert driver.rebind_scene_control({**target, "rect": [11, 20, 40, 50]}) is None
    assert driver.rebind_scene_control({**target, "runtime_id": [42, 8]}) is None
    assert driver.rebind_scene_control({**target, "pid": 99}) is None
    assert driver.rebind_scene_control({**target, "role": "item"}) is None
