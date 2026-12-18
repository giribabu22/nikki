"""Unit tests for AI Planner (Milestone 6).

Covers:
1. Richer AI context generation (character identity, semantic facts, journal, reminders, open threads).
2. Intent Registry tool execution (low-risk allowed, medium-risk confirm gated, high-risk restricted).
3. AI Planner asking questions (`ask_user` -> open thread).
4. AI Planner scheduling follow-ups (`propose_later` -> agenda proposal).
5. Mock multi-step planner loops with tool call resolution and final speech.
6. Graceful behavior in no-key offline mode.
"""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from nikki.ai import agenda, threads
from nikki.ai.planner import AIPlanner, TOOL_DEFINITIONS
from nikki.automation import commands
from nikki.automation.command_intents import register_all_intents
from nikki.core.state import NikkiState


@pytest.fixture(autouse=True)
def _ensure_intents():
    register_all_intents(commands)


class MockJournal:
    def __init__(self):
        self.actions = []

    def record(self, kind, summary, data=None, now=None):
        self.actions.append(((data or {}).get("intent", summary), data or {}))

    def tail(self, limit=10):
        return [{"action": "app_focused", "app": "vs code"}]

    def today_summary(self):
        return {"plan": "fix auth bug"}


def test_planner_tool_definitions_valid():
    """M6.2: Ensure all tools follow OpenAI function schema with name, description, parameters."""
    assert len(TOOL_DEFINITIONS) >= 10
    names = {tool["function"]["name"] for tool in TOOL_DEFINITIONS}
    assert "set_reminder" in names
    assert "open_app" in names
    assert "get_weather" in names
    assert "play_music" in names
    assert "ask_user" in names
    assert "propose_later" in names


@pytest.mark.usefixtures("network_lookup_permission")
def test_planner_executes_low_risk_tool(monkeypatch):
    """M6.2: Low-risk tools execute directly without confirmation thread."""
    import requests

    class _Wttr:
        status_code = 200
        text = "Paris: +12°C"
        ok = True

        def raise_for_status(self):
            pass

    monkeypatch.setattr(requests, "get", lambda *a, **k: _Wttr())
    state = NikkiState()
    journal = MockJournal()
    state.journal = journal

    planner = AIPlanner(state)
    result = planner.execute_tool("get_weather", {"city": "Paris"})
    assert result.ok is True
    assert result.intent in ("WEATHER_LOCATION", "WEATHER_CURRENT")
    assert len(journal.actions) >= 1


def test_planner_medium_risk_tool_requires_confirmation():
    """M6.2: Medium-risk tool calls (e.g. open_app) open a confirmation thread first."""
    state = NikkiState()
    threads_store = threads.ThreadStore()
    state.threads = threads_store

    planner = AIPlanner(state)
    result = planner.execute_tool("open_app", {"app_name": "notepad"})

    assert result.intent == "CONFIRM_REQUIRED"
    assert result.ok is False
    assert threads_store.active() is not None
    assert threads_store.active().kind == threads.CONFIRM
    assert "notepad" in threads_store.active().question.lower() or "open" in threads_store.active().question.lower()


def test_planner_high_risk_tool_strictly_prohibited():
    """M6.2: High-risk intents cannot be executed by the AI planner."""
    state = NikkiState()
    planner = AIPlanner(state)

    with patch.object(planner, "_map_tool_to_command", return_value="clear all memory"):
        res = planner.execute_tool("forget_all", {})
        assert res.ok is False
        assert "restricted" in res.speech.lower()


def test_planner_ask_user_opens_thread():
    """M6.3: ask_user creates an open thread so the next user input answers."""
    state = NikkiState()
    threads_store = threads.ThreadStore()
    state.threads = threads_store
    journal = MockJournal()
    state.journal = journal

    planner = AIPlanner(state)
    res = planner.execute_tool("ask_user", {"question": "What is your target score?"})

    assert res.ok is True
    assert res.intent == "ASK_USER"
    assert threads_store.active() is not None
    assert threads_store.active().question == "What is your target score?"
    assert any(a[0] == "ask_user" for a in journal.actions)


def test_planner_propose_later_schedules_agenda():
    """M6.3: propose_later adds a delayed proposal to the Agenda."""
    state = NikkiState()
    ag = agenda.Agenda()
    state.agenda = ag
    journal = MockJournal()
    state.journal = journal

    planner = AIPlanner(state)
    res = planner.execute_tool("propose_later", {"text": "Ready to resume DSA?", "delay_seconds": 120.0})

    assert res.ok is True
    assert res.intent == "PROPOSE_LATER"
    assert len(ag._pending) == 1
    p = ag._pending[0]
    assert p.text == "Ready to resume DSA?"
    assert p.source == "ai_planner"
    assert p.not_before > p.created_at
    assert any(a[0] == "propose_later" for a in journal.actions)


def test_planner_inert_without_api_key(monkeypatch):
    """M6: In offline mode without API key, planner returns empty PlanResult without raising."""
    monkeypatch.delenv("NIKKI_LLM_API_KEY", raising=False)
    state = NikkiState()
    planner = AIPlanner(state)
    res = planner.plan_and_run("prepare me for interview")
    assert res.ok is True
    assert res.steps == []
    assert res.final_speech == ""


def test_planner_multi_step_execution(monkeypatch):
    """M6: Multi-step planning loop executes tool calls and returns final assistant speech."""
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    state = NikkiState()
    threads_store = threads.ThreadStore()
    state.threads = threads_store
    journal = MockJournal()
    state.journal = journal
    planner = AIPlanner(state)

    mock_resp_1 = MagicMock()
    mock_resp_1.status_code = 200
    mock_resp_1.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "tool_calls": [{
                    "id": "call_1",
                    "function": {
                        "name": "set_reminder",
                        "arguments": '{"text": "mock interview in 1 hour"}',
                    },
                }],
            }
        }]
    }

    mock_resp_2 = MagicMock()
    mock_resp_2.status_code = 200
    mock_resp_2.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": "I've set your reminder and prepared your review session.",
            }
        }]
    }

    with patch("requests.post", side_effect=[mock_resp_1, mock_resp_2]):
        result = planner.plan_and_run("prepare me for my interview tomorrow")

    assert result.ok is True
    assert len(result.steps) == 1
    assert result.steps[0].tool_name == "set_reminder"
    assert result.final_speech == "I've set your reminder and prepared your review session."


def test_handing_a_job_to_the_browser_agent_ends_the_planner_turn(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    planner = AIPlanner(NikkiState())
    ran = []
    monkeypatch.setattr(planner, "execute_tool", lambda name, args: ran.append((name, args)) or MagicMock(ok=True, intent="AGENT_TASK", speech="On it.", data={}))

    def tool_call(goal):
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"choices": [{"message": {"role": "assistant", "tool_calls": [{
            "id": "c", "function": {"name": "run_task", "arguments": '{"goal": "%s"}' % goal}}]}}]}
        return resp

    with patch("requests.post", side_effect=[tool_call("find a hotel in goa"), tool_call("find the best laptop")]) as post:
        result = planner.plan_and_run("find me a good hotel in goa")

    assert ran == [("run_task", {"goal": "find a hotel in goa"})]
    assert post.call_count == 1
    assert result.ok and result.final_speech == ""


@pytest.mark.parametrize("said", [
    "Proud of you",
    "What's your name",
    "I'm not very sure",
    "ये लिए तुने तुने चेख्छा सर तास्क मेनेसर ग़े बूत है",
])
def test_chat_handed_to_the_task_agent_falls_back_to_a_chat_reply(monkeypatch, said):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    planner = AIPlanner(NikkiState())
    ran = []
    monkeypatch.setattr(planner, "execute_tool", lambda name, args: ran.append((name, args)))
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"choices": [{"message": {"role": "assistant", "tool_calls": [{
        "id": "c", "function": {"name": "run_task", "arguments": json.dumps({"goal": said})}}]}}]}

    with patch("requests.post", side_effect=[resp]) as post:
        result = planner.plan_and_run(said)

    assert ran == []
    assert post.call_count == 1
    assert result.ok is False and not result.steps


@pytest.mark.parametrize("said,goal,expected", [
    ("find me a good hotel in goa", "find a hotel in goa", True),
    ("can you get me tickets for the match on saturday", "can you get me tickets for the match on saturday", True),
    ("टास्क मैनेजर खोलो", "open task manager", True),
    ("Proud of you", "Proud of you", False),
    ("my sister is looking for a job", "my sister is looking for a job", False),
    ("anything", "", False),
])
def test_handoff_is_a_task(said, goal, expected):
    from nikki.ai.planner import handoff_is_a_task

    assert handoff_is_a_task(said, {"goal": goal}) is expected


def test_ask_user_speaks_through_the_orchestrator_when_state_has_one():
    calls = []
    state = NikkiState()
    state.threads = threads.ThreadStore()
    state.journal = MockJournal()
    state.orchestrator = SimpleNamespace(say=lambda text, **kw: calls.append((text, kw)))

    AIPlanner(state).execute_tool("ask_user", {"question": "What is your target score?"})

    assert calls == [("What is your target score?", {})]


def test_confirm_required_speaks_through_the_orchestrator_when_state_has_one():
    calls = []
    state = NikkiState()
    state.threads = threads.ThreadStore()
    state.orchestrator = SimpleNamespace(say=lambda text, **kw: calls.append((text, kw)))

    AIPlanner(state).execute_tool("open_app", {"app_name": "notepad"})

    assert len(calls) == 1 and ("notepad" in calls[0][0].lower() or "open" in calls[0][0].lower())


def test_plan_and_run_pauses_on_confirm_preserves_remaining_steps_and_resumes_on_yes(monkeypatch, tmp_path):
    from nikki.companion.notes import NotesStore

    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "perform", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)

    opened_apps = []
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda _t: False)
    monkeypatch.setattr(commands.app_launcher, "open_app", lambda target: opened_apps.append(target) or True)

    state = NikkiState()
    state.notes = NotesStore(path=tmp_path / "notes.json")
    state.threads = threads.ThreadStore()
    state.journal = MockJournal()

    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "open_app", "arguments": '{"app_name": "notepad"}'}},
                    {"id": "c2", "function": {"name": "add_note", "arguments": '{"text": "check sprint notes"}'}},
                    {"id": "c3", "function": {"name": "add_todo", "arguments": '{"text": "send summary"}'}},
                ],
            }
        }]
    }

    with patch("requests.post", return_value=resp) as post:
        result = AIPlanner(state).plan_and_run("open notepad, save a note, and add a todo")

    assert post.call_count == 1
    assert result.ok is True
    assert [s.tool_name for s in result.steps] == ["open_app"]
    assert [s.tool_name for s in result.remaining_steps] == ["add_note", "add_todo"]
    assert opened_apps == []
    assert state.notes.notes() == []
    assert state.notes.pending_todos() == []

    active = state.threads.active()
    assert active is not None and active.kind == threads.CONFIRM
    assert [s["tool_name"] for s in active.context["remaining_steps"]] == ["add_note", "add_todo"]

    commands.handle("yes", None, state)

    assert state.threads.active() is None
    assert opened_apps == ["notepad"]
    assert [n["text"] for n in state.notes.notes()] == ["check sprint notes"]
    assert [t["text"] for t in state.notes.pending_todos()] == ["send summary"]


def test_plan_and_run_cascades_multiple_confirmations_and_clears_on_decline(monkeypatch, tmp_path):
    from nikki.companion.notes import NotesStore

    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "perform", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)

    opened_apps = []
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda _t: False)
    monkeypatch.setattr(commands.app_launcher, "open_app", lambda target: opened_apps.append(target) or True)

    state = NikkiState()
    state.notes = NotesStore(path=tmp_path / "notes.json")
    state.threads = threads.ThreadStore()

    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "open_app", "arguments": '{"app_name": "notepad"}'}},
                    {"id": "c2", "function": {"name": "open_app", "arguments": '{"app_name": "calculator"}'}},
                    {"id": "c3", "function": {"name": "add_note", "arguments": '{"text": "both opened"}'}},
                ],
            }
        }]
    }

    with patch("requests.post", return_value=resp):
        AIPlanner(state).plan_and_run("open notepad, open calculator, and take a note")

    commands.handle("yes", None, state)
    assert opened_apps == ["notepad"]
    second_thread = state.threads.active()
    assert second_thread is not None and second_thread.kind == threads.CONFIRM
    assert [s["tool_name"] for s in second_thread.context["remaining_steps"]] == ["add_note"]
    assert state.notes.notes() == []

    # Declining the second confirmation clears the remaining plan cleanly
    commands.handle("no", None, state)
    assert state.threads.active() is None
    assert opened_apps == ["notepad"]
    assert state.notes.notes() == []
    assert "remaining_steps" not in second_thread.context


def test_plan_and_run_ask_user_mid_plan_resumes_remaining_steps_on_answer(monkeypatch, tmp_path):
    from nikki.companion.notes import NotesStore
    from nikki.companion.reminders import ReminderStore

    monkeypatch.setenv("NIKKI_LLM_API_KEY", "test-key")
    monkeypatch.setenv("NIKKI_AI_TOOLS", "true")
    monkeypatch.setattr(commands, "AI_TOOLS", True)
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "perform", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)

    state = NikkiState()
    state.notes = NotesStore(path=tmp_path / "notes.json")
    state.reminders = ReminderStore(path=tmp_path / "reminders.json")
    state.threads = threads.ThreadStore()

    first_turn = MagicMock(status_code=200)
    first_turn.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "ask_user", "arguments": '{"question": "What time should the reminder be?"}'}},
                    {"id": "c2", "function": {"name": "add_note", "arguments": '{"text": "follow-up saved"}'}},
                ],
            }
        }]
    }
    answer_turn = MagicMock(status_code=200)
    answer_turn.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {"id": "c3", "function": {"name": "set_reminder", "arguments": '{"text": "call Alex in 15 minutes"}'}},
                ],
            }
        }]
    }
    final_turn = MagicMock(status_code=200)
    final_turn.json.return_value = {
        "choices": [{"message": {"role": "assistant", "content": "Reminder set for 15 minutes."}}]
    }

    with patch("requests.post", side_effect=[first_turn, answer_turn, final_turn]):
        result = AIPlanner(state).plan_and_run("remind me to call Alex and save a note")

        assert [s.tool_name for s in result.steps] == ["ask_user"]
        assert [s.tool_name for s in result.remaining_steps] == ["add_note"]
        assert state.notes.notes() == []

        commands.handle("in 15 minutes", None, state)

    # set_reminder opened a CONFIRM thread and kept add_note queued in remaining_steps
    confirm_thread = state.threads.active()
    assert confirm_thread is not None and confirm_thread.kind == threads.CONFIRM
    assert [s["tool_name"] for s in confirm_thread.context["remaining_steps"]] == ["add_note"]
    assert state.notes.notes() == []

    commands.handle("yes", None, state)

    assert state.threads.active() is None
    assert [n["text"] for n in state.notes.notes()] == ["follow-up saved"]
    assert any("call alex" in (r.get("what") or "").lower() for r in state.reminders.pending())


def test_execute_handoff_run_task_avoids_text_roundtrip(monkeypatch):
    from nikki.agent import control as agent_control

    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    started = []
    monkeypatch.setattr(
        agent_control,
        "start",
        lambda st, goal, kind=None: started.append((goal, kind)) or (True, f"Started: {goal}"),
    )

    state = NikkiState()
    state.journal = MockJournal()
    goal = "compare prices: laptop A vs laptop B\ninclude warranty"
    res = AIPlanner(state).execute_tool("run_task", {"goal": goal, "kind": "research"})

    assert res.ok is True
    assert res.intent == "AGENT_TASK"
    assert started == [(goal, "research")]
    assert any(intent == "planner_run_task" for intent, _ in state.journal.actions)
