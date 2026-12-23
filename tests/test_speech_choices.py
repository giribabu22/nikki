"""Offline coverage for the desktop speech decision before command dispatch."""
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import speech_recognition as sr

from nikki.ai import threads
from nikki.ai.conversation import ConversationContext
from nikki.interaction import speech_choices as choices, stt
from nikki.ui import bubble


@pytest.mark.parametrize("first,second,question", [
    ("open Chrome", "close Chrome", "open or close"),
    ("open Chrome", "open Edge", "chrome or edge"),
    ("send it", "save it", "send or save"),
    ("call Ravi", "call Rani", "call"),
    ("delete file", "don't delete file", "negative"),
    ("set fifteen minutes", "set fifty minutes", "duration"),
    ("yes", "no", "yes or no"),
    ("avunu", "kaadu", "yes or no"),
    ("हाँ", "नहीं", "yes or no"),
    ("knock my computer", "lock my computer", "full request"),
])
def test_conflict_blocks_both_actions(first, second, question):
    for order in ([first, second], [second, first]):
        decision = choices.choose(order, choices.Context(), preferred=second)
        assert not decision.text
        assert all(part in decision.clarification for part in question.split(" or "))


@pytest.mark.parametrize("heard,expected", [
    ("Hey Nicky, open note bad", "open notepad"),
    ("Niki open get hub", "open github"),
    ("निक्की, Chrome खोलो", "open chrome"),
    ("YouTube kholo", "open youtube"),
    ("నిక్కీ, Chrome open cheyyi", "open chrome"),
    ("VS Code open cheyi", "open vs code"),
    ("What's up Nikki?", "What's up Nikki?"),
    ("I spoke to Nicky yesterday", "I spoke to Nicky yesterday"),
    ("don't open note bad", "don't open note bad"),
    ("open all downloads", "open all downloads"),
    ("type open note bad", "type open note bad"),
])
def test_repairs_are_scoped_to_app_requests(heard, expected):
    assert choices.choose([heard], choices.Context()).text == expected


def test_equivalent_app_names_and_existing_ranking():
    assert choices.choose(["open note bad", "open Notepad"], choices.Context()).text == "open notepad"
    assert not choices.choose(["open calc", "open calculator"], choices.Context()).clarification
    assert choices.choose(["lightbox", "lightroom"], choices.Context(), preferred="lightroom").rank == 1


def test_only_fresh_turns_and_active_question_influence_recognition():
    conv = ConversationContext()
    conv.add_user("Tell me about AI")
    conv.add_assistant("Which part interests you?")
    store = threads.ThreadStore()
    state = SimpleNamespace(conversation=conv, threads=store)
    words = ["research about all", "research about AI"]
    assert choices.choose(words, choices.Context.from_state(state)).rank == 1
    conv.add_user("Change the subject")
    assert choices.choose(words, choices.Context.from_state(state)).rank == 0
    store.open(threads.AI_QUESTION, "History or architecture?")
    pending = store.active()
    assert choices.choose(["his story", "history"], choices.Context.from_state(state)).rank == 1
    assert store.active() is pending
    store.clear()
    conv.clear()
    conv.add_user("Tell me about AI", now=time.monotonic() - 200)
    assert not choices.Context.from_state(state).recent


def test_time_and_reference_questions():
    context = choices.Context(expects="time")
    assert choices.choose(["at ate", "at eight"], context).text == "at eight"
    assert choices.choose(["at eight", "at nine"], context).clarification
    assert choices.choose(["at ate", "at eight", "at nine"], context).clarification
    assert not choices.choose(["at eight", "at 8"], context).clarification
    assert not choices.choose(["set a timer for 15 minutes", "set a timer for fifteen minutes"], context).clarification
    options = choices.Context(choices=("history", "architecture"))
    assert choices.choose(["history", "architecture"], options).clarification


def test_chart_is_only_repaired_with_conversation_evidence():
    guesses = ["can we do normal chart", "can we do normal chat"]
    assert choices.choose(guesses, choices.Context(recent=("Let's have a conversation",))).rank == 1
    assert choices.choose(guesses, choices.Context(recent=("Plot this data",))).rank == 0


@pytest.mark.parametrize("reply,expected", [("haan", "yes"), ("అవును", "yes"), ("nahi", "no"), ("కాదు", "no")])
def test_casual_reply_does_not_create_an_approval(reply, expected):
    casual = choices.Context(kind=threads.BREAK_OFFER, expects="yes_no")
    approval = choices.Context(kind=threads.CONFIRM, expects="yes_no")
    assert choices.choose([reply], casual).text == expected
    assert choices.choose([reply], approval).text == reply
    assert choices.choose(["yesterday", "yes"], approval, preferred="yes").clarification


def test_keep_dictation_and_stop_literal():
    assert choices.choose(["open note bad"], choices.Context(kind=threads.NOTE_CAPTURE)).text == "open note bad"
    assert choices.choose(["stop", "continue"], choices.Context()).text == "stop"


@pytest.mark.parametrize("kind,reply", [
    (threads.REMINDER_ACK, "done"), (threads.CONFIRM, "no thanks"), (threads.CONFIRM, "never mind"),
])
def test_closers_answer_only_an_active_thread(kind, reply):
    state = SimpleNamespace(threads=threads.ThreadStore())
    assert choices.is_closer(reply, state)
    state.threads.open(kind, "Are you done?")
    assert not choices.is_closer(reply, state)
    assert state.threads.active().kind == kind
    assert choices.is_closer("that's all", state)


@pytest.fixture
def worker(monkeypatch):
    w = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    w.state = SimpleNamespace(muted=False, threads=threads.ThreadStore())
    w.bus = Mock()
    w.level_meter = Mock()
    w.orchestrator = Mock()
    w._respond = Mock()
    w._needs_reauth = lambda: False
    w._should_greet = lambda: False
    w.conversation_mode = False
    w._in_conversation = False
    monkeypatch.setattr(bubble, "_safe_bool_setting", lambda *_: False)
    monkeypatch.setattr(bubble.voice_interrupt, "claim_handoff", lambda: None)
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    for name in ("last_status", "last_confidence", "last_avg_logprob", "last_transcribe_s"):
        monkeypatch.setattr(stt, name, None)
    monkeypatch.setattr(stt, "last_alternatives", [])
    audio = sr.AudioData(b"\0\0" * 1600, 16000, 2)
    monkeypatch.setattr(stt, "listen", lambda **kw: stt._transcribe(audio))
    return w


def _result(*alternatives):
    return {"alternative": [{"transcript": t} for t in alternatives]}


def test_desktop_retries_before_dispatch(worker, monkeypatch):
    responses = [_result("open Chrome", "close Chrome"), _result("open Chrome")]
    monkeypatch.setattr(stt._recognizer, "recognize_google", Mock(side_effect=responses))
    worker._listen_and_respond(None)
    worker.orchestrator.say.assert_called_once_with("Did you say open or close? Please repeat the full request.")
    worker._respond.assert_called_once_with("open Chrome", None)


def test_unresolved_conflict_does_not_dispatch(worker, monkeypatch):
    response = _result("send it", "save it")
    recognize = Mock(return_value=response)
    monkeypatch.setattr(stt._recognizer, "recognize_google", recognize)
    worker._listen_and_respond(None)
    assert recognize.call_count == 2
    worker._respond.assert_not_called()


def test_unrelated_alternatives_are_ignored(worker, monkeypatch):
    stt.last_alternatives = ["open Chrome", "close Chrome"]
    monkeypatch.setattr(stt, "listen", lambda **kw: "open Chrome")
    assert worker._listen_once(6) == "open Chrome"


def test_done_reaches_the_pending_reminder(worker, monkeypatch):
    worker.state.threads.open(threads.REMINDER_ACK, "Done or later?")
    worker._wait_until_question_asked = lambda: True
    monkeypatch.setattr(stt, "listen", lambda **kw: "done")
    worker._listen_for_answer(None)
    worker._respond.assert_called_once_with("done", None)
