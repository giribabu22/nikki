"""Upgrade 1, the conversation brain. Live logs: a code model answered
"I'm bored" with "Let's update sutradhara... here's the code", the same
words a week later (copied from its own old reply in the history), and
"My head's a little foggy" whenever the free model was rate-limited."""
import time

import requests

from nikki.ai import llm, smalltalk
from nikki.ai.conversation import ConversationContext


# -- history: old replies are not shown back to her -------------------------


def test_earlier_conversations_keep_only_what_the_user_said():
    ctx = ConversationContext()
    ctx.add_user("hey what are you doing")
    ctx.add_assistant("Okay! Let's update sutradhara. Here's the code.")
    ctx.add_user("what are you doing bro")
    week = 7 * 86400
    ctx._turns[0].at -= week
    ctx._turns[1].at -= week
    history = ctx.build_history()
    assert [m["role"] for m in history] == ["user", "user"]
    assert not any("sutradhara" in m["content"] for m in history)
    assert history[0]["content"].startswith("[7 days ago]")


def test_the_current_conversation_keeps_both_sides():
    ctx = ConversationContext()
    ctx.add_user("I'm bored")
    ctx.add_assistant("Want to play a game?")
    ctx.add_user("sure")
    assert [m["role"] for m in ctx.build_history()] == ["user", "assistant", "user"]


def test_a_three_hour_pause_starts_a_new_conversation():
    ctx = ConversationContext()
    ctx.add_user("morning chat")
    ctx.add_assistant("old reply")
    ctx.add_user("evening chat")
    for turn in ctx._turns[:2]:
        turn.at -= 4 * 3600
    assert "old reply" not in [m["content"] for m in ctx.build_history()]


# -- several models, rate-limited ones skipped -------------------------------


def _cloud(monkeypatch, models: str):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("NIKKI_LLM_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("NIKKI_LLM_MODEL", models)
    monkeypatch.setattr(llm.local_brain, "ready", lambda: False)
    monkeypatch.setattr(llm, "_model_cooling_until", {})


def test_model_list_is_tried_in_order(monkeypatch):
    _cloud(monkeypatch, "a/one:free, b/two:free")
    assert [e.model for e in llm._endpoints()] == ["a/one:free", "b/two:free"]


def test_a_rate_limited_model_goes_to_the_back_for_a_minute(monkeypatch):
    _cloud(monkeypatch, "a/one:free,b/two:free")
    first = llm._endpoints()[0]
    response = requests.Response()
    response.status_code = 429
    llm._note_http_error(first, requests.HTTPError(response=response))
    assert [e.model for e in llm._endpoints()] == ["b/two:free", "a/one:free"]
    llm._model_cooling_until["a/one:free"] = time.monotonic() - 1
    assert llm._endpoints()[0].model == "a/one:free"


def test_chat_falls_through_to_the_next_model(monkeypatch):
    _cloud(monkeypatch, "a/one:free,b/two:free")
    asked = []

    class _Resp:
        def __init__(self, model):
            self.model = model
            self.status_code = 429 if model == "a/one:free" else 200

        def raise_for_status(self):
            if self.status_code != 200:
                raise requests.HTTPError(response=self)

        def json(self):
            return {"choices": [{"message": {"content": "hi from " + self.model}}]}

    def _post(url, headers=None, json=None, timeout=None):
        asked.append(json["model"])
        return _Resp(json["model"])

    monkeypatch.setattr(llm.requests, "post", _post)
    assert llm.chat([{"role": "user", "content": "hey"}]) == "hi from b/two:free"
    assert asked == ["a/one:free", "b/two:free"]


# -- small talk without the brain ---------------------------------------------


def test_small_talk_answers_the_lines_from_the_logs():
    for said in (
        "nothing yaar I am feeling boring",
        "what are you doing bro",
        "yeah I am just planning to watch Naruto",
        "yeah nothing I just need to do work",
        "are you mad",
        "nothing bro",
    ):
        line = smalltalk.reply(said, hour=12)
        assert line, said
        assert "foggy" not in line


def test_small_talk_names_what_you_are_watching():
    assert "Naruto" in smalltalk.reply("I am watching naruto now", hour=21)


def test_small_talk_uses_the_right_part_of_the_day():
    import random

    line = smalltalk.reply("what are you doing", hour=12, rng=random.Random(0))
    assert "evening" not in line


def test_real_questions_are_not_small_talk():
    assert smalltalk.reply("what is the capital of France", hour=12) is None
    assert smalltalk.reply("can you play rock paper scissors", hour=12) is None


def test_the_model_is_told_the_weekday_and_date():
    # A live test had a model say "Monday evening" on a Thursday.
    text = llm._format_context({"hour": 18, "time_of_day": "evening", "date": "Thursday 12 November"})
    assert "time: Thursday 12 November, 6pm (evening)" in text
    assert "time: 6pm (evening)" in llm._format_context({"hour": 18, "time_of_day": "evening"})
