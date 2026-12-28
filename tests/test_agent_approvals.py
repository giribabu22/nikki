from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nikki.agent import approvals
from nikki.agent.approvals import ApprovalBroker, Outcome
from nikki.agent.schemas import AgentAction
from nikki.agent.store import AgentStore
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core.bus import EventBus

ORIGIN = "https://shop.example.test"
PLACE_ORDER = {
    "tag": "button", "type": "submit", "role": "button", "name": "Place order", "submit": True,
    "secret_form": True, "form_action": f"{ORIGIN}/order.html", "href": "", "origin": ORIGIN,
}
CLICK = AgentAction("browser", "browser_click", {"ref": "e7"}, "submit the order")


class Clock:
    def __init__(self) -> None:
        self.t = 2_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def env(tmp_path, monkeypatch):
    clock = Clock()
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32, clock=clock)
    broker = ApprovalBroker(store, clock=clock)
    approvals.reset_shared_for_tests(broker)
    said: list[str] = []
    monkeypatch.setattr(commands.tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    bus = EventBus()
    threads_store = ThreadStore()
    threads_store.attach_bus(bus)
    state = SimpleNamespace(
        muted=False, bus=bus, threads=threads_store, situation=None, digests=None, projects=None,
        user_controls=SimpleNamespace(quip_interval_factor=lambda: 1.0),
    )
    task_id = store.create_task("buy the blue mug", "form")
    yield SimpleNamespace(store=store, broker=broker, clock=clock, said=said, state=state, task=task_id)
    approvals.reset_shared_for_tests(None)
    store.close()


def _request(env, element=PLACE_ORDER):
    return env.broker.request(env.task, CLICK, ORIGIN, element, "Click 'Place order' on shop.example.test")


@pytest.mark.parametrize("via", ["api", "", "planner", "mcp"])
def test_high_approval_rejects_nonlocal_authority(env, via):
    req = env.broker.request(env.task, CLICK, ORIGIN, PLACE_ORDER, "Place order", tier="high")
    assert not env.broker.decide(req.approval_id, True, via)
    assert env.broker.is_pending(req.approval_id)
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) != Outcome.APPROVED
    assert env.broker.decide(req.approval_id, False, via)


@pytest.mark.parametrize("via", ["voice", "dialog"])
def test_high_approval_accepts_local_authority_once(env, via):
    req = env.broker.request(env.task, CLICK, ORIGIN, PLACE_ORDER, "Place order", tier="high")
    assert env.broker.decide(req.approval_id, True, via)
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) == Outcome.APPROVED
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) == Outcome.CONSUMED


def test_rejected_action_never_runs_and_is_not_asked_again(env):
    shown = []
    env.broker.add_presenter(lambda req: (shown.append(req), env.broker.decide(req.approval_id, False, "dialog")))
    outcome, req = env.broker.ask(env.task, CLICK, ORIGIN, PLACE_ORDER, "Place the order?")
    assert outcome == Outcome.REJECTED
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) != Outcome.APPROVED
    again, again_req = env.broker.ask(env.task, CLICK, ORIGIN, PLACE_ORDER, "Place the order?")
    assert again == Outcome.REJECTED and again_req is None and len(shown) == 1


def test_expired_approval_cannot_be_approved_or_used(env):
    req = _request(env)
    env.clock.t += approvals.APPROVAL_TTL_S + 1
    assert env.broker.wait(req.approval_id) == Outcome.EXPIRED
    assert env.broker.decide(req.approval_id, True, "voice") is False
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) != Outcome.APPROVED
    assert env.store.get_approval(req.approval_id)["decision"] == "expired"


def test_double_consume_fails(env):
    req = _request(env)
    assert env.broker.decide(req.approval_id, True, "dialog")
    assert env.broker.wait(req.approval_id) == Outcome.APPROVED
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) == Outcome.APPROVED
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) == Outcome.CONSUMED


@pytest.mark.parametrize("change", [
    {"name": "Place order and subscribe"},
    {"form_action": "https://evil.example.test/steal"},
    {"href": "https://elsewhere.example.test/"},
    {"type": "button", "submit": False},
])
def test_changed_fingerprint_invalidates(env, change):
    req = _request(env)
    env.broker.decide(req.approval_id, True, "voice")
    fresh = {**PLACE_ORDER, **change}
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, fresh) == Outcome.CHANGED
    assert env.broker.consume(req.approval_id, CLICK, ORIGIN, PLACE_ORDER) != Outcome.APPROVED


def test_other_origin_or_args_invalidate(env):
    req = _request(env)
    env.broker.decide(req.approval_id, True, "voice")
    other = AgentAction("browser", "browser_click", {"ref": "e8"})
    assert env.broker.consume(req.approval_id, other, ORIGIN, PLACE_ORDER) == Outcome.CHANGED
    req2 = _request(env)
    env.broker.decide(req2.approval_id, True, "voice")
    assert env.broker.consume(req2.approval_id, CLICK, "https://evil.example.test", PLACE_ORDER) == Outcome.CHANGED


def test_cancel_while_waiting_voids_the_approval(env):
    req = _request(env)
    stop = threading.Event()
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("o", env.broker.wait(req.approval_id, stop, poll_s=0.05)))
    t.start()
    time.sleep(0.15)
    stop.set()
    t.join(5)
    assert result["o"] == Outcome.CANCELLED
    assert env.broker.decide(req.approval_id, True, "voice") is False


def test_wait_wakes_on_decision_from_another_thread(env):
    req = _request(env)
    threading.Timer(0.1, lambda: env.broker.decide(req.approval_id, True, "dialog")).start()
    started = time.monotonic()
    assert env.broker.wait(req.approval_id, poll_s=5.0) == Outcome.APPROVED
    assert time.monotonic() - started < 3.0


def test_voice_thread_carries_only_the_approval_id(env):
    env.broker.add_presenter(approvals.voice_presenter(env.state, say=env.said.append))
    req = _request(env)
    thread = env.state.threads.active()
    assert thread.context == {"approval_id": req.approval_id}
    assert "Should I go ahead?" in env.said[-1]


def test_voice_yes_resolves_the_same_id_as_the_dialog(env):
    env.broker.add_presenter(approvals.voice_presenter(env.state, say=env.said.append))
    req = _request(env)
    assert commands._resolve_open_thread("yes go ahead", env.state) is True
    assert env.store.get_approval(req.approval_id)["decided_via"] == "voice"
    assert env.broker.wait(req.approval_id) == Outcome.APPROVED
    assert env.broker.decide(req.approval_id, False, "dialog") is False
    assert env.said[-1] == "Okay, going ahead."


def _ask_out_loud(env, tier):
    env.broker.add_presenter(approvals.voice_presenter(env.state, say=env.said.append))
    return env.broker.request(env.task, CLICK, ORIGIN, PLACE_ORDER, "Place order", tier=tier)


def test_val5_a_yes_over_the_api_cannot_stand_in_for_the_person_at_the_pc(env):
    req = _ask_out_loud(env, "high")
    asked = env.state.threads.active()
    with approvals.answers_from("api"):
        assert commands._resolve_open_thread("yes", env.state) is True
        assert commands._resolve_open_thread("yes go ahead", env.state) is True
    assert env.broker.is_pending(req.approval_id) and env.said[-2:] == [approvals.NEEDS_LOCAL] * 2
    still = env.state.threads.active()
    assert (still.context, still.question, still.expires_at) == (asked.context, asked.question, asked.expires_at)
    assert commands._resolve_open_thread("yes", env.state) is True
    assert env.store.get_approval(req.approval_id)["decided_via"] == "voice"
    assert env.broker.wait(req.approval_id) == Outcome.APPROVED


@pytest.mark.parametrize("tier,text,outcome", [
    ("medium", "yes", Outcome.APPROVED), ("low", "yes", Outcome.APPROVED),
    ("high", "no", Outcome.REJECTED), ("high", "never mind", Outcome.REJECTED),
])
def test_val5_the_api_keeps_the_answers_it_was_allowed_to_give(env, tier, text, outcome):
    req = _ask_out_loud(env, tier)
    with approvals.answers_from("api"):
        assert commands._resolve_open_thread(text, env.state) is True
    assert env.broker.wait(req.approval_id) == outcome
    assert env.store.get_approval(req.approval_id)["decided_via"] == "api"


@pytest.mark.parametrize("context,local", [
    ({"pending_intent": "FORGET_ALL_MEMORY"}, True), ({"pending_intent": "FORGET_ABOUT"}, True),
    ({"pending_intent": "TERMINAL_EXECUTE", "args": {"command": "git status"}}, True),
    ({"pending_intent": "NOT_A_COMMAND"}, True), ({"pending_mcp_tool": "kill_process", "args": {"pid": 7}}, True),
    ({"pending_mcp_tool": "send_email", "args": {}}, True), ({"pending_mcp_tool": "not_a_tool"}, True),
    ({"pending_mcp_tool": "organize_downloads", "args": {"dry_run": False}}, False),
    ({"pending_intent": "REMIND_ONESHOT"}, False), ({"pending_intent": "OPEN_APP"}, False),
    ({"pending_intent": "AGENT_TASK", "tool": "run_task", "args": {"goal": "find a mug"}}, False), ({}, False),
])
def test_val5_risky_commands_need_a_yes_at_the_pc(context, local):
    assert commands._needs_local_ok(context) is False
    with approvals.answers_from("api"):
        assert commands._needs_local_ok(context) is local


def test_val5_the_api_mark_ends_with_the_turn_and_stays_on_its_thread():
    elsewhere = []
    with pytest.raises(RuntimeError), approvals.answers_from("api"):
        other = threading.Thread(target=lambda: elsewhere.append(approvals.answer_channel()))
        other.start()
        other.join()
        raise RuntimeError
    assert elsewhere == ["voice"] and approvals.answer_channel() == "voice"


def test_voice_no_and_never_mind_reject(env):
    env.broker.add_presenter(approvals.voice_presenter(env.state, say=env.said.append))
    first = _request(env)
    commands._resolve_open_thread("no", env.state)
    assert env.broker.wait(first.approval_id) == Outcome.REJECTED
    second = env.broker.request(env.task, AgentAction("browser", "browser_click", {"ref": "e9"}), ORIGIN, PLACE_ORDER, "x")
    commands._resolve_open_thread("never mind", env.state)
    assert env.broker.wait(second.approval_id) == Outcome.REJECTED


def test_voice_answer_after_dialog_decided_is_stale(env):
    env.broker.add_presenter(approvals.voice_presenter(env.state, say=env.said.append))
    req = _request(env)
    env.broker.decide(req.approval_id, False, "dialog")
    commands._resolve_open_thread("yes", env.state)
    assert env.store.get_approval(req.approval_id)["decision"] == "rejected"
    assert "already closed" in env.said[-1]


def test_unclear_voice_answer_asks_again(env):
    env.broker.add_presenter(approvals.voice_presenter(env.state, say=env.said.append))
    req = _request(env)
    assert commands._resolve_open_thread("hmm maybe", env.state) is True
    assert env.broker.is_pending(req.approval_id)
    assert env.state.threads.active().context == {"approval_id": req.approval_id, "reprompted": True}


def test_dialog_presenter_decides_once(env):
    done = threading.Event()

    def ask(req):
        done.set()
        return True

    env.broker.add_presenter(approvals.dialog_presenter(env.broker, ask=ask))
    req = _request(env)
    assert done.wait(5)
    assert env.broker.wait(req.approval_id, poll_s=0.05) == Outcome.APPROVED
    assert env.store.get_approval(req.approval_id)["decided_via"] == "dialog"


def test_dialog_timeout_is_not_a_rejection(env):
    env.broker.add_presenter(approvals.dialog_presenter(env.broker, ask=lambda req: None))
    req = _request(env)
    time.sleep(0.2)
    assert env.broker.is_pending(req.approval_id)


def test_listeners_hear_outcomes(env):
    heard = []
    env.broker.add_listener(lambda aid, outcome: heard.append((aid, outcome)))
    req = _request(env)
    env.broker.decide(req.approval_id, True, "voice")
    req2 = _request(env)
    env.broker.cancel(req2.approval_id)
    assert heard == [(req.approval_id, Outcome.APPROVED), (req2.approval_id, Outcome.CANCELLED)]
