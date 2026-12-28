from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nikki.agent import computer_use_agent as cua
from nikki.agent import browser_undo, control, gateway, nuace, user_browser as ub, window_guard
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.schemas import ActionClass, AgentAction, ToolOutcome, Verdict
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import StepChoice, UndoEntry
from nikki.agent.verifier import Verifier
from nikki.automation.ui_automation import UIElementNode
from nikki.core import permissions
from nikki.perception import desktop_scene
from nikki.perception.ocr import OcrBox


class FakeWindows(WindowsAdapter):
    def __init__(self, evidence=True):
        super().__init__(client=SimpleNamespace(), tools=(), local=("app_click", "app_controls", "app_type"))
        self.ran = []
        self.evidence = evidence

    def call(self, action):
        self.ran.append(action.tool)
        data = {"changed": True, "verified": True, "evidence": "done"} if self.evidence else {}
        return ToolOutcome(True, f"ran {action.tool}", data)

    def snapshot(self, window=""):
        return ToolOutcome(True, "", {})

    def inspect(self, ref):
        return {"hwnd": 5, "title": "Calculator", "process": "calc.exe"}, ToolOutcome(True, "")

    def inspect_click(self, args):
        return {"hwnd": 5, "title": "Calculator", "process": "calc.exe", "x": 1, "y": 1}, ToolOutcome(True, "")


CLICK = StepChoice(tool="app_click", args={"window": "Calculator", "control": "Seven"})
READ = StepChoice(tool="app_controls", args={"window": "Calculator"})
DONE = StepChoice(final="All done.", success=True)


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setattr(permissions, "is_granted", lambda _p: True)
    monkeypatch.setattr(window_guard, "foreground_window", lambda: None, raising=False)
    monkeypatch.setattr(cua.ComputerUseAgent, "_capture_desktop", lambda self: ("", {}))
    stores = []

    def build(*choices, presenter=None, windows=None, **config):
        script = list(choices)
        store = AgentStore(tmp_path / f"a{len(stores)}.db", key=b"k" * 32)
        stores.append(store)
        windows = windows or FakeWindows()
        made = cua.ComputerUseAgent(
            cua.ComputerUseConfig(goal="press seven in calculator", **config), store=store,
            adapters={"windows": windows}, step_model=lambda _m, _t: script.pop(0) if script else None,
            presenter=presenter,
        )
        made.windows, made.db = windows, store
        return made

    yield build
    for store in stores:
        store.close()


def test_def04_no_direct_adapter_call_is_left():
    import inspect

    source = inspect.getsource(cua)
    assert "adapter.call(" not in source and ":memory:" not in source


def test_def04_an_unattended_run_declines_what_needs_approval(agent, monkeypatch):
    monkeypatch.setattr(cua, "_stdin_is_interactive", lambda: False)
    made = agent(CLICK, DONE)
    state = made.run()
    assert made.windows.ran == []
    assert state.status == "cancelled" and state.verdict != Verdict.VERIFIED.value


def test_def04_auto_approve_does_not_skip_the_question(agent):
    made = agent(CLICK, DONE, auto_approve=True)
    assert made.run().status == "cancelled"
    assert made.windows.ran == []


def test_def04_an_approved_click_runs_once_with_a_receipt(agent):
    asked = []
    made = agent(CLICK, DONE, presenter=lambda req: asked.append(req) or made.runner.broker.decide(
        req.approval_id, True, "dialog"))
    state = made.run()
    assert len(asked) == 1 and made.windows.ran == ["app_click"]
    events = made.db.events(made.runner.task_id)
    assert [e["tool_name"] for e in events] == ["app_click"]
    assert made.db.get_task(made.runner.task_id)["status"] == state.status


def test_def04_a_missing_permission_stops_the_action(agent, monkeypatch):
    monkeypatch.setattr(permissions, "is_granted", lambda _p: False)
    made = agent(READ, READ, READ)
    state = made.run()
    assert made.windows.ran == [] and state.status == "failed"


def test_def04_every_action_goes_through_run_action(agent, monkeypatch):
    seen = []
    real = gateway.run_action
    monkeypatch.setattr(gateway, "run_action", lambda req, host, **k: seen.append(req.tool) or real(req, host, **k))
    made = agent(READ, DONE)
    made.run()
    assert seen == ["app_controls"] == made.windows.ran


def test_def04_saying_done_without_evidence_is_not_verified(agent):
    state = agent(DONE).run()
    assert state.verdict != Verdict.VERIFIED.value
    assert "couldn't" in state.summary


def test_def04_one_headless_step_is_not_a_finished_task(agent):
    state = agent(READ, DONE, headless=True).run()
    assert state.status == "incomplete" and state.verdict == Verdict.UNCERTAIN.value


def test_def04_a_silent_model_ends_the_run(agent):
    started = time.monotonic()
    assert agent().run().status == "failed"
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("typed,interactive,expected", [
    ("y", True, True), ("yes", True, True), ("", True, False), ("n", True, False), ("y", False, False),
])
def test_def04_the_console_question_defaults_to_no(typed, interactive, expected):
    decided = []
    broker = SimpleNamespace(decide=lambda _id, ok, via: decided.append(ok) or True, needs_local=lambda _id: False)
    req = SimpleNamespace(approval_id="a", summary="Click Seven", site="", details={}, tier="medium")
    cua.console_presenter(broker, ask=lambda _q: typed, interactive=lambda: interactive)(req)
    assert decided == [expected]


TYPE = StepChoice(tool="app_type", args={"window": "Calculator", "control": "Display", "text": "7"})


@pytest.mark.parametrize("step,here,typed,summary", [
    (TYPE, False, "y", cua._NOBODY_HERE), (TYPE, True, "n", "You said no, so I stopped."),
    (TYPE, True, EOFError, cua._NOBODY_HERE), (TYPE, True, KeyboardInterrupt, "You said no, so I stopped."),
    (CLICK, True, "y", cua._NEEDS_NIKKI), (CLICK, False, "y", cua._NEEDS_NIKKI),
])
def test_val5_a_declined_step_says_who_declined_it(agent, monkeypatch, step, here, typed, summary):
    asked = []

    def ask(question):
        asked.append(question)
        if not isinstance(typed, str):
            raise typed
        return typed

    real = cua.console_presenter
    monkeypatch.setattr(cua, "console_presenter", lambda broker, declined=None: real(
        broker, ask=ask, interactive=lambda: here, declined=declined))
    made = agent(step, DONE)
    state = made.run()
    assert (made.windows.ran, state.status, state.summary) == ([], "cancelled", summary)
    assert len(asked) == (1 if here and step is TYPE else 0)
    rows = made.db.database.query("SELECT decision, decided_via FROM action_approvals")
    assert [(r["decision"], r["decided_via"]) for r in rows] == [("rejected", "console")]


A_PAGE, B_PAGE = "https://shop.example/basket", "https://shop.example/pay"


class Tab:
    def __init__(self, name="browser", pages=(A_PAGE, B_PAGE)):
        self.name, self.pages, self.ran, self.alive = name, list(pages), [], True

    def handles(self, tool):
        return tool.startswith("mybrowser_" if self.name == "user_browser" else "browser_")

    def context(self):
        return {"alive": self.alive}

    def snapshot(self):
        return ToolOutcome(True, "", {"url": self.pages[-1] if self.pages else ""})

    def call(self, action):
        self.ran.append(action.tool)
        if len(self.pages) > 1:
            self.pages.pop()
        return ToolOutcome(True, "Went back.", {})


@pytest.fixture
def undo(tmp_path, monkeypatch):
    granted = {"on": True}
    monkeypatch.setattr(permissions, "is_granted", lambda _p: granted["on"])
    audited, said = [], []
    monkeypatch.setattr("nikki.core.audit.record", lambda *a, **k: audited.append(k.get("outcome")))
    monkeypatch.setattr(control, "_say", said.append)
    monkeypatch.setattr(control, "_publish", lambda *a, **k: None)
    store = AgentStore(tmp_path / "undo.db", key=b"k" * 32)
    broker, asked = ApprovalBroker(store, ttl_s=30.0), []
    broker.add_presenter(asked.append)

    def build(tab=None, ttl_s=30.0):
        broker.ttl_s = ttl_s
        tab = tab or Tab()
        entry = UndoEntry(kind="browser", tool="browser_click", args={"adapter": tab.name}, reversible=True, description="x")
        stack = [entry]
        runner = SimpleNamespace(
            adapters={tab.name: tab}, active=False, store=store, broker=broker, verifier=Verifier(downloads=tmp_path),
            task_id=store.create_task("buy tea", "browser", status="completed"), undo_stack=stack,
            pop_undo=lambda: stack.pop() if stack else None, push_undo=stack.append)
        monkeypatch.setattr(control, "recent_runner", lambda: runner)
        return SimpleNamespace(tab=tab, runner=runner, stack=stack, broker=broker, said=said, audited=audited,
                               granted=granted, asked=asked)

    yield build
    browser_undo.cancel()
    _until(lambda: not browser_undo.waiting())
    store.close()


def _until(check, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def _finished(env, *said):
    return _until(lambda: not browser_undo.waiting() and env.said == list(said))


def _asked(env):
    assert _until(lambda: env.asked and env.broker.is_pending(env.asked[-1].approval_id))
    return env.asked[-1]


@pytest.mark.parametrize("name,tool,place", [("browser", "browser_back", "my browser"),
                                             ("user_browser", "mybrowser_back", "your browser")])
def test_val2_undo_in_the_browser_waits_for_a_yes(undo, name, tool, place):
    env = undo(Tab(name))
    assert control.undo_last() == (False, browser_undo.ASKING)
    req = _asked(env)
    assert "shop.example" in req.summary and place in req.summary
    time.sleep(0.2)
    assert env.tab.ran == [] and browser_undo.waiting()
    assert env.broker.decide(req.approval_id, True, "dialog")
    assert _finished(env, browser_undo.DONE)
    assert env.tab.ran == [tool] and env.tab.pages == [A_PAGE]
    assert env.audited[-1] == "undone" and env.stack == []


def test_val2_a_no_leaves_the_page_alone_and_undo_can_be_asked_again(undo):
    env = undo()
    for _ in range(2):
        assert control.undo_last() == (False, browser_undo.ASKING)
        env.broker.decide(_asked(env).approval_id, False, "dialog")
        assert _finished(env)
        assert env.tab.ran == [] and len(env.stack) == 1 and env.audited[-1] == "rejected"
    control.undo_last()
    env.broker.decide(_asked(env).approval_id, True, "voice")
    assert _finished(env, browser_undo.DONE) and env.tab.ran == ["browser_back"]


def test_val2_no_answer_means_no_undo(undo):
    env = undo(ttl_s=0.4)
    control.undo_last()
    assert _finished(env, browser_undo.NO_REPLY)
    assert env.tab.ran == [] and len(env.stack) == 1


def test_val2_only_one_undo_can_wait_and_the_others_keep_their_place(undo):
    env = undo()
    control.undo_last()
    _asked(env)
    env.stack.append("an older step")
    assert control.undo_last() == (False, browser_undo.WAITING)
    assert env.stack == ["an older step"] and len(env.asked) == 1


def test_val2_a_page_that_moved_on_after_the_question_is_left_alone(undo):
    env = undo()
    control.undo_last()
    req = _asked(env)
    env.tab.pages.append("https://shop.example/thanks")
    env.broker.decide(req.approval_id, True, "dialog")
    assert _finished(env, browser_undo.MOVED)
    assert env.tab.ran == [] and len(env.stack) == 1


def test_val2_going_back_with_no_history_is_not_called_a_success(undo):
    env = undo(Tab(pages=(B_PAGE,)))
    control.undo_last()
    env.broker.decide(_asked(env).approval_id, True, "dialog")
    assert _finished(env, browser_undo.UNCHANGED)
    assert env.tab.ran == ["browser_back"] and env.audited[-1] == "failed"


def test_val2_a_closed_browser_is_never_asked_about(undo):
    env = undo()
    env.tab.alive = False
    control.undo_last()
    assert _finished(env, browser_undo.CLOSED)
    assert env.asked == [] and env.tab.ran == []


def test_val2_stopping_while_it_waits_cancels_the_undo(undo, monkeypatch):
    env = undo()
    monkeypatch.setattr(control, "active_runner", lambda: None)
    control.undo_last()
    req = _asked(env)
    assert control.stop() == (True, "Okay, I won't go back.")
    assert _finished(env)
    assert env.tab.ran == [] and len(env.stack) == 1 and not env.broker.is_pending(req.approval_id)
    assert not env.broker.decide(req.approval_id, True, "dialog") and env.tab.ran == []


def test_val2_taking_the_permission_away_while_it_waits_blocks_it(undo):
    env = undo()
    control.undo_last()
    req = _asked(env)
    env.granted["on"] = False
    env.broker.decide(req.approval_id, True, "dialog")
    assert _until(lambda: not browser_undo.waiting() and env.said)
    assert env.tab.ran == [] and env.audited[-1] == "refused" and len(env.stack) == 1


def test_def04_undo_in_the_browser_needs_the_browser_permission(undo):
    env = undo()
    env.granted["on"] = False
    ok, why = control.undo_last()
    assert ok is False and why and env.tab.ran == [] and env.asked == []
    assert len(env.stack) == 1 and env.audited[-1] == "refused"


def _scene(title, process, elements=(), boxes=(), text=""):
    return desktop_scene.DesktopScene(
        frame_id="f", captured_at=1.0, virtual_screen=(0, 0, 10, 10),
        active_window=desktop_scene.WindowTarget(1, title, process, 2, (0, 0, 10, 10)),
        elements=list(elements), ocr_boxes=list(boxes), ocr_text=text,
    )


def test_def05_the_scene_hides_the_window_title_and_user_name(monkeypatch):
    monkeypatch.setattr(desktop_scene.ui_policy, "_user_name", lambda: "durga")
    title = "Divorce papers - File Explorer"
    scene = _scene(
        title, "explorer.exe",
        [UIElementNode("Refresh Divorce papers", "Button", "id-durga", (1, 1, 2, 2), True, ("Invoke",))],
        [OcrBox("Divorce papers durga", 1, 2, 3, 4)], "C:/Users/durga/Divorce papers",
    )
    payload = scene.for_model()
    shown = repr({k: v for k, v in payload.items() if k != "active_window"}).lower()
    assert "divorce" not in shown and "durga" not in shown
    assert "durga" not in payload["active_window"]["title"]
    assert payload["elements"][0]["rect"] == (1, 1, 2, 2) and payload["ocr_boxes"][0]["x"] == 1


def test_def05_notepad_tab_names_never_reach_the_model():
    scene = _scene("my diary.txt - Notepad", "Notepad.exe", [UIElementNode("my diary.txt", "TabItem", "tab my diary", None, True, ())])
    payload = scene.for_model()
    assert payload["elements"][0]["name"] == "(a tab)" and payload["elements"][0]["automation_id"] == ""
    assert payload["active_window"]["title"] == "Notepad"
    assert "diary" not in repr(payload)


def test_def05_element_count_and_ordinary_names_are_kept():
    scene = _scene("Untitled - Paint", "mspaint.exe", [UIElementNode(n, "Button", "", None, True, ()) for n in ("Red", "Line")])
    payload = scene.for_model()
    assert [e["name"] for e in payload["elements"]] == ["Red", "Line"]
    assert payload["active_window"]["title"] == "Untitled - Paint"


def test_def05_a_scene_without_a_window_still_serializes():
    scene = desktop_scene.DesktopScene("f", 1.0, (0, 0, 1, 1), ocr_text="hello")
    assert scene.for_model()["active_window"] is None and scene.for_model()["ocr_text"] == "hello"


def _page(field):
    return f"- Page URL: https://x.test/\n```yaml\n- generic [ref=e1]:\n{field}\n  - button \"Go\" [ref=e9]\n```"


class Link:
    status = "connected"

    def __init__(self, after, reply=None):
        self.after, self.reply, self.calls = after, reply, []
        self.acted = False

    def call(self, tool, arguments, timeout_s=60.0):
        self.calls.append(tool)
        if tool == "browser_snapshot":
            page = self.after if self.acted else _page('  - textbox "Email" [ref=e5]\n  - combobox "Size" [ref=e6]')
            return {"ok": page is not None, "for_model": page or "gone"}
        self.acted = True
        return {"ok": True, "for_model": self.reply if self.reply is not None else self.after or "ok"}


def _act(link, tool, **args):
    adapter = ub.UserBrowserAdapter(link)
    adapter.snapshot()
    action = AgentAction("user_browser", tool, args)
    out = adapter.call(action)
    return out, Verifier().step(action, out, ActionClass.INPUT).verdict


@pytest.mark.parametrize("field,verdict", [
    ('  - textbox "Email" [active] [ref=e5]: me@x.test', Verdict.VERIFIED),
    ('  - textbox "Email" [ref=e5] [cursor=pointer]: "me@x.test"', Verdict.VERIFIED),
    ('  - textbox "Email" [ref=e5]:\n    - /placeholder: you@x.test\n    - text: me@x.test', Verdict.VERIFIED),
    ("  - 'textbox \"Don''t: x\" [ref=e5]': me@x.test", Verdict.VERIFIED),
    ('  - textbox "Email" [ref=e5]: someone@else.test', Verdict.FAILED),
    ('  - textbox "Email" [ref=e5]', Verdict.UNCERTAIN),
    ('  - textbox "Other" [ref=e7]: me@x.test', Verdict.UNCERTAIN),
])
def test_def11_typing_is_verified_only_by_reading_the_field(field, verdict):
    out, got = _act(Link(_page(field)), "mybrowser_type", ref="e5", text="me@x.test")
    assert out.ok and got == verdict


def test_def11_a_reply_without_the_page_triggers_one_fresh_read():
    link = Link(_page('  - textbox "Email" [ref=e5]: hi'), reply="Typed.")
    assert _act(link, "mybrowser_type", ref="e5", text="hi")[1] == Verdict.VERIFIED
    assert link.calls == ["browser_snapshot", "browser_type", "browser_snapshot"]


def test_def11_an_unreadable_page_is_uncertain_not_done():
    out, verdict = _act(Link(None, reply="Typed."), "mybrowser_type", ref="e5", text="hi")
    assert "verified" not in out.data and verdict == Verdict.UNCERTAIN


def test_def11_a_reformatted_number_is_uncertain_not_wrong():
    link = Link(_page('  - textbox "Phone" [ref=e5]: (987) 654-3210'))
    assert _act(link, "mybrowser_type", ref="e5", text="9876543210")[1] == Verdict.UNCERTAIN


@pytest.mark.parametrize("options,verdict", [
    ('    - option "Small"\n    - option "Large" [selected]', Verdict.VERIFIED),
    ('    - option "Small" [selected]\n    - option "Large"', Verdict.UNCERTAIN),
    ('    - option "Small"\n    - option "Large"', Verdict.UNCERTAIN),
])
def test_def11_a_choice_is_verified_only_when_the_page_shows_it(options, verdict):
    link = Link(_page(f'  - combobox "Size" [ref=e6]:\n{options}'))
    assert _act(link, "mybrowser_select", ref="e6", option="Large")[1] == verdict


def test_def11_a_wait_that_checked_nothing_is_not_a_match():
    timed, verdict = _act(Link(_page("")), "mybrowser_wait", timeout_ms=1500)
    assert "matched" not in timed.data and verdict == Verdict.VERIFIED
    assert _act(Link(_page("")), "mybrowser_wait", selector="#late")[1] == Verdict.UNCERTAIN
    assert _act(Link(_page("")), "mybrowser_wait", text="Ready")[0].data["matched"] is True


def _adaptive(answer):
    task = nuace.AdaptiveTask(SimpleNamespace(name="windows"), lambda *a, **k: None)
    task.skill = SimpleNamespace(verify=lambda *a: answer, started=False)
    task.steps = [SimpleNamespace(id="save", status="in_progress")]
    task.event = {}
    task.phase = nuace.Phase.EXECUTING
    task.capture = lambda: {}
    return task


ACTION = SimpleNamespace(stage="save", tool="app_hotkey", expected="The drawing is saved")


@pytest.mark.parametrize("answer", [None, 1, "yes", {}])
def test_def11_an_unclear_check_is_never_verified(answer):
    task, outcome = _adaptive(answer), ToolOutcome(True, "", {})
    with pytest.raises(nuace.Blocked):
        task.compare(ACTION, outcome, None)
    assert "verified" not in outcome.data and task.steps[0].status == "in_progress"


def test_def11_a_partial_step_does_not_claim_the_finished_result():
    task, outcome = _adaptive(False), ToolOutcome(True, "", {})
    task.compare(ACTION, outcome, None)
    assert outcome.data["stage_complete"] is False
    assert outcome.data["evidence"] != ACTION.expected and "isn't finished" in outcome.data["evidence"]
    assert task.steps[0].status == "in_progress" and task.event["decision"] == "PARTIAL_SUCCESS"
    task, outcome = _adaptive(True), ToolOutcome(True, "", {})
    task.compare(ACTION, outcome, None)
    assert outcome.data["stage_complete"] is True and outcome.data["evidence"] == ACTION.expected
    assert task.steps[0].status == "done"
