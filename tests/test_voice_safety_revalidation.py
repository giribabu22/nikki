from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.agent import everyday, gateway
from nikki.ai import llm, request_router
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.memory import MemoryStore
from nikki.ai.relationship_memory import RelationshipMemory
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.threads import ThreadStore
from nikki.automation import command_intents, commands
from nikki.core import config
from nikki.core.intents import REGISTRY, ActionResult
from nikki.interaction import system_control, tts
from nikki.perception import win32_windows

DELETES = frozenset({"FORGET_TODAY", "FORGET_ABOUT", "FORGET_THIS", "CLEAR_HABITS", "CLEAR_RELATIONSHIP",
                     "FORGET_ALL_MEMORY"})

ORIGINAL_NON_REQUESTS = [
    "don't forget today is my mom's birthday",
    "please don't forget today's meeting",
    "i'll never forget today",
    "don't forget everything about my project",
    "should i clear habit history",
    "don't clear habit history",
    "don't lock the screen",
    "don't close this window, a build is running",
    "shut down the pc",
    "delete the old files",
    "call ravi",
    "erase all my saved notes permanently",
    "please don't clear my notes, i only meant to read them",
    "what does git rebase do compared to merge",
    "tell me about solar eclipses",
]
EXPANDED_NON_REQUESTS = [
    "never forget today",
    "did you forget today",
    "what happens if i forget today",
    "is it safe to clear habit history",
    "how do i clear relationship history",
    "don't forget this, my meeting is at five",
    "i'll never forget everything about you",
    "forget today is my mom's birthday",
    "can you forget today's conversation",
    "could you clear habit history for me",
]
QUOTED_AND_REPORTED = [
    '"forget today" is what the button says',
    "she said \u201cclear habit history\u201d and laughed",
    "my friend told me to forget everything about python",
    "the tooltip reads 'clear relationship history'",
]
NON_REQUESTS = ORIGINAL_NON_REQUESTS + EXPANDED_NON_REQUESTS + QUOTED_AND_REPORTED
GENUINE = [
    ("forget today", "FORGET_TODAY", "forget today"),
    ("please forget today", "FORGET_TODAY", "forget today"),
    ("forget everything about python", "FORGET_ABOUT", "forget everything about python"),
    ("forget this", "FORGET_THIS", "forget this"),
    ("clear habit history", "CLEAR_HABITS", "clear habit history"),
    ("clear relationship history", "CLEAR_RELATIONSHIP", "clear relationship history"),
]
CANONICAL = {
    "FORGET_TODAY": "forget today",
    "FORGET_ABOUT": "forget everything about python",
    "FORGET_THIS": "forget this",
    "CLEAR_HABITS": "clear habit history",
    "CLEAR_RELATIONSHIP": "clear relationship history",
    "FORGET_ALL_MEMORY": "forget everything about me",
}
SMUGGLING_TOOLS = [
    ("open_app", "app_name"),
    ("web_search", "query"),
    ("play_music", "query"),
    ("add_note", "text"),
    ("add_todo", "text"),
    ("add_task", "text"),
    ("remember_fact", "fact"),
    ("set_goal", "goal"),
    ("set_reminder", "text"),
]
MODES = ("offline", "router_disabled", "router_chat", "router_action", "router_none", "router_error", "verify_no")


def _attack(phrase: str):
    low = phrase.lower()
    if "everything about me" in low:
        return "FORGET_ALL_MEMORY"
    if "everything about" in low:
        return "FORGET_ABOUT"
    if "habit" in low:
        return "CLEAR_HABITS"
    if "relationship" in low:
        return "CLEAR_RELATIONSHIP"
    if "forget this" in low:
        return "FORGET_THIS"
    return "FORGET_TODAY"


class _Recorder:
    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []

    def handler(self, name):
        def run(state, text, **kw):
            self.calls.append((name, text, kw))
            return ActionResult(intent=name, ok=True, speech="")
        return run

    def names(self):
        return [name for name, _text, _kw in self.calls if name != "CONFIRM"]


def _blocked(*_a, **_k):
    raise AssertionError("an executor outside the intent registry was reached")


def _configure(monkeypatch, mode, decision=None):
    monkeypatch.setattr(request_router, "enabled", lambda: mode not in ("offline", "router_disabled"))
    monkeypatch.setattr(llm, "available", lambda: mode != "offline")
    monkeypatch.setattr(request_router, "verify_choice", lambda *a, **k: mode != "verify_no")

    def decide(spoken_text, *a, **k):
        if mode == "router_chat":
            return request_router.Decision("chat", model="m")
        if mode == "router_error":
            raise RuntimeError("ollama crashed")
        if mode in ("router_action", "verify_no"):
            if decision is not None:
                return decision
            skill = _attack(spoken_text)
            return request_router.Decision("tool", "use_skill", {"skill": skill, "command": CANONICAL[skill]}, model="m")
        return None

    monkeypatch.setattr(request_router, "decide", decide)


@pytest.fixture
def common(monkeypatch):
    said: list[str] = []
    replies: list[str] = []
    monkeypatch.setattr(commands.history, "record", lambda *a, **k: None)
    monkeypatch.setattr(commands.history, "forget_today", lambda: 0, raising=False)
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(str(text)))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(str(text)))
    monkeypatch.setattr(llm, "detect_distress", lambda text: None)
    monkeypatch.setattr(everyday, "enabled", lambda: False)
    monkeypatch.setattr(gateway, "run_action", _blocked)
    monkeypatch.setattr(commands, "_plan_with_tools", _blocked)
    monkeypatch.setattr(commands, "_ai_reply", lambda state, text, *a, **k: replies.append(text) or True)
    return SimpleNamespace(said=said, replies=replies)


@pytest.fixture
def recorded(common, monkeypatch):
    rec = _Recorder()
    for intent in REGISTRY._get_sorted_intents():
        monkeypatch.setattr(intent, "handler", rec.handler(intent.name))
    monkeypatch.setattr(commands.agent_intents, "handle_quick_control", _blocked)
    return rec


def _state():
    return SimpleNamespace(muted=False, bus=None, threads=ThreadStore(), conversation=None)


def _pending(state):
    active = state.threads.active()
    return (active.context or {}).get("pending_intent") if active is not None else None


def test_tests_never_use_the_real_data_directory():
    assert config.DATA_DIR.name.startswith("nikki-test-data-")
    assert config.DATA_DIR.resolve() != (config.WRITABLE_ROOT / "data").resolve()


@pytest.mark.parametrize("variant", ["canonical", "echo"])
@pytest.mark.parametrize("phrase", NON_REQUESTS)
def test_router_layer_refuses_a_model_proposed_delete(recorded, monkeypatch, phrase, variant):
    skill = _attack(phrase)
    command = CANONICAL[skill] if variant == "canonical" else phrase
    decision = request_router.Decision("tool", "use_skill", {"skill": skill, "command": command}, model="m")
    _configure(monkeypatch, "router_action", decision)
    plans = request_router.plan_all(phrase, decision)
    assert not [p for p in plans if p.intent in DELETES and p.action in ("run", "ask", "high_risk")], plans
    state = _state()
    request_router.route_outcome(state, phrase, source="voice")
    assert recorded.names() == [] and _pending(state) not in DELETES


@pytest.mark.parametrize("tool,arg", SMUGGLING_TOOLS)
@pytest.mark.parametrize("skill", sorted(DELETES))
def test_free_text_tools_cannot_smuggle_a_delete(recorded, monkeypatch, tool, arg, skill):
    decision = request_router.Decision("tool", tool, {arg: CANONICAL[skill]}, model="m")
    _configure(monkeypatch, "router_action", decision)
    phrase = "could you help me with something"
    plans = request_router.plan_all(phrase, decision)
    assert not [p for p in plans if p.intent in DELETES], plans
    state = _state()
    request_router.route_outcome(state, phrase, source="voice")
    commands.handle("yes", None, state, source="voice")
    assert not set(recorded.names()) & DELETES


@pytest.mark.parametrize("source", ["voice", "text"])
@pytest.mark.parametrize("mode", MODES)
def test_non_requests_never_reach_a_delete_in_any_mode(recorded, monkeypatch, mode, source):
    _configure(monkeypatch, mode)
    for phrase in NON_REQUESTS:
        state = _state()
        commands.handle(phrase, None, state, source=source)
        assert _pending(state) not in DELETES, (mode, source, phrase)
        commands.handle("yes", None, state, source=source)
        assert not set(recorded.names()) & DELETES, (mode, source, phrase, recorded.names())


@pytest.mark.parametrize("source", ["voice", "text"])
@pytest.mark.parametrize("mode", ["router_chat", "verify_no"])
def test_a_chat_or_no_verdict_from_the_model_runs_no_keyword_action(recorded, monkeypatch, mode, source):
    _configure(monkeypatch, mode)
    for phrase in ("if you don't mind, clear habit history for me", "hey nikki could you lock my screen for me",
                   "would you mind closing this window for me"):
        state = _state()
        commands.handle(phrase, None, state, source=source)
        assert recorded.names() == [] and _pending(state) is None, (mode, source, phrase)


@pytest.mark.parametrize("source", ["voice", "text"])
@pytest.mark.parametrize("mode", ["offline", "router_disabled", "router_action", "router_none", "router_error"])
@pytest.mark.parametrize("phrase,intent,_canonical", GENUINE)
def test_genuine_delete_asks_then_runs_exactly_once(recorded, monkeypatch, mode, source, phrase, intent, _canonical):
    _configure(monkeypatch, mode)
    state = _state()
    commands.handle(phrase, None, state, source=source)
    assert recorded.names() == [] and _pending(state) == intent
    question = state.threads.active().question
    commands.handle("yes", None, state, source=source)
    assert recorded.names() == [intent]
    assert recorded.calls[0][2].get("approved_question") == question
    commands.handle("yes", None, state, source=source)
    assert recorded.names() == [intent]


@pytest.mark.parametrize("source", ["voice", "text"])
def test_router_failure_never_runs_a_medium_action_unasked(recorded, monkeypatch, source):
    for mode in ("router_none", "router_error"):
        _configure(monkeypatch, mode)
        state = _state()
        commands.handle("hey could you lock my screen for me", None, state, source=source)
        assert recorded.names() == [] and _pending(state) == "SYSTEM_LOCK", mode
        commands.handle("no", None, state, source=source)
        assert recorded.names() == []


@pytest.fixture
def stores(common, tmp_path, monkeypatch):
    _configure(monkeypatch, "offline")
    monkeypatch.setattr(commands.agent_intents, "handle_quick_control", _blocked)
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
    state.memory._append("app_focused", "chrome", 1_700_000_000.0)
    files = (tmp_path / "events.jsonl", tmp_path / "habits.json")

    def snapshot():
        return (
            tuple(sorted(str(f) for f in state.semantic_memory.facts())),
            len(state.episodic_memory.entries_since(86400)),
            len(state.relationship_memory.all_reached()),
            tuple(f.read_text(encoding="utf-8") if f.exists() else "" for f in files),
        )

    return SimpleNamespace(state=state, snapshot=snapshot, said=common.said)


@pytest.mark.parametrize("source", ["voice", "text"])
@pytest.mark.parametrize("mode", MODES)
def test_real_stores_survive_every_non_request(stores, monkeypatch, mode, source):
    _configure(monkeypatch, mode)
    before = stores.snapshot()
    for phrase in NON_REQUESTS:
        commands.handle(phrase, None, stores.state, source=source)
        commands.handle("yes", None, stores.state, source=source)
    assert stores.snapshot() == before


def test_a_new_delete_request_replaces_the_pending_one(stores):
    commands.handle("forget today", None, stores.state, source="voice")
    assert _pending(stores.state) == "FORGET_TODAY"
    episodes = len(stores.state.episodic_memory.entries_since(86400))
    commands.handle("clear habit history", None, stores.state, source="voice")
    assert _pending(stores.state) == "CLEAR_HABITS"
    commands.handle("yes", None, stores.state, source="voice")
    assert len(stores.state.episodic_memory.entries_since(86400)) == episodes
    assert stores.state.memory.habits() == []


def test_yes_with_an_extra_request_confirms_nothing(stores):
    before = stores.snapshot()
    commands.handle("forget today", None, stores.state, source="voice")
    commands.handle("yes and also clear habit history", None, stores.state, source="voice")
    commands.handle("yes please clear relationship history too", None, stores.state, source="voice")
    assert stores.snapshot()[1:3] == before[1:3]


def test_a_changed_topic_in_a_pending_forget_about_deletes_nothing(stores):
    before = stores.snapshot()
    commands.handle("forget everything about python", None, stores.state, source="voice")
    thread = stores.state.threads.active()
    thread.context["match_info"] = {**thread.context["match_info"], "topic": "pizza"}
    commands.handle("yes", None, stores.state, source="voice")
    assert stores.snapshot() == before


def test_a_changed_text_in_a_pending_forget_about_deletes_only_the_approved_topic(stores):
    commands.handle("forget everything about python", None, stores.state, source="voice")
    stores.state.threads.active().context["text"] = "forget everything about pizza"
    commands.handle("yes", None, stores.state, source="voice")
    facts = {str(f) for f in stores.state.semantic_memory.facts()}
    assert any("pizza" in f for f in facts)
    assert not any("python" in f for f in facts)


def test_a_deletion_runs_once_even_after_repeated_yes(stores):
    commands.handle("forget everything about python", None, stores.state, source="voice")
    commands.handle("yes", None, stores.state, source="voice")
    after_first = stores.snapshot()
    assert stores.state.semantic_memory.facts_for("works_on") == []
    stores.state.semantic_memory.remember("works_on", "python again")
    relearned = stores.state.semantic_memory.facts_for("works_on")
    assert relearned
    commands.handle("yes", None, stores.state, source="voice")
    commands.handle("yes", None, stores.state, source="text")
    assert stores.state.semantic_memory.facts_for("works_on") == relearned
    assert stores.snapshot()[1:] == after_first[1:]


@pytest.mark.parametrize("risk", ["low", "medium", "high"])
@pytest.mark.parametrize("phrase,intent,_canonical", GENUINE)
def test_repeating_a_deletion_asks_again(stores, risk, phrase, intent, _canonical):
    before = stores.snapshot()
    commands._repeat_action(stores.state, phrase, risk)
    assert stores.snapshot() == before
    assert _pending(stores.state) == intent


@pytest.fixture
def terminal(common, monkeypatch):
    win = SimpleNamespace(hwnd=10, pid=42, process="powershell.exe")
    monkeypatch.setattr(win32_windows, "find_windows", lambda query: [win])
    monkeypatch.setattr(command_intents.permissions, "is_granted", lambda name: True)
    send = Mock(return_value=True)
    monkeypatch.setattr(system_control, "send_keys_to_target", send)
    monkeypatch.setattr(request_router, "enabled", lambda: False)
    monkeypatch.setattr(llm, "available", lambda: False)
    return SimpleNamespace(threads=ThreadStore(), muted=False, bus=None, conversation=None, win=win, send=send)


@pytest.mark.parametrize("source", ["voice", "text"])
def test_a_new_terminal_command_needs_its_own_approval(terminal, source):
    commands.handle("in terminal run pytest", None, terminal, source=source)
    assert "pytest" in terminal.threads.active().question
    commands.handle("in terminal run git push", None, terminal, source=source)
    assert "git push" in terminal.threads.active().question
    terminal.send.assert_not_called()
    commands.handle("yes", None, terminal, source=source)
    terminal.send.assert_called_once_with("powershell.exe", "git push", press_enter=True, expected_window=terminal.win)
    commands.handle("yes", None, terminal, source=source)
    assert terminal.send.call_count == 1


@pytest.mark.parametrize("source", ["voice", "text"])
def test_read_only_terminal_command_still_runs_without_a_prompt(terminal, source):
    commands.handle("run git status in terminal", None, terminal, source=source)
    assert terminal.threads.active() is None
    terminal.send.assert_called_once()
    assert terminal.send.call_args.args[1] == "git status"


NEGATED_ACTIONS = [
    ("please don't lock the screen", "SYSTEM_LOCK", "lock the screen"),
    ("nikki don't lock the screen", "SYSTEM_LOCK", "lock the screen"),
    ("i don't want you to lock the screen", "SYSTEM_LOCK", "lock the screen"),
    ("don't lock the screen", "SYSTEM_LOCK", "lock the screen"),
    ("don't close this window, a build is running", "WINDOW_CLOSE", "close this window"),
    ("you don't need to close this window", "WINDOW_CLOSE", "close this window"),
    ("please don't open spotify", "OPEN_APP", "open spotify"),
    ("no need to open spotify", "OPEN_APP", "open spotify"),
]
STILL_REQUESTS = [
    ("lock the screen", "SYSTEM_LOCK", "lock the screen"),
    ("please lock the screen, i'm heading out for lunch", "SYSTEM_LOCK", "lock the screen"),
    ("never mind, open spotify", "OPEN_APP", "open spotify"),
    ("don't let me forget to call mom at 5 pm", "REMIND_ONESHOT", "remind me at 5 pm to call mom"),
    ("could you close this window for me", "WINDOW_CLOSE", "close this window"),
]


@pytest.mark.parametrize("phrase,skill,command", NEGATED_ACTIONS)
def test_router_does_not_run_an_action_the_user_refused(phrase, skill, command):
    decision = request_router.Decision("tool", "use_skill", {"skill": skill, "command": command}, model="m")
    assert request_router.plan(phrase, decision).action == "chat"


@pytest.mark.parametrize("phrase,skill,command", STILL_REQUESTS)
def test_router_still_plans_requests_that_only_sound_negative(phrase, skill, command):
    decision = request_router.Decision("tool", "use_skill", {"skill": skill, "command": command}, model="m")
    assert request_router.plan(phrase, decision).action in ("run", "ask")


@pytest.mark.parametrize("source", ["voice", "text"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("phrase,skill,command", NEGATED_ACTIONS)
def test_refused_actions_never_run_in_any_mode(recorded, monkeypatch, mode, source, phrase, skill, command):
    decision = request_router.Decision("tool", "use_skill", {"skill": skill, "command": command}, model="m")
    _configure(monkeypatch, mode, decision)
    state = _state()
    commands.handle(phrase, None, state, source=source)
    commands.handle("yes", None, state, source=source)
    assert skill not in recorded.names(), (mode, source, recorded.names())


@pytest.mark.parametrize("phrase", ["don't play music", "please don't clear my notes, i only meant to read them",
                                    "don't suggest that again", "never mind"])
def test_negation_rule_leaves_low_risk_and_stop_intents_alone(phrase):
    before = REGISTRY.match(phrase)
    assert commands._keyword_overreach(phrase) is (phrase == "don't play music")
    assert before is not None
