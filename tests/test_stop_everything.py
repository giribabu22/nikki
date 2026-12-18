from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from nikki.agent import control, intents
from nikki.agent.approvals import ApprovalBroker, Outcome
from nikki.agent.store import AgentStore


class FakeBrowser:
    def __init__(self, status="connected"):
        self._link = SimpleNamespace(status=status)
        self.closed = threading.Event()

    def close(self):
        self.closed.set()


class FakeRunner:
    def __init__(self, broker, active=True, browser=None):
        self.active = active
        self.broker = broker
        self.adapters = {"browser": browser or FakeBrowser()}
        self.cancelled = False

    def cancel(self):
        self.cancelled = True
        self.active = False
        return True

    def join(self, timeout=None):
        return True


@pytest.fixture
def env(tmp_path, monkeypatch):
    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    audits = []
    from nikki.core import audit

    monkeypatch.setattr(audit, "record", lambda kind, name, **f: audits.append((kind, name, f)))
    yield SimpleNamespace(store=store, broker=broker, audits=audits, monkeypatch=monkeypatch)
    store.close()


def _use(env, runner):
    env.monkeypatch.setattr(control, "_runner", lambda create=True: runner)


def test_stop_everything_cancels_task_expires_approvals_and_closes_browser(env):
    tid = env.store.create_task("buy a lamp", "interactive")
    aid = env.store.create_approval(tid, "a1", "h1", "Place order", 120.0)
    runner = FakeRunner(env.broker)
    _use(env, runner)
    ok, msg = control.stop_everything(via="hotkey")
    assert ok and runner.cancelled
    assert "Stopped everything" in msg and "1 question" in msg
    assert env.store.get_approval(aid)["decision"] == Outcome.CANCELLED.value
    assert env.store.pending_approvals() == []
    assert runner.adapters["browser"].closed.wait(2.0)
    assert env.audits and env.audits[-1][1] == "stop_everything" and env.audits[-1][2]["actor"] == "hotkey"


def test_stop_everything_with_nothing_running_still_answers_and_audits(env):
    _use(env, None)
    ok, msg = control.stop_everything()
    assert ok and msg == "Nothing was running."
    assert env.audits[-1][1] == "stop_everything"


def test_stop_everything_does_not_start_an_idle_browser(env):
    idle = FakeBrowser(status="idle")
    runner = FakeRunner(env.broker, active=False, browser=idle)
    _use(env, runner)
    control.stop_everything()
    assert not idle.closed.wait(0.3)
    assert not runner.cancelled


@pytest.mark.parametrize("phrase", [
    "stop everything", "nikki, stop everything", "emergency stop", "stop all tasks", "cancel everything",
    "please stop everything now", "hey nikki stop all automation",
])
def test_stop_all_phrases(phrase):
    assert intents.match_stop_all(phrase)


@pytest.mark.parametrize("phrase", [
    "stop all suggestions", "stop the music", "don't stop everything", "how do i stop everything from crashing",
    "stop", "stop everything you're saying about cats",
])
def test_stop_all_does_not_swallow_other_phrases(phrase):
    assert not intents.match_stop_all(phrase)


def test_stop_hotkey_has_its_own_id_and_default(monkeypatch):
    from nikki.interaction import talk_hotkey

    monkeypatch.delenv(talk_hotkey.STOP_ENV, raising=False)
    assert talk_hotkey.spec_from_env(talk_hotkey.STOP_ENV, talk_hotkey.STOP_DEFAULT) == "ctrl+alt+shift+x"
    assert talk_hotkey.parse(talk_hotkey.STOP_DEFAULT) is not None
    assert talk_hotkey.STOP_HOTKEY_ID != talk_hotkey._HOTKEY_ID
    monkeypatch.setenv(talk_hotkey.STOP_ENV, "off")
    assert talk_hotkey.spec_from_env(talk_hotkey.STOP_ENV, talk_hotkey.STOP_DEFAULT) is None
