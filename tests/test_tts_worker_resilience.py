"""Regression tests for nikki/interaction/tts.py's _worker(): synthesis or
playback failures must never crash the worker thread or leave say()'s
done.wait() hanging forever. Before this fix, an unhandled exception from
model.generate() or _player.play()/_player.wait() (e.g. no speaker connected) would
propagate straight out of _worker()'s while-loop body: the thread died
mid-item, done.set() was never reached, and every future say() call queued
up behind a worker that would never come back.

_load_model/_load_or_bootstrap_voice are monkeypatched so no real model
loads; model.generate and _player.play/_player.wait are monkeypatched per-test to
simulate the failure being exercised.
"""
import queue
import threading
import time

import numpy as np
import pytest

from nikki.interaction import tts


class _FakeModel:
    def __init__(self, generate_fn=None):
        self._generate_fn = generate_fn or (lambda **_kw: (np.zeros(2400, dtype=np.float32),))

    def generate(self, **kwargs):
        return self._generate_fn(**kwargs)


@pytest.fixture(autouse=True)
def _fast_worker_setup(monkeypatch):
    """Every test gets a worker that skips real model loading/voice
    bootstrap; each test supplies its own fake model via monkeypatching
    tts._load_model again if it needs custom generate() behavior."""
    monkeypatch.setattr(tts, "_load_model", lambda: _FakeModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda model: object())
    monkeypatch.setattr(tts, "_worker_thread", None)
    # Do not leave a test worker consuming another test's queued speech.
    work = queue.Queue()
    monkeypatch.setattr(tts, "_queue", work)
    yield
    if tts._worker_thread is not None:
        work.put(None)
        tts._worker_thread.join(timeout=5)
        assert not tts._worker_thread.is_alive()


def _enqueue_and_wait(text="hi", timeout=5.0):
    """Puts one item directly on tts._queue and starts a fresh _worker
    thread for it -- lower-level than say() so a hung done.wait() shows up
    as an assertion failure (timeout) instead of hanging the whole test
    run the way say()'s blocking wait would."""
    done = threading.Event()
    tts._queue.put((text, 1.0, 1.0, None, None, None, 1.0, done))
    worker = threading.Thread(target=tts._worker, daemon=True)
    tts._worker_thread = worker
    worker.start()
    finished = done.wait(timeout=timeout)
    return worker, finished


def test_normal_synthesis_and_playback_completes(monkeypatch):
    monkeypatch.setattr(tts._player, "play", lambda *a, **k: None)
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    worker, finished = _enqueue_and_wait()
    assert finished is True
    time.sleep(0.05)
    assert worker.is_alive()


def test_playback_failure_still_completes_done_and_survives(monkeypatch):
    def _boom(*a, **k):
        raise OSError("no default output device")

    monkeypatch.setattr(tts._player, "play", _boom)
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    worker, finished = _enqueue_and_wait()
    assert finished is True
    time.sleep(0.05)
    assert worker.is_alive()
    assert tts.playback_started_at is None


def test_synthesis_failure_still_completes_done_and_survives(monkeypatch):
    def _boom_generate(**kwargs):
        raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(tts, "_load_model", lambda: _FakeModel(generate_fn=_boom_generate))
    monkeypatch.setattr(tts._player, "play", lambda *a, **k: None)
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    worker, finished = _enqueue_and_wait()
    assert finished is True
    time.sleep(0.05)
    assert worker.is_alive()


def test_worker_processes_a_second_item_after_a_playback_failure(monkeypatch):
    monkeypatch.setattr(tts._player, "play", lambda *a, **k: (_ for _ in ()).throw(OSError("no output device")))
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    worker, first_done = _enqueue_and_wait(text="first line")
    assert first_done is True

    second_done = threading.Event()
    tts._queue.put(("second line", 1.0, 1.0, None, None, None, 1.0, second_done))
    assert second_done.wait(timeout=5.0) is True
    assert worker.is_alive()
