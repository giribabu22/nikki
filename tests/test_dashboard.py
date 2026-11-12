"""P9: day/week/month roll-ups, confirmed accomplishments, the dashboard model
and window, and the spoken reports."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.automation import commands
from nikki.companion.notes import NotesStore
from nikki.interaction import tts
from nikki.mind import insights
from nikki.mind.digests import DigestStore
from nikki.mind.learning import LearningStore
from nikki.mind.suggestions import Suggestion, SuggestionLog
from nikki.mind.user_goals import GoalStore

NOW = datetime(2026, 11, 15, 19, 0)  # Sunday evening


def _world(tmp_path):
    digests, notes, goals = DigestStore(tmp_path / "d"), NotesStore(tmp_path / "n.json"), GoalStore(tmp_path / "g.json")
    learning = LearningStore(tmp_path / "l.json")
    for back, minutes in ((0, 60.0), (2, 120.0), (20, 200.0)):
        day = (NOW - timedelta(days=back)).date()
        digests.save({"day": day.isoformat(), "project_minutes": {"nikki": minutes}, "app_minutes": {},
                      "accomplishments": ["shipped P7"] if back == 2 else []})
    done = notes.add_todo("write report")
    notes.add_todo("review pr")
    notes.complete_todo(done["id"])
    goals.set("week", "finish the planner")
    goals.set("month", "ship v2")
    goals.set("long", "become a staff engineer")
    learning.start("numpy")
    learning.cover("numpy", "array creation", now=NOW.timestamp() - 3600)
    learning.cover("numpy", "indexing and slicing", now=NOW.timestamp() - 10 * 86400)
    return digests, notes, goals, learning


def test_periods_cover_the_right_days(tmp_path):
    digests, notes, goals, learning = _world(tmp_path)
    today = insights.daily(digests, notes, goals, NOW, learning)
    week = insights.weekly(digests, notes, goals, NOW, learning)
    month = insights.monthly(digests, notes, goals, NOW, learning)
    assert (today["label"], week["label"], month["label"]) == ("Today", "This week", "This month")
    assert today["project_minutes"] == {"nikki": 60.0}
    assert week["project_minutes"] == {"nikki": 180.0}
    assert month["project_minutes"] == {"nikki": 380.0}
    assert (today["learning"], week["learning"], month["learning"]) == ({"numpy": 1}, {"numpy": 1}, {"numpy": 2})
    assert week["accomplishments"] == ["shipped P7"] and today["accomplishments"] == []


def test_each_period_shows_its_own_goal_horizon(tmp_path):
    digests, notes, goals, learning = _world(tmp_path)
    weekly_goals = [t for t, _h, _p in insights.weekly(digests, notes, goals, NOW, learning)["goals"]]
    monthly_goals = [t for t, _h, _p in insights.monthly(digests, notes, goals, NOW, learning)["goals"]]
    assert weekly_goals == ["finish the planner", "become a staff engineer"]
    assert monthly_goals == ["ship v2", "become a staff engineer"]


def test_spoken_report_names_the_period_and_matches_the_lines(tmp_path):
    digests, notes, goals, learning = _world(tmp_path)
    month = insights.monthly(digests, notes, goals, NOW, learning)
    said = insights.describe(month)
    assert said.startswith("This month, you finished 1 task; you told me you completed shipped P7; 1 to-do is still open;")
    assert "Goals: ship v2." in said and "Long term: become a staff engineer." in said
    assert said.endswith("You covered 2 subtopics of numpy this month.")
    lines = insights.report_lines(month)
    assert lines[0] == "Finished 1: write report" and "You told me you completed: shipped P7" in lines
    assert "Goal: ship v2" in lines and "Long-term goal: become a staff engineer" in lines
    assert lines[-1].startswith("Time, for context: nikki") and "write report" not in lines[-1]  # outcomes first, time last
    empty = insights.daily(None, None, None, NOW)
    assert insights.describe(empty) == "I don't have much recorded for today yet."
    assert insights.report_lines(empty) == ["Not much recorded yet."]
    assert insights.describe_weekly is insights.describe


def test_accomplishments_are_recorded_once_and_survive_a_digest_rewrite(tmp_path):
    store = DigestStore(tmp_path / "d")
    now = NOW.timestamp()
    assert store.add_accomplishment("shipped the planner.", now) is True
    assert store.add_accomplishment("Shipped the planner", now) is False
    assert store.add_accomplishment("  ", now) is False
    digest = store.load(NOW.date())
    assert digest["accomplishments"] == ["shipped the planner"] and digest["project_minutes"] == {}
    from nikki.ai.session_journal import SessionJournal

    journal = SessionJournal(directory=tmp_path / "j", now=now)
    journal.record("context", "focused vs code", {"app": "vs code", "project": "nikki"}, now=now - 1200)
    store.refresh(journal, now=now)
    rebuilt = store.load(NOW.date())
    assert rebuilt["accomplishments"] == ["shipped the planner"] and "nikki" in rebuilt["project_minutes"]


@pytest.fixture
def run(tmp_path, monkeypatch):
    said, published = [], []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    digests, notes, goals, learning = _world(tmp_path)
    state = SimpleNamespace(muted=False, bus=SimpleNamespace(publish=lambda n, **k: published.append(n)),
                            digests=digests, notes=notes, goals=goals, learning=learning)

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state, go.published = state, published
    return go


def test_finished_something_with_no_todo_becomes_an_accomplishment(run):
    said = run("i finished the quarterly review")
    assert said == "I didn't have a to-do for that, so I've noted that you finished quarterly review. Well done."
    assert "quarterly review" in run.state.digests.load(datetime.now().date())["accomplishments"]
    assert run("i finished the quarterly review").startswith("I didn't have a to-do")  # duplicate: still friendly, stored once
    assert run.state.digests.load(datetime.now().date())["accomplishments"].count("quarterly review") == 1


def test_a_real_todo_is_checked_off_not_double_counted(run):
    assert run("i finished the review pr") == "Checked off: review pr."
    assert run.state.digests.load(datetime.now().date()) is None or "review pr" not in run.state.digests.load(datetime.now().date())["accomplishments"]


def test_achieving_a_goal_is_an_accomplishment(run):
    assert "Goal achieved" in run("i finished my goal ship v2")
    assert "the goal ship v2" in run.state.digests.load(datetime.now().date())["accomplishments"]


def test_spoken_reports_and_opening_the_dashboard(run):
    assert run("monthly review").startswith("This month,")
    assert run("daily report").startswith("Today, you finished 1 task")
    assert run("how was my week").startswith("This week,")
    assert "reflection window" in run("show my dashboard") and "open_dashboard" in run.published


def test_dashboard_model_has_three_tabs_and_the_suggestion_record(tmp_path):
    from nikki.ui.ui_dashboard import DashboardModel

    digests, notes, goals, learning = _world(tmp_path)
    log = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    sid = log.record_proposed(Suggestion("focus_offer", "x", 0.5), NOW.timestamp())
    log.mark_shown(sid, NOW.timestamp() + 1)
    log.record_outcome(sid, "accepted")
    snap = DashboardModel.build(SimpleNamespace(digests=digests, notes=notes, goals=goals, learning=learning, suggestions=log), NOW)
    assert list(snap.tabs) == ["Today", "This week", "This month"] and snap.header == "Sunday, November 15"
    assert snap.tabs["This week"] == insights.report_lines(insights.weekly(digests, notes, goals, NOW, learning))
    assert snap.suggestions == "In the last month, focus offer: 1 made, 1 taken."
    bare = DashboardModel.build(SimpleNamespace(), NOW)
    assert bare.tabs["Today"] == ["Not much recorded yet."] and bare.suggestions == ""


def test_dashboard_dialog_is_importable_and_wired_to_the_model():
    """The window is not instantiated here: creating real Qt widgets inside the
    full suite is unsafe (the other UI tests avoid it too). Its content is the
    DashboardModel tested above."""
    import inspect

    from nikki.ui import ui_dashboard

    assert callable(ui_dashboard.DashboardDialog.refresh)
    assert "DashboardModel.build" in inspect.getsource(ui_dashboard.DashboardDialog.refresh)
