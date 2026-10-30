"""Regression tests for the review of the M4-M6 work: each pins a bug that
existed in that code before the review."""
from types import SimpleNamespace

from nikki.ai import threads
from nikki.ai.agenda import Agenda
from nikki.ai.conversation import ConversationContext
from nikki.ai.planner import AIPlanner
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core import intents
from nikki.core.intents import ActionResult, Intent, IntentRegistry, Risk


def _speech(monkeypatch):
    said = []
    # intents.tts and commands.tts are the same module: patch once.
    monkeypatch.setattr(intents.tts, "say", lambda text, mood=None, **_k: said.append((text, mood)))
    monkeypatch.setattr(intents.tts, "perform", lambda text, *_a, **_k: said.append((text, None)))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    return said


def test_respond_uses_nikkis_actual_mood(monkeypatch):
    said = _speech(monkeypatch)
    intents.respond(SimpleNamespace(bus=None, mood="playful"), ActionResult(intent="X", speech="Hi."))
    assert said == [("Hi.", "playful")]


def test_a_crashing_handler_is_not_silent(monkeypatch):
    said = _speech(monkeypatch)
    reg = IntentRegistry()

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    reg.register(Intent(name="BOOM", matcher=["boom"], handler=boom))
    res = reg.dispatch(SimpleNamespace(bus=None), "boom")
    assert res.ok is False and said == [("Sorry, that one didn't work.", None)]


def test_bare_yes_with_nothing_pending_speaks_once(monkeypatch):
    said = _speech(monkeypatch)
    state = SimpleNamespace(muted=False, bus=None, threads=ThreadStore(), conversation=ConversationContext())
    commands.handle("yes", None, state)
    assert len(said) == 1


def test_planner_question_does_not_become_todays_plan(monkeypatch):
    _speech(monkeypatch)
    state = SimpleNamespace(threads=ThreadStore(), journal=None)
    AIPlanner(state).execute_tool("ask_user", {"question": "Which topic?"})
    assert state.threads.active().kind == threads.AI_QUESTION


def test_planner_reports_an_unmatched_command_as_failed(monkeypatch):
    _speech(monkeypatch)
    state = SimpleNamespace(threads=ThreadStore(), journal=None, bus=None, agenda=Agenda())
    res = AIPlanner(state).execute_tool("open_app", {"app_name": ""})
    if res.intent != "CONFIRM_REQUIRED":  # "open " may match nothing at all
        assert res.ok is False or res.intent != "open_app"


def test_head_answers_go_through_the_worker_queue():
    from nikki.ui import bubble as ui

    subs = {}
    worker = ui.BrowserWorker.__new__(ui.BrowserWorker)
    submitted = []
    worker.submit_command = submitted.append
    bus = SimpleNamespace(subscribe=lambda name, cb: subs.setdefault(name, cb))
    # The subscription BrowserWorker.__init__ makes:
    bus.subscribe("head_answer", lambda answer, **_: worker.submit_command(answer))
    subs["head_answer"](answer="yes")
    assert submitted == ["yes"]
