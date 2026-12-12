"""P7.2a: every trigger from seeded context, plus the cross-cutting rules."""
from datetime import date, datetime
from types import SimpleNamespace

from nikki.mind import triggers
from nikki.mind.suggestions import Suggestion, SuggestionLog
from nikki.mind.triggers import SuggestionContext, consider, pick

NOW = datetime(2026, 11, 12, 14, 50)


def _ctx(**kw):
    return SuggestionContext(now=kw.pop("now", NOW), **kw)


def _sit(**kw):
    base = dict(stuck_signals=(), observed=(), focus_state="focused", project="Nexus")
    base.update(kw)
    return SimpleNamespace(**base)


def test_debug_offer_needs_a_build_loop_not_just_any_stuck_signal():
    loop = _sit(stuck_signals=("the build failed 4 times in a row",))
    s = triggers.debug_offer(_ctx(situation=loop))
    assert s.kind == "debug_offer" and s.evidence == ("the build failed 4 times in a row",) and dict(s.extra)["project"] == "Nexus"
    assert triggers.debug_offer(_ctx(situation=_sit(stuck_signals=("20 files changed with no commit for about 7 hours",)))) is None
    assert triggers.debug_offer(_ctx(situation=None)) is None


def test_meeting_prep_only_when_soon_and_there_is_something_to_prep_with():
    meetings = [{"name": "Nexus standup", "start": "15:00", "end": "15:15"}]
    s = triggers.meeting_prep(_ctx(meetings=meetings, tracked_projects=["Nexus"]))
    assert s.text == "Nexus standup starts in 10 minutes. Want a quick prep?" and s.key == "Nexus standup@15:00"
    assert "mentions Nexus" in s.why and dict(s.extra) == {"meeting": "Nexus standup", "project": "Nexus"}
    by_task = triggers.meeting_prep(_ctx(meetings=meetings, open_task_texts=["write standup notes"]))
    assert by_task is not None and "open task" in by_task.why
    assert triggers.meeting_prep(_ctx(meetings=meetings)) is None
    far = [{"name": "Nexus sync", "start": "16:30", "end": "17:00"}]
    assert triggers.meeting_prep(_ctx(meetings=far, tracked_projects=["Nexus"])) is None
    started = [{"name": "Nexus sync", "start": "14:45", "end": "15:30"}]
    assert triggers.meeting_prep(_ctx(meetings=started, tracked_projects=["Nexus"])) is None
    assert triggers.meeting_prep(_ctx(meetings=[{"name": "Nexus", "all_day": True}], tracked_projects=["Nexus"])) is None


def test_reschedule_offer_late_in_the_day_with_unfinished_plan():
    ctx = _ctx(planned_unfinished=["a", "b", "c"], work_start=9.0, work_end=17.0)
    s = triggers.reschedule_offer(ctx)
    assert s.kind == "reschedule_offer" and "3 planned tasks" in s.text and "73% of your working day" in s.evidence[1]
    assert triggers.reschedule_offer(_ctx(planned_unfinished=["a"], work_start=9.0, work_end=17.0)) is None
    assert triggers.reschedule_offer(_ctx(now=datetime(2026, 11, 12, 11, 0), planned_unfinished=["a", "b"], work_start=9.0, work_end=17.0)) is None
    assert triggers.reschedule_offer(_ctx(now=datetime(2026, 11, 12, 19, 0), planned_unfinished=["a", "b"], work_start=9.0, work_end=17.0)) is None


def test_focus_offer_only_while_switching():
    s = triggers.focus_offer(_ctx(situation=_sit(focus_state="switching", observed=("switched apps about 15 times an hour lately",))))
    assert s.kind == "focus_offer" and s.evidence == ("switched apps about 15 times an hour lately",)
    assert triggers.focus_offer(_ctx(situation=_sit(focus_state="focused"))) is None


def test_milestone_nudge_needs_history_a_goal_and_a_quiet_stretch():
    ctx = _ctx(tracked_projects=["Nexus"], horizon_goals=["ship Nexus v2"], project_last_active={"Nexus": date(2026, 11, 8)})
    s = triggers.milestone_nudge(ctx)
    assert s.text == "Nexus has been quiet for 4 days and it's part of your goal. Want a status?"
    assert s.evidence[0] == "no Nexus activity since 2026-11-08" and dict(s.extra) == {"project": "Nexus"}
    assert triggers.milestone_nudge(_ctx(tracked_projects=["Nexus"], horizon_goals=["ship Nexus v2"], project_last_active={"Nexus": date(2026, 11, 11)})) is None
    assert triggers.milestone_nudge(_ctx(tracked_projects=["Nexus"], horizon_goals=["learn rust"], project_last_active={"Nexus": date(2026, 11, 1)})) is None
    assert triggers.milestone_nudge(_ctx(tracked_projects=["Nexus"], horizon_goals=["ship Nexus"], project_last_active={})) is None


def test_deep_focus_lets_only_a_stuck_build_through():
    sit = _sit(focus_state="deep", stuck_signals=("the build failed 3 times in a row",))
    ctx = _ctx(situation=sit, planned_unfinished=["a", "b"], work_start=9.0, work_end=17.0)
    assert [s.kind for s in consider(ctx)] == ["debug_offer"]
    calm = _ctx(situation=_sit(focus_state="deep"), planned_unfinished=["a", "b"], work_start=9.0, work_end=17.0)
    assert consider(calm) == []
    open_ctx = _ctx(situation=_sit(focus_state="focused"), planned_unfinished=["a", "b"], work_start=9.0, work_end=17.0)
    assert [s.kind for s in consider(open_ctx)] == ["reschedule_offer"]


def test_consider_orders_by_urgency():
    ctx = _ctx(
        situation=_sit(focus_state="switching", stuck_signals=("the build failed 3 times in a row",)),
        meetings=[{"name": "Nexus sync", "start": "15:00", "end": "15:30"}], tracked_projects=["Nexus"],
        planned_unfinished=["a", "b"], work_start=9.0, work_end=17.0,
    )
    assert [s.kind for s in consider(ctx)] == ["meeting_prep", "debug_offer", "reschedule_offer", "focus_offer"]


def test_pick_skips_what_the_log_blocks(tmp_path):
    log = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    a, b = Suggestion("meeting_prep", "a", 0.65), Suggestion("debug_offer", "b", 0.5)
    now = NOW.timestamp()
    assert pick([a, b], log, now) is a
    log.mute_kind("meeting_prep", now)
    assert pick([a, b], log, now) is b
    log.set_muted_all(True)
    assert pick([a, b], log, now) is None
    assert pick([], log, now) is None


def test_learning_next_needs_a_topic_free_time_and_nothing_practised_today():
    ctx = _ctx(now=datetime(2026, 11, 12, 16, 0), learning_topic="numpy", free_minutes_now=45, work_start=9.0, work_end=18.0)
    s = triggers.learning_next(ctx)
    assert s.kind == "learning_next" and s.text == "You have about 45 free minutes. Want a numpy exercise?"
    assert dict(s.extra) == {"topic": "numpy", "minutes": "45"} and "haven't practised today" in s.why
    assert triggers.command_for("learning_next", dict(s.extra)) == "give me an exercise on numpy for 45 minutes"
    assert triggers.learning_next(_ctx(now=ctx.now, learning_topic=None, free_minutes_now=45)) is None
    assert triggers.learning_next(_ctx(now=ctx.now, learning_topic="numpy", free_minutes_now=20)) is None
    assert triggers.learning_next(_ctx(now=ctx.now, learning_topic="numpy", free_minutes_now=45, learning_covered_today=True)) is None
    late = _ctx(now=datetime(2026, 11, 12, 22, 0), learning_topic="numpy", free_minutes_now=45, work_start=9.0)
    assert triggers.learning_next(late) is None
    assert dict(triggers.learning_next(_ctx(now=ctx.now, learning_topic="numpy", free_minutes_now=90)).extra)["minutes"] == "60"


def test_free_minutes_run_to_the_next_meeting_and_are_capped():
    now = datetime(2026, 11, 12, 14, 0)
    assert triggers._free_minutes(now, [{"name": "m", "start": "14:40", "end": "15:00"}], 18.0) == 40
    assert triggers._free_minutes(now, [], 18.0) == 90
    assert triggers._free_minutes(now, [{"name": "past", "start": "09:00", "end": "10:00"}], 14.5) == 30
    assert triggers._free_minutes(datetime(2026, 11, 12, 19, 0), [], 18.0) == 0


def test_research_and_tidy_triggers_and_mappings():
    ctx = _ctx(now=datetime(2026, 11, 12, 15, 0), research_goal="compare pytest plugins", free_minutes_now=30)
    r = triggers.research_offer(ctx)
    assert r is not None and r.kind == "research_offer" and r.action_kind == "task"
    assert r.task_goal == "compare pytest plugins" and r.task_type == "research" and r.requires_confirmation is True
    assert triggers.task_for("research_offer", dict(r.extra)) == ("compare pytest plugins", "research")
    assert triggers.command_for("research_offer", dict(r.extra)) == "web research: compare pytest plugins"
    assert triggers.research_offer(_ctx(now=ctx.now, research_goal="compare pytest plugins", free_minutes_now=10)) is None

    t = triggers.tidy_offer(_ctx(tidy_folder="Downloads", tidy_file_count=12))
    assert t is not None and t.kind == "tidy_offer" and t.action_kind == "task"
    assert triggers.task_for("tidy_offer", dict(t.extra)) == ("organize and tidy files in Downloads", "interactive")
    assert triggers.command_for("tidy_offer", dict(t.extra)) == "agent task: organize and tidy files in Downloads"
    assert triggers.tidy_offer(_ctx(tidy_folder="Downloads", tidy_file_count=3)) is None

    assert triggers.steps_for("focus_workflow", {"minutes": 30}) == [
        ("FOCUS_MODE", "focus mode"), ("TIMER_SET", "set a timer for 30 minutes"),
    ]
    assert triggers.steps_for("plan_workflow", {}) == [
        ("PLAN_TODAY_NOW", "help me plan today"), ("RECOMMEND_NEXT", "what should i work on next"),
    ]


def test_execute_suggestion_launches_everyday_steps_and_task_runner(tmp_path, monkeypatch):
    from nikki.agent import control, everyday
    from nikki.ai.threads import ThreadStore
    from nikki.core.bus import EventBus
    from nikki.core.orchestrator import CompanionOrchestrator
    from nikki.interaction import tts

    monkeypatch.setattr(tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "perform", lambda *_a, **_k: None)
    bus = EventBus()
    state = SimpleNamespace(muted=False, bus=bus, threads=ThreadStore())
    orch = CompanionOrchestrator(state=state, bus=bus)
    state.orchestrator = orch
    try:
        ran_steps = []
        monkeypatch.setattr(
            everyday, "run_steps",
            lambda st, steps, **kw: ran_steps.append((steps, kw.get("source"))) or [everyday.StepResult("A", c, "ok") for _, c in steps],
        )
        res = triggers.execute_suggestion(state, "plan_workflow", {}, confirmed=True)
        assert res["mode"] == "steps" and res["ok"] is True
        assert ran_steps[0][0] == [("PLAN_TODAY_NOW", "help me plan today"), ("RECOMMEND_NEXT", "what should i work on next")]

        started = []
        monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
        monkeypatch.setattr(control, "active_runner", lambda: None)
        monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: started.append((goal, kind)) or (True, "On it."))
        pending = triggers.execute_suggestion(state, "research_offer", {"goal": "compare uv and pip", "requires_confirm": True}, confirmed=False)
        assert pending["mode"] == "task" and pending["ok"] is False and started == []
        assert state.threads.active() is not None and state.threads.active().context["pending_goal"] == "compare uv and pip"
        state.threads.clear()

        ok_res = triggers.execute_suggestion(state, "research_offer", {"goal": "compare uv and pip"}, confirmed=True)
        assert ok_res["mode"] == "task" and ok_res["ok"] is True
        assert started == [("compare uv and pip", "research")]

        monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (False, "browser_agent", "Web tasks off"))
        denied = triggers.execute_suggestion(state, "research_offer", {"goal": "compare uv and pip"}, confirmed=True)
        assert denied["ok"] is False and len(started) == 1
    finally:
        orch.close()


def test_run_tick_respects_permissions_and_launches_autonomous_workflow(tmp_path, monkeypatch):
    from nikki.agent import control, everyday
    from nikki.ai.agenda import Agenda
    from nikki.core.bus import EventBus
    from nikki.mind import work_prefs
    from nikki.interaction import tts

    monkeypatch.setattr(tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(work_prefs, "load", lambda path=None: work_prefs.WorkPrefs(9.0, 18.0))
    monkeypatch.setattr("nikki.companion.meetings.all_today_agenda", lambda now=None: [])
    log = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    state = SimpleNamespace(
        muted=False, bus=EventBus(), agenda=Agenda(), suggestions=log,
        notes=None, plan_store=None, goals=None, projects=None, digests=None, situation=None,
        user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0),
    )

    auto_steps = Suggestion(
        "plan_workflow", "Want me to plan and pick next?", 0.7, ("midday check",),
        action_kind="steps",
        steps=(("PLAN_TODAY_NOW", "help me plan today"), ("RECOMMEND_NEXT", "what should i work on next")),
        autonomous=True, requires_confirmation=False,
    )
    monkeypatch.setattr(triggers, "consider", lambda ctx: [auto_steps])
    ran = []
    monkeypatch.setattr(
        everyday, "run_steps",
        lambda st, steps, **kw: ran.append(steps) or [everyday.StepResult(i, c, "ok") for i, c in steps],
    )
    # Quiet hours (3 AM) must hold autonomous launch and fall back to agenda rather than running silently.
    quiet_dt = datetime(2026, 11, 12, 3, 0)
    chosen_quiet = triggers.run_tick(state, quiet_dt)
    assert chosen_quiet is auto_steps and ran == [] and len(state.agenda.pending(quiet_dt.timestamp())) == 1

    # Daytime with clean guards launches autonomously and logs accepted.
    log.forget_all()
    day_dt = datetime(2026, 11, 12, 14, 0)
    chosen_day = triggers.run_tick(state, day_dt)
    assert chosen_day is auto_steps and len(ran) == 1
    rows = [r for r in log._rows if r["kind"] == "plan_workflow"]
    assert rows[-1]["outcome"] == "accepted"

    # Permission-gated task suggestion is filtered out when permission is denied.
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (False, "browser_agent", "Off"))
    denied_task = Suggestion("research_offer", "Research?", 0.8, ("open",), action_kind="task", task_goal="research rust")
    fallback = Suggestion("focus_offer", "Focus?", 0.4, ("switching",))
    monkeypatch.setattr(triggers, "consider", lambda ctx: [denied_task, fallback])
    log.forget_all()
    picked = triggers.run_tick(state, day_dt)
    assert picked is fallback


def test_propose_or_run_respects_restraint_guards_and_permissions(tmp_path, monkeypatch):
    from nikki.agent import control
    from nikki.ai.agenda import Agenda
    from nikki.interaction import tts

    monkeypatch.setattr(tts, "say", lambda *_a, **_k: None)
    log = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    state = SimpleNamespace(muted=False, agenda=Agenda(), suggestions=log)
    s = Suggestion(
        "research_offer", "Research Python?", 0.5, ("free time",),
        action_kind="task", task_goal="research python 3.13 features", task_type="research",
    )
    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (False, "browser_agent", "Off"))
    assert triggers.propose_or_run(state, s, datetime(2026, 11, 12, 14, 0))["status"] == "denied"

    monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
    assert triggers.propose_or_run(state, s, datetime(2026, 11, 12, 2, 0))["status"] == "held"
    res = triggers.propose_or_run(state, s, datetime(2026, 11, 12, 14, 0))
    assert res["status"] == "proposed" and len(state.agenda.pending(datetime(2026, 11, 12, 14, 0).timestamp())) == 1
    assert triggers.propose_or_run(state, s, datetime(2026, 11, 12, 14, 5))["status"] == "blocked"
