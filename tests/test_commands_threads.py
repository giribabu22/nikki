"""Tests for how commands.handle() answers the questions Nikki asked (M1
open threads): the next utterance is the answer when it is one, and moves
on -- closing the question -- when it isn't."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from nikki.ai import threads
from nikki.ai.agenda import Agenda
from nikki.ai.conversation import ConversationContext
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.companion import reminders


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))

    def named(self, name):
        return [payload for event, payload in self.events if event == name]


@pytest.fixture
def env(monkeypatch, tmp_path):
    said = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_k: said.append(text))
    import nikki.core.config as cfg

    monkeypatch.setattr(cfg, "HOME_LOCATION", "")
    weather = []
    monkeypatch.setattr(commands.info, "weather", lambda place: weather.append(place))
    events = []
    snoozed = []
    bus = _Bus()
    store = ThreadStore()
    store.attach_bus(bus)
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        conversation=ConversationContext(),
        threads=store,
        semantic_memory=SemanticMemoryStore(path=tmp_path / "facts.json"),
        needs=SimpleNamespace(apply_event=events.append),
        session=SimpleNamespace(reset=lambda: events.append("session_reset")),
        reminders=SimpleNamespace(add=lambda what, due: snoozed.append((what, due))),
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
        agenda=Agenda(),
    )
    return SimpleNamespace(state=state, said=said, weather=weather, events=events, snoozed=snoozed, bus=bus)


def _closed(env):
    return env.bus.named("thread_closed")


@pytest.mark.usefixtures("network_lookup_permission")
def test_weather_without_a_place_asks_and_the_next_tap_answers(env):
    commands.handle("what's the weather today", None, env.state)
    assert env.said == ["Weather where? Tell me a city."]
    assert env.state.threads.active().kind == threads.WEATHER_PLACE

    commands.handle("Hyderabad", None, env.state)
    assert env.weather == ["Hyderabad"]
    assert env.state.threads.active() is None
    assert _closed(env) == [{"thread": threads.WEATHER_PLACE, "outcome": "answered"}]


@pytest.mark.usefixtures("network_lookup_permission")
def test_a_remembered_home_skips_the_question(env):
    env.state.semantic_memory.remember("lives_in", "Pune")
    commands.handle("what's the weather today", None, env.state)
    assert env.weather == ["Pune"]
    assert env.state.threads.active() is None


@pytest.mark.usefixtures("network_lookup_permission")
def test_remember_that_i_live_in_feeds_the_weather_question(env):
    commands.handle("remember that I live in Chennai", None, env.state)
    commands.handle("what's the weather today", None, env.state)
    assert env.weather == ["Chennai"]


@pytest.mark.usefixtures("network_lookup_permission")
def test_a_new_request_instead_of_an_answer_moves_on(env, monkeypatch):
    told_time = []
    monkeypatch.setattr(commands.system_control, "say_current_time", lambda: told_time.append(1))
    commands.handle("what's the weather today", None, env.state)
    commands.handle("what time is it", None, env.state)
    assert env.weather == []
    assert told_time == [1]
    assert _closed(env) == [{"thread": threads.WEATHER_PLACE, "outcome": "ignored"}]


@pytest.mark.usefixtures("network_lookup_permission")
def test_never_mind_drops_the_question(env):
    commands.handle("what's the weather today", None, env.state)
    commands.handle("never mind", None, env.state)
    assert env.said[-1] == "Okay, never mind."
    assert env.weather == []
    assert _closed(env) == [{"thread": threads.WEATHER_PLACE, "outcome": "cancelled"}]


def test_yes_to_a_break_offer_takes_the_break(env):
    env.state.threads.open(threads.BREAK_OFFER, "Want to take a quick stretch or water break?")
    commands.handle("yeah sure", None, env.state)
    assert env.events == ["took_break", "session_reset"]
    assert {"intent": "took_break", "detail": "", "ok": True} in env.bus.named("action_done")


def test_no_to_a_break_offer(env):
    env.state.threads.open(threads.BREAK_OFFER, "Want to take a quick stretch or water break?")
    commands.handle("not now", None, env.state)
    assert env.events == []
    assert env.said == ["Okay, I'll check in again later."]


def test_ignoring_a_break_offer_runs_the_new_request(env, monkeypatch):
    monkeypatch.setattr(commands.jokes, "random_joke", lambda: "A joke.")
    env.state.threads.open(threads.BREAK_OFFER, "Want to take a quick stretch or water break?")
    commands.handle("tell me a joke", None, env.state)
    assert env.said == ["A joke."]
    assert env.events == []


def test_briefing_opens_the_plan_question(env, monkeypatch):
    monkeypatch.setattr(commands.daily, "morning_briefing", lambda _s: "That's your briefing. What are we starting with?")
    commands.handle("brief me", None, env.state)
    assert env.state.threads.active().kind == threads.PLAN_TODAY


def test_the_plan_answer_is_recorded(env):
    env.state.threads.open(threads.PLAN_TODAY, "What are we starting with?")
    commands.handle("the auth bug", None, env.state)
    assert {"intent": "plan_today", "detail": "the auth bug", "ok": True} in env.bus.named("action_done")


def test_a_command_as_the_plan_answer_just_runs(env, monkeypatch):
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda _t: False)
    opened = []
    monkeypatch.setattr(commands.app_launcher, "open_app", lambda target: opened.append(target) or True)
    env.state.threads.open(threads.PLAN_TODAY, "What are we starting with?")
    commands.handle("open vs code", None, env.state)
    assert opened == ["vs code"]


def test_a_due_reminder_is_proposed_with_its_ack_question(env):
    reminders.propose(env.state, "stretch")
    assert env.said == []
    assert env.bus.named("reminder_fired") == [{"what": "stretch"}]
    (proposal,) = env.state.agenda.pending()
    assert proposal.text == "Reminder: stretch."
    assert proposal.thread == (threads.REMINDER_ACK, {"what": "stretch"})


def _reminder_said(env, what):
    """What ui_agenda does when the reminder is finally spoken: open its
    question, then say it."""
    env.state.threads.open(threads.REMINDER_ACK, f"Reminder: {what}.", {"what": what})


def test_done_acknowledges_the_reminder(env):
    _reminder_said(env, "stretch")
    commands.handle("done", None, env.state)
    assert {"intent": "reminder_done", "detail": "stretch", "ok": True} in env.bus.named("action_done")
    assert env.snoozed == []


def test_later_snoozes_that_exact_reminder(env):
    _reminder_said(env, "stretch")
    commands.handle("in 20 minutes", None, env.state)
    assert env.snoozed == [("stretch", timedelta(minutes=20))]
    assert env.said[-1] == "Okay, I'll remind you to stretch again in 20 minutes."


def test_plain_later_defaults_to_ten_minutes(env):
    _reminder_said(env, "drink water")
    commands.handle("later", None, env.state)
    assert env.snoozed == [("drink water", timedelta(minutes=10))]


def test_bye_drops_open_questions(env, monkeypatch):
    env.state.threads.open(threads.BREAK_OFFER, "Want a break?")
    commands.handle("bye", None, env.state)
    assert env.state.threads.active() is None
    assert env.state.muted is True


def test_confirm_with_router_remaining_steps_resumes_on_yes_and_clears_on_no(env, monkeypatch):
    from nikki.ai import request_router

    continued = []
    monkeypatch.setattr(
        request_router,
        "continue_plan",
        lambda st, steps, browser=None, source="voice": continued.append((steps, browser, source)) or True,
    )
    opened = []
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda _t: False)
    monkeypatch.setattr(commands.app_launcher, "open_app", lambda target: opened.append(target) or True)

    remaining = [
        {"action": "run", "intent": "NOTE_ADD", "command": "note this down check logs", "tool": "add_note", "args": {"text": "check logs"}},
    ]
    env.state.threads.open(
        threads.CONFIRM,
        "Do you want me to open an app?",
        context={
            "pending_intent": "OPEN_APP",
            "text": "open notepad",
            "source": "voice",
            "match_info": {},
            "remaining_steps": list(remaining),
        },
    )

    commands.handle("yes", None, env.state)
    assert opened == ["notepad"]
    assert continued == [(remaining, None, "voice")]
    assert env.state.threads.active() is None

    # Declining clears remaining_steps without calling continue_plan again
    continued.clear()
    opened.clear()
    ctx_no = {
        "pending_intent": "OPEN_APP",
        "text": "open notepad",
        "source": "voice",
        "match_info": {},
        "remaining_steps": list(remaining),
    }
    env.state.threads.open(threads.CONFIRM, "Do you want me to open an app?", context=ctx_no)
    opened_thread = env.state.threads.active()
    commands.handle("no", None, env.state)
    assert opened == []
    assert continued == []
    assert "remaining_steps" not in opened_thread.context
    assert env.state.threads.active() is None


def test_confirm_cancel_clears_remaining_steps_without_running(env, monkeypatch):
    from nikki.ai import request_router

    called = []
    monkeypatch.setattr(request_router, "continue_plan", lambda *a, **k: called.append(a) or True)
    ctx = {
        "pending_intent": "OPEN_APP",
        "text": "open notepad",
        "source": "voice",
        "match_info": {},
        "remaining_steps": [{"action": "run", "intent": "NOTE_ADD", "command": "note this down x"}],
    }
    env.state.threads.open(threads.CONFIRM, "Should I open notepad?", context=ctx)
    opened_thread = env.state.threads.active()
    commands.handle("never mind", None, env.state)
    assert called == []
    assert "remaining_steps" not in opened_thread.context
    assert env.state.threads.active() is None


def test_confirm_runs_paused_run_task_directly_and_continues_plan(env, monkeypatch):
    from nikki.agent import control as agent_control
    from nikki.ai import request_router

    started = []
    monkeypatch.setattr(
        agent_control,
        "start",
        lambda st, goal, kind=None: started.append((goal, kind)) or (True, "On it."),
    )
    continued = []
    monkeypatch.setattr(
        request_router,
        "continue_plan",
        lambda st, steps, browser=None, source="voice": continued.append(steps) or True,
    )

    remaining = [{"action": "run", "intent": "TODO_ADD", "command": "add call sam to my to-do list"}]
    env.state.threads.open(
        threads.CONFIRM,
        "Do you want me to start that as a task?",
        context={
            "pending_intent": "AGENT_TASK",
            "tool": "run_task",
            "args": {"goal": "find hotels in Goa", "kind": "research"},
            "text": "web research: find hotels in Goa",
            "source": "voice",
            "match_info": {"goal": "find hotels in Goa", "kind": "research"},
            "remaining_steps": list(remaining),
        },
    )

    commands.handle("yes", None, env.state)
    assert started == [("find hotels in Goa", "research")]
    assert continued == [remaining]
    assert env.state.threads.active() is None


def test_suggestion_steps_or_task_accept_delegates_to_execute_suggestion(env, monkeypatch):
    from nikki.mind import triggers

    executed = []
    monkeypatch.setattr(
        triggers,
        "execute_suggestion",
        lambda st, kind, context=None, **kw: executed.append((kind, context, kw)) or {"ok": True},
    )

    ctx_steps = {
        "kind": "focus_workflow",
        "action_kind": "steps",
        "steps": [["FOCUS_MODE", "focus mode"], ["DAY_VIEW_SHOW", "open day view"]],
    }
    env.state.threads.open(threads.SUGGESTION, "Want me to start focus mode and open your day view?", context=ctx_steps)
    commands.handle("yes", None, env.state)
    assert len(executed) == 1
    assert executed[0][0] == "focus_workflow"
    assert executed[0][2]["confirmed"] is True

    executed.clear()
    ctx_task = {
        "kind": "research_offer",
        "action_kind": "task",
        "task_goal": "compare noise cancelling headphones",
        "task_type": "research",
    }
    env.state.threads.open(threads.SUGGESTION, "Want me to research that?", context=ctx_task)
    commands.handle("yes", None, env.state)
    assert len(executed) == 1
    assert executed[0][0] == "research_offer"
    assert executed[0][2]["confirmed"] is True


def test_multi_word_answers_resolve_free_text_threads(env, monkeypatch):
    from nikki.companion.notes import NotesStore

    env.state.notes = NotesStore(path=env.state.semantic_memory._path.with_name("notes.json"))
    recorded_episodes = []
    env.state.episodic_memory = SimpleNamespace(
        record=lambda kind, text, importance=0.5: recorded_episodes.append((kind, text, importance))
    )

    env.state.threads.open(threads.PLAN_TODAY, "What are we starting with?")
    commands.handle("I want to finish the auth bug and write tests", None, env.state)
    assert {"intent": "plan_today", "detail": "I want to finish the auth bug and write tests", "ok": True} in env.bus.named("action_done")
    assert _closed(env)[-1] == {"thread": threads.PLAN_TODAY, "outcome": "answered"}

    env.state.threads.open(threads.MEETING_CHECKIN, "How did your standup go?", {"meeting": "standup"})
    commands.handle("It went well we decided to ship on Friday", None, env.state)
    assert recorded_episodes == [("meeting", "after standup you said: It went well we decided to ship on Friday", 0.5)]
    assert _closed(env)[-1]["outcome"] == "answered"

    env.state.threads.open(threads.NOTE_CAPTURE, "What should I note down?")
    commands.handle("how to deploy the new service safely without downtime", None, env.state)
    assert [n["text"] for n in env.state.notes.notes()] == ["how to deploy the new service safely without downtime"]
    assert _closed(env)[-1]["outcome"] == "captured"

    env.state.threads.open(threads.TODO_CAPTURE, "What should I add to your to-do list?")
    commands.handle("finish the database migration and write unit tests for auth", None, env.state)
    assert [t["text"] for t in env.state.notes.pending_todos()] == ["finish the database migration and write unit tests for auth"]
    assert _closed(env)[-1]["outcome"] == "captured"

    env.state.threads.open(threads.WEATHER_PLACE, "Weather where? Tell me a city.")
    commands.handle("San Francisco Bay Area in California", None, env.state)
    assert env.weather == ["San Francisco Bay Area in California"]
    assert _closed(env)[-1]["outcome"] == "answered"


def test_weekly_review_ai_question_handles_keep_drop_change_and_commands(env, monkeypatch):
    from nikki.mind.user_goals import GoalStore

    env.state.goals = GoalStore(path=env.state.semantic_memory._path.with_name("goals.json"))
    env.state.goals.set("week", "ship the voice pipeline")

    env.state.threads.open(threads.AI_QUESTION, "Do you want to keep, change or drop this week's goals?", {"source": "weekly_review"})
    commands.handle("sounds good", None, env.state)
    assert [g.text for g in env.state.goals.active("week")] == ["ship the voice pipeline"]
    assert _closed(env)[-1]["outcome"] == "answered"

    env.state.threads.open(threads.AI_QUESTION, "Do you want to keep, change or drop this week's goals?", {"source": "weekly_review"})
    commands.handle("change", None, env.state)
    assert env.state.threads.active() is not None
    assert env.state.threads.active().context.get("source") == "weekly_review_change"
    commands.handle("finish the auth tests", None, env.state)
    assert [g.text for g in env.state.goals.active("week")] == ["finish the auth tests"]
    assert _closed(env)[-1]["outcome"] == "answered"

    env.state.threads.open(threads.AI_QUESTION, "Do you want to keep, change or drop this week's goals?", {"source": "weekly_review"})
    commands.handle("drop them", None, env.state)
    assert env.state.goals.active("week") == []
    assert _closed(env)[-1]["outcome"] == "answered"

    told_time = []
    monkeypatch.setattr(commands.system_control, "say_current_time", lambda: told_time.append(1))
    env.state.threads.open(threads.AI_QUESTION, "Do you want to keep, change or drop this week's goals?", {"source": "weekly_review"})
    commands.handle("what time is it", None, env.state)
    assert told_time == [1]
    assert _closed(env)[-1]["outcome"] == "ignored"


def test_generic_ai_question_and_conversational_ok_do_not_drop_thread(env, monkeypatch):
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    monkeypatch.setattr(commands, "AI_TOOLS", True)
    planned = []
    monkeypatch.setattr(commands, "_plan_with_tools", lambda st, prompt, hist, browser=None: planned.append(prompt) or True)
    continued = []
    from nikki.ai import request_router
    monkeypatch.setattr(request_router, "continue_plan", lambda st, steps, browser=None, source="voice": continued.append(steps) or True)

    remaining = [{"action": "run", "intent": "NOTE_ADD", "command": "note this down ok"}]
    env.state.threads.open(
        threads.AI_QUESTION,
        "Does that sound good?",
        context={"source": "ai_planner", "remaining_steps": list(remaining)},
    )
    commands.handle("sounds good", None, env.state)
    assert planned == ["sounds good"]
    assert continued == [remaining]
    assert _closed(env)[-1]["outcome"] == "answered"

    monkeypatch.setattr(commands.llm, "available", lambda: False)
    env.state.threads.open(threads.AI_QUESTION, "Which framework do you prefer?", context={"source": "chat"})
    commands.handle("ok", None, env.state)
    assert _closed(env)[-1]["outcome"] == "answered"


def test_break_offer_snoozes_on_later_and_in_minutes(env):
    env.state.threads.open(threads.BREAK_OFFER, "Want a quick stretch?")
    commands.handle("later", None, env.state)
    assert env.snoozed[-1] == ("take a break", timedelta(minutes=10))
    assert _closed(env)[-1] == {"thread": threads.BREAK_OFFER, "outcome": "later"}

    env.state.threads.open(threads.BREAK_OFFER, "Want a quick stretch?")
    commands.handle("maybe in 15 minutes", None, env.state)
    assert env.snoozed[-1] == ("take a break", timedelta(minutes=15))
    assert _closed(env)[-1] == {"thread": threads.BREAK_OFFER, "outcome": "later"}


def test_task_strike_forget_it_drops_task_instead_of_cancelling(env):
    from nikki.companion.notes import NotesStore

    env.state.notes = NotesStore(path=env.state.semantic_memory._path.with_name("notes.json"))
    item = env.state.notes.add_todo("stubborn task", estimate_min=30)
    env.state.threads.open(threads.TASK_STRIKE, "Should I drop, shrink, or keep it?", {"task": item["id"]})
    commands.handle("forget it", None, env.state)
    assert env.state.notes.pending_todos() == []
    assert _closed(env)[-1]["thread"] == threads.TASK_STRIKE
    assert _closed(env)[-1]["outcome"] == "drop"

    item2 = env.state.notes.add_todo("another task", estimate_min=30)
    env.state.threads.open(threads.TASK_STRIKE, "Should I drop, shrink, or keep it?", {"task": item2["id"]})
    commands.handle("never mind", None, env.state)
    assert len(env.state.notes.pending_todos()) == 1
    assert _closed(env)[-1]["thread"] == threads.TASK_STRIKE
    assert _closed(env)[-1]["outcome"] == "cancelled"


def test_confirm_stops_reopening_on_new_command_or_repeated_unclear(env, monkeypatch):
    told_time = []
    monkeypatch.setattr(commands.system_control, "say_current_time", lambda: told_time.append(1))
    env.state.threads.open(threads.CONFIRM, "Should I open notepad?", {"pending_intent": "OPEN_APP", "text": "open notepad"})
    commands.handle("what time is it", None, env.state)
    assert told_time == [1]
    assert env.state.threads.active() is None
    assert _closed(env)[-1]["thread"] == threads.CONFIRM
    assert _closed(env)[-1]["outcome"] == "ignored"

    monkeypatch.setattr(commands.llm, "available", lambda: False)
    monkeypatch.setattr(commands, "_report_offline", lambda *_a, **_k: None)
    env.state.threads.open(threads.CONFIRM, "Should I open notepad?", {"pending_intent": "OPEN_APP", "text": "open notepad"})
    commands.handle("maybe", None, env.state)
    assert env.state.threads.active() is not None
    commands.handle("maybe", None, env.state)
    assert env.state.threads.active() is None


def test_evening_routine_suggestion_yes_runs_plan_today(env, monkeypatch):
    from nikki.ai import routine

    plan = routine.routine_plan_for("evening")
    env.state.threads.open(plan.helper_thread, plan.helper_thread_ctx["question"], dict(plan.helper_thread_ctx))
    dispatched = []
    monkeypatch.setattr(commands.REGISTRY, "dispatch", lambda st, cmd, source="voice", **_k: dispatched.append((cmd, source)))
    commands.handle("yes", None, env.state)
    assert dispatched == [("help me plan today", "suggestion")]


def test_confirm_intent_expects_aligned_with_thread_kinds(env):
    from nikki.core.intents import REGISTRY

    env.state.threads.open(threads.AI_QUESTION, "What is your goal?")
    res = REGISTRY.dispatch(env.state, "yes")
    assert res.intent == "CONFIRM"
    assert env.state.threads.active() is not None and env.state.threads.active().kind == threads.AI_QUESTION


def test_forget_today_and_mark_chatted_today_hooks(env, monkeypatch):
    from nikki.core.intents import REGISTRY

    history_cleared = []
    monkeypatch.setattr(commands.history, "forget_today", lambda: history_cleared.append(1) or 2, raising=False)
    env.state.episodic_memory = SimpleNamespace(forget_today=lambda: 0)
    env.state.journal = SimpleNamespace(forget_today=lambda: 0)
    REGISTRY.dispatch(env.state, "forget today")
    assert history_cleared == []
    commands.handle("yes", None, env.state)
    assert history_cleared == [1]

    events = []
    monkeypatch.setattr(commands.daily, "mark_chatted_today", lambda st: events.append(("mark", st)), raising=False)
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    monkeypatch.setattr(commands, "AI_TOOLS", False)
    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda prompt, ctx, hist: events.append(("reply", prompt)) or iter([("Hey there!", "happy")]),
    )
    monkeypatch.setattr(commands.llm, "build_context", lambda st, **_k: {})
    commands.handle("hey nikki", None, env.state)
    assert events == [("reply", "hey nikki"), ("mark", env.state)]
