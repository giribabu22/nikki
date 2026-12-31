from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.agent import everyday
from nikki.core.intents import REGISTRY


class _Reminders:
    def __init__(self):
        self.items = []

    def pending(self):
        return list(self.items)


class _Threads:
    def __init__(self):
        self.open_now = None

    def active(self):
        return self.open_now


@pytest.fixture
def state():
    return SimpleNamespace(reminders=_Reminders(), threads=_Threads(), notes=None, bus=None)


@pytest.fixture
def checks(monkeypatch):
    monkeypatch.setenv("NIKKI_ACTION_CHECKS", "true")
    monkeypatch.setattr(everyday, "RETRY_PAUSE_S", 0)
    monkeypatch.setattr(everyday.audit, "record", lambda *a, **k: None)
    said = []
    monkeypatch.setattr(everyday, "_say", said.append)
    return said


def _result(ok=True, detail="", intent="x"):
    return SimpleNamespace(ok=ok, detail=detail, intent=intent)


def test_a_reminder_that_was_saved_is_ok(state, checks):
    def run(st, text, **k):
        st.reminders.items.append({"what": "stretch"})
        return _result()

    assert everyday.dispatch_checked(state, "remind me in 5 minutes to stretch", dispatch=run).status == "ok"
    assert checks == []


def test_a_reminder_that_was_not_saved_is_reported(state, checks):
    res = everyday.dispatch_checked(state, "remind me in 5 minutes to stretch", dispatch=lambda *a, **k: _result())
    assert res.status == "failed" and checks == ["That didn't work: nothing was added to your reminders."]


def test_a_question_back_is_not_a_failure(state, checks):
    def run(st, text, **k):
        st.threads.open_now = object()
        return _result()

    assert everyday.dispatch_checked(state, "remind me in 5 minutes to stretch", dispatch=run).status == "asked"


def test_a_missing_window_is_caught_and_a_failing_handler_is_not_spoken_twice(monkeypatch, state, checks):
    monkeypatch.setattr(everyday, "_wait_for_window", lambda target, timeout: False)
    res = everyday.dispatch_checked(state, "open notepad", dispatch=lambda *a, **k: _result(detail="notepad"))
    assert res.status == "failed" and "no notepad window appeared" in checks[0]
    checks.clear()
    res = everyday.dispatch_checked(state, "open notepad", dispatch=lambda *a, **k: _result(ok=False))
    assert res.status == "failed" and checks == []


def test_safe_actions_are_retried_once(monkeypatch, state, checks):
    from nikki.automation import web_actions

    answers = iter([False, True])
    monkeypatch.setattr(web_actions, "music_playing", lambda timeout_s=6.0: next(answers))
    runs = []
    res = everyday.dispatch_checked(state, "play some jazz music", dispatch=lambda *a, **k: runs.append(1) or _result())
    assert res.status == "retried" and len(runs) == 2 and checks == []


def test_checks_off_runs_without_looking(monkeypatch, state):
    monkeypatch.setenv("NIKKI_ACTION_CHECKS", "false")
    monkeypatch.setattr(everyday, "verify", lambda *a, **k: pytest.fail("checks are off"))
    assert everyday.dispatch_checked(state, "open notepad", dispatch=lambda *a, **k: _result()).status == "unchecked"


def test_steps_stop_after_a_failure_and_say_what_was_skipped(state, checks):
    ran = []
    res = everyday.run_steps(state, [("REMIND_ONESHOT", "remind me in 5 minutes to stretch"),
                                     ("PLAY_MUSIC", "play some jazz music")],
                             dispatch=lambda st, text, **k: ran.append(text) or _result())
    assert [r.status for r in res] == ["failed"] and len(ran) == 1
    assert checks[-1] == "So I stopped before: play some jazz music."


def test_stop_between_steps_and_status_while_running(state, monkeypatch):
    lines = []

    def run(st, text, **k):
        lines.append(everyday.status_line())
        everyday.cancel()
        return _result()

    monkeypatch.setattr(everyday, "_say", lambda text: lines.append(text))
    res = everyday.run_steps(state, [("WEATHER_CURRENT", "what's the weather"), ("PLAY_MUSIC", "play some jazz music")],
                             dispatch=run)
    assert len(res) == 1
    assert lines[0] == "I'm on step 1 of 2: what's the weather."
    assert lines[1] == "Stopped before: play some jazz music."
    assert everyday.status_line() is None


def test_snap_after_open_waits_for_the_window(monkeypatch, state):
    waited = []
    monkeypatch.setattr(everyday, "_wait_for_window", lambda target, timeout: waited.append(target) or True)
    everyday.run_steps(state, [("OPEN_APP", "open notepad"), ("WINDOW_SNAP", "snap notepad to the right")],
                       dispatch=lambda *a, **k: _result())
    assert waited == ["notepad"]


def test_every_checked_intent_name_exists():
    from nikki.automation import commands  # noqa: F401

    names = everyday.RETRY | everyday.REMINDER_INTENTS | set(everyday.LIST_INTENTS) | set(everyday.VOLUME_INTENTS)
    names |= everyday.WINDOW_STEPS | {"OPEN_APP", "PLAY_MUSIC", "BOOK_SEARCH", "FILE_TIDY", "CLIPBOARD_COPY", "TERMINAL_EXECUTE"}
    assert sorted(n for n in names if REGISTRY.get(n) is None) == []


def test_stop_everything_and_status_cover_a_running_plan(monkeypatch, state):
    from nikki.agent import control

    monkeypatch.setattr("nikki.core.audit.record", lambda *a, **k: None)
    monkeypatch.setattr(control, "_runner", lambda create=False: None)
    seen = []

    def run(st, text, **k):
        seen.append(control.status_line())
        seen.append(control.stop_everything(via="test"))
        return _result()

    monkeypatch.setattr(everyday, "_say", lambda text: None)
    everyday.run_steps(state, [("WEATHER_CURRENT", "what's the weather"), ("PLAY_MUSIC", "play some jazz music")],
                       dispatch=run)
    assert seen[0] == "I'm on step 1 of 2: what's the weather."
    assert seen[1] == (True, "Stopped everything.")
    assert len(seen) == 2


def test_the_tray_line_is_short():
    from nikki.ui.ui_menu import task_menu_text

    assert task_menu_text(None) == ""
    assert len(task_menu_text("I'm on step 1 of 3: " + "x" * 200)) == 70


def test_a_flow_that_already_said_it_failed_is_not_retried_or_repeated(monkeypatch, state, checks):
    from nikki.automation import web_actions

    runs = []

    def run(*a, **k):
        runs.append(1)
        web_actions._play_result = False
        return _result()

    res = everyday.dispatch_checked(state, "play some jazz music", dispatch=run)
    assert res.status == "failed" and len(runs) == 1 and checks == []


def test_run_steps_accepts_structured_run_task_without_regex_roundtrip(monkeypatch, state, checks):
    from nikki.agent import control

    started = []
    monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: started.append((goal, kind, urls)) or (True, "On it."))
    res = everyday.run_steps(
        state,
        [{"intent": "AGENT_TASK", "command": "web task: Compare Laptops", "tool": "run_task",
          "args": {"goal": "Compare Laptops on Amazon", "kind": "interactive"}}],
        source="proactive",
    )
    assert len(res) == 1 and res[0].status == "ok"
    assert started == [("Compare Laptops on Amazon", "interactive", None)]
    assert checks == ["On it."]


def test_failed_multistep_cross_domain_workflow_escalates_to_task_runner(monkeypatch, state, checks):
    from nikki.agent import control

    monkeypatch.setattr(control, "active_runner", lambda: None)
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
    started = []
    monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: started.append(goal) or (True, "On it."))
    monkeypatch.setattr(everyday, "_wait_for_window", lambda target, timeout: False)

    res = everyday.run_steps(
        state,
        [("OPEN_APP", "open chrome"), ("WEB_GOAL", "open amazon and search for earbuds")],
        dispatch=lambda st, text, **k: _result(detail="chrome"),
    )
    assert len(res) == 1 and res[0].status == "rescued"
    assert started == ["open chrome; then open amazon and search for earbuds"]
    assert any("task runner will handle the rest" in line for line in checks)


def test_run_steps_attaches_remaining_steps_to_confirm_thread_on_ask(state, checks):
    from nikki.ai import threads

    store = threads.ThreadStore()
    state.threads = store

    def run(st, text, **k):
        store.open(threads.CONFIRM, "Should I lock the screen?", context={"pending_intent": "SYSTEM_LOCK", "text": text})
        return _result(intent="CONFIRM_REQUIRED")

    res = everyday.run_steps(
        state,
        [("SYSTEM_LOCK", "lock the screen"), ("PLAY_MUSIC", "play some jazz music")],
        dispatch=run,
    )
    assert len(res) == 1 and res[0].status == "asked"
    active = store.active()
    assert active is not None
    assert [s["command"] for s in active.context["remaining_steps"]] == ["play some jazz music"]
    assert not any("ask me again for" in c for c in checks)


def test_files_tidy_by_date_and_batch_resilience_and_everyday_rescue(tmp_path, monkeypatch, state, checks):
    from nikki.agent import files
    from nikki.agent.skills import files_tidy
    from nikki.automation import file_goal

    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / "notes.txt").write_text("hello", encoding="utf-8")
    (home / "Downloads" / "installer.exe").write_bytes(b"MZ")
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")

    # tidy by date skips blocked .exe and organizes the valid file into a YYYY-MM-DD subfolder
    fg = file_goal.parse("tidy my downloads by date")
    ok, msg, data = files_tidy.run(fg)
    assert ok and data["count"] == 1 and data["partial"] is True
    assert "skipped 1" in msg

    # MCP_ORGANIZE_DOWNLOADS failure in everyday rescues via files_tidy
    (home / "Downloads" / "pic.png").write_bytes(b"png")
    res = everyday.dispatch_checked(
        state,
        "organize downloads",
        dispatch=lambda *a, **k: _result(ok=False, intent="MCP_ORGANIZE_DOWNLOADS"),
    )
    assert res.status == "rescued"
    assert (home / "Downloads" / "PNG" / "pic.png").exists()


def test_file_tidy_intent_registered_and_executes_end_to_end(tmp_path, monkeypatch, state, checks):
    from nikki.agent import control, files
    from nikki.automation import commands  # noqa: F401
    from nikki.core import permissions
    from nikki.core.intents import Risk

    intent = REGISTRY.get("FILE_TIDY")
    assert intent is not None and intent.risk == Risk.MEDIUM
    assert REGISTRY.match("tidy my downloads by date")[0].name == "FILE_TIDY"
    assert REGISTRY.match("organize my downloads")[0].name == "MCP_ORGANIZE_DOWNLOADS"

    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / "notes.txt").write_text("hello", encoding="utf-8")
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")
    monkeypatch.setattr(permissions, "is_granted", lambda perm: perm == control.FILES_PERMISSION)

    # Non-voice source requires confirmation due to Risk.MEDIUM
    from nikki.ai import threads

    state.threads = threads.ThreadStore()
    asked = everyday.dispatch_checked(state, "tidy my downloads", source="planner")
    assert asked is not None and asked.status == "asked"
    state.threads = threads.ThreadStore()

    # Voice dispatch matches FILE_TIDY in REGISTRY and executes files_tidy end-to-end
    res = everyday.dispatch_checked(state, "tidy my downloads", source="voice")
    assert res is not None and res.intent == "FILE_TIDY" and res.status == "ok"
    assert (home / "Downloads" / "TXT" / "notes.txt").exists()

    # Direct step tuple ("FILE_TIDY", ...) in run_steps also executes and enforces permission
    (home / "Downloads" / "doc.pdf").write_bytes(b"%PDF-1.4")
    step_res = everyday.run_steps(state, [("FILE_TIDY", "tidy my downloads")])
    assert len(step_res) == 1 and step_res[0].status == "ok"
    assert (home / "Downloads" / "PDF" / "doc.pdf").exists()

    monkeypatch.setattr(permissions, "is_granted", lambda _perm: False)
    denied = everyday.run_steps(state, [("FILE_TIDY", "tidy my downloads")])
    assert len(denied) == 1 and denied[0].status == "failed"


def test_verify_app_close_checks_window_absence(monkeypatch, state, checks):
    from nikki.perception import win32_windows

    win = SimpleNamespace(hwnd=101, title="Notepad", process="notepad.exe", pid=10, class_name="Notepad", minimized=False)
    monkeypatch.setattr(everyday, "_foreground_hwnd", lambda: 101)

    # Window closed -> ok
    calls = iter([[win], []])
    monkeypatch.setattr(win32_windows, "find_windows", lambda _q: next(calls))
    res = everyday.dispatch_checked(state, "close notepad", dispatch=lambda *a, **k: _result(detail="notepad"))
    assert res.status == "ok"

    # Window stayed open despite ok=True -> failed
    monkeypatch.setattr(win32_windows, "find_windows", lambda _q: [win])
    res_still_open = everyday.dispatch_checked(state, "close notepad", dispatch=lambda *a, **k: _result(detail="notepad"))
    assert res_still_open.status == "failed"
    assert "still open" in res_still_open.detail

    # Generic window target checks foreground hwnd
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: None if hwnd == 101 else win)
    assert everyday.verify("APP_CLOSE", {"foreground_hwnd": 101}, _result(detail="window"), state) == ("ok", "")
    monkeypatch.setattr(win32_windows, "window_info", lambda _hwnd: win)
    status, detail = everyday.verify("APP_CLOSE", {"foreground_hwnd": 101}, _result(detail="window"), state, wait_s=0.0)
    assert status == "failed" and "still open" in detail

    # Unobservable close -> unknown (never silently ok)
    status_unk, _ = everyday.verify("APP_CLOSE", {}, _result(detail=""), state, wait_s=0.0)
    assert status_unk == "unknown"


def test_verify_window_snap_checks_geometry_and_retries(monkeypatch, state, checks):
    from nikki.perception import win32_windows

    win = SimpleNamespace(hwnd=202, title="Notepad", process="notepad.exe", pid=11, class_name="Notepad", minimized=False)
    monkeypatch.setattr(everyday, "_work_area", lambda: (0, 0, 1920, 1040))
    monkeypatch.setattr(win32_windows, "find_windows", lambda _q: [win])

    # First attempt leaves window on right half; retry snaps it to left half
    geoms = iter([
        SimpleNamespace(rect=(0, 0, 1920, 1040), visible=True, minimized=False, maximized=True),
        SimpleNamespace(rect=(960, 0, 1920, 1040), visible=True, minimized=False, maximized=False),
        SimpleNamespace(rect=(960, 0, 1920, 1040), visible=True, minimized=False, maximized=False),
        SimpleNamespace(rect=(0, 0, 960, 1040), visible=True, minimized=False, maximized=False),
    ])
    monkeypatch.setattr(win32_windows, "window_geometry", lambda _hwnd: next(geoms))
    runs = []
    res = everyday.dispatch_checked(
        state,
        "snap notepad to the left",
        dispatch=lambda *a, **k: runs.append(1) or _result(detail="notepad:left"),
    )
    assert res.status == "retried" and len(runs) == 2

    # Missing geometry -> unknown rather than silently ok
    monkeypatch.setattr(win32_windows, "window_geometry", lambda _hwnd: None)
    status_unk, _ = everyday.verify("WINDOW_SNAP", {}, _result(detail="notepad:left"), state)
    assert status_unk == "unknown"


def test_verify_clipboard_write_checks_contents(monkeypatch, state, checks):
    import pyperclip
    from nikki.agent import drivers

    clip = {"val": "old"}

    class _FakeDriver:
        def clipboard_read(self):
            return {"text": clip["val"]}

    monkeypatch.setattr(drivers, "native_selected", lambda: True)
    monkeypatch.setattr(drivers, "get_driver", lambda: _FakeDriver())
    monkeypatch.setattr(pyperclip, "paste", lambda: pytest.fail("should use native Rust clipboard_read on Windows"))

    # Clipboard updated to expected phrase -> ok
    def copy_ok(st, text, **k):
        clip["val"] = "hello world"
        return _result()

    res_ok = everyday.dispatch_checked(state, "copy hello world to clipboard", dispatch=copy_ok)
    assert res_ok.status == "ok"

    # Handler returned ok=True without actually changing clipboard -> failed
    res_fail = everyday.dispatch_checked(state, "copy goodbye to clipboard", dispatch=lambda *a, **k: _result())
    assert res_fail.status == "failed"
    assert "clipboard" in res_fail.detail

    # Unreadable clipboard via Rust driver -> unknown (must not fall back to pyperclip)
    class _BrokenDriver:
        def clipboard_read(self):
            raise RuntimeError("blocked_window")

    monkeypatch.setattr(drivers, "get_driver", lambda: _BrokenDriver())
    status_unk, _ = everyday.verify("CLIPBOARD_WRITE", {}, _result(detail="hello"), state)
    assert status_unk == "unknown"

    # Non-Windows fallback still uses pyperclip
    monkeypatch.setattr(drivers, "native_selected", lambda: False)
    monkeypatch.setattr(pyperclip, "paste", lambda: "fallback text")
    assert everyday._clipboard_text() == "fallback text"


def test_verify_terminal_execute_checks_terminal_and_output(monkeypatch, state, checks):
    from nikki.automation import ui_automation
    from nikki.perception import win32_windows

    # No open terminal window -> failed even when handler returned ok=True
    monkeypatch.setattr(win32_windows, "find_windows", lambda _q: [])
    monkeypatch.setattr(win32_windows, "list_windows", lambda: [])
    res_missing = everyday.dispatch_checked(state, "in terminal run pytest", dispatch=lambda *a, **k: _result(detail="pytest"))
    assert res_missing.status == "failed"
    assert "terminal" in res_missing.detail

    # Open terminal with observable Rust read_text buffer change -> ok
    from nikki.agent import drivers

    term_win = SimpleNamespace(hwnd=303, title="PowerShell", process="powershell.exe", pid=12, class_name="CASCADIA", minimized=False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [term_win] if q == "powershell" else [])
    outputs = iter([
        {"text": "PS> "},
        {"text": "PS> pytest\n1 passed"},
    ])

    class _FakeDriver:
        def read_text(self, window, max_chars=4096):
            assert window == "303"
            return next(outputs)

    monkeypatch.setattr(drivers, "native_selected", lambda: True)
    monkeypatch.setattr(drivers, "get_driver", lambda: _FakeDriver())
    monkeypatch.setattr(ui_automation, "inspect_window", lambda _w: pytest.fail("should use Rust read_text on Windows"))
    res_ok = everyday.dispatch_checked(state, "in terminal run pytest", dispatch=lambda *a, **k: _result(detail="pytest"))
    assert res_ok.status == "ok"

    # Open terminal without readable Rust output -> unknown (not silently ok)
    class _BrokenDriver:
        def read_text(self, window, max_chars=4096):
            raise RuntimeError("blocked_window")

    monkeypatch.setattr(drivers, "get_driver", lambda: _BrokenDriver())
    status_unk, _ = everyday.verify("TERMINAL_EXECUTE", {}, _result(detail="pytest"), state)
    assert status_unk == "unknown"

    # Non-Windows fallback still uses ui_automation
    monkeypatch.setattr(drivers, "native_selected", lambda: False)
    monkeypatch.setattr(ui_automation, "available", lambda: True)
    monkeypatch.setattr(ui_automation, "inspect_window", lambda _w: SimpleNamespace(ok=True, data={"text": "fallback"}))
    assert everyday._terminal_text(term_win) == "fallback"

    # Explicit exit_code in result data
    assert everyday.verify("TERMINAL_EXECUTE", {}, SimpleNamespace(ok=True, detail="pytest", data={"exit_code": 0}), state) == ("ok", "")
    st_err, msg_err = everyday.verify("TERMINAL_EXECUTE", {}, SimpleNamespace(ok=True, detail="pytest", data={"exit_code": 2}), state)
    assert st_err == "failed" and "2" in msg_err
