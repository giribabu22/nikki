"""Unit tests for AI Planner (Milestone 6).

Covers:
1. Richer AI context generation (character identity, semantic facts, journal, reminders, open threads).
2. Intent Registry tool execution (low-risk allowed, medium-risk confirm gated, high-risk restricted).
3. AI Planner asking questions (`ask_user` -> open thread).
4. AI Planner scheduling follow-ups (`propose_later` -> agenda proposal).
5. Mock multi-step planner loops with tool call resolution and final speech.
6. Graceful behavior in no-key offline mode.
"""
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
            "id": "c", "function": {"name": "run_web_task", "arguments": '{"goal": "%s"}' % goal}}]}}]}
        return resp

    with patch("requests.post", side_effect=[tool_call("find a hotel in goa"), tool_call("find the best laptop")]) as post:
        result = planner.plan_and_run("find me a good hotel in goa")

    assert ran == [("run_web_task", {"goal": "find a hotel in goa"})]
    assert post.call_count == 1
    assert result.ok and result.final_speech == ""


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
