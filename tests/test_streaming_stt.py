from __future__ import annotations

import threading
import time

import numpy as np

from nikki.core.bus import EventBus
from nikki.interaction import follow_up, streaming_stt, stt


def _pcm_silence(ms: float, sample_rate: int = 16_000) -> bytes:
    n = int(sample_rate * (ms / 1000.0))
    return np.zeros(n, dtype="<i2").tobytes()


def _pcm_speech(ms: float, amp: int = 2200, sample_rate: int = 16_000) -> bytes:
    n = int(sample_rate * (ms / 1000.0))
    t = np.arange(n, dtype=np.float64) / float(sample_rate)
    wave = np.sin(2.0 * np.pi * 220.0 * t) * amp
    return np.clip(wave, -32768, 32767).astype("<i2").tobytes()


def test_clause_stream_listener_emits_partial_and_final_clauses():
    bus = EventBus()
    bus_events: list[tuple[str, dict]] = []
    bus.subscribe("stt_partial_clause", lambda **kw: bus_events.append(("stt_partial_clause", kw)))

    clauses: list[tuple[str, int, bool]] = []
    interrupts: list[str] = []
    speech_starts: list[bool] = []
    phrases = iter(["open chrome", "and search for headphones"])

    listener = streaming_stt.ClauseStreamListener(
        on_clause=lambda text, idx, fin: clauses.append((text, idx, fin)),
        on_interrupt=lambda text: interrupts.append(text),
        bus=bus,
        enabled_fn=lambda: True,
        transcribe_fn=lambda _pcm, _sr: next(phrases, ""),
        on_speech_start=lambda: speech_starts.append(True),
        pause_ms=300.0,
        final_pause_ms=800.0,
        min_speech_ms=100.0,
        energy_threshold=300.0,
    )

    # Brief idle silence + short noise click should not trigger transcription
    assert listener.feed_audio_chunk(_pcm_silence(200)) == []
    assert listener.feed_audio_chunk(_pcm_speech(40)) == []
    assert listener.feed_audio_chunk(_pcm_silence(350)) == []
    assert clauses == []
    speech_starts.clear()

    # Clause 1 + mid-utterance pause -> partial clause (is_final=False)
    listener.feed_audio_chunk(_pcm_speech(250))
    out1 = listener.feed_audio_chunk(_pcm_silence(350))
    assert out1 == [{"text": "open chrome", "clause_index": 0, "is_final": False}]
    assert clauses == [("open chrome", 0, False)]
    assert len(speech_starts) == 1

    # Clause 2 + final pause -> final clause (is_final=True) and index resets
    listener.feed_audio_chunk(_pcm_speech(250))
    out2 = listener.feed_audio_chunk(_pcm_silence(900))
    assert out2 == [{"text": "and search for headphones", "clause_index": 1, "is_final": True}]
    assert clauses == [
        ("open chrome", 0, False),
        ("and search for headphones", 1, True),
    ]
    assert interrupts == []
    assert [kw for _ev, kw in bus_events] == [
        {"text": "open chrome", "clause_index": 0, "is_final": False},
        {"text": "and search for headphones", "clause_index": 1, "is_final": True},
    ]


def test_clause_stream_listener_fast_path_interrupts_and_env_toggle(monkeypatch):
    for phrase in ("stop", "pause", "undo that", "go back"):
        clauses: list[tuple[str, int, bool]] = []
        interrupts: list[str] = []
        listener = streaming_stt.ClauseStreamListener(
            on_clause=lambda t, i, f: clauses.append((t, i, f)),
            on_interrupt=lambda t: interrupts.append(t),
            enabled_fn=lambda: True,
            transcribe_fn=lambda _pcm, _sr, p=phrase: p,
            pause_ms=200.0,
            final_pause_ms=400.0,
            min_speech_ms=100.0,
        )
        listener.feed_audio_chunk(_pcm_speech(200))
        listener.flush()
        assert clauses == [(phrase, 0, True)]
        assert interrupts == [phrase]

    # Non-task media phrase must NOT fire fast-path task interrupt
    assert follow_up.classify_live_interrupt("pause the music") is None
    assert follow_up.classify_live_interrupt("stop the song") is None

    # Env flag disables streaming listener
    monkeypatch.setenv("NIKKI_STREAM_CLAUSES", "false")
    assert streaming_stt.stream_clauses_enabled() is False
    disabled = streaming_stt.ClauseStreamListener(on_clause=lambda *a: None)
    assert disabled.feed_audio_chunk(_pcm_speech(300)) == []
    assert disabled.start() is False


def test_clause_stream_listener_sounddevice_never_starves_mic_lock(monkeypatch):
    from nikki.core import permissions
    from nikki.interaction import tts

    monkeypatch.setattr(permissions, "is_granted", lambda perm: perm == "mic_access")
    monkeypatch.setenv("NIKKI_STREAM_CLAUSES", "true")

    created = []

    class _FakeInputStream:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.started = False
            self.stopped = False
            self.closed = False
            created.append(self)

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

        def close(self):
            self.closed = True

    monkeypatch.setattr(tts.sd, "InputStream", lambda **kw: _FakeInputStream(**kw))

    clauses: list[tuple[str, int, bool]] = []
    listener = streaming_stt.ClauseStreamListener(
        on_clause=lambda t, i, f: clauses.append((t, i, f)),
        transcribe_fn=lambda _pcm, _sr: "hello",
        pause_ms=120.0,
        final_pause_ms=200.0,
        min_speech_ms=80.0,
    )
    assert listener.start() is True
    assert len(created) == 1 and created[0].started is True

    try:
        cb = created[0].kwargs["callback"]
        # Hold stt._mic_lock and feed loud audio into PortAudio callback: must NOT block or transcribe
        with stt._mic_lock:
            cb(np.full((640, 1), 0.5, dtype=np.float32), 640, None, None)
            cb(np.zeros((3200, 1), dtype=np.float32), 3200, None, None)
        time.sleep(0.08)
        assert clauses == []

        # With _mic_lock free, live callback streams audio to worker and emits clause
        cb(np.full((1600, 1), 0.5, dtype=np.float32), 1600, None, None)
        cb(np.zeros((3200, 1), dtype=np.float32), 3200, None, None)
        cb(np.zeros((1600, 1), dtype=np.float32), 1600, None, None)
        deadline = time.monotonic() + 2.0
        while not clauses and time.monotonic() < deadline:
            time.sleep(0.02)
        assert clauses and clauses[0][0] == "hello"
    finally:
        listener.stop()
        assert created[0].stopped is True and created[0].closed is True


def test_active_task_monitor_handles_undo_go_back_and_steer(monkeypatch):
    from nikki.agent import control

    calls: list[tuple] = []
    fake_runner = type("R", (), {"active": True, "task_type": "research", "goal": "research headphones"})()
    monkeypatch.setattr(control, "active_runner", lambda: fake_runner)
    monkeypatch.setattr(control, "undo_last", lambda state=None: (calls.append(("undo", state)), (True, "Undone."))[1], raising=False)
    monkeypatch.setattr(control, "go_back", lambda state=None: (calls.append(("go_back", state)), (True, "Went back."))[1])
    monkeypatch.setattr(control, "steer", lambda text, state=None, mode="append": (calls.append(("steer", text, mode)), (True, "Redirected."))[1])
    monkeypatch.setattr(control, "research_next", lambda state, goal, mode="after": (calls.append(("next", goal, mode)), (True, "Next."))[1])

    state = type("S", (), {"bus": EventBus()})()
    spoken = iter([
        "undo that",
        "go back",
        "actually search amazon for sony headphones instead",
        "instead, research cheap flights to goa",
    ])
    mon = stt.ActiveTaskMonitor(
        state,
        transcribe_fn=lambda _pcm, _sr: next(spoken, ""),
        pause_ms=150.0,
        final_pause_ms=300.0,
        min_speech_ms=80.0,
        enabled_fn=lambda: True,
    )

    # First clause: "undo that" -> fast-path control.undo_last(state) even while _mic_lock is held
    with stt._mic_lock:
        mon.feed_audio_chunk(_pcm_speech(100))
        mon.feed_audio_chunk(_pcm_silence(350))
    assert ("undo", state) in calls

    # Second clause: "go back" -> fast-path control.go_back(state)
    mon.feed_audio_chunk(_pcm_speech(100))
    mon.feed_audio_chunk(_pcm_silence(350))
    assert ("go_back", state) in calls

    # Third clause: live redirect while research task is active -> control.steer(..., mode="redirect")
    mon.feed_audio_chunk(_pcm_speech(150))
    mon.feed_audio_chunk(_pcm_silence(350))
    assert ("steer", "actually search amazon for sony headphones instead", "redirect") in calls

    # Fourth clause: next task replacement -> control.research_next
    mon.feed_audio_chunk(_pcm_speech(150))
    mon.feed_audio_chunk(_pcm_silence(350))
    assert ("next", "research cheap flights to goa", "instead") in calls
