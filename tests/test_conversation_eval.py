from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import speech_recognition as sr

from nikki.ai import llm, threads
from nikki.ai import request_router as rr
from nikki.ai.conversation import ConversationContext
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core.intents import REGISTRY
from nikki.interaction import stt, tts


class Session:
    """One conversation through the real commands.handle. Only the language
    model is replaced: it records what it was asked and what history it was
    given, so a test can check where each turn went and what it knew."""

    def __init__(self, monkeypatch, tmp_path):
        from nikki.avatar import body_log

        monkeypatch.setattr(commands.history, "record", Mock())
        monkeypatch.setattr(body_log, "shared", Mock())
        monkeypatch.setattr(commands, "_apply_passive_memory", lambda *a, **k: None)
        monkeypatch.setattr(commands.stt, "set_context_hint", lambda *_a: None)
        self.state = SimpleNamespace(
            muted=False, bus=None, journal=Mock(), threads=ThreadStore(),
            conversation=ConversationContext(path=None), accessibility=None,
        )
        self.chat: list[tuple[str, list[dict]]] = []
        self.routed: list[str] = []
        self.said: list[str] = []
        self.model_picks: dict[str, rr.Decision] = {}
        self.checker_says: dict[str, str] = {}
        self.checked: list[str] = []
        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(commands, "_ai_tools_enabled", lambda: False)
        monkeypatch.setattr(rr, "enabled", lambda: True)
        monkeypatch.setattr(rr, "decide", self._decide)
        monkeypatch.setattr(rr, "_ollama_chat", self._checker)
        monkeypatch.setattr(rr, "verify_choice", self._verify(rr.verify_choice))
        monkeypatch.setattr(commands, "_stream_ai_reply", self._reply)
        monkeypatch.setattr(commands.tts, "say", self._tts_say)
        monkeypatch.setattr(commands.tts, "perform", lambda text, *a, **k: self._tts_say(text))
        monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
        self.monkeypatch = monkeypatch

    def _tts_say(self, text, *a, **k):
        self.said.append(text)
        self.state.conversation.add_assistant(text)

    def _decide(self, text, history=None, **_kw):
        pick = self.model_picks.get(text)
        return pick or rr.Decision("chat", text=text)

    def _checker(self, model, messages, tools, timeout):
        prompt = messages[-1]["content"]
        self.checked.append(prompt)
        message = prompt.split("New message: ", 1)[1].split("\n", 1)[0]
        return {"content": self.checker_says.get(message, "NO")}

    def _verify(self, real):
        return lambda text, decision, history=None, **kw: real(text, decision, history, chat_fn=self._checker, **kw)

    def _reply(self, state, prompt, history_msgs):
        self.chat.append((prompt, list(history_msgs)))
        self._tts_say(f"reply {len(self.chat)}")
        return True

    def says(self, text, source="voice"):
        self.routed.append(text)
        commands.handle(text, None, self.state, source=source)
        return self


@pytest.fixture
def talk(monkeypatch, tmp_path):
    return Session(monkeypatch, tmp_path)


AI_CHAT = [
    "can we talk about AI",
    "how does it actually work",
    "can you explain that more simply",
    "what about the models",
]


def test_follow_ups_are_answered_by_the_model_with_the_earlier_turns(talk):
    for line in AI_CHAT:
        talk.says(line)
    assert [prompt for prompt, _h in talk.chat] == AI_CHAT
    last_prompt, history = talk.chat[-1]
    seen = " | ".join(m["content"] for m in history)
    for earlier in AI_CHAT[:-1]:
        assert earlier in seen


def test_the_topic_follows_the_conversation_and_resets_on_a_real_change(talk):
    from nikki.ai import topic

    for line in AI_CHAT:
        talk.says(line)
    assert topic.current(talk.state.conversation.recent_user_text(4)) == "AI"
    for line in ("i had a long day", "my feet hurt so much", "i want to sleep early"):
        talk.says(line)
    assert topic.current(talk.state.conversation.recent_user_text(3)) == ""


@pytest.mark.parametrize("line", [
    "can you tell the complete story",
    "yeah I just want to know about like how that AI works",
    "here you can give me some options I will pick the topic",
    "actually never mind that, let's talk about cricket",
    "hmm interesting",
])
def test_casual_talk_never_starts_a_tool_even_when_the_model_picks_one(talk, line):
    talk.model_picks[line] = rr.Decision("tool", "play_music", {"query": "something"}, model="router", text=line)
    played = []
    talk.monkeypatch.setattr(rr, "_execute_plans", lambda *a, **k: played.append(a) or (True, [], []))
    talk.says(line)
    assert not played
    assert talk.chat and talk.chat[-1][0] == line


@pytest.mark.parametrize("line", ["right", "okay", "yeah", "ya go ahead", "actually"])
def test_acknowledgements_start_nothing_and_cancel_nothing(talk, line):
    talk.model_picks[line] = rr.Decision("tool", "play_music", {"query": "something"}, model="router", text=line)
    played = []
    talk.monkeypatch.setattr(rr, "_execute_plans", lambda *a, **k: played.append(a) or (True, [], []))
    talk.says(line)
    assert not played
    assert "Cancelled." not in talk.said


def test_a_real_music_request_still_reaches_the_music_tool(talk):
    line = "play some jazz for me"
    talk.model_picks[line] = rr.Decision("tool", "play_music", {"query": "jazz"}, model="router", text=line)
    talk.checker_says[line] = "YES"
    plans = []
    talk.monkeypatch.setattr(rr, "_execute_plans", lambda state, p, **k: plans.append(p) or (True, p, []))
    talk.says(line)
    assert plans and plans[0][0].tool == "play_music"


@pytest.mark.parametrize("answer", ["ya go ahead", "yes", "yeah okay", "no", "sure"])
def test_a_bare_yes_or_no_is_not_taken_as_the_plan_note_or_place(talk, answer):
    for kind in (threads.PLAN_TODAY, threads.WEATHER_PLACE, threads.NOTE_CAPTURE, threads.TODO_CAPTURE):
        talk.state.threads.open(kind, "What now?", {})
        assert commands._resolve_open_thread(answer, talk.state) is False
        assert talk.state.threads.active() is None


def test_a_real_answer_to_a_free_text_question_still_counts(talk, monkeypatch):
    talk.state.notes = Mock()
    talk.state.notes.add_note.return_value = {"text": "buy milk"}
    talk.state.threads.open(threads.NOTE_CAPTURE, "What should I note?", {})
    assert commands._resolve_open_thread("buy milk tomorrow morning", talk.state) is True
    talk.state.notes.add_note.assert_called_once()


def test_an_old_free_text_question_does_not_swallow_a_chat_turn(talk):
    talk.state.threads.open(threads.PLAN_TODAY, "What are we starting with?", {})
    talk.says("ya go ahead")
    assert talk.state.threads.active() is None
    assert talk.said and not any("that's the plan" in s for s in talk.said)


def test_no_followed_by_a_new_request_does_not_say_cancelled(talk):
    talk.state.threads.open(threads.CONFIRM, "Do you want me to practice questions on your weakest topic?",
                            {"pending_intent": "PRACTICE_WEAK_TOPIC", "text": "practise weak topic"})
    talk.says("no I am saying like we can talk something")
    assert "Cancelled." not in talk.said
    assert talk.chat and "talk something" in talk.chat[-1][0]


def test_cancel_only_cancels_a_question_that_is_actually_open(talk):
    talk.says("cancel")
    assert "Cancelled." not in talk.said


def test_text_and_voice_take_the_same_route_for_the_same_words(monkeypatch, tmp_path):
    outcomes = []
    for source in ("typed", "voice"):
        talk = Session(monkeypatch, tmp_path)
        monkeypatch.setattr(stt, "last_confidence", "high")
        for line in AI_CHAT[:3]:
            talk.says(line, source=source)
        outcomes.append([prompt for prompt, _h in talk.chat])
    assert outcomes[0] == outcomes[1] == AI_CHAT[:3]


def test_an_unsure_voice_transcript_asks_again_instead_of_acting(talk, monkeypatch):
    monkeypatch.setattr(stt, "last_confidence", "low")
    talk.says("lightbox for me", source="voice")
    assert not talk.chat
    assert talk.said and "?" in talk.said[-1] or "again" in talk.said[-1].lower() or "catch" in talk.said[-1].lower()


def test_the_same_words_typed_are_taken_at_face_value(talk, monkeypatch):
    monkeypatch.setattr(stt, "last_confidence", "low")
    talk.says("can we talk about AI", source="typed")
    assert talk.chat


def _alternatives(*texts, confidence=0.7):
    return {"alternative": [{"transcript": texts[0], "confidence": confidence}] + [{"transcript": t} for t in texts[1:]],
            "final": True}


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt, "_context_hint", "")
    monkeypatch.setattr(stt, "STT_PROMPT", "Nikki, Flipkart, YouTube, GitHub, Notepad")
    monkeypatch.setattr(stt, "last_status", None)
    monkeypatch.setattr(stt, "last_confidence", None)
    audio = sr.AudioData(b"\0\0" * 1600, 16_000, 2)

    def hear(result):
        monkeypatch.setattr(stt._recognizer, "recognize_google", lambda a, **kw: result)
        return stt._transcribe(audio)

    return hear


def test_google_is_the_default_speech_recognizer():
    import importlib
    import os

    from nikki.core import config, settings

    previous = os.environ.pop("NIKKI_STT_BACKEND", None)
    try:
        assert os.getenv("NIKKI_STT_BACKEND", "google") == "google"
        assert settings.get_str("NIKKI_STT_BACKEND").lower() == "google"
        importlib.reload(config)
        assert config.STT_BACKEND == "google"
    finally:
        if previous is not None:
            os.environ["NIKKI_STT_BACKEND"] = previous
        importlib.reload(config)


def test_a_sure_google_reading_is_kept(google):
    assert google(_alternatives("open notepad", "open note pad", confidence=0.95)) == "open notepad"
    assert stt.last_confidence == "high"


def test_an_unsure_reading_that_misses_the_topic_gives_way_to_one_that_fits(google):
    stt.set_context_hint("AI")
    heard = google(_alternatives("research about all how it started", "research about AI how it started", confidence=0.6))
    assert heard == "research about AI how it started"
    assert stt.last_alternatives[0].startswith("research about all")


def test_with_no_context_the_acoustic_best_guess_stays(google):
    assert google(_alternatives("lightbox for me", "lightroom for me", confidence=0.6)) == "lightbox for me"


def test_a_known_app_name_wins_when_google_is_unsure(google):
    assert google(_alternatives("open note bad", "open notepad", confidence=0.6)) == "open notepad"


def test_low_google_confidence_is_reported_as_unclear(google):
    assert google(_alternatives("what time is it", confidence=0.3)) == "what time is it"
    assert stt.is_low_confidence()


def test_nothing_intelligible_is_unclear_not_a_command(google):
    assert google({"alternative": []}) is None
    assert stt.last_status == "unclear"
    assert google([]) is None
    assert stt.last_status == "unclear"


def test_a_network_failure_is_reported_honestly(monkeypatch, google):
    said = []
    monkeypatch.setattr(stt.tts, "say", said.append)

    def offline(audio, **kw):
        raise sr.RequestError("no route")

    monkeypatch.setattr(stt._recognizer, "recognize_google", offline)
    assert stt._transcribe(sr.AudioData(b"\0\0" * 1600, 16_000, 2)) is None
    assert stt.last_status == "network"
    assert said and "network" in said[0]


def test_an_indian_english_speaker_gets_the_indian_english_model(monkeypatch):
    monkeypatch.setattr(stt, "STT_LANGUAGE", "en,te,hi")
    assert stt._google_language() == {"language": "en-IN"}
    monkeypatch.setattr(stt, "STT_LANGUAGE", "en")
    assert stt._google_language() == {}


def test_the_checker_sees_the_conversation_and_the_action_before_it_runs(talk):
    for line in AI_CHAT[:2]:
        talk.says(line)
    line = "play some jazz for me"
    talk.model_picks[line] = rr.Decision("tool", "play_music", {"query": "jazz"}, model="router", text=line)
    talk.checker_says[line] = "YES"
    talk.monkeypatch.setattr(rr, "_execute_plans", lambda state, p, **k: (True, p, []))
    talk.says(line)
    prompt = talk.checked[-1]
    assert AI_CHAT[1] in prompt and line in prompt and "play_music" in prompt


def test_a_checker_must_affirm_the_models_tool_choice():
    decision = rr.Decision("tool", "play_music", {"query": "jazz"}, model="router", text="play jazz")

    def broken(*_a):
        raise TimeoutError

    assert rr.verify_choice("play jazz", decision, [], chat_fn=broken) is False
    for response in (None, {}, {"content": ""}, {"content": "maybe"}, {"content": "yes, but wait"}):
        assert not rr.verify_choice("play jazz", decision, [], chat_fn=lambda *_a: response)
    assert not rr.verify_choice("play jazz", rr.Decision("tool", "play_music"), chat_fn=lambda *_a: {"content": "YES"})
    assert rr.verify_choice("play jazz", decision, [], chat_fn=lambda *_a: {"content": " Yes. "})
    assert rr.verify_choice("i had a long day", rr.Decision("tool", "analyze_screen", {}, model="router"), [],
                            chat_fn=lambda *_a: {"content": "NO"}) is False
    assert rr.verify_choice("x", rr.Decision("chat", model="router"), [], chat_fn=lambda *_a: {"content": "NO"}) is True
    assert rr.verify_choice("play jazz", decision, [], chat_fn=lambda *_a: {"content": "No."}) is False


def test_a_follow_up_inside_a_topic_reaches_the_router_with_the_conversation():
    history = [{"role": "user", "content": "can we talk about AI"}, {"role": "assistant", "content": "Of course"}]
    assert "can we talk about AI" in rr._messages("what about the models", history, "AI")[1]["content"]
    assert "can we talk about AI" not in rr._messages("how much battery is left", history)[1]["content"]


def test_every_registered_intent_still_loads():
    assert REGISTRY.get("WEB_SEARCH") is not None
    assert REGISTRY.get("AGENT_TASK") is not None


def test_the_models_know_every_registered_ability():
    from nikki.ai import capabilities
    from nikki.automation import commands as cmds

    known = {a.name for a in capabilities.abilities()}
    expected = set(REGISTRY._intents) - set(cmds._CHAT_INTENTS) - set(cmds._ANSWER_INTENTS)
    assert known == expected
    assert all(a.description for a in capabilities.abilities())


def test_the_router_is_offered_the_abilities_that_fit_the_message():
    from nikki.ai import capabilities

    tool = capabilities.skill_tool("turn on accessibility mode")
    offered = tool["function"]["parameters"]["properties"]["skill"]["enum"]
    assert "ACCESSIBILITY_ON" in offered
    assert "turn on accessibility mode" in tool["function"]["description"]
    assert capabilities.skill_tool("hmm") is None


def test_a_skill_the_model_picks_runs_through_the_registry():
    p = rr.plan("could you switch on the accessibility thing",
                rr.Decision("tool", "use_skill", {"skill": "ACCESSIBILITY_ON", "command": "turn on accessibility mode"}))
    assert (p.action, p.intent, p.command) == ("run", "ACCESSIBILITY_ON", "turn on accessibility mode")


def test_a_skill_whose_command_reaches_another_ability_does_not_run():
    p = rr.plan("tell me a story", rr.Decision("tool", "use_skill", {"skill": "SYSTEM_LOCK", "command": "tell me a story"}))
    assert p.action == "unmapped"
    p = rr.plan("x", rr.Decision("tool", "use_skill", {"skill": "NOT_A_SKILL", "command": "lock the pc"}))
    assert p.action == "unmapped"


def test_the_checker_is_told_what_the_chosen_ability_does():
    prompts = []
    decision = rr.Decision("tool", "use_skill", {"skill": "SYSTEM_LOCK", "command": "lock the pc"}, model="router")
    rr.verify_choice("lock the pc", decision, [], chat_fn=lambda m, msgs, t, to: prompts.append(msgs[-1]["content"]) or {"content": "YES"})
    from nikki.ai import capabilities

    assert f"What it does: {capabilities.describe('SYSTEM_LOCK')}" in prompts[0]


def test_the_conversation_model_knows_what_nikki_can_do():
    system = llm.conversation_messages("can you lock my computer", {"mood": "content"}, [])[0]["content"]
    assert "What you can do on this PC" in system
    assert "SYSTEM_LOCK" in system
    assert "Only claim abilities listed here." in system


def test_a_word_nikki_knows_beats_a_sound_alike_when_google_is_unsure(google):
    from nikki.automation import commands as _commands

    heard = google(_alternatives("nikki can you knock my computer", "nikki can you lock my computer", confidence=None))
    assert heard == "nikki can you lock my computer"
