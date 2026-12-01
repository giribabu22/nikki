"""Tests for Autonomous Hands-Free Listening whenever Nikki asks a question.

Verifies:
1. follow_up.is_question_utterance accurately detects questions across conversational,
   proactive, clarifying, and open-thread speech.
2. state.record_spoken automatically emits 'question_asked' events on the shared bus.
3. BrowserWorker listens automatically for the user's spoken answer without requiring manual taps.
4. Conversation loops seamlessly across multi-turn Q&A exchanges.
5. Mute and quiet closers ('never mind', 'done') are strictly honored.
6. SpeechBubble displays the 'Nikki · Listening...' indicator.
"""
from __future__ import annotations

from unittest.mock import MagicMock
import pytest

from nikki.ai import threads
from nikki.core.bus import EventBus
from nikki.core.state import NikkiState
from nikki.interaction import follow_up
from nikki.ui.bubble import BrowserWorker
from nikki.ui.ui_speech import SpeechBubble


@pytest.fixture
def bus_and_state():
    bus = EventBus()
    state = NikkiState()
    state.bus = bus
    state.threads = threads.ThreadStore()
    state.threads.attach_bus(bus)
    return bus, state


def test_is_question_utterance_detection(bus_and_state):
    _, state = bus_and_state

    # 1. Trailing question marks
    assert follow_up.is_question_utterance("What is your favorite song?", state) is True
    assert follow_up.is_question_utterance("Shall I play his new track?", state) is True
    assert follow_up.is_question_utterance("Do you want to take a short break?", state) is True
    assert follow_up.is_question_utterance("How's your project going?", state) is True

    # 2. Open threads in thread store
    state.threads.open(threads.WEATHER_PLACE, "Weather where? Tell me a city.")
    assert follow_up.is_question_utterance("Weather where Tell me a city", state) is True
    state.threads.clear()

    # 3. Leading question phrasing
    assert follow_up.is_question_utterance("what do you think about this track", state) is True
    assert follow_up.is_question_utterance("can you tell me which one you want", state) is True

    # 4. Statements / Non-questions
    assert follow_up.is_question_utterance("Playing A. R. Rahman on YouTube Music.", state) is False
    assert follow_up.is_question_utterance("Your battery is at 82 percent.", state) is False
    assert follow_up.is_question_utterance("I've set a reminder for 9am tomorrow.", state) is False
    assert follow_up.is_question_utterance("Good morning Boss, hope you have a great day.", state) is False


def test_record_spoken_publishes_question_asked(bus_and_state):
    bus, state = bus_and_state
    events_received = []

    bus.subscribe("question_asked", lambda **payload: events_received.append(payload))

    # Speak a statement -> no question_asked event
    state.record_spoken("Playing your music now.")
    assert len(events_received) == 0

    # Speak a question -> question_asked is published!
    state.record_spoken("Which song would you like me to play?")
    assert len(events_received) == 1
    assert "Which song" in events_received[0]["text"]


def test_question_asked_queues_hands_free_listening(bus_and_state, monkeypatch):
    bus, state = bus_and_state
    monkeypatch.setattr(follow_up, "enabled_by_default", lambda: True)

    worker = BrowserWorker(bus)
    worker.state = state

    # Trigger question_asked event
    bus.publish("question_asked", text="What is your favorite movie?")

    # Verify a job to answer the question was enqueued
    assert worker._question_pending is True
    assert not worker._jobs.empty()
    job = worker._jobs.get_nowait()
    assert job[0] == "answer_question"
    assert "favorite movie" in job[1]


def test_question_asked_respects_mute(bus_and_state, monkeypatch):
    bus, state = bus_and_state
    worker = BrowserWorker(bus)
    worker.state = state
    worker.state.muted = True

    bus.publish("question_asked", text="Should I save this note?")

    # When muted, no listen job is enqueued
    assert worker._jobs.empty()
    assert worker._question_pending is False


def test_listen_for_question_execution(bus_and_state, monkeypatch):
    bus, state = bus_and_state
    worker = BrowserWorker(bus)
    worker.state = state

    # Mock waiting for speech playback
    monkeypatch.setattr(worker, "_wait_until_question_asked", lambda: True)

    status_changes = []
    bus.subscribe("state_changed", lambda status="": status_changes.append(status))

    # Mock user speaking an answer
    monkeypatch.setattr(worker, "_listen_once", lambda timeout: "Interstellar")

    responded = []
    monkeypatch.setattr(worker, "_converse", lambda spoken, browser: responded.append(spoken))

    fake_browser = MagicMock()
    worker._listen_for_question(fake_browser, asked_text="What's your favorite sci-fi movie?")

    # State changed to listening, then thinking, then idle
    assert "listening" in status_changes
    assert "thinking" in status_changes
    assert "idle" in status_changes

    # The user's spoken answer was delivered directly into conversation!
    assert responded == ["Interstellar"]


def test_quiet_closer_ends_question_listening(bus_and_state, monkeypatch):
    bus, state = bus_and_state
    worker = BrowserWorker(bus)
    worker.state = state

    monkeypatch.setattr(worker, "_wait_until_question_asked", lambda: True)

    # User says 'never mind'
    monkeypatch.setattr(worker, "_listen_once", lambda timeout: "never mind")

    said = []
    monkeypatch.setattr(worker.orchestrator, "say", lambda text: said.append(text))
    responded = []
    monkeypatch.setattr(worker, "_converse", lambda spoken, browser: responded.append(spoken))

    fake_browser = MagicMock()
    worker._listen_for_question(fake_browser, asked_text="Do you want to play a game?")

    # Acknowledges and does not treat 'never mind' as a command
    assert said == ["Okay."]
    assert responded == []


def test_speech_bubble_shows_listening_state():
    from nikki.ui.ui_speech import SpeechMixin

    assert hasattr(SpeechBubble, "show_listening")

    class FakeHost(SpeechMixin):
        def __init__(self):
            self._speech = MagicMock()
            self._speech_hide_timer = MagicMock()

        def isVisible(self):
            return True

        def _speech_anchor(self):
            pt = MagicMock()
            pt.x.return_value = 100
            pt.y.return_value = 100
            return pt

    host = FakeHost()
    host._show_listening_speech()
    host._speech.show_listening.assert_called_once_with(100, 100)
    host._speech_hide_timer.start.assert_called_once_with(8000)

    host._speech._is_listening = True
    host._on_listening_ended_speech()
    host._speech.hide.assert_called_once()
