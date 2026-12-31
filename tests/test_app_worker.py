import time

import pytest

from nikki.agent import app_work, followup, session_tracker
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy import AgentPolicy
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from fake_apps import COLOURS, Brain, FakeCalculator, FakeDriver, FakeNotepad, FakePaint


@pytest.fixture(autouse=True)
def _fresh():
    app_work.forget()
    session_tracker.reset_for_tests()
    yield
    app_work.forget()
    session_tracker.reset_for_tests()


@pytest.fixture
def desk(monkeypatch, tmp_path):
    def build(driver, brain, **policy):
        monkeypatch.setattr("nikki.agent.drivers.get_driver", lambda *a, **k: driver)
        monkeypatch.setattr("nikki.agent.gateway.authorize", lambda spec: None)
        monkeypatch.setattr("nikki.agent.app_canvas.PATIENCE_S", 0.2)
        settings = {"desktop_needs_approval": False, "click_needs_approval": False, "fill_needs_approval": False, **policy}
        store = AgentStore(tmp_path / "agent.db")
        runner = TaskRunner(
            step_model=lambda *_: None, adapters={"windows": WindowsAdapter()}, store=store,
            broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(**settings), work_in_apps=True, app_model=brain)
        return runner

    return build


def do(runner, request, answer=None):
    runner.start(request, task_type="apps")
    deadline = time.monotonic() + 8
    while runner.active and time.monotonic() < deadline:
        if runner.pending_approval and answer is not None:
            runner.broker.decide(runner.pending_approval, answer, "dialog")
        time.sleep(0.01)
    assert not runner.active
    return runner


def remembered_house(paint):
    app_work.add_mark(paint.hwnd, paint.pid, "Paint", paint.draw_house(), request="draw a house", did="drew a house")


def test_the_house_conversation(desk):
    paint = FakePaint()
    remembered_house(paint)
    driver = FakeDriver(paint)
    brain = Brain(
        {"steps": [{"do": "ask", "text": "What colours would you like for the house?"}]},
        {"steps": [{"do": "fill", "part": "roof", "colour": "red"}, {"do": "fill", "part": "walls", "colour": "green"},
                   {"do": "fill", "part": "door", "colour": "pink"}]},
        {"steps": [{"do": "fill", "part": "door", "colour": "blue"}]},
        {"steps": [{"do": "undo"}]},
    )
    runner = desk(driver, brain)

    do(runner, "in the paint for that house can you colour them")
    assert runner.verdict == "asked" and "colours" in runner.summary
    assert app_work.question() is not None
    assert followup.quick("red green and pink", app_work.current()) is True

    do(runner, "red green and pink")
    assert runner.status.value == "completed" and runner.verdict == "verified", runner.summary
    assert paint.colour_at(570, 215) == COLOURS["Red"]
    assert paint.colour_at(500, 310) == COLOURS["Green"]
    assert paint.colour_at(570, 340) == COLOURS["Rose"]
    assert runner.summary == "I coloured the roof red, the walls green and the door pink."
    assert "What colours would you like" in brain.seen[1]

    assert followup.quick("make the door blue", app_work.current()) is True
    do(runner, "make the door blue")
    assert paint.colour_at(570, 340) == COLOURS["Indigo"]
    assert paint.colour_at(570, 215) == COLOURS["Red"]

    do(runner, "undo that")
    assert paint.colour_at(570, 340) == COLOURS["Rose"]
    assert runner.verdict == "verified"
    assert not [c for c in driver.calls if c[0] == "open"]


def test_a_leaking_fill_is_taken_back_and_not_called_done(desk):
    paint = FakePaint()
    remembered_house(paint)
    paint.leaky = True
    runner = desk(FakeDriver(paint), Brain({"steps": [{"do": "fill", "part": "roof", "colour": "red"}]}))
    do(runner, "colour the roof red")
    assert runner.status.value == "failed" and "took it back" in runner.summary
    assert paint.colour_at(3, 3) == (255, 255, 255)


def test_a_fill_that_does_nothing_is_not_called_done(desk):
    paint = FakePaint()
    remembered_house(paint)
    paint.click_at = lambda x, y: None
    runner = desk(FakeDriver(paint), Brain({"steps": [{"do": "fill", "part": "roof", "colour": "red"}]}))
    do(runner, "colour the roof red")
    assert runner.status.value == "failed" and "didn't change" in runner.summary


def test_adds_a_yellow_sun_and_can_recolour_it_later(desk):
    paint = FakePaint()
    remembered_house(paint)
    runner = desk(FakeDriver(paint), Brain(
        {"steps": [{"do": "draw", "what": "sun", "colour": "yellow", "where": "top right", "size": "small"}]},
        {"steps": [{"do": "fill", "part": "sun", "colour": "orange"}]}))
    do(runner, "add a yellow sun")
    assert runner.verdict == "verified", runner.summary
    assert runner.summary == "I drew a yellow sun."
    left, top, right, bottom = app_work.current().marks[-1]["box"]
    spot = (left + right) // 2 + 191 - 382, (top + bottom) // 2 + 107 - 365
    assert paint.colour_at(*spot) == COLOURS["Yellow"]
    do(runner, "make the sun orange")
    assert paint.colour_at(*spot) == COLOURS["Orange"]


def test_the_second_half_of_a_request_is_not_forgotten(desk):
    paint = FakePaint()
    remembered_house(paint)
    runner = desk(FakeDriver(paint), Brain(
        {"steps": [{"do": "draw", "what": "tree", "colour": "", "where": "left of the house"}]},
        {"steps": [{"do": "draw", "what": "star", "colour": "yellow", "where": "top right"}]}))
    do(runner, "draw a tree next to it and a yellow star on the right")
    assert runner.summary == "I drew a tree and drew a yellow star."
    assert [m["what"] for m in app_work.current().marks] == ["house", "tree", "star"]


def test_calculator_presses_the_keys_and_reads_the_result(desk):
    calculator = FakeCalculator()
    driver = FakeDriver(FakeNotepad(), installed={"calculator": calculator})
    runner = desk(driver, Brain({"answer": "It's 100."}))
    do(runner, "open calculator and tell me what is 25 times 4")
    assert calculator.clicks == ["Two", "Five", "Multiply by", "Four", "Equals"]
    assert runner.summary == "It's 100." and runner.verdict == "verified"


def test_the_same_key_twice_in_a_row_is_pressed_twice(desk):
    calculator = FakeCalculator()
    runner = desk(FakeDriver(calculator), Brain({"answer": "It's 66."}))
    do(runner, "in calculator work out 55 + 11")
    assert calculator.clicks == ["Five", "Five", "Plus", "One", "One", "Equals"]
    assert runner.summary == "It's 66."


def test_an_answer_that_is_not_on_the_screen_is_not_told(desk):
    runner = desk(FakeDriver(FakeCalculator()), Brain({"answer": "It's 4242."}))
    do(runner, "in calculator work out 5 + 1")
    assert "4242" not in runner.summary


def test_writes_on_a_new_page_when_the_open_one_has_the_users_text(desk):
    notepad = FakeNotepad(text="my private list")
    step = {"steps": [{"do": "type", "on": "Text editor", "text": "Milk\nEggs"}], "then": "done"}
    runner = desk(FakeDriver(notepad), Brain(step, step, {"steps": [], "then": "done"}))
    do(runner, "open notepad and write a shopping list")
    assert notepad.kept == "my private list" and notepad.text == "Milk\nEggs"
    assert runner.verdict == "verified"


def test_the_next_sentence_continues_in_the_same_page(desk):
    notepad = FakeNotepad()
    runner = desk(FakeDriver(notepad), Brain(
        {"steps": [{"do": "type", "on": "Text editor", "text": "Milk"}], "then": "done"},
        {"steps": [{"do": "type", "on": "Text editor", "text": "Bread"}], "then": "done"}))
    do(runner, "in notepad write milk")
    do(runner, "add bread on the next line")
    assert notepad.text == "Milk\nBread" and "Add New Tab" not in notepad.clicks


def test_a_save_prompt_is_put_to_the_user(desk):
    notepad = FakeNotepad(text="draft")
    notepad.dialog = {"hwnd": 601, "title": "Notepad", "rect": [300, 300, 700, 500]}
    notepad.add("d0", "text", "Do you want to save changes to Untitled?", (310, 320, 690, 350), (), surface=601)
    for i, name in enumerate(("Save", "Don't save", "Cancel")):
        notepad.add(f"d{i + 1}", "btn", name, (310 + 100 * i, 440, 400 + 100 * i, 470), surface=601)
    brain = Brain({"steps": [{"do": "click", "on": "Don't save"}], "then": "done"})
    runner = desk(FakeDriver(notepad), brain)
    do(runner, "make the text bigger in notepad")
    assert runner.verdict == "asked" and "Don't save" in runner.summary
    assert notepad.clicks == [] and brain.seen == []


def test_an_unconfirmed_click_is_not_repeated_blindly_or_called_done(desk):
    notepad = FakeNotepad()
    press = {"steps": [{"do": "click", "on": "File"}], "then": "done"}
    runner = desk(FakeDriver(notepad), Brain(press, press, press, press))
    do(runner, "in notepad open the file list")
    assert runner.status.value == "failed" and notepad.clicks.count("File") <= 2


def test_strict_mode_asks_once_and_no_means_no(desk):
    notepad = FakeNotepad()
    runner = desk(FakeDriver(notepad), Brain({"steps": [{"do": "type", "on": "Text editor", "text": "hello"}], "then": "done"}),
                  desktop_needs_approval=True)
    do(runner, "in notepad write hello", answer=False)
    assert runner.status.value == "cancelled" and notepad.text == ""


def test_strict_mode_needs_only_one_yes(desk):
    paint = FakePaint()
    remembered_house(paint)
    runner = desk(FakeDriver(paint), Brain({"steps": [{"do": "fill", "part": "roof", "colour": "red"}]}), desktop_needs_approval=True)
    asked = []
    runner.add_listener(lambda e: asked.append(e) if e["type"] == "approval" else None)
    do(runner, "colour the roof red", answer=True)
    assert runner.verdict == "verified", runner.summary
    assert len(asked) == 1


def test_a_private_window_is_left_alone(desk):
    paint = FakePaint(title="Bitwarden password manager")
    runner = desk(FakeDriver(paint), Brain())
    do(runner, "press the red button")
    assert runner.status.value == "failed" and paint.clicks == []


def test_easel_after_uses_cv_wait_transition_and_falls_back(monkeypatch):
    import numpy as np
    from types import SimpleNamespace
    from nikki.agent import app_canvas
    from nikki.agent.agent_common import AgentError

    sleeps = []
    monkeypatch.setattr(app_canvas.time, "sleep", lambda s: sleeps.append(s))

    def make_easel(wait_fn):
        drv = SimpleNamespace(cv_wait_transition=wait_fn) if wait_fn is not None else SimpleNamespace()
        worker = SimpleNamespace(_driver=lambda: drv, _so_far=lambda msg: msg)
        look = SimpleNamespace(window={"rect": [0, 0, 100, 100]}, nodes=[])
        easel = app_canvas.Easel(worker, look, {"rect": [0, 0, 100, 100]})
        blank = np.zeros((100, 100, 3), dtype=np.uint8)
        easel._capture = lambda: blank
        return easel

    # 1. Immediate match: 1 capture, 0 waits, 0 sleeps
    waits = []
    easel = make_easel(lambda **kw: waits.append(kw) or {"changed": True})
    caps = []
    easel._capture = lambda: (caps.append(1) or np.zeros((100, 100, 3), dtype=np.uint8))
    _, found = easel._after(lambda pic: "ok")
    assert found == "ok" and len(caps) == 1 and waits == [] and sleeps == []

    # 2. Delayed match: calls cv_wait_transition once, then re-captures without polling sleep
    waits.clear()
    caps.clear()
    easel = make_easel(lambda **kw: waits.append(kw) or {"changed": True})
    easel._capture = lambda: (caps.append(1) or np.zeros((100, 100, 3), dtype=np.uint8))
    _, found = easel._after(lambda pic: "ready" if len(caps) >= 2 else None)
    assert found == "ready" and len(caps) == 2 and len(waits) == 1 and sleeps == []
    assert 100 <= waits[0]["timeout_ms"] <= 1500 and waits[0]["settle_ms"] == 100

    # 3. cv_wait_transition error falls back cleanly to sleep polling
    caps.clear()
    def fail_wait(**kw):
        raise AgentError("cv_error", "unavailable")
    easel = make_easel(fail_wait)
    easel._capture = lambda: (caps.append(1) or np.zeros((100, 100, 3), dtype=np.uint8))
    _, found = easel._after(lambda pic: "ready" if len(caps) >= 3 else None)
    assert found == "ready" and len(caps) == 3 and len(sleeps) == 2


def test_draw_request_cannot_finish_verified_without_canvas_change(desk):
    paint = FakePaint()
    runner = desk(FakeDriver(paint), Brain({"steps": [], "then": "done"}))
    from nikki.agent import app_worker

    worker = app_worker.AppWorker(runner, runner.adapters["windows"], runner.policy_loader(), set(), runner.clock())
    worker.request = "draw a house in red"
    worker.app = "Paint"
    worker.done = ["went to Paint"]
    worker.said = ["went to Paint"]
    with pytest.raises(app_worker._End) as exc:
        worker._finish()
    assert exc.value.status.value == "failed" and "actually draw" in exc.value.text
