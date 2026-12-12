from __future__ import annotations

import time

from test_agent_task_runner import SHOP, FakeBrowser, Script, call, finish

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import IDLE_CLOSE_MIN, TaskRunner, _idle_minutes


class LiveBrowser(FakeBrowser):
    def __init__(self):
        super().__init__()
        self.alive = True
        self.epoch = 1
        self.playing = False

    def context(self):
        return {"alive": self.alive, "epoch": self.epoch, "url": self.url, "playing": self.playing}

    def call(self, action):
        if action.tool == "browser_close":
            self.alive = False
        return super().call(action)


def make(tmp_path, browser, idle):
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    runner = TaskRunner(step_model=Script(call("browser_open", url=SHOP), finish()), adapters={"browser": browser},
                        store=store, broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy(),
                        max_steps=5, idle_close_s=idle)
    events = []
    runner.add_listener(events.append)
    return runner, events


def wait(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def test_browser_closes_after_an_idle_spell(tmp_path):
    browser = LiveBrowser()
    runner, events = make(tmp_path, browser, 0.2)
    runner.start("open shop.example.test")
    assert runner.join(5)
    assert wait(lambda: browser.ran("browser_close"))
    assert any(e["type"] == "browser_closed" for e in events)


def test_browser_the_user_is_using_stays_open(tmp_path):
    browser = LiveBrowser()
    runner, _ = make(tmp_path, browser, 0.3)
    runner.start("open shop.example.test")
    assert runner.join(5)
    for _ in range(4):
        time.sleep(0.15)
        browser.epoch += 1
    assert not browser.ran("browser_close")
    assert wait(lambda: browser.ran("browser_close"), 2.0)


def test_a_new_task_cancels_the_close(tmp_path):
    browser = LiveBrowser()
    runner, _ = make(tmp_path, browser, 0.4)
    runner.start("open shop.example.test")
    assert runner.join(5)
    runner.step_model = Script(call("browser_open", url=SHOP), finish())
    runner.start("open shop.example.test again")
    assert runner.join(5)
    time.sleep(0.25)
    assert not browser.ran("browser_close")
    assert wait(lambda: browser.ran("browser_close"))
    assert len(browser.ran("browser_close")) == 1


def test_zero_keeps_it_open(tmp_path):
    browser = LiveBrowser()
    runner, _ = make(tmp_path, browser, 0)
    runner.start("open shop.example.test")
    assert runner.join(5)
    time.sleep(0.3)
    assert not browser.ran("browser_close")


def test_a_closed_browser_is_left_alone(tmp_path):
    browser = LiveBrowser()
    runner, _ = make(tmp_path, browser, 0.1)
    runner.start("open shop.example.test")
    assert runner.join(5)
    browser.alive = False
    time.sleep(0.3)
    assert not browser.ran("browser_close")


def test_idle_minutes_come_from_settings():
    class S:
        def __init__(self, value):
            self.value = value

        def get_int(self, name):
            assert name == "NIKKI_AGENT_IDLE_CLOSE_MIN"
            return self.value

    assert _idle_minutes(S(None)) == IDLE_CLOSE_MIN
    assert _idle_minutes(S(0)) == 0
    assert _idle_minutes(S(3)) == 3


def test_music_that_is_still_playing_keeps_the_browser_open(tmp_path):
    browser = LiveBrowser()
    browser.playing = True
    runner, _ = make(tmp_path, browser, 0.15)
    runner.start("play something on shop.example.test")
    assert runner.join(5)
    time.sleep(0.6)
    assert not browser.ran("browser_close")
    browser.playing = False
    assert wait(lambda: browser.ran("browser_close"), 2.0)
