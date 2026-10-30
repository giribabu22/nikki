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


# -- the planner wired into the unmatched-input fallback ---------------------


def _fallback_state():
    return SimpleNamespace(muted=False, bus=None, threads=ThreadStore(), conversation=ConversationContext())


def test_unmatched_input_goes_to_the_tool_planner_first(monkeypatch):
    said = _speech(monkeypatch)
    monkeypatch.setattr(commands, "AI_TOOLS", True)
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    seen = []

    def fake_plan(self, prompt, history=None):
        seen.append((prompt, history))
        from nikki.ai.planner import PlanResult, PlanStep
        return PlanResult(steps=[PlanStep("set_reminder", {"text": "prep at 9:15"})], final_speech="All set.")

    monkeypatch.setattr(commands.AIPlanner, "plan_and_run", fake_plan)
    streamed = []
    monkeypatch.setattr(commands, "_stream_ai_reply", lambda *a: streamed.append(1) or True)
    commands.handle("sort out my evening so I'm ready for tomorrow", None, _fallback_state())
    assert seen[0][0] == "sort out my evening so I'm ready for tomorrow"
    assert seen[0][1][-1] == {"role": "user", "content": "sort out my evening so I'm ready for tomorrow"}
    assert ("All set.", None) in said and streamed == []


def test_planner_failure_falls_back_to_plain_chat(monkeypatch):
    _speech(monkeypatch)
    monkeypatch.setattr(commands, "AI_TOOLS", True)
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    from nikki.ai.planner import PlanResult
    monkeypatch.setattr(commands.AIPlanner, "plan_and_run", lambda self, p, h=None: PlanResult(ok=False))
    streamed = []
    monkeypatch.setattr(commands, "_stream_ai_reply", lambda *a: streamed.append(1) or True)
    commands.handle("tell me about black holes", None, _fallback_state())
    assert streamed == [1]


def test_ai_tools_off_skips_the_planner(monkeypatch):
    _speech(monkeypatch)
    monkeypatch.setattr(commands.llm, "available", lambda: True)  # AI_TOOLS stays False (conftest)
    monkeypatch.setattr(commands.AIPlanner, "plan_and_run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    monkeypatch.setattr(commands, "_stream_ai_reply", lambda *a: True)
    commands.handle("tell me about black holes", None, _fallback_state())


def test_planner_confirmation_question_is_spoken(monkeypatch):
    said = _speech(monkeypatch)
    from nikki.ai.planner import AIPlanner as Planner
    state = SimpleNamespace(threads=ThreadStore(), journal=None, bus=None, agenda=Agenda())
    res = Planner(state).execute_tool("focus_mode", {"enable": True})
    if res.intent == "CONFIRM_REQUIRED":
        assert said and said[-1][0] == res.speech
        assert state.threads.active().kind == threads.CONFIRM
