"""P6.2/P6.3: user goals and work preferences, by voice and as stores."""
from types import SimpleNamespace

import pytest

from nikki.automation import commands
from nikki.companion.notes import NotesStore
from nikki.interaction import tts
from nikki.mind import user_goals, work_prefs
from nikki.mind.user_goals import GoalStore


def test_goal_is_created_once_and_never_duplicated(tmp_path):
    store = GoalStore(tmp_path / "g.json")
    a = store.set("week", "finish the planner")
    b = store.set("week", "Finish the planner.")
    assert a.id == b.id and len(store.active()) == 1
    assert GoalStore(tmp_path / "g.json").active("week")[0].text == "finish the planner"


def test_progress_comes_from_linked_todos_not_screen_time(tmp_path):
    notes = NotesStore(tmp_path / "n.json")
    store = GoalStore(tmp_path / "g.json")
    goal = store.set("week", "finish the planner module")
    assert store.progress(goal, notes) is None  # nothing linked yet: unknown, not 0
    done = notes.add_todo("write planner tests")
    notes.add_todo("review planner docs")
    notes.add_todo("buy milk")
    notes.complete_todo(done["id"])
    assert store.progress(goal, notes) == 0.5
    assert "planner" in store.goal_words()


def test_milestones_are_the_fallback(tmp_path):
    store = GoalStore(tmp_path / "g.json")
    goal = store.set("long", "become a staff engineer")
    goal.milestones = [{"text": "lead a project", "done": True}, {"text": "mentor two people", "done": False}]
    assert store.progress(goal) == 0.5


def test_review_is_due_for_old_week_goals_only(tmp_path):
    store = GoalStore(tmp_path / "g.json")
    store.set("week", "old", now=1000.0)
    store.set("long", "career", now=1000.0)
    assert [g.text for g in store.due_for_review(now=1000.0 + 8 * 86400)] == ["old"]
    assert store.due_for_review(now=1000.0 + 3 * 86400) == []


def test_achieve_and_drop_remove_from_active(tmp_path):
    store = GoalStore(tmp_path / "g.json")
    store.set("week", "ship v2")
    store.set("month", "learn rust")
    assert store.achieve("ship v2").status == "achieved"
    assert store.drop("rust").status == "dropped"
    assert store.active() == []


@pytest.mark.parametrize("text, expected", [
    ("i work from 10 to 6", (10.0, 18.0)),
    ("my work hours are 9 to 5", (9.0, 17.0)),
    ("my work hours are 8:30am to 4:30pm", (8.5, 16.5)),
    ("i work 7 to 3", (7.0, 15.0)),
])
def test_parse_work_hours(text, expected):
    assert work_prefs.parse_work_hours(text) == expected


def test_parse_work_hours_rejects_nonsense_and_breaks():
    assert work_prefs.parse_work_hours("hello there") is None
    assert work_prefs.parse_break_every("take a break every 45 minutes") == 45
    assert work_prefs.parse_break_every("break every 5 minutes") is None


def test_prefs_default_and_roundtrip(tmp_path):
    path = tmp_path / "p.json"
    assert work_prefs.load(path) == work_prefs.WorkPrefs()
    prefs = work_prefs.WorkPrefs(work_start=10.0, break_every_min=60)
    work_prefs.save(prefs, path)
    assert work_prefs.load(path) == prefs
    assert work_prefs.describe(work_prefs.WorkPrefs()) == "You work 9am to 6pm, with a break about every 90 minutes."


@pytest.fixture
def run(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(work_prefs, "PREFS_FILE", tmp_path / "prefs.json")
    monkeypatch.setattr(work_prefs, "load", lambda path=tmp_path / "prefs.json", _l=work_prefs.load: _l(path))
    monkeypatch.setattr(work_prefs, "save", lambda prefs, path=tmp_path / "prefs.json", _s=work_prefs.save: _s(prefs, path))
    state = SimpleNamespace(muted=False, bus=None, goals=GoalStore(tmp_path / "g.json"), notes=NotesStore(tmp_path / "n.json"))

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state = state
    return go


def test_voice_goal_lifecycle(run):
    assert run("my goal this week is to finish the Planner") == "Got it. Your goal this week: finish the Planner. I'll check in on it."
    run("my long term goal is to become a staff engineer")
    assert [g.horizon for g in run.state.goals.active()] == ["week", "long"]
    status = run("how are my goals")
    assert "this week: finish the Planner" in status and "long term: become a staff engineer" in status
    assert "Goal achieved" in run("i finished my goal finish the planner")
    assert "dropped the goal: become a staff engineer" in run("drop my goal staff engineer")
    assert run.state.goals.active() == []


def test_voice_work_prefs(run):
    assert run("my work hours are 10 to 6") == "Okay. You work 10am to 6pm, with a break about every 90 minutes."
    assert "every 60 minutes" in run("take a break every 60 minutes")
    assert run("when do i work") == "You work 10am to 6pm, with a break about every 60 minutes."
