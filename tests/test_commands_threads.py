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


def test_weather_without_a_place_asks_and_the_next_tap_answers(env):
    commands.handle("what's the weather today", None, env.state)
    assert env.said == ["Weather where? Tell me a city."]
    assert env.state.threads.active().kind == threads.WEATHER_PLACE

    commands.handle("Hyderabad", None, env.state)
    assert env.weather == ["Hyderabad"]
    assert env.state.threads.active() is None
    assert _closed(env) == [{"thread": threads.WEATHER_PLACE, "outcome": "answered"}]


def test_a_remembered_home_skips_the_question(env):
    env.state.semantic_memory.remember("lives_in", "Pune")
    commands.handle("what's the weather today", None, env.state)
    assert env.weather == ["Pune"]
    assert env.state.threads.active() is None


def test_remember_that_i_live_in_feeds_the_weather_question(env):
    commands.handle("remember that I live in Chennai", None, env.state)
    commands.handle("what's the weather today", None, env.state)
    assert env.weather == ["Chennai"]


def test_a_new_request_instead_of_an_answer_moves_on(env, monkeypatch):
    told_time = []
    monkeypatch.setattr(commands.system_control, "say_current_time", lambda: told_time.append(1))
    commands.handle("what's the weather today", None, env.state)
    commands.handle("what time is it", None, env.state)
    assert env.weather == []
    assert told_time == [1]
    assert _closed(env) == [{"thread": threads.WEATHER_PLACE, "outcome": "ignored"}]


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
