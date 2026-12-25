"""P6.7-P6.9: weekly review, recommendations with reasons, planner tools."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai.planner import AIPlanner, TOOL_DEFINITIONS
from nikki.automation import commands, planning_intents
from nikki.companion.notes import NotesStore
from nikki.interaction import tts
from nikki.mind import decide, insights, tasks, work_prefs
from nikki.mind.day_plan import PlanStore
from nikki.mind.digests import DigestStore
from nikki.mind.tasks import Task
from nikki.mind.user_goals import GoalStore

SUN = datetime(2026, 11, 15, 19, 0)
TODAY = date(2026, 11, 12)


def _week(tmp_path):
    digests, notes, goals = DigestStore(tmp_path / "d"), NotesStore(tmp_path / "n.json"), GoalStore(tmp_path / "g.json")
    for back, minutes in ((1, 120.0), (2, 90.0)):
        day = (SUN - timedelta(days=back)).date()
        digests.save({"day": day.isoformat(), "project_minutes": {"nikki": minutes}, "app_minutes": {}, "accomplishments": ["P4"] if back == 2 else []})
    a = notes.add_todo("write planner tests")
    notes.add_todo("review docs")
    carried = notes.add_todo("tidy desk")
    notes.update_todo(carried["id"], carried_over=2)
    notes.complete_todo(a["id"])
    goals.set("week", "finish the planner")
    return digests, notes, goals


def test_weekly_summary_puts_outcomes_first_and_reports_goals(tmp_path):
    digests, notes, goals = _week(tmp_path)
    s = insights.weekly(digests, notes, goals, SUN)
    assert s["tasks_done"] == ["write planner tests"] and s["tasks_open"] == 2 and s["tasks_carried"] == 1
    assert s["project_minutes"] == {"nikki": 210.0}
    text = insights.describe_weekly(s)
    assert text.startswith("This week, you finished 1 task; you told me you completed P4; 2 to-dos are still open, 1 of them carried over;")
    assert "most time went to nikki (about 3.5 hours)." in text
    assert "Goals: finish the planner at 100%." in text


def test_weekly_with_nothing_recorded():
    s = insights.weekly(None, None, None, SUN)
    assert insights.describe_weekly(s) == "I don't have much recorded for this week yet."


def test_weekly_is_due_only_sunday_evening_once_per_week(tmp_path):
    marker = tmp_path / "w.json"
    assert not insights.weekly_due(datetime(2026, 11, 14, 19, 0), marker)
    assert not insights.weekly_due(datetime(2026, 11, 15, 10, 0), marker)
    assert insights.weekly_due(SUN, marker)
    insights.mark_weekly(SUN, marker)
    assert not insights.weekly_due(SUN + timedelta(hours=2), marker)
    assert insights.weekly_due(SUN + timedelta(days=7), marker)


def _t(id, text, **kw):
    return Task(id, text, **kw)


def test_recommendation_explains_why_and_lists_alternatives():
    open_tasks = [
        _t("a", "tidy desk"),
        _t("b", "send invoice", due=date(2026, 11, 10), priority=tasks.HIGH),
        _t("c", "write planner tests", carried_over=2),
    ]
    rec = decide.recommend_next(open_tasks, TODAY, lambda t: "planner" in t.text)
    assert rec.option.id == "b"
    assert rec.reasons == ("it's overdue", "you marked it high priority")
    assert [t.id for t in rec.alternatives] == ["c", "a"]
    assert rec.uncertainty == "I'm fairly sure."
    text = decide.describe_recommendation(rec)
    assert text.startswith("I'd start with send invoice, because it's overdue and you marked it high priority.")
    assert "Other candidates: write planner tests, tidy desk." in text


def test_recommendation_admits_when_it_is_guessing_or_close():
    plain = decide.recommend_next([_t("a", "one"), _t("b", "two")], TODAY)
    assert "mostly going by your list" in plain.uncertainty
    close = decide.recommend_next([_t("a", "one", priority=1), _t("b", "two", priority=1, carried_over=1)], TODAY)
    assert close.uncertainty == "It's a close call between the first two."
    assert decide.recommend_next([], TODAY) is None
    assert "nothing open" in decide.describe_recommendation(None)


def test_time_check_needs_a_lot_more_than_usual():
    assert decide.time_check({}, []) is None
    assert decide.time_check({"nikki": 60.0}, []) is None
    assert decide.time_check({"nikki": 200.0}, [{"nikki": 180.0}]) is None
    said = decide.time_check({"nikki": 300.0}, [{"nikki": 100.0}, {"nikki": 120.0}])
    assert "5 hours on nikki today" in said and "usual day" in said
    assert "usual" not in decide.time_check({"nikki": 300.0}, [])


@pytest.fixture
def run(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(planning_intents.meetings, "all_today_agenda", lambda now=None: [])
    monkeypatch.setattr(work_prefs, "load", lambda path=None: work_prefs.WorkPrefs(0.0, 24.0))
    digests, notes, goals = _week(tmp_path)
    state = SimpleNamespace(muted=False, bus=None, digests=digests, notes=notes, goals=goals,
                            plan_store=PlanStore(tmp_path / "p.json"), journal=None)

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state = state
    return go


def test_voice_recommend_and_weekly(run):
    run.state.notes.update_todo(run.state.notes.pending_todos()[0]["id"], priority=1, due=date.today().isoformat())
    said = run("what should i work on next")
    assert said.startswith("I'd start with review docs, because it's due today and you marked it high priority.")
    assert run("how was my week").startswith("This week,")


def test_time_check_without_a_journal_says_so(run):
    assert run("am i spending too much time on this") == "I don't have enough recorded today to say."


def test_planner_exposes_the_planning_tools_and_routes_them_through_intents(tmp_path, monkeypatch):
    names = {t["function"]["name"] for t in TOOL_DEFINITIONS}
    assert {"add_task", "plan_today", "set_goal", "recommend"} <= names
    planner = AIPlanner(SimpleNamespace())
    assert planner._map_tool_to_command("add_task", {"text": "write report, high priority"}) == "add write report, high priority to my to-do list"
    assert planner._map_tool_to_command("plan_today", {}) == "help me plan today"
    assert planner._map_tool_to_command("set_goal", {"horizon": "week", "goal": "ship v2"}) == "my weekly goal is ship v2"
    assert planner._map_tool_to_command("set_goal", {"horizon": "long", "goal": "lead a team"}) == "my long term goal is lead a team"
    assert planner._map_tool_to_command("recommend", {}) == "what should i work on next"
    for tool, args in (("add_task", {"text": "x"}), ("plan_today", {}), ("set_goal", {"horizon": "week", "goal": "x"}), ("recommend", {})):
        matched = planning_intents.REGISTRY.match(planner._map_tool_to_command(tool, args))
        assert matched is not None and matched[0].risk.name == "LOW", tool


def test_decide_action_classifies_task_runner_everyday_steps_and_speech(monkeypatch):
    from nikki.agent import control

    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
    research_task = _t("r1", "research best mechanical keyboards")
    plan_confirm = decide.decide_action(research_task, allow_autonomous=False)
    assert plan_confirm.mode == "task" and plan_confirm.task_kind == "research"
    assert plan_confirm.requires_confirmation is True and plan_confirm.permission_ok is True

    plan_auto = decide.decide_action(research_task, allow_autonomous=True)
    assert plan_auto.mode == "task" and plan_auto.requires_confirmation is False

    # Interactive/file tasks always require confirmation even when allow_autonomous=True.
    tidy_task = _t("f1", "organize files in downloads")
    plan_tidy = decide.decide_action(tidy_task, allow_autonomous=True)
    assert plan_tidy.mode == "task" and plan_tidy.task_kind == "interactive" and plan_tidy.requires_confirmation is True

    # Denied permissions surface cleanly on ProactivePlan.
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (False, "browser_agent", "Web tasks off"))
    plan_denied = decide.decide_action(research_task, allow_autonomous=True)
    assert plan_denied.mode == "task" and plan_denied.permission_ok is False and plan_denied.requires_confirmation is True

    # Compound everyday commands map to multi-step everyday.run_steps.
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
    rec, step_plan = decide.recommend_action(
        [_t("s1", "help me plan today then what should i work on next", priority=tasks.HIGH)],
        TODAY,
        allow_autonomous=True,
    )
    assert rec is not None and step_plan is not None and step_plan.mode == "steps"
    assert len(step_plan.steps) == 2 and step_plan.requires_confirmation is False

    # Plain unmapped task stays speech-only.
    plain_plan = decide.decide_action("call mom about weekend dinner")
    assert plain_plan.mode == "speech" and plain_plan.requires_confirmation is False
