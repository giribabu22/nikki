"""Regression tests for nikki/interaction/tts.py's _worker(): synthesis or
playback failures must never crash the worker thread or leave say()'s
done.wait() hanging forever. Before this fix, an unhandled exception from
model.generate() or sd.play()/sd.wait() (e.g. no speaker connected) would
propagate straight out of _worker()'s while-loop body: the thread died
mid-item, done.set() was never reached, and every future say() call queued
up behind a worker that would never come back.

_load_model/_load_or_bootstrap_voice are monkeypatched so no real model
loads; model.generate and sd.play/sd.wait are monkeypatched per-test to
simulate the failure being exercised.
"""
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
    yield
    tts._worker_thread = None


def _enqueue_and_wait(text="hi", timeout=5.0):
    """Puts one item directly on tts._queue and starts a fresh _worker
    thread for it -- lower-level than say() so a hung done.wait() shows up
    as an assertion failure (timeout) instead of hanging the whole test
    run the way say()'s blocking wait would."""
    done = threading.Event()
    tts._queue.put((text, 1.0, 1.0, None, None, None, 1.0, done))
    worker = threading.Thread(target=tts._worker, daemon=True)
    worker.start()
    finished = done.wait(timeout=timeout)
    return worker, finished


def test_normal_synthesis_and_playback_completes(monkeypatch):
    monkeypatch.setattr(tts.sd, "play", lambda *a, **k: None)
    monkeypatch.setattr(tts.sd, "wait", lambda: None)
    worker, finished = _enqueue_and_wait()
    assert finished is True
    time.sleep(0.05)  # let the worker loop back around to _queue.get()
    assert worker.is_alive()  # still running, ready for the next item


def test_playback_failure_still_completes_done_and_survives(monkeypatch):
    # The bug this guards against: no speaker connected -- sd.play() raises.
    def _boom(*a, **k):
        raise OSError("no default output device")

    monkeypatch.setattr(tts.sd, "play", _boom)
    monkeypatch.setattr(tts.sd, "wait", lambda: None)
    worker, finished = _enqueue_and_wait()
    assert finished is True  # done.set() fired -- say()'s caller isn't stuck
    time.sleep(0.05)
    assert worker.is_alive()  # the worker thread survived the exception
    assert tts.playback_started_at is None  # state was cleaned up, not left stuck "speaking"


def test_synthesis_failure_still_completes_done_and_survives(monkeypatch):
    def _boom_generate(**kwargs):
        raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(tts, "_load_model", lambda: _FakeModel(generate_fn=_boom_generate))
    monkeypatch.setattr(tts.sd, "play", lambda *a, **k: None)
    monkeypatch.setattr(tts.sd, "wait", lambda: None)
    worker, finished = _enqueue_and_wait()
    assert finished is True
    time.sleep(0.05)
    assert worker.is_alive()


def test_worker_processes_a_second_item_after_a_playback_failure(monkeypatch):
    # The real-world consequence check: a failure on one line must not
    # strand every *subsequent* say() call either.
    monkeypatch.setattr(tts.sd, "play", lambda *a, **k: (_ for _ in ()).throw(OSError("no output device")))
    monkeypatch.setattr(tts.sd, "wait", lambda: None)
    worker, first_done = _enqueue_and_wait(text="first line")
    assert first_done is True

    # Second call reuses the same (still-alive) worker thread via the
    # queue -- no need to start a new one.
    second_done = threading.Event()
    tts._queue.put(("second line", 1.0, 1.0, None, None, None, 1.0, second_done))
    assert second_done.wait(timeout=5.0) is True
    assert worker.is_alive()
