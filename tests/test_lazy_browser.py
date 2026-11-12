"""Tests for LazyBrowser (nikki/automation/browser.py) and how BrowserWorker
(nikki/ui/bubble.py) handles a browser that can't start: Chromium launches
on first real use, never at startup or on a routine background tick, and a
failed launch costs one job, not the whole worker."""
import pytest
from types import SimpleNamespace

from nikki.core.orchestrator import Trace
from nikki.automation import web_actions
from nikki.automation.browser import BrowserUnavailable, LazyBrowser
from nikki.companion import meetings
from nikki.ui import bubble


class _FakeBrowser:
    def __init__(self):
        self.closed = False

    def new_page(self, url=None):
        return f"page:{url}"

    def close(self):
        self.closed = True


def _counting_factory(made):
    def factory():
        browser = _FakeBrowser()
        made.append(browser)
        return browser

    return factory


def test_construction_does_not_launch():
    made = []
    lazy = LazyBrowser(_counting_factory(made))
    assert made == []
    assert lazy.started is False


def test_first_use_launches_once_and_delegates():
    made = []
    lazy = LazyBrowser(_counting_factory(made))
    assert lazy.new_page("a") == "page:a"
    assert lazy.new_page("b") == "page:b"
    assert len(made) == 1
    assert lazy.started is True


def test_close_without_launch_never_launches():
    made = []
    LazyBrowser(_counting_factory(made)).close()
    assert made == []


def test_close_after_launch_closes_the_real_browser():
    made = []
    lazy = LazyBrowser(_counting_factory(made))
    lazy.new_page()
    lazy.close()
    assert made[0].closed is True
    assert lazy.started is False


def test_failed_launch_raises_and_is_retried_next_use():
    attempts = []

    def flaky_factory():
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("chromium missing")
        return _FakeBrowser()

    lazy = LazyBrowser(flaky_factory)
    with pytest.raises(BrowserUnavailable, match="OSError: chromium missing"):
        lazy.new_page()
    assert lazy.new_page("x") == "page:x"
    assert len(attempts) == 2


def test_background_tick_paths_do_not_launch_the_browser(monkeypatch):
    # The per-tick browser users: meeting auto-join (no meeting due, since
    # the test data dir has no meetings.json) and the music song-change
    # poll (reads its own tracked tab, never the browser). A missing
    # meetings.json makes meetings.py speak a one-time setup hint -- stub
    # it, or the test loads the real voice model and talks out loud.
    monkeypatch.setattr(meetings.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(meetings, "_warned_no_file", False)
    made = []
    lazy = LazyBrowser(_counting_factory(made))
    assert meetings.check_and_join_due(lazy) is None
    assert web_actions.poll_song_change(lazy) is False
    assert made == []


# -- BrowserWorker._run_job: failure handling per job ------------------------


def _bare_worker():
    worker = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    worker.orchestrator = SimpleNamespace(trace=Trace(), say=lambda text, mood=None, **kw: bubble.tts.say(text, mood=mood, **kw), perform=lambda text, emotion=None, **kw: bubble.tts.perform(text, emotion, **kw))
    return worker


def test_browser_failure_is_spoken_and_the_worker_carries_on(monkeypatch):
    said = []
    monkeypatch.setattr(bubble.tts, "say", lambda text, **_kw: said.append(text))
    worker = _bare_worker()

    def needs_browser(_browser, _phrase):
        raise BrowserUnavailable("OSError: chromium missing")

    worker._run_command = needs_browser
    worker._run_job(LazyBrowser(), "command", ["play some music"])  # must not raise
    assert said == ["Sorry, I couldn't open the browser for that one."]


def test_other_job_errors_stay_silent_and_contained(monkeypatch):
    said = []
    monkeypatch.setattr(bubble.tts, "say", lambda text, **_kw: said.append(text))
    worker = _bare_worker()

    def broken_tick(_browser):
        raise ValueError("unrelated bug")

    worker._browser_tick = broken_tick
    worker._run_job(LazyBrowser(), "tick", [])  # must not raise
    assert said == []
