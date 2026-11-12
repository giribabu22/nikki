"""P6.5/P6.6: carry-over, the three-strikes question, and the plan commands."""
import threading
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai import threads
from nikki.ai.needs import Needs
from nikki.automation import commands, planning_intents
from nikki.companion import daily, meetings
from nikki.companion.notes import NotesStore
from nikki.companion.reminders import ReminderStore
from nikki.interaction import tts
from nikki.mind import day_plan, work_prefs
from nikki.mind.day_plan import PlanStore
from nikki.mind.user_goals import GoalStore

D1, D2, D3, D4 = (date(2026, 11, 9) + timedelta(days=i) for i in range(4))


def _plan_with(notes, ids, day):
    tasks_ = [day_plan.Task.from_item(i) for i in notes.pending_todos() if i["id"] in ids]
    midnight = datetime.combine(day, datetime.min.time())
    blocks = tuple(day_plan.Block(midnight, midnight, "task", t.text, t.id) for t in tasks_)
    return day_plan.DayPlan(day, blocks, (), 0)


def test_unfinished_planned_tasks_slip_once_per_day_and_done_ones_do_not(tmp_path):
    notes, store = NotesStore(tmp_path / "n.json"), PlanStore(tmp_path / "p.json")
    a, b = notes.add_todo("write report"), notes.add_todo("review pr")
    store.save(_plan_with(notes, {a["id"], b["id"]}, D1))
    notes.complete_todo(a["id"])
    assert store.finalize(notes, D1) == []  # same day: nothing slipped yet
    assert store.finalize(notes, D2) == [b["id"]]
    assert store.finalize(notes, D2) == []  # counted once
    assert notes.pending_todos()[0]["carried_over"] == 1


def test_discarded_task_is_not_counted_as_slipped(tmp_path):
    notes, store = NotesStore(tmp_path / "n.json"), PlanStore(tmp_path / "p.json")
    a = notes.add_todo("moved task")
    store.save(_plan_with(notes, {a["id"]}, D1))
    store.discard(a["id"])
    assert store.finalize(notes, D2) == []


def test_three_strikes_ask_once_a_day(tmp_path):
    notes, store = NotesStore(tmp_path / "n.json"), PlanStore(tmp_path / "p.json")
    state = SimpleNamespace(notes=notes, plan_store=store)
    a = notes.add_todo("stubborn task")
    asked = []
    for day, plan_day in ((D2, D1), (D3, D2), (D4, D3)):
        store.save(_plan_with(notes, {a["id"]}, plan_day))
        asked.append([t.id for t in day_plan.rollover(state, day)])
    assert asked == [[], [], [a["id"]]]  # the third slip triggers the question
    assert day_plan.rollover(state, D4) == []  # not twice the same day
    question = day_plan.strike_question(day_plan.Task.from_item(notes.pending_todos()[0]))
    assert "stubborn task has slipped 3 days" in question


@pytest.mark.parametrize("said, expected", [
    ("drop it", "drop"), ("make it smaller", "shrink"), ("keep it", "keep"), ("hmm", None),
])
def test_parse_strike_answer(said, expected):
    assert day_plan.parse_strike_answer(said) == expected


def test_strike_answers(tmp_path, monkeypatch):
    lines = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: lines.append(text))
    notes = NotesStore(tmp_path / "n.json")
    item = notes.add_todo("stubborn task", estimate_min=60)
    notes.update_todo(item["id"], carried_over=3)
    state = SimpleNamespace(notes=notes, muted=False, bus=None)
    thread = threads.OpenThread(threads.TASK_STRIKE, "q", "free", 0, 1e12, {"task": item["id"]})

    assert commands._answer_task_strike("hmm", "hmm", thread, state) is None
    assert commands._answer_task_strike("make it smaller", "make it smaller", thread, state) == "shrink"
    now = notes.pending_todos()[0]
    assert now["estimate_min"] == 30 and now["carried_over"] == 0 and "30 minutes" in lines[-1]
    notes.update_todo(item["id"], carried_over=3)
    assert commands._answer_task_strike("keep it", "keep it", thread, state) == "keep"
    assert notes.pending_todos()[0]["carried_over"] == 0
    assert commands._answer_task_strike("drop it", "drop it", thread, state) == "drop"
    assert notes.pending_todos() == []


@pytest.fixture
def run(tmp_path, monkeypatch):
    said, published = [], []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(planning_intents.meetings, "all_today_agenda", lambda now=None: [])
    monkeypatch.setattr(work_prefs, "load", lambda path=None: work_prefs.WorkPrefs(8.0, 18.0))

    class _Nine(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.combine(date.today(), cls.min.time()).replace(hour=9)

    monkeypatch.setattr(planning_intents, "datetime", _Nine)
    state = SimpleNamespace(
        muted=False, bus=SimpleNamespace(publish=lambda name, **kw: published.append(name)),
        notes=NotesStore(tmp_path / "n.json"), plan_store=PlanStore(tmp_path / "p.json"),
        goals=GoalStore(tmp_path / "g.json"),
    )

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state, go.published = state, published
    return go


def test_help_me_plan_today_speaks_saves_and_opens_the_day_view(run):
    run.state.notes.add_todo("write report", priority=1, estimate_min=60)
    run.state.notes.add_todo("buy milk")
    said = run("help me plan today")
    assert said.startswith("Here's what's left of today.") and "write report" in said
    assert "open_day_view" in run.published
    assert any("write report" in line for line in run.state.plan_store.lines(date.today()))


def test_plan_with_nothing_to_do(run):
    assert "nothing left to plan" in run("plan my day")


def test_goal_linked_tasks_are_planned_first(run):
    run.state.goals.set("week", "finish the planner")
    run.state.notes.add_todo("water plants")
    run.state.notes.add_todo("planner tests")
    said = run("plan my day")
    assert said.index("planner tests") < said.index("water plants")


def test_move_to_tomorrow_sets_due_and_drops_it_from_the_plan(run):
    item = run.state.notes.add_todo("write report")
    run("help me plan today")
    assert run("move write report to tomorrow") == "Moved write report to tomorrow."
    moved = run.state.notes.pending_todos()[0]
    assert moved["due"] == (date.today() + timedelta(days=1)).isoformat()
    assert item["id"] not in run.state.plan_store._load()["task_ids"]
    assert "didn't find" in run("move nothing here to tomorrow")


def test_i_finished_completes_a_todo_but_a_goal_goes_to_goals(run):
    run.state.notes.add_todo("write report")
    run.state.goals.set("week", "ship v2")
    assert run("i finished the write report") == "Checked off: write report."
    assert "Goal achieved" in run("i finished my goal ship v2")
    assert run.state.notes.pending_todos() == []


def test_briefing_mentions_carried_tasks(tmp_path, monkeypatch):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "m.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "HOME_LOCATION", "")
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)
    needs = Needs.__new__(Needs)
    needs._values = dict.fromkeys(("energy", "curiosity", "confidence", "stress", "playfulness", "sleepiness", "excitement"), 50.0)
    needs._lock = threading.Lock()
    notes = NotesStore(tmp_path / "n.json")
    item = notes.add_todo("write report")
    notes.update_todo(item["id"], carried_over=2)
    reminders = ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    state = SimpleNamespace(reminders=reminders, needs=needs, notes=notes)
    assert "1 carried over from yesterday: write report." in daily.morning_briefing(state, now=datetime(2026, 11, 12, 7, 0))


def test_day_view_model_shows_the_saved_plan(tmp_path):
    from nikki.ui.ui_day_view import DayViewModel

    notes, store = NotesStore(tmp_path / "n.json"), PlanStore(tmp_path / "p.json")
    item = notes.add_todo("write report")
    store.save(_plan_with(notes, {item["id"]}, date.today()))
    snap = DayViewModel.build(SimpleNamespace(notes=notes, plan_store=store))
    assert snap.plan and "write report" in snap.plan[0]
