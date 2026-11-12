"""M1 exit checks (docs/NIKKI_MASTER_PLAN.md), end to end:

  (a) a question Nikki asked is answered by the next tap;
  (b) a command reply and an ambient remark both land in the session
      journal and in the conversation history the LLM sees;
  (c) no fresh greeting within 90 seconds of the last exchange.

Driven through the real tap flow (BrowserWorker._listen_and_respond), the
real commands.handle(), a real EventBus and tts's real said-listener hook
-- only the microphone, the voice model and the OS are stubbed.
"""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication

from nikki.core.orchestrator import Trace
from nikki.ai import threads
from nikki.ai.conversation import ConversationContext
from nikki.ai.session_journal import SessionJournal
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core.bus import EventBus
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.ui import bubble


@pytest.fixture
def bus():
    QCoreApplication.instance() or QCoreApplication([])
    return EventBus()


@pytest.fixture
def state(bus, tmp_path):
    s = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        conversation=ConversationContext(),
        journal=SessionJournal(tmp_path / "journal"),
        threads=ThreadStore(),
        needs=SimpleNamespace(applied=[], apply_event=lambda e: s.needs.applied.append(e)),
        session=SimpleNamespace(reset=lambda: None),
        affection=SimpleNamespace(
            nickname=lambda: None, greeting=lambda: "Hi there!", record=lambda *_a, **_k: None
        ),
        relationship_memory=SimpleNamespace(mark=lambda *_a: None, note_conversation=lambda: None),
        personality=SimpleNamespace(traits=lambda: {}),
    )
    s.journal.subscribe_to(bus)
    s.threads.attach_bus(bus)
    return s


@pytest.fixture
def voice(monkeypatch, state):
    """Real tts.say/perform without the voice model: lines still go through
    the said-listener (NikkiState.record_spoken), nothing plays."""
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "last_said", tts.last_said)
    monkeypatch.setattr(
        tts, "_said_listeners", [lambda text, mood, priority: NikkiState.record_spoken(state, text, mood, priority)]
    )
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)


def _worker(state, monkeypatch, heard):
    """A BrowserWorker without its threads/monitors: just the tap flow."""
    worker = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    worker.state = state
    worker.bus = state.bus
    worker.level_meter = SimpleNamespace(start=lambda: None, stop=lambda: None)
    worker._last_exchange_at = float("-inf")
    worker._needs_reauth = lambda: False
    worker.orchestrator = SimpleNamespace(trace=Trace(), say=lambda text, mood=None, **kw: bubble.tts.say(text, mood=mood, **kw), perform=lambda text, emotion=None, **kw: bubble.tts.perform(text, emotion, **kw))
    monkeypatch.setattr(bubble.stt, "listen", lambda **_k: heard.pop(0))
    return worker


def _spoken(state):
    return [e.summary for e in state.journal.recent(100, kinds=("nikki_said",))]


# -- (a) --------------------------------------------------------------------------


def test_a_question_is_answered_by_the_next_tap(state, voice, monkeypatch):
    worker = _worker(state, monkeypatch, heard=["yes"])
    # Nikki's break nudge asked the question (ui_reactions._on_break_suggested).
    state.threads.open(threads.BREAK_OFFER, "Want to take a quick stretch or water break?")

    worker._listen_and_respond(browser=None)

    assert state.needs.applied == ["took_break"]
    assert "Hi there!" not in _spoken(state)  # the tap was the answer, not a new hello
    assert state.threads.active() is None


# -- (b) --------------------------------------------------------------------------


def test_command_and_ambient_lines_reach_journal_and_llm_history(state, voice, monkeypatch):
    monkeypatch.setattr(commands.system_control, "say_current_time", lambda: tts.say("It's 3 PM."))

    commands.handle("what time is it", None, state)
    tts.perform("Ooh, nice song!", "playful")  # what _say_ambient does for a music remark

    journal = [(e.kind, e.summary) for e in state.journal.recent(100)]
    assert ("user_said", "what time is it") in journal
    assert ("nikki_said", "It's 3 PM.") in journal
    assert ("nikki_said", "Ooh, nice song!") in journal

    history = state.conversation.build_history()
    assert history[0] == {"role": "user", "content": "what time is it"}
    assistant = " ".join(m["content"] for m in history if m["role"] == "assistant")
    assert "It's 3 PM." in assistant and "Ooh, nice song!" in assistant


# -- (c) --------------------------------------------------------------------------


def test_no_greeting_within_90_seconds_of_the_last_exchange(state, voice, monkeypatch):
    worker = _worker(state, monkeypatch, heard=["hello", "hello again", "hello once more"])
    monkeypatch.setattr(bubble, "handle", lambda *_a, **_k: None)
    greetings = []
    state.bus.subscribe("greeted", lambda **_k: greetings.append(1))

    worker._listen_and_respond(browser=None)  # first tap: greeted
    worker._listen_and_respond(browser=None)  # seconds later: straight to listening
    assert len(greetings) == 1

    worker._last_exchange_at -= bubble._GREETING_QUIET_S + 1  # a while later
    worker._listen_and_respond(browser=None)
    assert len(greetings) == 2


def test_greeting_is_silent_and_never_delays_the_mic(state, voice, monkeypatch):
    worker = _worker(state, monkeypatch, heard=["hello"])
    monkeypatch.setattr(bubble, "handle", lambda *_a, **_k: None)
    order = []
    monkeypatch.setattr(bubble.tts, "perform", lambda *a, **k: order.append("perform"))
    monkeypatch.setattr(bubble.stt, "listen", lambda **_k: order.append("listen") or "hello")

    worker._listen_and_respond(browser=None)

    assert order[0] == "listen"
    assert "perform" not in order
    assert not [s for s in _spoken(state) if s.startswith(("Hi", "Hey"))]


def test_should_greet_is_off_while_a_question_is_open(state, monkeypatch):
    worker = _worker(state, monkeypatch, heard=[])
    assert worker._should_greet() is True
    state.threads.open(threads.PLAN_TODAY, "What are we starting with?")
    assert worker._should_greet() is False


def test_silent_greeting_still_marks_the_first_nickname_milestone(state, voice, monkeypatch):
    worker = _worker(state, monkeypatch, heard=["hello"])
    monkeypatch.setattr(bubble, "handle", lambda *_a, **_k: None)
    monkeypatch.setattr(state.affection, "nickname", lambda: "Boss")
    marked = []
    monkeypatch.setattr(state.relationship_memory, "mark", lambda key, *a, **k: marked.append(key))

    worker._listen_and_respond(browser=None)

    assert marked == ["first_nickname"]


def test_a_tap_while_the_speech_model_is_still_loading_says_so_instead_of_hanging(state, voice, monkeypatch):
    worker = _worker(state, monkeypatch, heard=[])  # any listen would pop from an empty list and fail
    monkeypatch.setattr(bubble.stt, "ready", lambda: False)
    statuses = []
    state.bus.subscribe("state_changed", lambda status="", **_k: statuses.append(status))

    worker._listen_and_respond(browser=None)

    assert _spoken(state) == [bubble._STILL_LOADING_LINE]
    assert statuses[-1] == "idle"
