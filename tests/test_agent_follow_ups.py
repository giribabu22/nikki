from __future__ import annotations

import threading

from nikki.agent import control
from nikki.core.intents import REGISTRY
from test_agent_entry import SHOP, env, say, wait_for
from test_agent_task_runner import Script, call, finish

__all__ = ["env"]

LINKS = [
    {"url": "https://alpha.example.test/pricing.html", "title": "Alpha", "tried": True},
    {"url": "https://beta.example.test/pricing.html", "title": "Beta", "tried": True},
    {"url": "https://gamma.example.test/pricing.html", "title": "Gamma", "tried": False},
    {"url": "https://delta.example.test/pricing.html", "title": "Delta", "tried": False},
]


def held(env, steps=2):
    reached = threading.Event()
    release = threading.Event()

    def hold(n):
        if n == steps:
            reached.set()
            release.wait(5)

    script = Script(call("browser_open", url=SHOP), call("browser_click", ref="e4"), finish(), gate=hold)
    runner = env.runner_for(script)
    return runner, script, reached, release


def finished_research(env, monkeypatch):
    runner = env.runner_for(Script(finish()))
    say(env, "web task: browse shop.example.test")
    assert runner.join(5)
    runner.task_type = "research"
    runner.goal = "compare event platform pricing"
    runner.links = [dict(link) for link in LINKS]
    started = []
    monkeypatch.setattr(control, "start", lambda state, goal, kind=None, urls=None: (started.append((goal, kind, urls)), (True, "On it."))[1])
    return runner, started


def test_without_a_recent_task_go_back_and_links_stay_with_the_page_reader(env):
    assert REGISTRY.match("go back")[0].name == "BROWSE_BACK"
    assert REGISTRY.match("open the second link")[0].name == "BROWSE_CLICK"


def test_open_the_second_link_reads_just_that_page_for_the_same_question(env, monkeypatch):
    _runner, started = finished_research(env, monkeypatch)
    name, res = say(env, "open the second link")
    assert name == "AGENT_OPEN_LINK" and res.ok
    assert started == [("compare event platform pricing", "research", ["https://beta.example.test/pricing.html"])]
    assert "beta.example.test" in res.speech


def test_open_the_other_links_reads_the_ones_not_read_yet(env, monkeypatch):
    _runner, started = finished_research(env, monkeypatch)
    name, res = say(env, "read the other results")
    assert name == "AGENT_OPEN_LINK" and res.ok
    assert started[0][2] == ["https://gamma.example.test/pricing.html", "https://delta.example.test/pricing.html"]


def test_a_link_number_past_the_end_lists_what_there_is(env, monkeypatch):
    _runner, started = finished_research(env, monkeypatch)
    name, res = say(env, "open the sixth link")
    assert name == "AGENT_OPEN_LINK" and not res.ok and started == []
    assert "only found 4 links" in res.speech and "Gamma" in res.speech


def test_listing_the_links_and_going_back_after_research(env, monkeypatch):
    _runner, started = finished_research(env, monkeypatch)
    name, res = say(env, "what links did you find")
    assert name == "AGENT_LIST_LINKS" and "1. Alpha" in res.speech and "4. Delta" in res.speech
    name, res = say(env, "go back")
    assert name == "AGENT_GO_BACK" and res.ok
    assert started[0][2] == ["https://gamma.example.test/pricing.html", "https://delta.example.test/pricing.html"]


def test_follow_ups_expire(env, monkeypatch):
    runner, _started = finished_research(env, monkeypatch)
    control._finished_at[runner.task_id] -= control.FOLLOW_UP_WINDOW_S + 1
    assert REGISTRY.match("go back")[0].name == "BROWSE_BACK"


def test_a_running_task_takes_directions_on_its_next_step(env):
    runner, script, reached, release = held(env)
    say(env, "web task: browse shop.example.test")
    assert reached.wait(5)
    for text in ("open notepad", "play some music", "turn the volume up"):
        matched = REGISTRY.match(text)
        assert matched is None or matched[0].name != "AGENT_STEER", text
    name, res = say(env, "click the reviews tab")
    assert name == "AGENT_STEER" and res.ok
    release.set()
    assert runner.join(5)
    seen = [m[-1]["content"] for m in script.messages[2:]]
    assert any('The user just said: "click the reviews tab"' in text for text in seen)


def test_go_back_during_a_task_is_passed_to_it(env):
    runner, script, reached, release = held(env)
    say(env, "web task: browse shop.example.test")
    assert reached.wait(5)
    name, res = say(env, "go back")
    assert name == "AGENT_GO_BACK" and res.ok
    release.set()
    assert runner.join(5)
    assert any("Go back to the previous page." in m[-1]["content"] for m in script.messages[2:])


def test_research_something_after_that_waits_for_the_current_task(env):
    runner, _script, reached, release = held(env)
    say(env, "web task: browse shop.example.test")
    assert reached.wait(5)
    name, res = say(env, "after that research the best budget laptops")
    assert name == "AGENT_NEXT_TASK" and res.ok and "once" in res.speech
    assert control.queued_goals() == ["research the best budget laptops"]
    release.set()
    assert wait_for(lambda: runner.goal == "research the best budget laptops")
    assert control.queued_goals() == []
    runner.join(10)


def test_research_something_instead_drops_the_current_task(env):
    runner, _script, reached, release = held(env)
    say(env, "web task: browse shop.example.test")
    assert reached.wait(5)
    name, res = say(env, "instead, research cheap flights to goa")
    assert name == "AGENT_NEXT_TASK" and res.ok and "instead" in res.speech
    release.set()
    assert wait_for(lambda: runner.goal == "research cheap flights to goa")
    assert env.browser.ran("browser_click") == []
    runner.join(10)


def test_stop_everything_also_drops_queued_tasks(env):
    runner, _script, reached, release = held(env)
    say(env, "web task: browse shop.example.test")
    assert reached.wait(5)
    say(env, "then research the best budget laptops")
    name, _res = say(env, "stop everything")
    assert name == "STOP_EVERYTHING" and control.queued_goals() == []
    release.set()
    assert runner.join(5)
    assert runner.goal == "browse shop.example.test"
