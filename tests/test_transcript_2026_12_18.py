from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.ai import llm, threads, topic
from nikki.ai import request_router as rr
from nikki.ai.threads import ThreadStore
from nikki.automation import commands, web_actions
from nikki.companion import info
from nikki.core import speech_arbiter
from nikki.core.intents import REGISTRY
from nikki.interaction import stt

TRANSCRIPT = [
    "can we talk something",
    "yeah I just want to know about like how that AI works",
    "about AI how we actually work what is the architecture when it started where it is right now "
    "complete history like a story",
    "can you tell me the can you tell the complete story",
]


def _tool(name, **args):
    return rr.Decision("tool", name, args)


@pytest.fixture
def state(monkeypatch):
    from nikki.avatar import body_log

    monkeypatch.setattr(commands.history, "record", Mock())
    monkeypatch.setattr(body_log, "shared", Mock())
    return SimpleNamespace(muted=False, threads=ThreadStore(), bus=None, journal=Mock(), conversation=None)


def test_asking_for_topic_options_is_chat_not_interview_practice():
    spoken = "here you can give me some options I will pick the topic"
    assert rr.plan(spoken, _tool("start_interview", topic="")).action == "chat"
    assert rr.plan(spoken, _tool("start_interview", topic="weakest")).action == "chat"


def test_an_interview_still_starts_when_the_user_asks_for_one():
    spoken = "start a mock interview on react"
    assert rr.plan(spoken, _tool("start_interview", topic="react")).action in ("run", "ask")


def test_the_planner_drops_an_interview_the_user_never_asked_for():
    from nikki.ai import planner

    assert planner.own_words_missing("start_interview", "give me some options, i will pick the topic")
    assert not planner.own_words_missing("start_interview", "quiz me on system design")
    assert not planner.own_words_missing("web_search", "anything at all")


def test_no_followed_by_a_new_request_is_handled_as_that_request(state, monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, *a, **k: said.append(text))
    state.threads.open(threads.CONFIRM, "Do you want me to practice questions on your weakest topic?",
                       context={"pending_intent": "PRACTICE_WEAK_TOPIC", "text": "practise weak topic"})
    result = commands._resolve_open_thread("no I am saying like we can talk something", state)
    assert result == "we can talk something"
    assert state.threads.active() is None
    assert "Cancelled." not in said


def test_a_plain_no_still_cancels(state, monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, *a, **k: said.append(text))
    state.threads.open(threads.CONFIRM, "Do you want me to practice questions on your weakest topic?",
                       context={"pending_intent": "PRACTICE_WEAK_TOPIC", "text": "practise weak topic"})
    assert commands._resolve_open_thread("no thanks", state) is True
    assert said == ["Cancelled."]


@pytest.mark.parametrize("reply, rest", [
    ("no I am saying like we can talk something", "we can talk something"),
    ("no, I want to hear about space", "I want to hear about space"),
    ("no no I meant play some jazz", "play some jazz"),
    ("no I meant calculator", "calculator"),
    ("no, I mean the second one", "the second one"),
    ("no thanks", ""),
    ("no I do", ""),
    ("no, not now", ""),
    ("no don't do that", ""),
])
def test_rest_after_no(reply, rest):
    assert threads.rest_after_no(reply) == rest


@pytest.mark.parametrize("spoken", TRANSCRIPT[2:] + ["tell me the history of rome", "how does a jet engine work"])
def test_asking_for_the_whole_story_gets_a_full_answer(spoken):
    system = llm.conversation_messages(spoken, {"mood": "content"}, [])[0]["content"]
    assert "1-2 brief sentences" not in system
    assert "just start telling it" in system
    assert llm.conversation_max_tokens(spoken) > llm.conversation_max_tokens("what time is it")


def test_small_talk_stays_short():
    system = llm.conversation_messages("i had a long day", {"mood": "content"}, [])[0]["content"]
    assert "1-2 brief sentences" in system


def test_the_conversation_topic_is_ai():
    assert topic.current(TRANSCRIPT) == "AI"
    assert topic.current(["i had a long day", "make me laugh"]) == ""


def test_speech_recognition_hears_the_topic(monkeypatch):
    monkeypatch.setattr(stt, "_context_hint", "")
    plain = stt.whisper_prompt()
    stt.set_context_hint("AI")
    assert stt.whisper_prompt().endswith("We are talking about AI.")
    assert stt.whisper_prompt().startswith(plain)
    stt.set_context_hint("")
    assert stt.whisper_prompt() == plain


def test_each_user_turn_refreshes_the_topic_hint(state, monkeypatch):
    from nikki.ai.conversation import ConversationContext

    hints = []
    monkeypatch.setattr(commands.stt, "set_context_hint", hints.append)
    monkeypatch.setattr(commands, "_apply_passive_memory", lambda *a: None)
    state.conversation = ConversationContext(path=None)
    for line in TRANSCRIPT[:3]:
        commands._record_user_turn(line, state)
    assert hints[-1] == "AI"


def test_the_router_sees_the_topic_so_a_misheard_word_can_be_read_in_context():
    msgs = rr._messages("I said you something about to research about AI Allah how it started", None, "AI")
    assert "Conversation topic so far: AI." in msgs[1]["content"]
    assert "misheard" in msgs[0]["content"]
    assert rr._messages("play jazz", None)[1]["content"] == "play jazz"


def test_a_named_site_is_kept_when_the_model_drops_it():
    p = rr.plan("can you check in the Wikipedia about AI", _tool("web_search", query="AI"))
    assert p.command == "search AI on wikipedia"


@pytest.mark.parametrize("query, expected", [
    ("AI on wikipedia", ("AI", "wikipedia")),
    ("in the wikipedia about AI", ("AI", "wikipedia")),
    ("lofi beats on youtube", ("lofi beats", "youtube")),
    ("react tutorials", ("react tutorials", "")),
])
def test_split_site(query, expected):
    assert info.split_site(query) == expected


def test_a_wikipedia_search_opens_wikipedia_and_reads_the_summary(state, monkeypatch):
    opened, summaries = [], []
    monkeypatch.setattr(web_actions, "search_allowed", lambda: True)
    monkeypatch.setattr(web_actions, "in_open_browser", lambda: True)
    monkeypatch.setattr(web_actions, "browse_open", lambda url: opened.append(url) or url)
    monkeypatch.setattr(info, "who_is", lambda q: summaries.append(q))
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    state.accessibility = None
    intent = REGISTRY.get("WEB_SEARCH")
    res = intent.handler(state, "search AI on wikipedia", browser=None)
    assert opened == [info.site_search_url("wikipedia", "AI")] and summaries == ["AI"]
    assert res.detail == "AI on wikipedia"
    assert info.site_search_url("wikipedia", "AI").startswith("https://en.wikipedia.org/wiki/Special:Search")


def _habit(urgency=0.3):
    return speech_arbiter.SpeechRequest(kind="agenda", text="Music time, buddy!", source="habit", urgency=urgency)


def _signals(since_user_spoke_s):
    return speech_arbiter.SpeechSignals(now=1000.0, since_user_spoke_s=since_user_spoke_s, chatter_ok=True,
                                        input_quiet_s=None, ambient_gap_s=0.0)


def test_habit_lines_wait_while_the_user_is_talking():
    assert speech_arbiter.hold_reason(_habit(), _signals(10.0))[0] == "in_conversation"
    assert speech_arbiter.hold_reason(_habit(), _signals(120.0)) is None
    assert speech_arbiter.hold_reason(_habit(urgency=0.9), _signals(10.0)) is None


def test_quips_wait_while_the_user_is_talking():
    arbiter = speech_arbiter.SpeechArbiter()
    quip = speech_arbiter.SpeechRequest(kind="quip", text="Hello again, friend!", urgency=0.2)
    assert arbiter.evaluate(quip, _signals(5.0)).code == "in_conversation"


def test_seconds_since_user_spoke():
    from nikki.ai.conversation import ConversationContext

    conv = ConversationContext(path=None)
    assert conv.seconds_since_user() >= 1e9
    conv.add_user("hi", now=100.0)
    assert conv.seconds_since_user(now=130.0) == pytest.approx(30.0)
    state = SimpleNamespace(conversation=conv)
    assert speech_arbiter.since_user_spoke(state) < 1e9
