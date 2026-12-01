"""Tests for Contextual Task & Action Execution during Multi-turn Conversation.

Verifies that Nikki can seamlessly converse, understand references to artists, actors,
movies, events, or topics discussed in conversation, resolve pronouns and contextual
phrases (e.g. 'play that song', 'play his new song', 'the actor we talked about',
'remind me about that', 'look that up'), execute safe tools via the Intent Registry,
and respond with natural, warm conversational speech and synchronized avatar animations.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from nikki.ai import agenda, llm, threads
from nikki.ai.conversation import ConversationContext
from nikki.ai.planner import AIPlanner, TOOL_DEFINITIONS
from nikki.automation import commands, web_actions
from nikki.core.intents import ActionResult, REGISTRY
from nikki.core.state import NikkiState
from nikki.interaction import tts


@pytest.fixture
def chat_state():
    state = NikkiState()
    state.conversation = ConversationContext()
    state.threads = threads.ThreadStore()
    state.agenda = agenda.Agenda()
    return state


def test_is_contextual_action_detection(chat_state):
    """Verifies that _is_contextual_action correctly identifies contextual requests

    only when conversation history exists, and ignores standalone direct commands.
    """
    conv = chat_state.conversation

    # Without history: returns False
    assert commands._is_contextual_action("play his new song", conv) is False
    assert commands._is_contextual_action("play that song", conv) is False

    # Seed conversation history
    conv.add_user("Do you like A. R. Rahman?")
    conv.add_spoken("Yes! He is an incredible composer, especially his Roja and Slumdog Millionaire scores.")

    # Contextual music references
    assert commands._is_contextual_action("play his new song", conv) is True
    assert commands._is_contextual_action("play that song", conv) is True
    assert commands._is_contextual_action("can you play his songs", conv) is True
    assert commands._is_contextual_action("play songs by that singer", conv) is True
    assert commands._is_contextual_action("the actor we talked about new songs to play", conv) is True
    assert commands._is_contextual_action("play that movie's track", conv) is True

    # Contextual tasks/actions
    assert commands._is_contextual_action("remind me about that tomorrow", conv) is True
    assert commands._is_contextual_action("look that up", conv) is True
    assert commands._is_contextual_action("search him on google", conv) is True
    assert commands._is_contextual_action("open that", conv) is True
    assert commands._is_contextual_action("what is the weather like there", conv) is True

    # Standalone non-contextual direct commands should NOT be flagged as contextual
    assert commands._is_contextual_action("play bohemian rhapsody", conv) is False
    assert commands._is_contextual_action("open notepad", conv) is False
    assert commands._is_contextual_action("weather in tokyo", conv) is False
    assert commands._is_contextual_action("remind me in 10 minutes to drink water", conv) is False


def test_is_conversation_routes_pronoun_who_is_to_llm():
    """Pronoun queries like 'who is he' or 'what about him' should route to conversation

    intelligence rather than querying Wikipedia for literal 'he' or 'him'.
    """
    assert commands._is_conversation("who is he") is True
    assert commands._is_conversation("who is she") is True
    assert commands._is_conversation("who are they") is True
    assert commands._is_conversation("tell me about him") is True


def test_planner_tool_definitions_instruct_context_resolution():
    """Verify tool definitions explicitly instruct resolving entities from conversation history."""
    tools_by_name = {t["function"]["name"]: t["function"]["description"] for t in TOOL_DEFINITIONS}

    assert "play_music" in tools_by_name
    assert "conversation history" in tools_by_name["play_music"].lower()

    assert "web_search" in tools_by_name
    assert "resolve" in tools_by_name["web_search"].lower()

    assert "set_reminder" in tools_by_name
    assert "conversation" in tools_by_name["set_reminder"].lower()


def test_planner_stores_and_passes_browser_instance(chat_state):
    """AIPlanner preserves and passes the browser instance to REGISTRY.dispatch."""
    fake_browser = MagicMock(name="FakeBrowser")
    planner = AIPlanner(chat_state, browser=fake_browser)

    assert planner.browser is fake_browser

    with patch.object(REGISTRY, "dispatch", return_value=ActionResult(intent="test", ok=True)) as mock_dispatch:
        planner.execute_tool("play_music", {"query": "A. R. Rahman Jai Ho"})
        mock_dispatch.assert_called_once()
        assert mock_dispatch.call_args[1].get("browser") is fake_browser


def test_contextual_music_request_in_conversation(chat_state, monkeypatch):
    """User talks about music, asks 'play his new song' mid-conversation,
    and Nikki resolves the artist, executes playback, and responds naturally.
    """
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(commands, "AI_TOOLS", True)

    conv = chat_state.conversation
    conv.add_user("A. R. Rahman is such a genius composer.")
    conv.add_spoken("Absolutely, his soundtracks for Roja and Bombay are timeless masterpieces.")

    fake_browser = MagicMock(name="FakeBrowser")
    played_songs = []

    def fake_play_song(browser, spoken_text):
        played_songs.append((browser, spoken_text))

    monkeypatch.setattr(web_actions, "play_song", fake_play_song)

    performed_lines = []

    def fake_perform(text, emotion=None, body=None, **kw):
        performed_lines.append((text, emotion, body))

    monkeypatch.setattr(tts, "perform", fake_perform)
    monkeypatch.setattr(tts, "say", lambda text, **kw: performed_lines.append((text, "neutral", None)))

    # Mock LLM Planner tool call resolving 'his new song' -> 'A. R. Rahman latest'
    mock_msg_tool = {
        "role": "assistant",
        "tool_calls": [{
            "id": "call_music_1",
            "function": {
                "name": "play_music",
                "arguments": json.dumps({"query": "A. R. Rahman latest"}),
            },
        }],
    }
    mock_msg_final = {
        "role": "assistant",
        "content": "Playing A. R. Rahman's latest songs on YouTube Music now! Enjoy the music!",
    }

    step_responses = [mock_msg_tool, mock_msg_final]

    def mock_chat_with_tools(messages, tools, **kwargs):
        if step_responses:
            return step_responses.pop(0)
        return None

    monkeypatch.setattr(llm, "chat_with_tools", mock_chat_with_tools)

    # User says: "Can you play his new song?"
    commands.handle("Can you play his new song?", fake_browser, chat_state, source="voice")

    # 1. Play song was called on YouTube Music with resolved artist
    assert len(played_songs) == 1
    assert "A. R. Rahman" in played_songs[0][1]

    # 2. Conversational response with happy emotion and dance body action
    assert len(performed_lines) >= 1
    speech, emotion, body = performed_lines[-1]
    assert "A. R. Rahman" in speech
    assert emotion == "happy"
    assert body == "dance"

    # 3. Spoken response recorded in conversation history
    assert any("A. R. Rahman" in msg.get("content", "") for msg in conv.build_history())


def test_contextual_task_reminder_in_conversation(chat_state, monkeypatch):
    """User discusses a meeting and asks 'remind me about that tomorrow'."""
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(commands, "AI_TOOLS", True)

    conv = chat_state.conversation
    conv.add_user("I have to submit the system architecture proposal tomorrow morning.")
    conv.add_spoken("Good luck with the proposal! Make sure to highlight the caching layer.")

    mock_msg_tool = {
        "role": "assistant",
        "tool_calls": [{
            "id": "call_remind_1",
            "function": {
                "name": "set_reminder",
                "arguments": json.dumps({"text": "submit system architecture proposal tomorrow at 9am"}),
            },
        }],
    }
    mock_msg_final = {
        "role": "assistant",
        "content": "I've set a reminder for tomorrow morning to submit your proposal!",
    }

    step_responses = [mock_msg_tool, mock_msg_final]
    monkeypatch.setattr(llm, "chat_with_tools", lambda msgs, tools, **kw: step_responses.pop(0) if step_responses else None)

    performed = []
    monkeypatch.setattr(tts, "perform", lambda text, **kw: performed.append(text))
    monkeypatch.setattr(tts, "say", lambda text, **kw: performed.append(text))

    fake_browser = MagicMock(name="FakeBrowser")
    commands.handle("Remind me about that tomorrow morning", fake_browser, chat_state)

    assert any("proposal" in p.lower() or "reminder" in p.lower() for p in performed)


def test_command_intents_resolve_contextual_song_defense_in_depth(chat_state, monkeypatch):
    """When _handle_play_music is called directly with a pronoun query,
    _resolve_contextual_song resolves the artist from conversation context.
    """
    conv = chat_state.conversation
    conv.add_user("I was listening to Taylor Swift earlier.")
    conv.add_spoken("Her Folklore album is brilliant.")

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat", lambda msgs, **kw: "Taylor Swift")

    played = []
    monkeypatch.setattr(web_actions, "play_song", lambda browser, text: played.append(text))

    fake_browser = MagicMock(name="FakeBrowser")
    REGISTRY.dispatch(chat_state, "play her new song", browser=fake_browser)

    assert len(played) == 1
    assert "Taylor Swift" in played[0]
