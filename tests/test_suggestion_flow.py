"""P7.2b: tick -> agenda proposal -> thread -> answer -> logged outcome ->
restraint, plus the safety and explanation hooks."""
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai import threads
from nikki.ai.agenda import Agenda
from nikki.ai.threads import ThreadStore
from nikki.automation import commands, planning_intents
from nikki.companion.notes import NotesStore
from nikki.core import speech_arbiter
from nikki.core.bus import EventBus
from nikki.core.intents import Risk
from nikki.mind import day_plan, triggers, work_prefs
from nikki.mind.day_plan import PlanStore
from nikki.mind.suggestions import SuggestionLog
from nikki.mind.user_goals import GoalStore

AFTERNOON = datetime(2026, 11, 12, 14, 50)  # 73% through a 9-17 day


@pytest.fixture
def env(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(work_prefs, "load", lambda path=None: work_prefs.WorkPrefs(9.0, 17.0))
    monkeypatch.setattr("nikki.companion.meetings.all_today_agenda", lambda now=None: [])
    monkeypatch.setattr(planning_intents.meetings, "all_today_agenda", lambda now=None: [])
    bus = EventBus()
    log = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    log.subscribe_to(bus)
    store = ThreadStore()
    store.attach_bus(bus)
    notes = NotesStore(tmp_path / "n.json")
    plans = PlanStore(tmp_path / "p.json")
    state = SimpleNamespace(
        muted=False, bus=bus, agenda=Agenda(), threads=store, suggestions=log, notes=notes, plan_store=plans,
        goals=GoalStore(tmp_path / "g.json"), situation=None, digests=None, projects=None,
        user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0),
    )
    a, b = notes.add_todo("write report"), notes.add_todo("review pr")
    midnight = datetime.combine(AFTERNOON.date(), datetime.min.time())
    blocks = tuple(day_plan.Block(midnight, midnight, "task", t["text"], t["id"]) for t in (a, b))
    plans.save(day_plan.DayPlan(AFTERNOON.date(), blocks, (), 0))
    return SimpleNamespace(state=state, said=said, log=log, bus=bus)


def _deliver(state, now):
    """What the beat does: take the proposal, mark it shown, open its thread."""
    proposal = state.agenda.pending(now.timestamp())[0]
    state.agenda.delivered([proposal])
    state.suggestions.mark_shown(proposal.data["suggestion"], now.timestamp() + 1)
    kind, context = proposal.thread
    state.threads.open(kind, proposal.text, context)  # real clock: the store judges expiry by it
    return proposal


def test_tick_queues_one_suggestion_with_its_evidence_and_thread(env):
    chosen = triggers.run_tick(env.state, AFTERNOON)
    assert chosen.kind == "reschedule_offer"
    (proposal,) = env.state.agenda.pending(AFTERNOON.timestamp())
    assert proposal.source == "reschedule_offer" and proposal.urgency == 0.5
    assert proposal.thread[0] == threads.SUGGESTION and proposal.thread[1]["kind"] == "reschedule_offer"
    assert proposal.data["evidence"] == "2 planned tasks unfinished; 73% of your working day has passed"
    assert env.log.get(proposal.data["suggestion"])["outcome"] is None
    assert triggers.run_tick(env.state, AFTERNOON + timedelta(minutes=1)) is None  # nothing stacked within 20 minutes


def test_nothing_is_proposed_when_nothing_is_due_or_stores_are_missing(env):
    assert triggers.run_tick(env.state, datetime(2026, 11, 12, 10, 0)) is None
    assert triggers.run_tick(SimpleNamespace(), AFTERNOON) is None


def test_yes_runs_the_offer_and_records_accepted(env):
    triggers.run_tick(env.state, AFTERNOON)
    proposal = _deliver(env.state, AFTERNOON)
    assert commands._resolve_open_thread("yes please", env.state) is True
    assert env.log.get(proposal.data["suggestion"])["outcome"] == "accepted"
    assert env.said  # "help me plan today" ran and spoke
    assert env.state.plan_store.lines(date.today()) or any("plan" in s.lower() or "left" in s.lower() for s in env.said)


def test_no_later_and_unclear_answers(env):
    triggers.run_tick(env.state, AFTERNOON)
    proposal = _deliver(env.state, AFTERNOON)
    sid = proposal.data["suggestion"]
    assert commands._answer_suggestion("hmm what", "hmm what", env.state.threads.active(), env.state) is None
    thread = env.state.threads.take()
    assert commands._answer_suggestion("not now", "not now", thread, env.state) == "later"
    assert commands._answer_suggestion("no thanks", "no thanks", thread, env.state) == "no"
    env.state.threads.finish(thread, "later")
    assert env.log.get(sid)["outcome"] == "snoozed"


def _plan_for(env, day):
    midnight = datetime.combine(day.date(), datetime.min.time())
    blocks = tuple(day_plan.Block(midnight, midnight, "task", t["text"], t["id"]) for t in env.state.notes.pending_todos())
    env.state.plan_store.save(day_plan.DayPlan(day.date(), blocks, (), 0))


def _offer_and_decline(env, day):
    _plan_for(env, day)
    assert triggers.run_tick(env.state, day) is not None, day
    _deliver(env.state, day)
    commands._resolve_open_thread("no", env.state)


def test_repeated_dismissals_quiet_a_kind_then_it_may_return(env):
    days = [AFTERNOON + timedelta(days=i, minutes=i) for i in range(3)]  # a minute apart so each is past the 24 h wait
    _offer_and_decline(env, days[0])
    _offer_and_decline(env, days[1])  # two in a row: 24 h of quiet, long over by the next day
    assert env.log.outcomes("reschedule_offer") == ["dismissed", "dismissed"]
    _offer_and_decline(env, days[2])  # three in a row: now 72 h
    day4 = AFTERNOON + timedelta(days=3, minutes=3)
    _plan_for(env, day4)
    assert env.log.blocked("reschedule_offer", day4.timestamp()) == "restraint"
    assert triggers.run_tick(env.state, day4) is None
    day6 = AFTERNOON + timedelta(days=5, minutes=5)
    _plan_for(env, day6)
    assert triggers.run_tick(env.state, day6) is not None  # 72 h later it may ask again


def test_ignored_offers_count_the_same_as_dismissed(env):
    triggers.run_tick(env.state, AFTERNOON)
    proposal = _deliver(env.state, AFTERNOON)
    env.state.threads.active(now=time.time() + 3600)  # the thread expires unanswered
    assert env.log.get(proposal.data["suggestion"])["outcome"] == "ignored"


def test_why_did_you_suggest_that_uses_the_evidence(env):
    triggers.run_tick(env.state, AFTERNOON)
    proposal = env.state.agenda.pending(AFTERNOON.timestamp())[0]
    cause = speech_arbiter.agenda_cause([proposal], AFTERNOON.timestamp())
    assert cause == "I suggested that because 2 planned tasks unfinished; 73% of your working day has passed."
    plain = SimpleNamespace(source="break_offer", data={}, created_at=0.0)
    assert speech_arbiter.agenda_cause([plain], 1.0).startswith("I suggested a break")  # other sources unchanged


def test_meeting_prep_speaks_tasks_decision_and_lesson(env):
    env.state.notes.add_todo("write nexus agenda")
    env.state.semantic_memory = SimpleNamespace(facts=lambda subject="user": [
        {"predicate": "decision", "value": "use sqlite for Nexus"}, {"predicate": "lesson", "value": "pin the dll for Nexus"}])
    text = triggers.prep_text(env.state, "Nexus standup", "Nexus")
    assert text.startswith("For Nexus standup. Open tasks: write nexus agenda.")
    assert "Your last decision on Nexus: use sqlite for Nexus." in text and "A lesson to remember: pin the dll for Nexus." in text
    assert "starting fresh" in triggers.prep_text(SimpleNamespace(notes=None), "Offsite", None)


def test_command_for_each_kind():
    assert triggers.command_for("debug_offer", {"project": "Nexus"}) == "add investigate the failing build in Nexus to my to-do list"
    assert triggers.command_for("debug_offer", {}) == "add investigate the failing build to my to-do list"
    assert triggers.command_for("reschedule_offer", {}) == "help me plan today"
    assert triggers.command_for("focus_offer", {}) == "focus mode"
    assert triggers.command_for("milestone_nudge", {"project": "Nexus"}) == "where is Nexus at"
    assert triggers.command_for("milestone_nudge", {}) is None and triggers.command_for("meeting_prep", {}) is None


def test_suggested_actions_keep_the_registry_risk_tiers(env, monkeypatch):
    ran = []
    monkeypatch.setattr(commands.REGISTRY, "dispatch", lambda state, text, **kw: ran.append(text))
    fake = lambda risk: (SimpleNamespace(risk=risk, description="do a thing", name="X", confirm_prompt=None), {})
    monkeypatch.setattr(commands.REGISTRY, "match", lambda text: fake(Risk.LOW))
    commands._run_suggested(env.state, "a command")
    assert ran == ["a command"]
    monkeypatch.setattr(commands.REGISTRY, "match", lambda text: fake(Risk.MEDIUM))
    commands._run_suggested(env.state, "another")
    assert ran == ["a command"] and env.state.threads.active().kind == threads.CONFIRM  # asked first
    env.state.threads.clear()
    monkeypatch.setattr(commands.REGISTRY, "match", lambda text: fake(Risk.HIGH))
    commands._run_suggested(env.state, "scary")
    assert ran == ["a command"] and env.said[-1] == "I can't do that one myself."
    monkeypatch.setattr(commands.REGISTRY, "match", lambda text: None)
    commands._run_suggested(env.state, "unknown")  # silently nothing


def test_beat_marks_a_delivered_suggestion_shown(env):
    from nikki.ui import ui_agenda  # noqa: F401  (module under test)
    from tests.test_agenda_wiring import _bubble

    b = _bubble(suggestions=env.log, bus=env.bus)
    from nikki.mind.suggestions import Suggestion

    sid = env.log.record_proposed(Suggestion("focus_offer", "Want focus?", 0.5, ("lots of switching",)))
    b.worker.state.agenda.propose("focus_offer", "Want focus?", 0.5, 1200, data={"suggestion": sid, "evidence": "x", "kind": "focus_offer"},
                                  thread=(threads.SUGGESTION, {"suggestion": sid, "kind": "focus_offer"}))
    b._run_agenda()
    assert b.spoken == ["Want focus?"] and env.log.get(sid)["shown_at"] is not None
    assert b.worker.state.threads.active().context["suggestion"] == sid


def _reactions_bubble(env):
    from nikki.ui import bubble as ui

    b = ui.Bubble.__new__(ui.Bubble)
    b.worker = SimpleNamespace(state=env.state)
    return b


def test_break_offer_is_logged_with_evidence_and_still_asks_the_break_question(env):
    b = _reactions_bubble(env)
    b._on_break_suggested(minutes=180)
    (proposal,) = env.state.agenda.pending()
    assert proposal.source == "break_offer" and proposal.thread[0] == threads.BREAK_OFFER
    sid = proposal.thread[1]["suggestion"]
    assert proposal.data["evidence"] == "you have been working for about 3.0 hours without a break"
    assert speech_arbiter.agenda_cause([proposal], 1.0) == "I suggested that because you have been working for about 3.0 hours without a break."
    env.state.agenda.delivered([proposal])
    env.log.mark_shown(sid)
    thread = env.state.threads.open(*proposal.thread[:1], "q", proposal.thread[1])
    env.state.threads.finish(env.state.threads.take(), "yes")
    assert env.log.get(sid)["outcome"] == "accepted"


def test_break_offers_back_off_after_two_declines_and_respect_mutes(env):
    b = _reactions_bubble(env)
    for _ in range(2):
        b._on_break_suggested(minutes=90)
        proposal = env.state.agenda.pending()[0]
        env.state.agenda.delivered([proposal])
        sid = proposal.thread[1]["suggestion"]
        env.log.mark_shown(sid, time.time() - 2 * 3600)
        env.log.record_outcome(sid, "dismissed")
        env.log._find(sid)["proposed_at"] = time.time() - 3 * 3600  # past the 1 h gap; only restraint is left
    b._on_break_suggested(minutes=90)
    assert env.state.agenda.pending() == [] and env.log.blocked("break_offer") == "restraint"
    env.log.set_muted_all(False)


def test_long_session_keeps_its_approach_gesture_and_a_plain_state_still_works(env):
    b = _reactions_bubble(env)
    b._on_long_session(hours=6)
    (proposal,) = env.state.agenda.pending()
    assert proposal.gesture == "approach" and proposal.data["kind"] == "long_session"
    plain = SimpleNamespace(agenda=Agenda())  # no suggestion log: exactly the old behaviour
    assert triggers.propose_logged(plain, "break_offer", "Want a break?", 0.6, 1200.0, "x", threads.BREAK_OFFER) is True
    only = plain.agenda.pending()[0]
    assert only.data == {} and only.thread == (threads.BREAK_OFFER, {})
    assert triggers.propose_logged(SimpleNamespace(), "break_offer", "t", 0.6, 1.0, "x", threads.BREAK_OFFER) is False
