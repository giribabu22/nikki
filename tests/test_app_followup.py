import pytest

from nikki.agent import app_planner, app_surface, app_work, app_worker, canvas, followup, milestones
from nikki.ai import reply_guard
from fake_apps import Brain, FakeCalculator, FakeDriver, FakeNotepad, FakePaint


@pytest.fixture(autouse=True)
def _fresh():
    app_work.forget()
    yield
    app_work.forget()


def paint_work(**more):
    return app_work.Work("Paint", 500, 507, request="draw a house", did="drew a house", drawing=True,
                         marks=({"what": "house", "box": [0, 0, 10, 10]},), **more)


@pytest.mark.parametrize("said", [
    "in the paint for that house can you colour them", "red green and pink", "make the door blue", "colour it yellow",
    "undo that", "take it back please", "can you paint the roof red", "add a sun to it",
])
def test_these_belong_to_the_drawing(said):
    assert followup.quick(said, paint_work()) is True


@pytest.mark.parametrize("said", [
    "how are you", "thanks nikki", "what do you think about it", "is it raining", "remind me to call mum at five", "",
    "that looks great now", "i love it",
])
def test_these_do_not(said):
    assert followup.quick(said, paint_work()) is False


def test_an_unclear_sentence_is_decided_by_the_model():
    work = app_work.Work("Notepad", 600, 607, request="write a list", did="wrote 3 words")
    assert followup.quick("add bread", work) is None
    assert followup.by_model("add bread", work, Brain({"for": "app"})) is True
    assert followup.by_model("add bread", work, Brain({"for": "other"})) is False
    assert followup.by_model("add bread", work, Brain("nonsense")) is False
    assert followup.by_model("add bread", work, Brain()) is False


def test_an_answer_to_her_question_goes_to_the_app_and_no_drops_it():
    app_work.remember(paint_work(asked="What colours would you like?"))
    assert followup.quick("green", app_work.current()) is True
    assert followup.quick("whatever you like", app_work.current()) is True
    assert followup.declines("no leave it") and not followup.declines("no, make it red and green and also a bit of pink")
    app_work.answered()
    assert not followup.declines("no")


def test_nothing_is_taken_without_work_or_for_a_closed_window(monkeypatch):
    assert followup.goal_for("make the door blue") == ""
    app_work.remember(paint_work())
    monkeypatch.setattr(followup, "ready", lambda: True)
    monkeypatch.setattr("nikki.agent.session_tracker._default_window_verifier", lambda hwnd: None)
    assert followup.goal_for("make the door blue") == ""
    assert app_work.current() is None


@pytest.mark.parametrize("said,expected", [
    ("open youtube and play some songs", True), ("open calculator", True), ("open the file menu", False), ("add a line below", False),
    ("search for eggs in the list", False),
])
def test_requests_for_another_place_are_left_alone(monkeypatch, said, expected):
    monkeypatch.setattr("nikki.automation.app_launcher._get_index", lambda force=False: {})
    assert followup.elsewhere(said, "Notepad") is expected


def test_an_old_engine_keeps_the_old_behaviour(monkeypatch):
    app_work.remember(paint_work())
    monkeypatch.setattr(followup, "ready", lambda: False)
    assert followup.goal_for("make the door blue") == ""


def test_other_commands_win_over_an_unclear_follow_up(monkeypatch):
    app_work.remember(app_work.Work("Notepad", 600, 607, request="write a list", did="wrote 3 words"))
    monkeypatch.setattr(followup, "ready", lambda: True)
    monkeypatch.setattr(followup, "still_open", lambda work: True)
    assert followup.goal_for("open chrome", taken_elsewhere=lambda _t: True) == ""
    assert followup.goal_for("write eggs in notepad", taken_elsewhere=lambda _t: True) == "write eggs in notepad"


@pytest.mark.parametrize("said", [
    "I can start coloring it now!", "I'm getting those colors ready for the house.", "The house is looking pretty now, isn't it?",
    "I just painted the roof for you.", "I'm drawing it now.", "I've typed it in the note.",
])
def test_chat_may_not_claim_desktop_work(said):
    assert reply_guard.is_action_claim(said)


@pytest.mark.parametrize("said", [
    "Red, green and pink is a lovely mix.", "What colours would you like for the house?", "I like drawing too.",
    "You could paint the roof red.", "The house where you grew up sounds lovely.", "I can colour it if you want.",
])
def test_normal_talk_is_not_blocked(said):
    assert not reply_guard.is_action_claim(said)


def test_a_question_is_spoken_as_a_question():
    line = milestones.finish_line({"status": "cancelled", "verdict": "asked", "summary": "Notepad asks: save changes?"})
    assert line == "Notepad asks: save changes?"


@pytest.mark.parametrize("request_text,name,opens,rest", [
    ("open notepad and write a list", "notepad", True, "and write a list"),
    ("nikki can you open calculator", "calculator", True, ""),
    ("in the paint for that house can you colour them", "paint", False, None),
    ("write hello in notepad", "notepad", False, None),
    ("make the door blue", "", False, None),
])
def test_finds_the_app_that_was_named(monkeypatch, request_text, name, opens, rest):
    monkeypatch.setattr("nikki.automation.app_launcher._get_index", lambda force=False: {})
    found, opened, left = app_worker.app_in(request_text, [])
    assert (found, opened) == (name, opens)
    assert rest is None or left == rest


@pytest.mark.parametrize("said,sum_", [
    ("what is 25 times 4", "25*4"), ("1,200 divided by 4", "1200/4"), ("12.5 + 3 please", "12.5+3"), ("open 2 files", ""),
    ("25 x 4 and 3 + 2", ""),
])
def test_reads_a_sum(said, sum_):
    assert app_planner.sum_in(said) == sum_


def look_at(window):
    return app_surface.Look(FakeDriver(window).scene(window.hwnd))


def test_keypad_clears_only_when_needed():
    calculator = FakeCalculator()
    names = lambda fresh=False: [s["on_name"] for s in app_planner.keypad_plan("7 + 2", look_at(calculator), fresh).steps]
    assert names() == ["Seven", "Plus", "Two", "Equals"]
    calculator.sum = "9"
    calculator.nodes["out"]["name"] = "Display is 9"
    assert names()[0] == "Clear"
    assert names(True)[0] == "Seven"


def test_a_password_box_is_never_offered():
    notepad = FakeNotepad()
    notepad.add("pw", "edit", "Password", (200, 200, 400, 230), ("val",), is_protected=True)
    look = look_at(notepad)
    named = app_surface.labels(look)
    assert all(not app_planner.can("type", node) for node in named.values() if node["id"] == "pw")
    plan = app_planner.check(app_planner.Plan([{"do": "type", "on": "pw", "text": "x"}]), look)
    assert all(step.get("on") != "pw" for step in plan.steps)


def test_broken_model_answers_are_read_where_possible():
    whole = '{"steps":[{"do":"click","on":"File"}],"then":"look"}'
    assert app_planner.parse(f"```json\n{whole}\n```").then == "look"
    assert app_planner.parse('{"steps":[{"do":"click","on":"File"},{"do":"type"').steps[0]["on"] == "File"
    assert app_planner.parse("sorry, no") is None


def test_the_canvas_names_the_parts_she_drew_and_checks_the_fill():
    paint = FakePaint()
    mark = paint.draw_house()
    look = look_at(paint)
    node = canvas.canvas_node(look)
    assert node["id"] == "cv" and canvas.tool(look, "fill")["name"] == "Fill"
    import numpy as np

    picture = canvas.Picture(np.asarray(paint.image), paint.canvas[0], paint.canvas[1])
    shift = paint.rect[0] - paint.canvas[0], paint.rect[1] - paint.canvas[1]
    areas = canvas.named_areas(picture, [mark], shift)
    assert {a.name for a in areas} == {"roof", "walls", "door", "background"}
    roof = canvas.find_area(areas, "roof")
    paint.tool, paint.colour = "Fill", "Red"
    paint.click_at(*picture.screen(roof.point))
    after = canvas.Picture(np.asarray(paint.image), paint.canvas[0], paint.canvas[1])
    fill = canvas.fill_result(picture, after, roof)
    assert fill.changed and fill.share == 1.0 and fill.spilled == 0
    assert canvas.pick_swatch("pink", canvas.palette(look)).name == "Rose"
