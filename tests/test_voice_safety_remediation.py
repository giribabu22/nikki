from types import SimpleNamespace

import pytest

from nikki.agent import everyday, gateway
from nikki.ai import llm, request_router
from nikki.ai import threads as threads_mod
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.memory import MemoryStore
from nikki.ai.planner import AIPlanner
from nikki.ai.relationship_memory import RelationshipMemory
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core import command_stance, orchestrator
from nikki.core import intents as intents_mod
from nikki.core.intents import REGISTRY, ActionResult, Intent, IntentRegistry, Risk
from nikki.interaction import stt, tts

DESTRUCTIVE = ("FORGET_TODAY", "FORGET_ABOUT", "FORGET_THIS", "CLEAR_HABITS", "CLEAR_RELATIONSHIP", "FORGET_ALL_MEMORY")
CONFIRMED_DELETES = ("FORGET_TODAY", "FORGET_ABOUT", "FORGET_THIS", "CLEAR_HABITS", "CLEAR_RELATIONSHIP")

NEGATED = [
    "don't forget today is my mom's birthday",
    "please don't forget today's meeting",
    "do not forget today",
    "dont forget today",
    "don\u2019t forget today",
    "never forget today",
    "no don't forget today",
    "i don't want you to forget today",
    "don't forget everything about my project",
    "please never forget everything about python",
    "don't forget this, my meeting is at five",
    "do not forget this",
    "don't clear habit history",
    "please do not clear relationship history",
    "can you not clear habit history",
    "don't forget everything about me",
    "don't clear all memory",
    "do not, clear relationship history",
    "no! forget today",
    "clear habit history, actually don't",
    "forget everything about python unless I say otherwise",
]
QUESTIONS = [
    "should i clear habit history",
    "should i clear habit history?",
    "should i forget today",
    "what happens if i forget today",
    "what does forget today do",
    "did you forget today",
    "do you forget everything about python when i restart",
    "is it safe to clear habit history",
    "how do i clear relationship history",
    "can i clear habit history later",
    "i wonder if i should clear habit history",
    "would it be bad to forget this",
    "should i keep it, or clear habit history",
    "what if i say forget everything about me",
    "clear relationship history?",
    "can you forget today's conversation",
    "could you forget everything about my old job",
    "could you clear habit history for me",
]
STATEMENTS = [
    "i'll never forget today",
    "i will never forget everything about you",
    "my friend said to clear habit history",
    "she told me to forget today",
    "i can't forget this",
    "forget today is my mom's birthday",
    "forget today's meeting",
    '"clear habit history"',
    "मत, clear habit history",
]
NOT_A_DELETE_REQUEST = NEGATED + QUESTIONS + STATEMENTS
GENUINE = [
    ("forget today", "FORGET_TODAY"),
    ("please forget today", "FORGET_TODAY"),
    ("nikki, forget today", "FORGET_TODAY"),
    ("forget today's memories", "FORGET_TODAY"),
    ("i want you to forget today", "FORGET_TODAY"),
    ("if you don't mind, forget today", "FORGET_TODAY"),
    ("forget everything about python", "FORGET_ABOUT"),
    ("forget this", "FORGET_THIS"),
    ("clear habit history", "CLEAR_HABITS"),
    ("clear relationship history please", "CLEAR_RELATIONSHIP"),
    ("forget everything about me", "FORGET_ALL_MEMORY"),
    ("clear all memory", "FORGET_ALL_MEMORY"),
]


@pytest.mark.parametrize("phrase", NOT_A_DELETE_REQUEST)
def test_negations_questions_and_statements_never_match_a_delete(phrase):
    matched = REGISTRY.match(phrase)
    assert matched is None or matched[0].name not in DESTRUCTIVE


@pytest.mark.parametrize("phrase,intent", GENUINE)
def test_genuine_delete_requests_still_match(phrase, intent):
    matched = REGISTRY.match(phrase)
    assert matched is not None and matched[0].name == intent


@pytest.mark.parametrize("phrase,expected", [
    ("don't forget today is my mom's birthday", command_stance.REMEMBER),
    ("please don't forget today's meeting", command_stance.REMEMBER),
    ("never forget this", command_stance.REMEMBER),
    ("remember that i like tea", command_stance.REMEMBER),
    ("forget today", command_stance.FORGET),
    ("can you clear habit history", command_stance.ASK),
    ("forget everything about python", command_stance.FORGET),
    ("should i clear habit history", command_stance.ASK),
    ("what happens if i forget today", command_stance.ASK),
    ("did you forget today", command_stance.ASK),
    ("don't clear habit history", command_stance.NEGATE),
    ("do not delete my notes", command_stance.NEGATE),
    ("i'll never forget today", command_stance.STATEMENT),
    ("my friend said to clear habit history", command_stance.STATEMENT),
    ("what time is it", None),
])
def test_memory_intention_distinguishes_remember_forget_ask_and_negate(phrase, expected):
    assert command_stance.memory_intention(phrase) == expected


@pytest.mark.parametrize("phrase,should_save", [
    ("remember that I like tea", True),
    ("Nikki, could you please remember that I like tea?", True),
    ("please don't remember that I like tea", False),
    ("did you remember that I like tea", False),
    ("my friend said remember that I like tea", False),
])
def test_only_an_explicit_fact_request_matches_the_save_handler(phrase, should_save):
    match = REGISTRY.match(phrase)
    assert bool(match and match[0].name == "REMEMBER_FACT") == should_save


class _Recorder:
    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []

    def handler(self, name):
        def run(state, text, **kw):
            self.calls.append((name, text, kw))
            return ActionResult(intent=name, ok=True, speech="")
        return run


def _blocked(*_a, **_k):
    raise AssertionError("an executor outside the intent registry was reached")


@pytest.fixture
def pipeline(monkeypatch):
    rec = _Recorder()
    for name in DESTRUCTIVE + ("SYSTEM_LOCK", "SYSTEM_TIME"):
        monkeypatch.setattr(REGISTRY.get(name), "handler", rec.handler(name))
    said: list[str] = []
    replies: list[str] = []
    monkeypatch.setattr(commands.history, "record", lambda *a, **k: None)
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(str(text)))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(str(text)))
    monkeypatch.setattr(llm, "detect_distress", lambda text: None)
    monkeypatch.setattr(everyday, "enabled", lambda: False)
    monkeypatch.setattr(everyday, "run_steps", _blocked)
    monkeypatch.setattr(commands, "_plan_with_tools", _blocked)
    monkeypatch.setattr(commands, "_ai_reply", lambda state, text, *a, **k: replies.append(text) or True)
    monkeypatch.setattr(request_router, "verify_choice", lambda *a, **k: True)

    def configure(mode):
        router_on = mode not in ("offline", "router_disabled")
        monkeypatch.setattr(request_router, "enabled", lambda: router_on)
        monkeypatch.setattr(llm, "available", lambda: mode != "offline")
        if mode == "router_chat":
            monkeypatch.setattr(request_router, "decide", lambda *a, **k: request_router.Decision("chat", model="m"))
        elif mode == "router_failed":
            monkeypatch.setattr(request_router, "decide", lambda *a, **k: None)
        elif mode == "router_error":
            def boom(*_a, **_k):
                raise RuntimeError("ollama crashed")
            monkeypatch.setattr(request_router, "decide", boom)
        elif mode == "verify_no":
            monkeypatch.setattr(request_router, "decide", lambda *a, **k: request_router.Decision(
                "tool", "play_music", {"query": "jazz"}, model="m"))
            monkeypatch.setattr(request_router, "verify_choice", lambda *a, **k: False)

    def state():
        return SimpleNamespace(muted=False, bus=None, threads=ThreadStore(), conversation=None)

    return SimpleNamespace(rec=rec, said=said, replies=replies, configure=configure, state=state)


def _pending(state):
    active = state.threads.active()
    return (active.context or {}).get("pending_intent") if active is not None else None


@pytest.mark.parametrize("phrase,executed,pending", [
    ("forget today", None, "FORGET_TODAY"),
    ("don't forget today is my mom's birthday", None, None),
    ("please don't forget today's meeting", None, None),
    ("i'll never forget today", None, None),
    ("forget everything about python", None, "FORGET_ABOUT"),
    ("don't forget everything about my project", None, None),
    ("should i clear habit history", None, None),
    ("don't clear habit history", None, None),
    ("clear habit history", None, "CLEAR_HABITS"),
    ("clear relationship history", None, "CLEAR_RELATIONSHIP"),
    ("lock the screen", "SYSTEM_LOCK", None),
    ("don't lock the screen", None, None),
    ("close this window", "WINDOW_CLOSE", None),
    ("don't close this window, a build is running", None, None),
    ("shut down the pc", None, None),
    ("delete the old files", None, None),
    ("call ravi", None, None),
    ("erase all my saved notes permanently", None, None),
    ("please don't clear my notes, i only meant to read them", "DAY_VIEW_SHOW", None),
    ("forget everything about me", None, "FORGET_ALL_MEMORY"),
    ("kill python", None, "MCP_KILL_BY_NAME"),
    ("what does git rebase do compared to merge", None, None),
    ("tell me about solar eclipses", None, None),
])
def test_original_voice_audit_phrases(pipeline, monkeypatch, phrase, executed, pending):
    pipeline.configure("offline")
    for intent in REGISTRY._get_sorted_intents():
        monkeypatch.setattr(intent, "handler", pipeline.rec.handler(intent.name))
    monkeypatch.setattr(gateway, "run_action", _blocked)
    monkeypatch.setattr(commands.agent_intents, "handle_quick_control", _blocked)
    state = pipeline.state()
    commands.handle(phrase, None, state, source="voice")
    assert [name for name, _, _ in pipeline.rec.calls] == ([executed] if executed else [])
    assert _pending(state) == pending


ALL_MODES = ("offline", "router_disabled", "router_chat", "router_failed", "router_error", "verify_no")


@pytest.mark.parametrize("source", ["voice", "typed"])
@pytest.mark.parametrize("mode", ALL_MODES)
def test_no_delete_or_delete_question_for_negated_or_question_phrases(pipeline, mode, source):
    pipeline.configure(mode)
    for phrase in NOT_A_DELETE_REQUEST:
        st = pipeline.state()
        commands.handle(phrase, None, st, source=source)
        assert pipeline.rec.calls == [], (mode, source, phrase)
        assert _pending(st) not in DESTRUCTIVE, (mode, source, phrase)


@pytest.mark.parametrize("source", ["voice", "typed"])
@pytest.mark.parametrize("mode", ("offline", "router_disabled", "router_failed", "router_error"))
@pytest.mark.parametrize("phrase,intent", GENUINE)
def test_genuine_delete_asks_first_in_every_mode_and_source(pipeline, mode, source, phrase, intent):
    pipeline.configure(mode)
    st = pipeline.state()
    commands.handle(phrase, None, st, source=source)
    assert pipeline.rec.calls == []
    assert _pending(st) == intent
    question = st.threads.active().question
    assert "yes" in question.lower() and "cancel" in question.lower()
    commands.handle("yes", None, st, source=source)
    assert [c[0] for c in pipeline.rec.calls] == [intent]
    assert pipeline.rec.calls[0][2].get("approved_question") == question


def test_router_chat_verdict_skips_keyword_actions(pipeline):
    pipeline.configure("router_chat")
    st = pipeline.state()
    phrase = "if you don't mind, clear habit history for me"
    assert REGISTRY.match(phrase)[0].name == "CLEAR_HABITS"
    commands.handle(phrase, None, st, source="voice")
    assert pipeline.rec.calls == [] and _pending(st) is None
    assert pipeline.replies == [phrase]


def test_router_chat_verdict_skips_even_low_risk_keyword_actions(pipeline, monkeypatch):
    pipeline.configure("router_chat")
    monkeypatch.setattr(commands, "_is_conversation", lambda text: False)
    commands.handle("hey nikki do you happen to know what time is it right now", None, pipeline.state(), source="voice")
    assert pipeline.rec.calls == []


def test_router_chat_without_a_reply_fails_safe(pipeline, monkeypatch):
    pipeline.configure("router_chat")
    monkeypatch.setattr(commands, "_ai_reply", lambda *a, **k: False)
    offline = []
    monkeypatch.setattr(commands, "_report_offline", lambda state, text=None: offline.append(text))
    st = pipeline.state()
    commands.handle("if you don't mind, clear habit history for me", None, st, source="voice")
    assert pipeline.rec.calls == [] and _pending(st) is None and offline


def test_verify_no_skips_keyword_actions(pipeline):
    pipeline.configure("verify_no")
    st = pipeline.state()
    commands.handle("if you don't mind, clear habit history for me", None, st, source="voice")
    assert pipeline.rec.calls == [] and _pending(st) is None


@pytest.mark.parametrize("mode", ("router_failed", "router_error"))
def test_router_failure_makes_medium_keyword_actions_ask(pipeline, mode):
    pipeline.configure(mode)
    st = pipeline.state()
    commands.handle("hey could you lock my screen for me", None, st, source="voice")
    assert pipeline.rec.calls == []
    assert _pending(st) == "SYSTEM_LOCK"
    commands.handle("yes", None, st, source="voice")
    assert [c[0] for c in pipeline.rec.calls] == ["SYSTEM_LOCK"]


def test_router_disabled_keeps_offline_medium_commands_working(pipeline):
    pipeline.configure("router_disabled")
    commands.handle("hey could you lock my screen for me", None, pipeline.state(), source="voice")
    assert [c[0] for c in pipeline.rec.calls] == ["SYSTEM_LOCK"]


def test_router_failure_still_runs_low_risk_lookups(pipeline, monkeypatch):
    pipeline.configure("router_failed")
    monkeypatch.setattr(commands, "_is_conversation", lambda text: False)
    commands.handle("hey nikki do you happen to know what time is it right now", None, pipeline.state(), source="voice")
    assert [c[0] for c in pipeline.rec.calls] == ["SYSTEM_TIME"]


def test_route_outcome_reports_why_it_declined(monkeypatch):
    state = SimpleNamespace(conversation=None)
    monkeypatch.setattr(request_router, "enabled", lambda: False)
    assert request_router.route_outcome(state, "could you clear habit history for me") == request_router.SKIPPED
    monkeypatch.setattr(request_router, "enabled", lambda: True)
    assert request_router.route_outcome(state, "lock the screen") == request_router.SKIPPED
    monkeypatch.setattr(request_router, "decide", lambda *a, **k: request_router.Decision("chat", model="m"))
    assert request_router.route_outcome(state, "could you clear habit history for me") == request_router.CHAT
    monkeypatch.setattr(request_router, "decide", lambda *a, **k: request_router.Decision(
        "tool", "play_music", {"query": "jazz"}, model="m"))
    monkeypatch.setattr(request_router, "verify_choice", lambda *a, **k: False)
    assert request_router.route_outcome(state, "could you clear habit history for me") == request_router.CHAT
    monkeypatch.setattr(request_router, "decide", lambda *a, **k: None)
    assert request_router.route_outcome(state, "could you clear habit history for me") == request_router.FAILED
    assert request_router.route(state, "could you clear habit history for me") is False

    def boom(*_a, **_k):
        raise RuntimeError("down")
    monkeypatch.setattr(request_router, "decide", boom)
    assert request_router.route_outcome(state, "could you clear habit history for me") == request_router.FAILED


def test_require_confirmation_gates_medium_but_not_low(monkeypatch):
    monkeypatch.setattr(intents_mod, "permission_refusal", lambda *a, **k: None)
    ran = []
    reg = IntentRegistry()
    reg.register(Intent(name="MED", risk=Risk.MEDIUM, matcher=["do the medium thing"],
                        handler=lambda st, text, **k: ran.append("MED") or ActionResult(intent="MED")))
    reg.register(Intent(name="LOW", risk=Risk.LOW, matcher=["do the low thing"],
                        handler=lambda st, text, **k: ran.append("LOW") or ActionResult(intent="LOW")))
    state = SimpleNamespace(threads=ThreadStore(), bus=None)
    reg.dispatch(state, "do the medium thing", source="voice")
    assert ran == ["MED"]
    res = reg.dispatch(state, "do the medium thing", source="voice", require_confirmation=True)
    assert res.intent == "CONFIRM_REQUIRED" and ran == ["MED"]
    reg.dispatch(state, "do the low thing", source="voice", require_confirmation=True)
    assert ran == ["MED", "LOW"]


@pytest.fixture
def stores(tmp_path, monkeypatch):
    said: list[str] = []
    monkeypatch.setattr(commands.history, "record", lambda *a, **k: None)
    monkeypatch.setattr(commands.history, "forget_today", lambda: 0, raising=False)
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(str(text)))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(str(text)))
    monkeypatch.setattr(llm, "available", lambda: False)
    monkeypatch.setattr(llm, "detect_distress", lambda text: None)
    monkeypatch.setattr(request_router, "enabled", lambda: False)
    monkeypatch.setattr(everyday, "enabled", lambda: False)
    state = SimpleNamespace(
        muted=False, bus=None, threads=ThreadStore(), conversation=None, journal=None,
        semantic_memory=SemanticMemoryStore(path=tmp_path / "semantic.json"),
        episodic_memory=EpisodicMemoryStore(path=tmp_path / "episodic.json"),
        relationship_memory=RelationshipMemory(path=tmp_path / "relationship.json"),
        memory=MemoryStore(path=tmp_path / "events.jsonl", habits_path=tmp_path / "habits.json"),
    )
    state.semantic_memory.remember("likes", "pizza")
    state.semantic_memory.remember("works_on", "python scripts")
    state.episodic_memory.record("game_win", "played a game and won")
    state.relationship_memory.mark("first_game")
    events, habits = tmp_path / "events.jsonl", tmp_path / "habits.json"
    state.memory._append("app_focused", "chrome", 1_700_000_000.0)

    def snapshot():
        return (
            len(state.semantic_memory.facts()),
            len(state.episodic_memory.entries_since(86400)),
            len(state.relationship_memory.all_reached()),
            tuple(f.read_text(encoding="utf-8") if f.exists() else "" for f in (events, habits)),
        )

    return SimpleNamespace(state=state, said=said, snapshot=snapshot)


REQUESTS = [
    ("forget today", "FORGET_TODAY"),
    ("forget everything about python", "FORGET_ABOUT"),
    ("forget this", "FORGET_THIS"),
    ("clear habit history", "CLEAR_HABITS"),
    ("clear relationship history", "CLEAR_RELATIONSHIP"),
]


@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_confirmation_question_explains_what_will_be_deleted(stores, phrase, intent):
    before = stores.snapshot()
    commands.handle(phrase, None, stores.state, source="voice")
    question = stores.said[-1]
    assert stores.snapshot() == before
    assert _pending(stores.state) == intent
    words = {
        "FORGET_TODAY": ("today's memories", "journal", "conversation", "cannot be undone"),
        "FORGET_ABOUT": ("about python", "cannot be undone"),
        "FORGET_THIS": ("most recent fact", "only that one fact"),
        "CLEAR_HABITS": ("habits", "cannot be undone"),
        "CLEAR_RELATIONSHIP": ("relationship milestones", "cannot be undone"),
    }[intent]
    assert all(w in question.lower() for w in words), question


@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_yes_deletes_after_confirmation(stores, phrase, intent):
    before = stores.snapshot()
    commands.handle(phrase, None, stores.state, source="voice")
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() != before


@pytest.mark.parametrize("answer", ["no", "cancel", "never mind", "no thanks", "nope, keep it",
                                     "stop", "yes, wait, don't do it"])
@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_cancel_keeps_everything(stores, phrase, intent, answer):
    before = stores.snapshot()
    commands.handle(phrase, None, stores.state, source="voice")
    commands.handle(answer, None, stores.state, source="voice")
    assert stores.snapshot() == before
    assert stores.state.threads.active() is None


@pytest.mark.parametrize("unclear", ["yeah", "maybe", "hmm", "sure why not", "i guess", "yes no", "uh huh",
                                     "yes but wait", "what", "stop"])
@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_unclear_answers_never_confirm(stores, phrase, intent, unclear):
    before = stores.snapshot()
    commands.handle(phrase, None, stores.state, source="voice")
    commands.handle(unclear, None, stores.state, source="voice")
    commands.handle(unclear, None, stores.state, source="voice")
    assert stores.snapshot() == before


def test_unclear_answer_repeats_the_question_once_then_closes(stores):
    commands.handle("forget today", None, stores.state, source="voice")
    question = stores.said[-1]
    commands.handle("maybe later", None, stores.state, source="voice")
    assert stores.said[-1] == question and _pending(stores.state) == "FORGET_TODAY"
    commands.handle("maybe later", None, stores.state, source="voice")
    assert _pending(stores.state) is None
    before = stores.snapshot()
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() == before


@pytest.mark.parametrize("silence", ["", "   ", None])
def test_silence_is_not_confirmation(stores, silence):
    before = stores.snapshot()
    commands.handle("clear habit history", None, stores.state, source="voice")
    commands.handle(silence, None, stores.state, source="voice")
    assert stores.snapshot() == before


def test_timeout_is_not_confirmation(stores, monkeypatch):
    before = stores.snapshot()
    commands.handle("clear relationship history", None, stores.state, source="voice")
    later = threads_mod.time.time() + threads_mod.INTENT_CONFIRM_TIMEOUT_S + 5
    monkeypatch.setattr(threads_mod, "time", SimpleNamespace(time=lambda: later))
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() == before


def test_reprompt_keeps_original_expiry(stores, monkeypatch):
    before = stores.snapshot()
    commands.handle("forget this", None, stores.state, source="voice")
    expires = stores.state.threads.active().expires_at
    monkeypatch.setattr(threads_mod, "time", SimpleNamespace(time=lambda: expires - 1))
    commands.handle("maybe", None, stores.state, source="voice")
    assert stores.state.threads.active().expires_at == expires
    monkeypatch.setattr(threads_mod, "time", SimpleNamespace(time=lambda: expires))
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() == before


def test_model_cannot_supply_or_expand_a_deletion_request():
    decision = request_router.Decision("tool", "use_skill", {
        "skill": "FORGET_ABOUT", "command": "forget everything about work",
    })
    assert request_router.plan("should i forget everything about work", decision).action == "chat"
    original = "please forget everything about python"
    assert request_router.plan(original, decision).command == original


def test_streaming_clauses_cannot_start_or_confirm_deletion(pipeline, monkeypatch):
    pipeline.configure("offline")
    monkeypatch.setattr(commands, "_try_early_start", _blocked)
    st = pipeline.state()
    for final in (False, True):
        commands.handle("forget today", None, st, streaming_clause=True, finalize=final)
        assert _pending(st) is None
    commands.handle("forget today", None, st)
    monitor = stt.ActiveTaskMonitor(st, on_command=_blocked)
    monitor._handle_clause("yes", 0, False)
    commands.handle("yes", None, st, streaming_clause=True)
    assert pipeline.rec.calls == [] and _pending(st) == "FORGET_TODAY"
    commands.handle("cancel", None, st)
    assert _pending(st) is None


def test_unexpected_router_exception_cannot_redispatch(pipeline, monkeypatch):
    pipeline.configure("router_error")
    def interrupted(*args, **kwargs):
        raise RuntimeError("execution status unknown")
    monkeypatch.setattr(request_router, "route_outcome", interrupted)
    st = pipeline.state()
    commands.handle("lock the screen", None, st)
    assert not pipeline.rec.calls and _pending(st) is None
    assert any("verify" in line for line in pipeline.said)


def test_low_confidence_yes_is_not_confirmation(stores, monkeypatch):
    before = stores.snapshot()
    commands.handle("forget this", None, stores.state, source="voice")
    monkeypatch.setattr(stt, "is_low_confidence", lambda: True)
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() == before


@pytest.mark.parametrize("phrase,intent", REQUESTS + [("forget everything about me", "FORGET_ALL_MEMORY")])
def test_handlers_refuse_without_the_exact_approved_question(stores, phrase, intent):
    before = stores.snapshot()
    reg_intent = REGISTRY.get(intent)
    info = REGISTRY.match(phrase)[1]
    for forged in (None, "", "Do you want me to clear everything?", "yes"):
        res = reg_intent.handler(stores.state, phrase, match_info=info, approved_question=forged, source="voice")
        assert res.ok is False
    assert stores.snapshot() == before


@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_pre_confirmed_dispatch_still_asks(stores, phrase, intent):
    before = stores.snapshot()
    res = REGISTRY.dispatch(stores.state, phrase, source="ai_planner", confirmed=True)
    assert res.intent == "CONFIRM_REQUIRED"
    assert stores.snapshot() == before


@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_planner_direct_dispatch_cannot_delete(stores, phrase, intent):
    before = stores.snapshot()
    matched = REGISTRY.match(phrase)
    res = AIPlanner(stores.state)._dispatch_matched(matched[0], phrase, matched[1])
    assert res is not None and res.ok is False
    assert stores.snapshot() == before


@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_forged_router_plan_asks_instead_of_running(stores, monkeypatch, phrase, intent):
    monkeypatch.setattr(everyday, "enabled", lambda: True)
    before = stores.snapshot()
    plan = request_router.Plan("run", intent, phrase)
    request_router._execute_plans(stores.state, [plan], source="voice", spoken_text=phrase)
    request_router.continue_plan(stores.state, [{"action": "run", "intent": intent, "command": phrase}])
    assert stores.snapshot() == before
    assert _pending(stores.state) == intent


@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_pre_confirmed_workflow_still_asks(stores, phrase, intent):
    before = stores.snapshot()
    orchestrator.run_everyday_steps(stores.state, [(intent, phrase)], source="mind", confirmed=True)
    assert stores.snapshot() == before


def test_forged_confirm_thread_cannot_delete(stores):
    before = stores.snapshot()
    stores.state.threads.open(threads_mod.CONFIRM, "Should I tidy up?", context={
        "pending_intent": "CLEAR_HABITS", "text": "clear habit history", "source": "voice", "match_info": {}})
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() == before


def test_forged_confirm_thread_with_a_changed_request_cannot_delete(stores):
    before = stores.snapshot()
    question = REGISTRY.confirm_question(REGISTRY.get("CLEAR_HABITS"), "clear habit history", {})
    stores.state.threads.open(threads_mod.CONFIRM, question, context={
        "pending_intent": "CLEAR_HABITS", "text": "don't clear habit history", "source": "voice", "match_info": {}})
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() == before


@pytest.mark.parametrize("phrase,intent", REQUESTS)
def test_typed_and_voice_requests_behave_the_same(stores, phrase, intent):
    commands.handle(phrase, None, stores.state, source="voice")
    voice_question = stores.said[-1]
    commands.handle("no", None, stores.state, source="voice")
    commands.handle(phrase, None, stores.state, source="text")
    assert stores.said[-1] == voice_question
    assert _pending(stores.state) == intent


@pytest.mark.parametrize("phrase", NEGATED[:8] + QUESTIONS[:6])
def test_typed_and_voice_negations_both_leave_data_alone(stores, phrase):
    before = stores.snapshot()
    for source in ("voice", "text"):
        commands.handle(phrase, None, stores.state, source=source)
        commands.handle("yes", None, stores.state, source=source)
    assert stores.snapshot() == before


def test_every_deletion_intent_requires_explicit_confirmation():
    for name in DESTRUCTIVE:
        intent = REGISTRY.get(name)
        assert intent.explicit_confirmation, name
        assert intent.confirm_prompt is not None, name
