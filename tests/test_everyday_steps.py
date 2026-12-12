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


def test_a_broken_book_search_goes_to_the_agent(monkeypatch, state, checks):
    from nikki.agent import control
    from nikki.automation import web_actions

    monkeypatch.setattr(control, "enabled", lambda: True)
    started = []
    monkeypatch.setattr(control, "start", lambda st, goal, kind="": started.append(goal) or (True, "On it."))

    def run(*a, **k):
        web_actions._book_opened = False
        return _result()

    res = everyday.dispatch_checked(state, "open the book dune", dispatch=run)
    assert res.status == "rescued" and started == ["open the Google Books page for the book dune"]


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
    names = everyday.RETRY | everyday.REMINDER_INTENTS | set(everyday.LIST_INTENTS) | set(everyday.VOLUME_INTENTS)
    names |= everyday.WINDOW_STEPS | {"OPEN_APP", "PLAY_MUSIC", "BOOK_SEARCH"}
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


def test_failed_web_goal_is_rescued_by_task_runner(monkeypatch, state, checks):
    from nikki.agent import control

    monkeypatch.setattr(control, "enabled", lambda: True)
    monkeypatch.setattr(control, "active_runner", lambda: None)
    started = []
    monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: started.append((goal, kind)) or (True, "Opening browser."))
    res = everyday.dispatch_checked(
        state,
        "search amazon for wireless earbuds",
        dispatch=lambda *a, **k: _result(ok=False, intent="WEB_GOAL"),
    )
    assert res.status == "rescued"
    assert started == [("search amazon for wireless earbuds", "interactive")]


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
