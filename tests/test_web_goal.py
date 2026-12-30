from types import SimpleNamespace
from unittest import mock

import pytest

from nikki.agent import control
from nikki.automation import command_intents, commands, web_actions, web_goal
from nikki.automation.web_goal import WebGoal, hint_for, parse, search_url
from nikki.core.intents import REGISTRY


@pytest.mark.parametrize("text,expected", [
    ("open amazon and search for wireless earbuds", WebGoal("site_search", "amazon", "wireless earbuds")),
    ("search for wireless earbuds on amazon", WebGoal("site_search", "amazon", "wireless earbuds")),
    ("look up wireless earbuds on amazon", WebGoal("site_search", "amazon", "wireless earbuds")),
    ("search amazon for a usb c cable", WebGoal("site_search", "amazon", "usb c cable")),
    ("find iphone 15 on flipkart", WebGoal("site_search", "flipkart", "iphone 15")),
    ("search wikipedia for eiffel tower", WebGoal("site_search", "wikipedia", "eiffel tower")),
    ("find restaurants near me on google maps", WebGoal("site_search", "google maps", "restaurants near me")),
    ("play kesariya on spotify", WebGoal("play", "spotify", "kesariya")),
    ("play believer on youtube", WebGoal("play", "youtube", "believer")),
    ("hey nikki can you put on some lofi beats on youtube please", WebGoal("play", "youtube", "lofi beats")),
    ("open youtube and play lofi music", WebGoal("play", "youtube", "lofi music")),
    ("find the cheapest iphone 15 on flipkart", WebGoal("task", "flipkart", "cheapest iphone 15")),
    ("go to flipkart and compare the top 3 phones under 20000", WebGoal("task", "flipkart", "")),
    ("open amazon and add a usb c cable to the cart", WebGoal("task", "amazon", "")),
    ("order biryani from swiggy", WebGoal("task", "swiggy", "")),
    ("book a train ticket from hyderabad to chennai on irctc", WebGoal("task", "irctc", "")),
    ("open wikipedia and tell me when the eiffel tower was built", WebGoal("task", "wikipedia", "")),
    ("how many subscribers does mrbeast have on youtube", WebGoal("task", "youtube", "")),
    ("open amazon", WebGoal("open", "amazon", "")),
    ("go to youtube", WebGoal("open", "youtube", "")),
])
def test_what_the_user_wants_on_the_web(text, expected):
    goal = parse(text)
    assert goal is not None
    assert (goal.kind, goal.site, goal.query) == (expected.kind, expected.site, expected.query)


@pytest.mark.parametrize("text", [
    "open spotify",
    "open github.com",
    "open notepad",
    "search for python tutorials",
    "play some music",
    "i need help in booking tickets",
    "how are you today",
    "in order to sleep better i drink tea",
])
def test_everything_else_is_left_to_the_other_commands(text):
    assert parse(text) is None


def test_search_urls_and_agent_hints():
    assert search_url("amazon", "usb c cable") == "https://www.amazon.in/s?k=usb+c+cable"
    assert search_url("google maps", "cafes near me") == "https://www.google.com/maps/search/cafes%20near%20me"
    assert search_url("swiggy", "biryani") == ""
    assert hint_for("play arijit singh songs on youtube").endswith(
        "https://www.youtube.com/results?search_query=arijit+singh+songs")
    assert hint_for("go to flipkart and find the cheapest iphone 15").endswith("https://www.flipkart.com/search?q=iphone+15")
    assert hint_for("order biryani from swiggy") == "Swiggy is at https://www.swiggy.com."
    assert hint_for("booking a train ticket from hyderabad") == ""


@pytest.fixture
def run(monkeypatch):
    said, opened, started = [], [], []
    monkeypatch.setattr(web_goal, "_say", said.append)
    monkeypatch.setattr(web_goal, "open_url", opened.append)
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    allowed = {"on": True}
    monkeypatch.setattr(control, "enabled", lambda: allowed["on"])
    monkeypatch.setattr(control, "start", lambda state, goal, kind: (started.append(goal) or True, "On it."))

    def say(text):
        intent, info = REGISTRY.match(text)
        result = intent.handler(SimpleNamespace(), text, match_info=info, browser=None)
        return intent.name, result

    return SimpleNamespace(say=say, said=said, opened=opened, started=started, allowed=allowed)


@pytest.mark.usefixtures("network_lookup_permission")
def test_a_site_search_opens_the_sites_own_results(run):
    name, res = run.say("open amazon and search for wireless earbuds")
    assert name == "WEB_GOAL" and res.ok
    assert run.opened == ["https://www.amazon.in/s?k=wireless+earbuds"]
    assert run.said == ["Searching Amazon for wireless earbuds."]


def test_a_job_on_a_site_goes_to_the_agent(run, network_lookup_permission):
    name, res = run.say("go to flipkart and find the cheapest iphone 15 and tell me the price")
    assert name == "WEB_GOAL" and res.ok
    assert run.started == ["go to flipkart and find the cheapest iphone 15 and tell me the price"]
    assert run.opened == []


@pytest.mark.usefixtures("network_lookup_permission")
def test_with_web_tasks_off_a_job_falls_back_to_the_sites_search(run):
    run.allowed["on"] = False
    run.say("find the cheapest iphone 15 on flipkart")
    assert run.started == []
    assert run.opened == ["https://www.flipkart.com/search?q=cheapest+iphone+15"]
    assert "Web tasks are switched off" in run.said[0]


@pytest.mark.parametrize("enabled", [True, False])
def test_denied_site_lookup_neither_starts_nor_falls_back(run, enabled, monkeypatch):
    from nikki.core import permissions

    monkeypatch.setattr(permissions, "_cache", dict(permissions.DEFAULT_PERMISSIONS))
    run.allowed["on"] = enabled
    _, result = run.say("find the cheapest iphone 15 on flipkart")
    assert not result.ok and result.data["permission"] == "network_lookup"
    assert not run.started and not run.opened


def test_opening_a_site_by_name(run):
    name, _ = run.say("open flipkart")
    assert name == "WEB_GOAL" and run.opened == ["https://www.flipkart.com"]


def test_planner_web_commands_are_not_taken(run):
    matched = REGISTRY.match("web task: go to flipkart and find the cheapest iphone 15")
    assert matched[0].name == "AGENT_TASK"


@pytest.mark.parametrize("text,query", [
    ("play believer on youtube", "believer"),
    ("play arijit singh songs on youtube", "arijit singh songs"),
    ("open youtube and play lofi music", "lofi music"),
    ("youtube cat videos", "cat videos"),
])
def test_youtube_plays_what_was_asked(monkeypatch, text, query, network_lookup_permission):
    got = []
    monkeypatch.setattr(web_actions, "open_youtube_search", lambda q: got.append(q))
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    intent, info = REGISTRY.match(text)
    assert intent.name == "YOUTUBE_SEARCH"
    intent.handler(SimpleNamespace(), text, match_info=info, browser=None)
    assert got == [query]


@pytest.mark.parametrize("text,url", [
    ("open github.com", "https://github.com"),
    ("visit wikipedia.org", "https://wikipedia.org"),
    ("open the website python.org", "https://python.org"),
    ("go to https://example.com/page", "https://example.com/page"),
])
@pytest.mark.parametrize("engine_here", [True, False])
def test_open_website_opens_the_address_that_was_said(monkeypatch, text, url, engine_here):
    opened = []
    monkeypatch.setattr(web_actions, "in_open_browser", lambda: engine_here)
    monkeypatch.setattr(web_actions, "_open", lambda address, said="": opened.append(address) or address)
    monkeypatch.setattr(command_intents.info.webbrowser, "open", opened.append)
    monkeypatch.setattr(command_intents.info.tts, "say", lambda *a, **k: None)
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    intent, info = REGISTRY.match(text)
    assert intent.name == "OPEN_WEBSITE"
    intent.handler(SimpleNamespace(accessibility=None), text, match_info=info)
    assert opened == [url]
