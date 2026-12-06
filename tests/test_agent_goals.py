from __future__ import annotations

from nikki.agent import goals
from nikki.automation import commands


def test_web_goal_parses_through_goals():
    g = goals.parse("find the cheapest iPhone 15 on Flipkart and tell me the price")
    assert g.domain == "web"
    assert g.kind == "task"
    assert g.site == "flipkart"
    assert g.source == "web_goal"
    assert g.wants_action


def test_file_goal_parses_through_goals():
    g = goals.parse("rename the PDFs in Downloads by date")
    assert g.domain == "files"
    assert g.kind == "rename_by_date"
    assert g.source == "file_goal"
    assert g.wants_action


def test_meta_chat_is_not_an_action():
    g = goals.parse("what can you do?")
    assert g.domain == "chat"
    assert g.kind == "chat"
    assert not g.wants_action
    assert not commands._wants_action("what can you do?")


def test_classifier_fallback_handles_do_ask_chat():
    g_do = goals.parse("my desk is messy", allow_llm=True, classifier=lambda _: "do")
    assert g_do.kind == "do" and g_do.source == "classifier" and g_do.wants_action

    g_ask = goals.parse("handle that thing", allow_llm=True, classifier=lambda _: "ask")
    assert g_ask.kind == "ask" and g_ask.source == "classifier" and not g_ask.wants_action

    g_chat = goals.parse("hello there", allow_llm=True, classifier=lambda _: "nonsense")
    assert g_chat.kind == "chat" and not g_chat.wants_action
