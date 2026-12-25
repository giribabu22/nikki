"""P8.1/P8.2: learning topics, roadmaps, next exercise, gaps, and the commands."""
import time
from types import SimpleNamespace

import pytest

from nikki.automation import commands
from nikki.companion.notes import NotesStore
from nikki.interaction import tts
from nikki.mind import learning
from nikki.mind.learning import LearningStore
from nikki.mind.user_goals import GoalStore


@pytest.fixture(autouse=True)
def _isolated_files(tmp_path, monkeypatch):
    monkeypatch.setattr(learning, "LEARNING_FILE", tmp_path / "learning.json")
    monkeypatch.setattr(learning, "ROADMAPS_FILE", tmp_path / "roadmaps.json")


def test_canonical_names():
    assert [learning.canonical(n) for n in ("NumPy", "np", "PostgreSQL", "Node.js", " System  Design ", "haskell")] == [
        "numpy", "numpy", "sql", "node", "system design", "haskell"]


def test_next_exercise_follows_the_roadmap_order_and_skips_covered():
    first = learning.next_exercise("numpy", [], 60)
    assert (first.subtopic, first.fits) == ("array creation", True)
    second = learning.next_exercise("numpy", ["Array Creation"], 60)
    assert second.subtopic == "indexing and slicing"
    assert learning.next_exercise("numpy", [s for s, _t, _m in learning.roadmap("numpy")], 60) is None
    assert learning.next_exercise("haskell", [], 60) is None


def test_the_exercise_fits_the_time_you_have():
    covered = ["array creation", "indexing and slicing"]
    assert learning.next_exercise("numpy", covered, 25).subtopic == "broadcasting"
    short = learning.next_exercise("numpy", covered, 15)
    assert short.fits is False and short.minutes == 25
    assert "longer than the time you have" in learning.describe_exercise(short, covered)


def test_interview_weak_areas_move_a_matching_subtopic_first():
    ex = learning.next_exercise("sql", [], 60, prefer=["joins"])
    assert ex.subtopic == "joins"
    assert learning.next_exercise("sql", [], 60, prefer=["nonsense"]).subtopic == "select and filter"


def test_your_own_roadmap_steps_come_first_and_persist():
    learning.add_subtopic("numpy", "views and copies", "Show that a slice is a view and a fancy index is a copy.", 20)
    learning.add_subtopic("numpy", "Views and Copies")
    assert [r[0] for r in learning.roadmap("np")][:2] == ["views and copies", "array creation"]
    assert learning.next_exercise("numpy", [], 60).text.startswith("Show that a slice is a view")


def test_store_only_adds_topics_when_told_and_tracks_coverage(tmp_path):
    store = LearningStore(tmp_path / "l.json")
    assert store.topics() == []
    store.start("NumPy")
    store.cover("np", "array creation", now=1000.0)
    store.cover("np", "Array Creation", now=2000.0)
    assert store.get("numpy").covered_names == ["array creation"]
    assert store.cover("rust", "x") is None
    store.pause("numpy")
    assert store.topics(active_only=True) == [] and learning.describe_progress(store) == "You're learning numpy (paused): 1 of 6 subtopics."
    store.start("numpy")
    again = LearningStore(tmp_path / "l.json")
    assert again.get("numpy").status == "learning" and again.get("numpy").covered_names == ["array creation"]


def test_weekly_and_daily_coverage(tmp_path):
    store = LearningStore(tmp_path / "l.json")
    store.start("numpy")
    store.start("python")
    from datetime import datetime

    now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).timestamp()
    store.cover("numpy", "array creation", now - 8 * 86400)
    store.cover("numpy", "indexing and slicing", now - 3600)
    store.cover("python", "comprehensions", now - 2 * 86400)
    assert store.covered_this_week(now) == {"numpy": 1, "python": 1}
    assert learning.week_line({"numpy": 2, "python": 1}) == "You covered 2 subtopics of numpy, 1 subtopic of python this week."
    assert learning.week_line({}) is None
    assert store.covered_today(now) is True and LearningStore(tmp_path / "x.json").covered_today(now) is False


def _sess(topic, score, weak=None):
    return {"topic": topic, "score": score, "weak_areas": weak or []}


def test_gaps_use_honest_scores_only_and_link_to_career_goals():
    sessions = [_sess("python", 90), _sess("postgresql", 40, ["joins"]), _sess("postgresql", 50, ["joins", "indexes"]),
                {"topic": "docker", "score": None, "weak_areas": ["x"]}, _sess("react", 70)]
    gaps = learning.interview_gaps(sessions)
    assert gaps == [("sql", 45, ["joins", "indexes"])]
    assert learning.describe_gaps(gaps) == "From your interview practice, the gaps are sql (averaging 45, weak on joins, indexes)."
    said = learning.describe_gaps(gaps, ["become a staff engineer with strong sql"])
    assert "which supports your goal to become a staff engineer with strong sql" in said
    assert "don't show a weak topic" in learning.describe_gaps([])


@pytest.fixture
def run(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state = SimpleNamespace(
        muted=False, bus=None, learning=LearningStore(tmp_path / "l.json"), notes=NotesStore(tmp_path / "n.json"),
        goals=GoalStore(tmp_path / "g.json"), interviews=SimpleNamespace(sessions=lambda: []),
    )

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state = state
    return go


def test_voice_learning_flow(run):
    assert "Ask me for an exercise" in run("i'm learning numpy")
    said = run("give me an exercise")
    assert said.startswith("Next in numpy is array creation, about 20 minutes.")
    assert run.state.learning.last_offered() == ("numpy", "array creation")
    assert run("i finished the exercise") == "Marked array creation as covered in numpy."
    said = run("what should i practice for 25 minutes")
    assert "You've covered array creation." in said and "Next in numpy is indexing and slicing" in said
    assert run("i covered broadcasting in numpy") == "Marked broadcasting as covered in numpy."
    assert run("what am i learning") == "You're learning numpy: 2 of 6 subtopics."


def test_finished_a_todo_still_goes_to_the_todo_list(run):
    run.state.notes.add_todo("write report")
    assert run("i finished the write report") == "Checked off: write report."
    assert "haven't given you an exercise recently" in run("i finished the exercise")
    assert run("i finished the report for acme") != "Marked the report as covered in acme."


def test_exercise_with_no_topic_or_no_roadmap(run):
    assert "Tell me what you're learning first" in run("give me an exercise")
    run("i'm learning haskell")
    assert "don't have a roadmap for haskell" in run("give me an exercise")
    assert run("add monads to my haskell roadmap") == "Added monads to your haskell roadmap."
    assert "Next in haskell is monads" in run("give me an exercise")


def test_named_topic_starts_it_and_weak_areas_steer_the_choice(run):
    run.state.interviews = SimpleNamespace(sessions=lambda: [_sess("postgresql", 45, ["joins"])])
    said = run("give me an exercise on sql")
    assert "Next in sql is joins" in said and run.state.learning.get("sql") is not None


def test_several_topics_rotate_to_the_one_practised_least_recently(run):
    run("i'm learning numpy")
    run("i'm learning python")
    run.state.learning.cover("numpy", "array creation", now=time.time() + 60)
    assert run("give me an exercise").startswith("Next in python is functions and scope")


def test_pause_and_gaps_commands(run):
    run("i'm learning numpy")
    assert run("stop learning numpy") == "Okay, I've paused numpy."
    assert run("stop learning cobol") == "You weren't learning cobol."
    run.state.interviews = SimpleNamespace(sessions=lambda: [_sess("python", 50, ["generators"])])
    run.state.goals.set("long", "become a senior python engineer")
    said = run("where are my gaps")
    assert "python (averaging 50, weak on generators), which supports your goal to become a senior python engineer" in said


def test_forget_everything_clears_learning(run):
    from nikki.ai.threads import ThreadStore

    run.state.threads = ThreadStore()
    run("i'm learning numpy")
    run.state.episodic_memory = SimpleNamespace(forget_all=lambda: 0)
    run.state.relationship_memory = SimpleNamespace(forget_all=lambda: 0)
    run.state.memory = SimpleNamespace(forget_all=lambda: None)
    run.state.semantic_memory = SimpleNamespace(forget_all=lambda: 0)
    run("clear all nikki memory")
    assert run.state.learning.topics()
    run("yes")
    assert run.state.learning.topics() == []


def test_learning_next_is_built_from_the_learning_store_and_blocked_by_open_plan(tmp_path, monkeypatch):
    from datetime import datetime

    from nikki.mind import day_plan, triggers, work_prefs
    from nikki.mind.day_plan import PlanStore

    monkeypatch.setattr(work_prefs, "load", lambda path=None: work_prefs.WorkPrefs(9.0, 18.0))
    monkeypatch.setattr("nikki.companion.meetings.all_today_agenda", lambda now=None: [])
    store = LearningStore(tmp_path / "l.json")
    store.start("numpy", now=1.0)
    store.start("python", now=2.0)
    store.cover("numpy", "array creation", now=time.time() - 3 * 86400)
    notes, plans = NotesStore(tmp_path / "n.json"), PlanStore(tmp_path / "p.json")
    state = SimpleNamespace(learning=store, notes=notes, plan_store=plans, goals=None, projects=None, digests=None, situation=None)
    now = datetime.now().replace(hour=15, minute=0, second=0, microsecond=0)
    ctx = triggers.build_context(state, now)
    assert ctx.learning_topic == "python" and ctx.free_minutes_now == 90 and ctx.learning_covered_today is False
    item = notes.add_todo("write report")
    midnight = datetime.combine(now.date(), datetime.min.time())
    plans.save(day_plan.DayPlan(now.date(), (day_plan.Block(midnight, midnight, "task", "write report", item["id"]),), (), 0))
    assert triggers.build_context(state, now).free_minutes_now == 0


def test_weekly_review_has_a_career_and_a_learning_line(tmp_path):
    from datetime import datetime

    from nikki.mind import insights
    from nikki.mind.digests import DigestStore

    notes, goals = NotesStore(tmp_path / "n.json"), GoalStore(tmp_path / "g.json")
    goals.set("week", "finish the numpy basics")
    goals.set("long", "become a staff engineer")
    store = LearningStore(tmp_path / "l.json")
    store.start("numpy")
    store.cover("numpy", "array creation")
    store.cover("numpy", "indexing and slicing")
    summary = insights.weekly(DigestStore(tmp_path / "d"), notes, goals, datetime.now(), store)
    text = insights.describe_weekly(summary)
    assert "Goals: finish the numpy basics." in text and "Long term: become a staff engineer." in text
    assert text.endswith("You covered 2 subtopics of numpy this week.")
    assert "covered" not in insights.describe_weekly(insights.weekly(DigestStore(tmp_path / "d"), notes, goals, datetime.now()))
