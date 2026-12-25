from __future__ import annotations

import threading
import time
import queue

from nikki.interaction import stt
from nikki.ui.bubble import BrowserWorker


def test_wake_word_monitor_is_opt_in(monkeypatch):
    monkeypatch.setenv("NIKKI_WAKE_WORD", "false")
    monitor = stt.WakeWordMonitor(lambda _text: None, listen_fn=lambda: "Hey Nikki")
    monitor.start()
    assert monitor.running is False


def test_wake_word_monitor_delivers_accepted_phrase(monkeypatch):
    monkeypatch.setenv("NIKKI_WAKE_WORD", "true")
    delivered = []
    ready = threading.Event()

    def heard():
        ready.set()
        return "Hey Nikki, open Notepad"

    monitor = stt.WakeWordMonitor(delivered.append, listen_fn=heard, poll_interval_s=0.02)
    monitor.start()
    try:
        assert ready.wait(1.0)
        deadline = time.monotonic() + 1.0
        while not delivered and time.monotonic() < deadline:
            time.sleep(0.01)
        assert delivered[0] == "Hey Nikki, open Notepad"
    finally:
        monitor.stop()


def test_wake_word_monitor_respects_runtime_pause(monkeypatch):
    monkeypatch.setenv("NIKKI_WAKE_WORD", "true")
    allowed = threading.Event()
    called = threading.Event()
    monitor = stt.WakeWordMonitor(
        lambda _text: None,
        can_listen=allowed.is_set,
        listen_fn=lambda: called.set(),
        poll_interval_s=0.02,
    )
    monitor.start()
    try:
        time.sleep(0.08)
        assert called.is_set() is False
        allowed.set()
        assert called.wait(1.0)
    finally:
        monitor.stop()


def test_worker_routes_wake_phrase_through_normal_command_queue():
    worker = BrowserWorker.__new__(BrowserWorker)
    worker._jobs = queue.Queue()
    worker._wake_idle = threading.Event()
    worker._wake_idle.set()

    worker._on_wake_phrase("Hey Nikki, open Notepad")

    assert worker._jobs.get_nowait() == ("command", "open Notepad")
    assert worker._wake_idle.is_set() is False
