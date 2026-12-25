"""P0-T10: one whole turn end to end. A tap opens the mic, the phrase is
captured and recognized (real stt.listen), the command runs (real
commands.handle), the reply is spoken (real tts, voiceless) and lands in the
conversation history and journal -- with only the microphone, the speech
model and the voice model replaced. Pins that the pieces still fit together,
and that a turn with those three mocked is quick."""
from types import SimpleNamespace

import pytest
import speech_recognition as sr
from PySide6.QtWidgets import QApplication

from nikki.core.orchestrator import Trace
from nikki.ai.conversation import ConversationContext
from nikki.ai.session_journal import SessionJournal
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core import latency
from nikki.core.bus import EventBus
from nikki.core.state import NikkiState
from nikki.interaction import stt, tts
from nikki.ui import bubble

MOCKED_TURN_BUDGET_S = 0.5


class _OpenMic:
    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


@pytest.fixture
def state(tmp_path):
    QApplication.instance() or QApplication([])
    bus = EventBus()
    s = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        conversation=ConversationContext(),
        journal=SessionJournal(tmp_path / "journal"),
        threads=ThreadStore(),
        needs=SimpleNamespace(applied=[], apply_event=lambda e: s.needs.applied.append(e)),
        session=SimpleNamespace(reset=lambda: None),
        affection=SimpleNamespace(nickname=lambda: None, greeting=lambda: "Hi!", record=lambda *_a, **_k: None),
        relationship_memory=SimpleNamespace(mark=lambda *_a: None, note_conversation=lambda: None),
        personality=SimpleNamespace(traits=lambda: {}),
    )
    s.journal.subscribe_to(bus)
    s.threads.attach_bus(bus)
    return s


@pytest.fixture
def turn(state, monkeypatch):
    """Everything real except the mic (a synthetic phrase), the speech model
    (the stubbed Google path) and the voice (voiceless tts)."""
    monkeypatch.setattr(stt, "_microphone", lambda: _OpenMic())
    monkeypatch.setattr(stt._recognizer, "listen", lambda source, **_k: sr.AudioData(b"\0\0" * 16_000, 16_000, 2))
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio, **_kw: "what time is it")
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [lambda text, mood, priority: NikkiState.record_spoken(state, text, mood, priority)])
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.system_control, "say_current_time", lambda: tts.say("It's 3 PM."))
    latency.reset()
    worker = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    worker.state, worker.bus = state, state.bus
    worker.level_meter = SimpleNamespace(start=lambda: None, stop=lambda: None)
    worker._last_exchange_at = float("-inf")
    worker._needs_reauth = lambda: False
    worker.orchestrator = SimpleNamespace(trace=Trace(), say=lambda text, mood=None, **kw: bubble.tts.say(text, mood=mood, **kw), perform=lambda text, emotion=None, **kw: bubble.tts.perform(text, emotion, **kw))
    yield worker
    latency.reset()


def test_a_tap_hears_the_phrase_runs_the_command_and_speaks_the_reply(state, turn):
    statuses = []
    state.bus.subscribe("state_changed", lambda status="", **_k: statuses.append(status))

    turn._listen_and_respond(browser=None)

    assert stt.last_status == "heard"
    assert tts.last_said == "It's 3 PM."
    history = state.conversation.build_history()
    assert {"role": "user", "content": "what time is it"} in history
    assert any(m["role"] == "assistant" and "It's 3 PM." in m["content"] for m in history)
    journal = [(e.kind, e.summary) for e in state.journal.recent(50)]
    assert ("user_said", "what time is it") in journal and ("nikki_said", "It's 3 PM.") in journal
    assert statuses[-1] == "idle"


def test_a_mocked_turn_is_measured_and_quick(state, turn):
    turn._listen_and_respond(browser=None)

    measured = latency.summary()
    assert measured["stt"] is not None
    assert measured["turn"] is not None, "the phrase end was never tied to the reply starting"
    assert measured["turn"][0] < MOCKED_TURN_BUDGET_S


@pytest.mark.parametrize("said, expect", [
    ("nothing yaar I am feeling boring", "Bored"),
    ("what are you doing bro", "ou?"),
    ("yeah I am just planning to watch Naruto", "Naruto"),
])
def test_everyday_talk_gets_a_real_answer_when_no_model_answers(state, turn, monkeypatch, said, expect):
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio, **_kw: said)
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    turn._listen_and_respond(browser=None)
    assert expect in tts.last_said
    assert "foggy" not in tts.last_said and "learning that one" not in tts.last_said


def test_a_silent_tap_gets_one_nudge_then_a_second_chance(state, turn, monkeypatch):
    listens = []

    def fake_listen(source, phrase_time_limit=None, timeout=None):
        listens.append(timeout)
        if len(listens) == 1:
            raise sr.WaitTimeoutError()
        return sr.AudioData(b"\0\0" * 16_000, 16_000, 2)

    monkeypatch.setattr(stt._recognizer, "listen", fake_listen)
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    turn._listen_and_respond(browser=None)
    assert listens[:2] == [bubble._TAP_LISTEN_S, bubble._TAP_RETRY_S]
    assert tts.last_said == "It's 3 PM."
    said = [e.summary for e in state.journal.recent(50) if e.kind == "nikki_said"]
    assert "I'm listening." in said and "I didn't hear anything." not in said


def test_the_conversation_history_the_model_sees_drops_her_old_replies(state, turn):
    state.conversation.add_user("hey what are you doing")
    state.conversation.add_assistant("Okay! Let's update sutradhara. Here's the code.")
    for t in state.conversation._turns:
        t.at -= 7 * 86400
    turn._listen_and_respond(browser=None)
    history = state.conversation.build_history()
    assert not any("sutradhara" in m["content"] for m in history)
    assert any(m["role"] == "user" and "hey what are you doing" in m["content"] for m in history)


def test_what_are_you_doing_is_small_talk_not_who_are_you():
    from nikki.automation.command_intents import _asks_about_nikki

    for chatty in ("what are you doing bro", "what are you up to", "what are you watching"):
        assert not _asks_about_nikki(chatty)
    for about in ("what are you", "who are you", "tell me about yourself", "who made you"):
        assert _asks_about_nikki(about)


def _heard(monkeypatch, text):
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio, **_kw: text)
    monkeypatch.setattr(commands.llm, "available", lambda: False)


@pytest.mark.parametrize("said, mode", [
    ("follow me", "follow"),
    ("come here", "follow"),
    ("stay here", "stop"),
    ("stop following me", "stop"),
    ("get down", "get_down"),
])
def test_voice_commands_ask_the_pet_where_to_go(state, turn, monkeypatch, said, mode):
    requests = []
    state.bus.subscribe("companion_request", lambda **payload: requests.append(payload["mode"]))
    _heard(monkeypatch, said)
    turn._listen_and_respond(browser=None)
    assert requests == [mode]
    assert tts.last_said


def test_sit_on_my_window_needs_a_window_she_can_see(state, turn, monkeypatch):
    requests = []
    state.bus.subscribe("companion_request", lambda **payload: requests.append(payload["mode"]))
    _heard(monkeypatch, "sit on my window")
    turn._listen_and_respond(browser=None)
    assert requests == [] and "app awareness" in tts.last_said
    state.context = SimpleNamespace(current_window_rect=(100, 300, 1200, 900))
    turn._listen_and_respond(browser=None)
    assert requests == ["sit_window"]


def test_a_request_with_more_in_it_is_not_taken_for_follow_me(state, turn, monkeypatch):
    requests = []
    state.bus.subscribe("companion_request", lambda **payload: requests.append(payload["mode"]))
    _heard(monkeypatch, "come here and tell me a joke")
    turn._listen_and_respond(browser=None)
    assert requests == []


def test_are_you_nikki_counts_misheard_names():
    from nikki.automation.command_intents import _asks_about_nikki, _asks_are_you_nikki

    for asked in ("are you nikki?", "Are you Nicky", "is this nikkei", "you are niki right", "are you really nikki"):
        assert _asks_are_you_nikki(asked) and _asks_about_nikki(asked)
    for other in ("open nikki's settings", "hey nikki what time is it", "are you okay"):
        assert not _asks_are_you_nikki(other)


def test_who_are_you_gets_a_fixed_answer_but_chat_about_her_does_not():
    from nikki.automation.command_intents import _asks_are_you_nikki

    for asked in ("who are you", "Who are you exactly?", "but what are you", "nikki, who are you"):
        assert _asks_are_you_nikki(asked)
    for other in ("tell me about yourself", "who made you", "who are you talking to"):
        assert not _asks_are_you_nikki(other)


def test_are_you_a_bot_gets_a_fixed_answer():
    from nikki.automation.command_intents import _asks_about_nikki

    for asked in ("are you a chatbot?", "Are you an AI", "are you a real human", "r u a bot"):
        assert _asks_about_nikki(asked)
    for other in ("are you available", "are you okay", "are you there"):
        assert not _asks_about_nikki(other)
