"""P0-T4: the 60 s tick is split. The browser steps stay a queued worker job
(Playwright is bound to that thread); everything else runs on its own thread
so a long conversation, game or interview can't hold reminders, and it speaks
only through the agenda because it can now fire mid-conversation."""
import queue
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

from nikki.core.orchestrator import Trace
from nikki.ai.agenda import Agenda
from nikki.companion import special_days
from nikki.ui import bubble


def _noop(*_a, **_k):
    return None


def _tick_state(**overrides):
    state = SimpleNamespace(
        bus=SimpleNamespace(publish=_noop),
        affection=SimpleNamespace(last_seen=0, decay_if_ignored=_noop),
        reminders=SimpleNamespace(due=lambda: []),
        focus_until=None,
        muted=False,
        agenda=Agenda(),
        memory=SimpleNamespace(analyze=_noop),
        semantic_memory=SimpleNamespace(prune_stale=_noop),
        episodic_memory=SimpleNamespace(prune_old=_noop),
        journal=SimpleNamespace(prune_old=_noop),
        routine=SimpleNamespace(check=_noop),
        daily_announcer=SimpleNamespace(check=_noop),
        uptime_watcher=SimpleNamespace(check=_noop),
    )
    for key, value in overrides.items():
        setattr(state, key, value)
    return state


def _wait_idle(worker, timeout=5.0):
    deadline = time.monotonic() + timeout
    while worker._light_tick_lock.locked():
        assert time.monotonic() < deadline, "the tick never finished"
        time.sleep(0.01)


def _worker(state=None):
    worker = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    worker._jobs = queue.Queue()
    worker._light_tick_lock = threading.Lock()
    worker.state = state or _tick_state()
    worker.bus = worker.state.bus
    worker.context = SimpleNamespace(poll_battery=_noop)
    worker.orchestrator = SimpleNamespace(trace=Trace(), say=lambda text, mood=None, **kw: bubble.tts.say(text, mood=mood, **kw), perform=lambda text, emotion=None, **kw: bubble.tts.perform(text, emotion, **kw))
    return worker


# -- the split ----------------------------------------------------------------------


def test_housekeeping_runs_even_while_the_worker_is_busy():
    worker = _worker()
    ran = threading.Event()
    worker._lightweight_tick = ran.set

    worker.submit_tick()  # nothing is consuming worker._jobs: the worker is "stuck" in a long session

    assert ran.wait(2), "the lightweight tick must not wait behind the worker queue"
    assert worker._jobs.get_nowait() == ("tick",)  # the browser half is still queued in order


def test_a_slow_tick_is_skipped_not_stacked():
    worker = _worker()
    started, release, runs = threading.Event(), threading.Event(), []

    def slow():
        runs.append(1)
        started.set()
        release.wait(5)

    worker._lightweight_tick = slow
    worker.submit_tick()
    assert started.wait(2)
    worker.submit_tick()  # the first is still running
    worker.submit_tick()
    assert runs == [1]

    started.clear()
    release.set()
    _wait_idle(worker)
    worker.submit_tick()
    assert started.wait(2) and len(runs) == 2  # runs again once the previous finished


def test_a_failing_tick_is_contained_and_the_next_one_still_runs(capsys):
    worker = _worker()
    calls = []

    def boom():
        calls.append(1)
        raise ValueError("bug")

    worker._lightweight_tick = boom
    worker.submit_tick()
    _wait_idle(worker)
    worker.submit_tick()
    _wait_idle(worker)
    assert len(calls) == 2
    assert "background tick failed" in capsys.readouterr().out


def test_the_queued_tick_job_is_only_the_browser_half(monkeypatch):
    worker = _worker()
    seen = []
    worker._browser_tick = lambda browser: seen.append("browser")
    worker._lightweight_tick = lambda: seen.append("light")
    monkeypatch.setattr(bubble.tts, "clear_interrupt", _noop)

    worker._run_job(None, "tick", [])

    assert seen == ["browser"]


# -- the lightweight half never speaks directly -------------------------------------


def test_focus_expiry_goes_through_the_agenda_not_tts(monkeypatch):
    said = []
    monkeypatch.setattr(bubble.tts, "say", lambda *a, **k: said.append(a))
    monkeypatch.setattr(special_days, "greet_if_special", lambda say=None: False)
    state = _tick_state(focus_until=datetime.now() - timedelta(minutes=1), muted=True)
    worker = _worker(state)

    worker._lightweight_tick()

    assert said == []
    assert state.muted is False and state.focus_until is None
    assert [p.text for p in state.agenda.pending()] == ["Focus time's up, I'm back!"]


def test_a_special_day_greeting_goes_through_the_agenda(monkeypatch, tmp_path):
    said = []
    monkeypatch.setattr(special_days.tts, "say", lambda *a, **k: said.append(a))
    monkeypatch.setattr(special_days, "CELEBRATED_FILE", tmp_path / "celebrated.json")
    monkeypatch.setattr(special_days, "HOLIDAYS", {(datetime.now().month, datetime.now().day): "Test Day"})
    monkeypatch.setattr(special_days, "BIRTHDAY_MMDD", "")
    recorded = []
    state = _tick_state(affection=SimpleNamespace(last_seen=0, decay_if_ignored=_noop, record=recorded.append))
    worker = _worker(state)

    worker._lightweight_tick()

    assert said == []
    assert len(state.agenda.pending()) == 1
    assert recorded == ["holiday"]


def test_the_lightweight_tick_never_touches_the_browser(monkeypatch):
    def touched(*_a, **_k):
        raise AssertionError("the lightweight tick used Playwright")

    monkeypatch.setattr(bubble, "check_and_join_due", touched)
    monkeypatch.setattr(bubble.web_actions, "poll_song_change", touched)
    monkeypatch.setattr(special_days, "greet_if_special", lambda say=None: False)
    _worker()._lightweight_tick()  # must not raise


def test_greet_if_special_hands_the_line_to_say(monkeypatch, tmp_path):
    monkeypatch.setattr(special_days, "CELEBRATED_FILE", tmp_path / "celebrated.json")
    monkeypatch.setattr(special_days, "HOLIDAYS", {(12, 25): "Christmas Day"})
    monkeypatch.setattr(special_days, "BIRTHDAY_MMDD", "")
    monkeypatch.setattr(special_days.tts, "say", lambda *a, **k: (_ for _ in ()).throw(AssertionError("spoke directly")))
    lines = []

    from datetime import date

    assert special_days.greet_if_special(date(2026, 12, 25), say=lines.append) is True
    assert len(lines) == 1 and "Christmas" in lines[0]


def test_the_real_state_survives_a_lightweight_tick_off_the_worker_thread(monkeypatch):
    from PySide6.QtCore import QCoreApplication

    from nikki.core.bus import EventBus
    from nikki.core.state import NikkiState

    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(special_days, "greet_if_special", lambda say=None: False)
    state = NikkiState()
    worker = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    worker.state, worker.bus = state, EventBus()
    worker.context = SimpleNamespace(poll_battery=_noop)
    errors = []

    def run():
        try:
            worker._lightweight_tick()
        except Exception as exc:  # noqa: BLE001 -- the point is to catch any attribute/thread slip
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(10)
    assert not thread.is_alive() and errors == []
