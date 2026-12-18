from __future__ import annotations

import json

import pytest

from nikki.agent.task_runner import StepChoice, only_an_intention, parse_message
from nikki.ai.planner import _extract_embedded_tool_calls

ALLOWED = {"browser_open", "browser_search", "browser_fill", "finish"}


def _calls(text):
    calls, cleaned = _extract_embedded_tool_calls(text, ALLOWED)
    return [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in calls], cleaned


@pytest.mark.parametrize("text", [
    '[{"type":"function","function":{"name":"browser_open","description":"Open a web page.",'
    '"parameters":{"url":"https://shop.example.test/checkout.html"}}}]',
    '{"name": "browser_open", "parameters": {"url": "https://shop.example.test/checkout.html"}}',
    '{"name": "browser_open", "arguments": "{\\"url\\": \\"https://shop.example.test/checkout.html\\"}"}',
    'browser_open({"url": "https://shop.example.test/checkout.html"})',
    'Sure. browser_open({"url": "https://shop.example.test/checkout.html"}) ',
    'browser_open(url="https://shop.example.test/checkout.html")',
    "Sure. browser_open(url='https://shop.example.test/checkout.html')",
    '<tool_call>{"name": "browser_open", "arguments": {"url": "https://shop.example.test/checkout.html"}}</tool_call>',
])
def test_small_models_text_tool_calls_are_understood(text):
    calls, cleaned = _calls(text)
    assert calls == [("browser_open", {"url": "https://shop.example.test/checkout.html"})]
    assert "browser_open" not in cleaned


def test_the_phi4_mini_search_reply_becomes_a_step():
    choice = parse_message({"content": 'browser_search({"query": "arijit singh songs"})'}, ALLOWED)
    assert choice == StepChoice(tool="browser_search", args={"query": "arijit singh songs"})


def test_the_phi4_mini_kwarg_reply_becomes_a_step():
    choice = parse_message({"content": 'browser_search(query="https://shop.example.test/checkout.html")'}, ALLOWED)
    assert choice == StepChoice(tool="browser_search", args={"query": "https://shop.example.test/checkout.html"})


def test_kwarg_tool_calls_handle_json_literals_and_prose():
    calls, cleaned = _calls('Next: browser_fill(ref="e1", value="Sam", clear=true) Done.')
    assert calls == [("browser_fill", {"ref": "e1", "value": "Sam", "clear": True})]
    assert cleaned == "Next:  Done."


def test_ordinary_parentheses_are_not_parsed_as_tool_calls():
    text = "The price is ₹799 (see details) or foo(bar)."
    calls, cleaned = _calls(text)
    assert calls == [] and cleaned == text


def test_tools_that_were_not_offered_never_run_but_are_not_read_aloud():
    calls, cleaned = _calls('Done. {"name": "kill_process", "arguments": {"pid": 4}}')
    assert calls == [] and cleaned == "Done."


def test_ordinary_json_and_brackets_are_left_alone():
    text = 'The price is [₹799] and the specs are {"battery": "42 h"}.'
    calls, cleaned = _calls(text)
    assert calls == [] and cleaned == text


def test_a_plain_answer_is_still_an_answer():
    choice = parse_message({"content": "The price of boAt Airdopes 141 on Flipkart is ₹799."}, ALLOWED)
    assert choice.final.startswith("The price") and choice.from_text and not only_an_intention(choice.final)


@pytest.mark.parametrize("text", [
    "I will now fill in the fields as requested: Full Name: Sam. Please proceed with this information.",
    "…I will navigate to that URL and fill in the required fields…",
    "HttpRequest to YouTube… I will click on the first video…",
    "Let's try a different approach to find Arijit Singh songs on YouTube.",
    "I'll open the checkout page first.",
    "I should click the submit button next.",
    "Let me check the cart first.",
    "browser_search(query='something') is not in allowed",
    "The user wants Sam. Step 3 of at most 8.",
    '[{"type": "function"}]',
    "",
])
def test_a_stated_intention_is_not_a_result(text):
    assert only_an_intention(text)


def test_the_runner_nudges_then_fails_instead_of_claiming_success(tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from test_agent_task_runner import FakeBrowser, Script, run

    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    script = Script(
        StepChoice(final="I will now fill in the name.", from_text=True),
        StepChoice(final="Let me fill the name field.", from_text=True),
    )
    runner = TaskRunner(step_model=script, adapters={"browser": FakeBrowser()}, store=store,
                        broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(), max_steps=6)
    view = run(runner)
    assert view["status"] == "failed"
    assert "describing what it would do" in view["reason"]
    assert "wrote what you would do" in script.messages[1][-1]["content"]
    store.close()


@pytest.mark.usefixtures("web_task_permission")
def test_a_nudged_model_that_then_acts_carries_on(tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from test_agent_task_runner import FakeBrowser, Script, call, finish, run

    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    script = Script(
        StepChoice(final="I will open the page.", from_text=True),
        call("browser_open", url="shop.example.test/checkout.html"),
        finish("Opened it."),
    )
    runner = TaskRunner(step_model=script, adapters={"browser": FakeBrowser()}, store=store,
                        broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(), max_steps=6)
    view = run(runner)
    assert view["status"] == "completed" and view["verdict"] == "verified"
    store.close()


@pytest.mark.usefixtures("web_task_permission")
def test_a_plain_text_final_answer_is_done_but_never_verified(tmp_path):
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from test_agent_task_runner import FakeBrowser, Script, call, run

    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    script = Script(
        call("browser_open", url="shop.example.test/checkout.html"),
        StepChoice(final="The price of boAt Airdopes 141 on Flipkart is ₹799.", from_text=True),
    )
    runner = TaskRunner(step_model=script, adapters={"browser": FakeBrowser()}, store=store,
                        broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(), max_steps=6)
    view = run(runner)
    assert view["status"] == "completed"
    assert view["verdict"] == "uncertain"
    assert "plain text" in view["reason"]
    store.close()
