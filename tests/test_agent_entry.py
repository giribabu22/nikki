from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nikki.agent import approvals, control, task_runner
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from nikki.ai import planner
from nikki.automation import commands
from nikki.core import permissions
from nikki.core.bus import EventBus
from nikki.core.intents import REGISTRY
from test_agent_task_runner import FakeBrowser, Script, call, finish

SHOP = "https://shop.example.test"


@pytest.fixture
def env(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    approvals.reset_shared_for_tests(broker)
    monkeypatch.setattr(control, "_wired_state", None)
    monkeypatch.setattr(control, "_speech_listener", None)
    monkeypatch.setattr(control, "_dialog_presenter", lambda b: (lambda req: None))
    monkeypatch.setattr(control, "_install_chip", lambda runner, speaker: None)
    monkeypatch.setattr(control, "_brain_can_act", lambda: True)
    allowed = {"on": True}
    monkeypatch.setattr(control, "enabled", lambda: allowed["on"])
    bus = EventBus()
    hub = []
    bus.subscribe("open_hub", lambda **kw: hub.append(kw))
    state = SimpleNamespace(bus=bus, threads=None, muted=False, situation=None, digests=None, projects=None)
    browser = FakeBrowser()

    def runner_for(script):
        runner = TaskRunner(step_model=script, text_model=lambda m, n: "{}", adapters={"browser": browser}, store=store,
                            broker=broker, policy_loader=lambda: AgentPolicy(), max_steps=10)
        task_runner.reset_shared_for_tests(runner)
        return runner

    yield SimpleNamespace(said=said, store=store, state=state, hub=hub, allowed=allowed, browser=browser,
                          runner_for=runner_for)
    runner = task_runner.peek()
    if runner is not None and runner.active:
        runner.cancel()
        runner.join(5)
    task_runner.reset_shared_for_tests(None)
    approvals.reset_shared_for_tests(None)
    store.close()


def say(env, text):
    matched = REGISTRY.match(text)
    assert matched is not None, f"nothing matched {text!r}"
    intent, info = matched
    return intent.name, intent.handler(env.state, text.lower(), match_info=info)


def wait_for(pred, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_permission_is_off_by_default():
    assert permissions.DEFAULT_PERMISSIONS["browser_agent"] is False
    assert permissions.PERMISSION_METADATA["browser_agent"]["category"] == "Web & Browser"


def test_permission_off_gives_a_spoken_refusal_and_a_hub_link(env):
    env.allowed["on"] = False
    runner = env.runner_for(Script(finish()))
    name, res = say(env, "research event platforms for a 300 person meetup")
    assert name == "AGENT_TASK" and res.ok is False
    assert "Permissions" in env.said[-1] and "Hub" in env.said[-1]
    assert env.hub == [{"page": "permissions", "focus": "browser_agent"}]
    assert runner.task_id is None


def test_research_request_starts_a_research_task(env):
    runner = env.runner_for(Script(finish()))
    name, res = say(env, "Can you compare pricing of Eventbrite and Meetup")
    assert name == "AGENT_TASK" and res.ok
    assert runner.join(10)
    assert runner.view()["task_type"] == "research"
    assert runner.view()["goal"].startswith("compare pricing")


def test_site_task_is_interactive_and_only_matches_when_enabled(env):
    runner = env.runner_for(Script(call("browser_open", url=SHOP), finish()))
    name, res = say(env, "go to shop.example.test and fill the checkout form with my name")
    assert name == "AGENT_TASK" and res.ok
    assert runner.join(10)
    assert runner.view()["task_type"] == "interactive"
    env.allowed["on"] = False
    matched = REGISTRY.match("go to shop.example.test and fill the checkout form")
    assert matched is None or matched[0].name != "AGENT_TASK"


@pytest.mark.parametrize("text,goal", [
    ("fill the form on example.com", "fill the form on example.com"),
    ("please submit the signup form at naukri", "submit the signup form at naukri"),
])
def test_a_web_form_is_an_interactive_agent_task(env, text, goal):
    intent, info = REGISTRY.match(text)
    if intent.name == "WEB_GOAL":
        assert info["kind"] == "task" and info["goal"] == goal
        assert control.task_kind(goal) == "interactive"
    else:
        assert intent.name == "AGENT_TASK"
        assert info == {"goal": goal, "kind": "interactive"}


@pytest.mark.parametrize("text", [
    "open notepad and find the word hello",
    "fill the form in notepad",
])
def test_simple_searches_and_desktop_apps_keep_their_own_commands(env, text):
    matched = REGISTRY.match(text)
    assert matched is None or matched[0].name != "AGENT_TASK"


@pytest.mark.parametrize("text,action", [
    ("book a train ticket from hyderabad to chennai", True),
    ("order a pizza from dominos", True),
    ("get me the cheapest flight from delhi to mumbai next friday", True),
    ("what is the price of bitcoin today", True),
    ("which phone should i buy under 20000", True),
    ("how are you today", False),
    ("in order to sleep better i drink tea", False),
])
def test_web_jobs_reach_the_planner_and_chat_does_not(text, action):
    assert commands._wants_action(text) is action
    assert commands._is_conversation(text) is not action


def test_without_a_brain_that_can_call_tools_it_says_so_instead_of_starting(env, monkeypatch):
    monkeypatch.setattr(control, "_brain_can_act", lambda: False)
    env.runner_for(Script(finish()))
    name, res = say(env, "research the best budget phones")
    assert name == "AGENT_TASK" and not res.ok
    assert res.speech == control.NO_TOOLS_BRAIN
    assert env.store.list_tasks() == []


def test_web_forms_wait_for_the_permission(env):
    env.allowed["on"] = False
    for text in ("fill the form on example.com", "please submit the signup form at naukri"):
        matched = REGISTRY.match(text)
        assert matched is None or matched[0].name != "AGENT_TASK"


def test_stop_the_task_cancels_within_one_action(env):
    reached = threading.Event()
    release = threading.Event()

    def hold(n):
        if n == 2:
            reached.set()
            release.wait(5)

    runner = env.runner_for(Script(call("browser_open", url=SHOP), call("browser_click", ref="e4"),
                                   call("browser_click", ref="e1"), finish(), gate=hold))
    say(env, "web task: click around shop.example.test")
    assert reached.wait(5)
    name, res = say(env, "stop the task")
    assert name == "AGENT_STOP" and res.ok
    release.set()
    assert runner.join(5)
    assert runner.view()["status"] == "cancelled"
    assert env.browser.ran("browser_click") == []
    assert wait_for(lambda: any("stopped" in s.lower() for s in env.said))


def test_control_words_leave_music_and_small_talk_alone(env):
    for text, name in (("stop", "AGENT_STOP"), ("what are you doing", "AGENT_STATUS")):
        matched = REGISTRY.match(text)
        assert matched is None or matched[0].name != name
    release = threading.Event()
    runner = env.runner_for(Script(gate=lambda n: release.wait(5)))
    runner.start("x")
    try:
        assert REGISTRY.match("stop the music")[0].name != "AGENT_STOP"
        assert REGISTRY.match("pause the song")[0].name != "AGENT_PAUSE"
        assert REGISTRY.match("stop")[0].name == "AGENT_STOP"
        assert REGISTRY.match("what are you doing")[0].name == "AGENT_STATUS"
    finally:
        release.set()
        runner.join(5)


def test_pause_resume_take_control_and_status_by_voice(env):
    gate = threading.Event()
    release = threading.Event()

    def hold(n):
        if n == 2:
            gate.set()
            release.wait(5)

    runner = env.runner_for(Script(call("browser_open", url=SHOP), call("browser_click", ref="e4"), finish(), gate=hold))
    say(env, "web task: browse shop.example.test")
    assert gate.wait(5)
    name, _ = say(env, "pause the task")
    assert name == "AGENT_PAUSE"
    release.set()
    assert wait_for(lambda: runner.view()["status"] == "paused")
    name, res = say(env, "how's the task going")
    assert name == "AGENT_STATUS" and "paused" in res.speech
    name, _ = say(env, "resume the task")
    assert name == "AGENT_RESUME"
    assert runner.join(5) and runner.view()["status"] == "completed"
    assert say(env, "what's the task status")[1].speech.startswith("My last task")


def test_take_control_pauses_with_a_reason(env):
    release = threading.Event()
    runner = env.runner_for(Script(call("browser_open", url=SHOP), call("browser_read"), finish(),
                                   gate=lambda n: release.wait(5) if n == 2 else None))
    say(env, "web task: read shop.example.test")
    name, _ = say(env, "let me take over")
    assert name == "AGENT_TAKE_CONTROL"
    release.set()
    assert wait_for(lambda: runner.view()["status"] == "paused")
    assert "took over" in runner.view()["reason"]
    runner.cancel()
    runner.join(5)


def test_second_task_is_refused_while_one_runs(env):
    release = threading.Event()
    runner = env.runner_for(Script(gate=lambda n: release.wait(5)))
    say(env, "research venues in Hyderabad")
    try:
        name, res = say(env, "research cake shops")
        assert res.ok is False and "already working" in res.speech
    finally:
        release.set()
        runner.join(5)


def test_planner_offers_and_routes_run_web_task(env):
    names = [t["function"]["name"] for t in planner.tool_definitions("compare laptop prices online")]
    assert "run_web_task" in names
    env.allowed["on"] = False
    assert "run_web_task" not in [t["function"]["name"] for t in planner.tool_definitions("set a timer")]
    text = control.command_text({"goal": "compare laptop prices", "kind": "research"})
    intent, info = REGISTRY.match(text)
    assert intent.name == "AGENT_TASK" and info == {"goal": "compare laptop prices", "kind": "research"}


def test_task_kind():
    assert control.task_kind("compare prices of event platforms") == "research"
    assert control.task_kind("find out the best rated venue") == "research"
    assert control.task_kind("compare plans and sign up for the cheapest") == "interactive"
    assert control.task_kind("fill the contact form on acme.com") == "interactive"
    assert control.task_kind("how many subscribers does mrbeast have on youtube") == "research"
    assert control.task_kind("open wikipedia and tell me when the eiffel tower was built") == "research"
    assert control.task_kind("play arijit singh songs on youtube") == "interactive"
    assert control.task_kind("book a train ticket and tell me the price") == "interactive"


@pytest.mark.parametrize("mode,model,kind,warned", [
    ("local", "gemma4-e2b", "interactive", True),
    ("local", "gemma4-e4b", "interactive", False),
    ("local", "gemma4-e2b", "research", False),
    ("cloud", "gemma4-e2b", "interactive", False),
    ("hybrid", "gemma4-e2b", "interactive", False),
])
def test_small_on_device_model_is_flagged_once(monkeypatch, mode, model, kind, warned):
    from nikki.ai import local_brain

    monkeypatch.setattr(local_brain, "mode", lambda: mode)
    monkeypatch.setattr(local_brain, "model_id", lambda: model)
    monkeypatch.setattr(control, "_small_brain_warned", False)
    assert (control.small_brain_note(kind) == control.SMALL_BRAIN_NOTE) == warned
    assert control.small_brain_note(kind) == ""


def test_starting_a_form_task_on_e2b_says_so(env, monkeypatch):
    from nikki.ai import local_brain

    monkeypatch.setattr(local_brain, "mode", lambda: "local")
    monkeypatch.setattr(local_brain, "model_id", lambda: "gemma4-e2b")
    monkeypatch.setattr(control, "_small_brain_warned", False)
    runner = env.runner_for(Script(call("browser_open", url=SHOP), finish()))
    ok, line = control.start(env.state, "fill the checkout form on shop.example.test", "interactive")
    assert ok and line.endswith(control.SMALL_BRAIN_NOTE)
    assert runner.join(10)
