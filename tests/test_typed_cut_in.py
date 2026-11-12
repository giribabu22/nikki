"""Switching between voice and text mid-conversation: a typed line cuts in
right away. Her speech stops, an open mic closes within a chunk of audio,
no follow-up mic opens in front of it, and the typed line runs next."""
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import speech_recognition as sr

from nikki.core.orchestrator import Trace
from nikki.interaction import stt, tts
from nikki.ui import bubble as ui

_RATE, _CHUNK = 16_000, 512


@pytest.fixture(autouse=True)
def _isolated_stt(monkeypatch):
    monkeypatch.setattr(stt, "last_status", None)
    monkeypatch.setattr(stt, "_baseline_threshold", None)
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt, "_preload_started", True)
    monkeypatch.setattr(stt._recognizer, "energy_threshold", 300)
    monkeypatch.setattr(stt.audio_duck, "ducked", lambda: _Nothing())
    stt._cancel_requested.clear()
    yield
    stt._cancel_requested.clear()


class _Nothing:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class _RealTimeQuietMic(sr.AudioSource):
    """A quiet room, delivered at real speed (one chunk per 32 ms), like a
    real microphone -- so a listen lasts as long as its timeout."""

    def __init__(self):
        self.SAMPLE_RATE, self.SAMPLE_WIDTH, self.CHUNK = _RATE, 2, _CHUNK
        self.stream = self
        self.closed = False
        rng = np.random.default_rng(0)
        self._chunk = np.clip(rng.normal(0, 30, _CHUNK), -32768, 32767).astype("<i2").tobytes()

    def read(self, _size):
        time.sleep(_CHUNK / _RATE)
        return self._chunk

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def test_typing_closes_an_open_mic_at_once(monkeypatch):
    mic = _RealTimeQuietMic()
    monkeypatch.setattr(stt, "_microphone", lambda: mic)
    threading.Timer(0.3, stt.cancel_listen).start()
    started = time.monotonic()
    assert stt.listen(phrase_time_limit=6, timeout=5) is None
    assert stt.last_status == "cancelled"
    assert time.monotonic() - started < 1.0  # not the 5 s timeout


def test_a_cancel_with_no_mic_open_does_not_eat_the_next_listen(monkeypatch):
    stt.cancel_listen()
    mic = _RealTimeQuietMic()
    monkeypatch.setattr(stt, "_microphone", lambda: mic)
    assert stt.listen(phrase_time_limit=1, timeout=0.3) is None
    assert stt.last_status == "silence"


def test_the_wrapped_stream_still_closes_the_real_one():
    mic = _RealTimeQuietMic()
    wrapped = stt._CancellableStream(mic, threading.Event())
    wrapped.close()
    assert mic.closed


# -- The worker ---------------------------------------------------------------------------


@pytest.fixture
def worker(monkeypatch):
    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    handled, listens, stops = [], [], []
    w.bus = SimpleNamespace(publish=lambda *_a, **_k: None)
    w.state = SimpleNamespace(
        muted=False,
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
        relationship_memory=SimpleNamespace(note_conversation=lambda: None),
        threads=SimpleNamespace(active=lambda: object()),
    )
    w.level_meter = SimpleNamespace(start=lambda: None, stop=lambda: None)
    w._needs_reauth = lambda: False
    w._should_greet = lambda: False
    w.conversation_mode = True
    w._in_conversation = False
    w._jobs = queue.Queue()
    w.orchestrator = SimpleNamespace(trace=Trace(), say=lambda *_a, **_k: None)
    heard = []

    def fake_listen(phrase_time_limit=4, timeout=5, pause_threshold=None):
        listens.append(timeout)
        text = heard.pop(0) if heard else None
        ui.stt.last_status = "heard" if text else "silence"
        return text

    monkeypatch.setattr(ui.stt, "listen", fake_listen)
    monkeypatch.setattr(ui, "handle", lambda text, browser, state: handled.append(text))
    monkeypatch.setattr(tts, "stop_speaking", lambda generation=None, source="tap": stops.append(source))
    return SimpleNamespace(w=w, heard=heard, handled=handled, listens=listens, stops=stops)


def test_typing_while_she_talks_stops_her_and_queues_the_line(worker, monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: True)
    cancels = []
    monkeypatch.setattr(ui.stt, "cancel_listen", lambda: cancels.append(1))
    worker.w.submit_typed("actually, what's the weather")
    assert worker.stops == ["typed"]
    assert cancels == [1]
    assert worker.w._jobs.get_nowait() == ("command", "actually, what's the weather", "typed")
    assert worker.w._typed_pending()


def test_typing_while_she_is_quiet_does_not_cut_anything(worker, monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    worker.w.submit_typed("hello")
    assert worker.stops == []


def test_no_follow_up_mic_opens_in_front_of_a_typed_line(worker, monkeypatch):
    """Voice turn, then they type: the conversation hands over to the
    typed line instead of holding the mic open for another 6 s."""
    def handle_then_type(text, browser, state):
        worker.handled.append(text)
        worker.w._typed_waiting = 1

    monkeypatch.setattr(ui, "handle", handle_then_type)
    worker.heard.extend(["what time is it", "and the date"])
    worker.w._listen_and_respond(browser=None)
    assert worker.handled == ["what time is it"]
    assert worker.listens == [ui._TAP_LISTEN_S]


def test_a_tap_with_a_typed_line_waiting_lets_the_line_go_first(worker):
    worker.w._typed_waiting = 1
    worker.w._listen_and_respond(browser=None)
    assert worker.listens == []


def test_running_the_typed_line_clears_the_hold_and_needs_no_mic(worker, monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    worker.w.submit_typed("tell me a joke")
    kind, *rest = worker.w._jobs.get_nowait()
    worker.w._run_job(browser=None, kind=kind, rest=rest)
    assert worker.handled == ["tell me a joke"]
    assert not worker.w._typed_pending()
    assert worker.listens == []  # typed: no mic afterwards
    # ...and the next tap listens as usual.
    worker.heard.append("and another one")
    worker.w._listen_and_respond(browser=None)
    assert worker.handled[-1] == "and another one"


def test_menu_commands_do_not_touch_the_typed_hold(worker):
    worker.w.submit_command("play rock paper scissors")
    kind, *rest = worker.w._jobs.get_nowait()
    assert rest == ["play rock paper scissors"]
    assert not worker.w._typed_pending()


def test_her_question_is_not_listened_for_while_they_type_the_answer(worker, monkeypatch):
    monkeypatch.setattr(worker.w, "_wait_until_question_asked", lambda: True)
    worker.w._typed_waiting = 1
    worker.heard.append("yes")
    worker.w._listen_for_answer(browser=None)
    assert worker.listens == []
