"""Tests for Day 3: Natural Turn-Taking, Barge-In, Perceived Latency & Hub Voice Status."""
from __future__ import annotations

import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
import speech_recognition as sr
from PySide6.QtWidgets import QApplication

from nikki.ai import llm, threads
from nikki.automation import commands
from nikki.core.bus import EventBus
from nikki.core.orchestrator import Trace
from nikki.core.state import NikkiState
from nikki.interaction import follow_up, stt, tts, voice_interrupt as vi
from nikki.ui import bubble as ui
from nikki.ui.ui_app_window import NikkiAppWindow
from nikki.ui.ui_speech import SpeechMixin


def _app():
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------------------
# D3.1: Question-triggered mic privacy, 1.8s stall removal, follow_up parsing
# ---------------------------------------------------------------------------


def test_record_spoken_skips_question_asked_when_suppressed_or_disallowed():
    bus = EventBus()
    state = NikkiState()
    state.bus = bus
    state.threads = threads.ThreadStore()
    seen = []
    bus.subscribe("question_asked", lambda **p: seen.append(p))

    state.record_spoken("What are you working on?", allow_question=False)
    assert seen == []

    state.suppress_question_for("Wanna see me walk around?")
    state.record_spoken("Wanna see me walk around?")
    assert seen == []

    state.record_spoken("Which song should I play?")
    assert len(seen) == 1


def test_speak_unprompted_suppresses_question_asked_on_bus(monkeypatch):
    bus = EventBus()
    state = NikkiState()
    state.bus = bus
    state.threads = threads.ThreadStore()
    seen = []
    bus.subscribe("question_asked", lambda **p: seen.append(p))

    worker = ui.BrowserWorker(bus)
    worker.state = state

    class FakeBubble(SpeechMixin):
        def __init__(self, w):
            self.worker = w
            self.mood = "curious"
            self.status = "idle"
            self._personality = MagicMock()
            self._personality.traits.return_value = {}

    class ImmediateThread:
        def __init__(self, target=None, daemon=None):
            self._target = target

        def start(self):
            if self._target:
                self._target()

    monkeypatch.setattr("nikki.ui.ui_speech.threading.Thread", ImmediateThread)
    monkeypatch.setattr("nikki.ui.ui_speech.tts.perform", lambda text, *_a, **_k: state.record_spoken(text))

    FakeBubble(worker)._speak_unprompted("Everything okay out there?", mood="nervous", reason="quip")
    assert seen == []
    assert worker._jobs.empty()


def test_run_command_question_opens_mic_without_1_8s_dead_air(monkeypatch):
    bus = EventBus()
    state = NikkiState()
    state.bus = bus
    state.threads = threads.ThreadStore()
    worker = ui.BrowserWorker(bus)
    worker.state = state
    worker._needs_reauth = lambda: False

    monkeypatch.setattr(tts, "is_busy", lambda: False)
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(tts, "last_finished_at", time.monotonic() - 0.5)
    monkeypatch.setattr(ui, "handle", lambda text, browser, st: st.record_spoken("Which city?"))
    monkeypatch.setattr(worker, "_listen_once", lambda timeout: None)

    started = time.monotonic()
    worker._run_command(browser=None, phrase="weather")
    elapsed = time.monotonic() - started
    assert elapsed < 0.4


@pytest.mark.parametrize("text", [
    "Have you eaten yet",
    "Do you want coffee",
    "Are you okay",
    "Should I save this",
    "Sure. Do you want me to check that",
    "Do you want coffee? Let me know.",
])
def test_is_question_utterance_inversion_without_question_mark(text):
    assert follow_up.is_question_utterance(text) is True


@pytest.mark.parametrize("text", [
    "What a nice day!",
    "How cool is that!",
    "Wait, what? Never mind, I got it.",
    "When you finish that, let me relax.",
])
def test_is_question_utterance_ignores_exclamations_and_resolved_clauses(text):
    assert follow_up.is_question_utterance(text) is False


@pytest.mark.parametrize("text", ["bas", "ho gaya", "bas ho gaya", "nothing else", "all good"])
def test_quiet_closers_hinglish_and_casual(text):
    assert follow_up.is_quiet_closer(text) is True


@pytest.mark.parametrize("text", ["thank you so much", "thanks a lot", "okay thank you so much Nikki"])
def test_ends_conversation_expanded_thanks(text):
    assert follow_up.ends_conversation(text) is True


# ---------------------------------------------------------------------------
# D3.2: Live voice_interrupt toggle, _barge_in_pending, handoff order, MIC/speaker
# ---------------------------------------------------------------------------


def test_play_loop_toggles_voice_interrupt_dynamically(monkeypatch):
    monkeypatch.setenv("NIKKI_VOICE_INTERRUPT", "false")
    created = []
    started = []
    stopped = []

    class FakeListener:
        def __init__(self):
            self.triggered = False
            created.append(self)

        def start(self, gen):
            started.append(gen)

        def stop(self):
            stopped.append(self)

    monkeypatch.setattr(tts._player, "play", lambda *_a: None)
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    monkeypatch.setattr(tts._player, "get_stream", lambda: SimpleNamespace(latency=0.0))

    playback = queue.Queue()
    loop = threading.Thread(
        target=tts._play_loop,
        args=(playback, None),
        kwargs={"listener_factory": FakeListener},
        daemon=True,
    )
    loop.start()

    done1 = threading.Event()
    playback.put(("Line one.", np.zeros(1200, dtype=np.float32), 0.05, None, None, None, 1.0, done1))
    assert done1.wait(3)
    assert len(created) == 0
    assert started == []

    monkeypatch.setenv("NIKKI_VOICE_INTERRUPT", "true")
    done2 = threading.Event()
    playback.put(("Line two.", np.zeros(1200, dtype=np.float32), 0.05, None, None, None, 1.0, done2))
    assert done2.wait(3)
    assert len(created) == 1
    assert len(started) == 1

    monkeypatch.setenv("NIKKI_VOICE_INTERRUPT", "false")
    done3 = threading.Event()
    playback.put(("Line three.", np.zeros(1200, dtype=np.float32), 0.05, None, None, None, 1.0, done3))
    assert done3.wait(3)
    assert len(started) == 1
    assert len(stopped) >= 2


@pytest.mark.parametrize("scenario", ["conv_mode_off", "after_thanks", "at_max_followups"])
def test_converse_honors_voice_barge_in_in_all_three_states(monkeypatch, scenario):
    bus = EventBus()
    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    w.bus = bus
    w.state = SimpleNamespace(
        muted=False,
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
        relationship_memory=SimpleNamespace(note_conversation=lambda: None),
    )
    w.level_meter = SimpleNamespace(start=lambda: None, stop=lambda: None)
    w.orchestrator = SimpleNamespace(trace=Trace(), say=lambda *_a, **_k: None)
    w.conversation_mode = scenario != "conv_mode_off"
    w._in_conversation = True
    w._barge_in_pending = False
    w._question_pending = False
    w._typed_waiting = 0

    if scenario == "at_max_followups":
        monkeypatch.setattr(follow_up, "MAX_FOLLOW_UPS", 1)

    handled = []
    listens = []

    def fake_handle(text, browser, state):
        handled.append(text)
        if text in ("first", "okay thanks") or (scenario == "at_max_followups" and text == "second"):
            w._on_interrupted("voice")

    heard = ["second", "third"] if scenario == "at_max_followups" else ["after barge-in"]
    if scenario == "after_thanks":
        initial = "okay thanks"
    else:
        initial = "first"

    def fake_listen(timeout=5):
        listens.append(timeout)
        return heard.pop(0) if heard else None

    monkeypatch.setattr(ui, "handle", fake_handle)
    monkeypatch.setattr(w, "_listen_once", fake_listen)

    w._converse(initial, browser=None)
    if scenario == "at_max_followups":
        assert handled == ["first", "second", "third"]
    elif scenario == "after_thanks":
        assert handled == ["okay thanks", "after barge-in"]
    else:
        assert handled == ["first", "after barge-in"]
    assert len(listens) >= 1


def test_stop_speaking_voice_offers_handoff_before_interrupt_listeners(monkeypatch):
    order = []
    fake_handoff = SimpleNamespace(claimed=False, _closed=False)
    fake_listener = SimpleNamespace(
        triggered=True,
        generation=1,
        detach=lambda: order.append("detach") or fake_handoff,
        stop=lambda: None,
    )

    monkeypatch.setattr(vi, "handoff_allowed", lambda: True)
    monkeypatch.setattr(vi, "offer_handoff", lambda h: order.append(("offer", h)))
    monkeypatch.setattr(tts, "_active_interrupt_listener", fake_listener)
    monkeypatch.setattr(tts, "_playback_generation", 1)
    monkeypatch.setattr(tts._player, "stop", lambda: None)

    def on_int(source):
        order.append(("listener", source))

    tts.add_interrupt_listener(on_int)
    try:
        tts.stop_speaking(generation=1, source="voice")
    finally:
        tts.remove_interrupt_listener(on_int)
        tts.clear_interrupt()
        tts.forget_cut_off()

    assert order == ["detach", ("offer", fake_handoff), ("listener", "voice")]


def test_voice_interrupt_uses_dynamic_nikki_mic_and_resets_on_speaker_change(monkeypatch):
    monkeypatch.setenv("NIKKI_MIC", "USB Podcast Mic")
    monkeypatch.setattr(
        vi.sd,
        "query_devices",
        lambda: [
            {"name": "Built-in Mic", "max_input_channels": 2},
            {"name": "USB Podcast Mic", "max_input_channels": 1},
        ],
    )
    opened = []

    class _Stream:
        def __init__(self, **kwargs):
            opened.append(kwargs)

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(vi.sd, "InputStream", _Stream)
    monkeypatch.setattr(vi.sd, "default", SimpleNamespace(reset=lambda: None, device=[None, None]), raising=False)

    listener = vi.VoiceInterruptListener(on_trigger=lambda: None, reference=lambda: 0.0)
    listener._noise = 0.01
    listener._coupling = 0.2
    listener._calibrated_s = 1.0
    listener.start(generation=1)
    assert opened[-1]["device"] == 1
    listener.stop()

    tts.set_output_device(None)
    listener.start(generation=2)
    assert listener._calibrated_s == 0.0
    assert listener._noise is None
    listener.stop()


# ---------------------------------------------------------------------------
# D3.3: Thinking timer coverage, cut-off hygiene, playback clock, warm-up, cancel
# ---------------------------------------------------------------------------


def test_thinking_cue_covers_slow_build_context_and_plan_with_tools(monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, record_as=None, wait=True, **k: said.append((text, record_as)))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append((text, None)))
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(commands, "_THINKING_AFTER_S", 0.05)
    monkeypatch.delenv("NIKKI_THINKING_SOUNDS", raising=False)

    def slow_context(state, query=None):
        time.sleep(0.15)
        return {}

    monkeypatch.setattr(llm, "build_context", slow_context)
    monkeypatch.setattr(llm, "stream_complete_with_history", lambda *a, **k: iter([("Done.", "happy")]))

    st = SimpleNamespace(bus=None, mood=None)
    assert commands._stream_ai_reply(st, "hello", []) is True
    assert any(rec == "" and txt in commands._THINKING_LINES for txt, rec in said)

    said.clear()

    class SlowPlanner:
        def __init__(self, state, browser=None):
            pass

        def plan_and_run(self, prompt, history_msgs):
            time.sleep(0.15)
            return SimpleNamespace(ok=True, final_speech="All done.", steps=[])

    monkeypatch.setattr(commands, "AIPlanner", SlowPlanner)
    assert commands._plan_with_tools(st, "open notes", []) is True
    assert any(rec == "" and txt in commands._THINKING_LINES for txt, rec in said)


def test_interrupting_thinking_filler_is_never_recorded_in_cut_off(monkeypatch):
    tts.forget_cut_off()
    tts.clear_interrupt()
    seen_during_play = []

    def fake_play(_samples, _rate):
        seen_during_play.append(tts.playback_started_at)
        tts.stop_speaking(source="voice")

    monkeypatch.setattr(tts._player, "play", fake_play)
    monkeypatch.setattr(tts._player, "wait", lambda: None)
    monkeypatch.setattr(tts._player, "stop", lambda: None)
    monkeypatch.setattr(tts._player, "get_stream", lambda: SimpleNamespace(latency=0.0))

    done = tts._Done(said=("Hmm.", "", None, None))
    tts._in_flight += 1
    playback = queue.Queue()
    playback.put(("Hmm.", np.zeros(1200, dtype=np.float32), 0.05, None, None, None, 1.0, done))
    threading.Thread(target=tts._play_loop, args=(playback, None), daemon=True).start()
    assert done.wait(3)
    assert seen_during_play == [None]
    assert tts.cut_off_lines() == []
    tts.clear_interrupt()
    tts.forget_cut_off()


def test_warm_up_speech_prewarms_kokoro_on_low_ram_unless_tiny(monkeypatch):
    from nikki.core import resources

    calls = []
    monkeypatch.setattr(stt, "preload", lambda: calls.append("stt"))
    monkeypatch.setattr(tts, "_ensure_worker", lambda: calls.append("tts"))
    monkeypatch.setattr(tts, "voice_backend", lambda: "kokoro")
    monkeypatch.setattr(resources, "is_low", lambda: True)
    monkeypatch.setattr(resources, "tiny_machine", lambda: False)

    ui._warm_up_speech()
    assert calls == ["stt", "tts"]

    calls.clear()
    monkeypatch.setattr(resources, "tiny_machine", lambda: True)
    ui._warm_up_speech()
    assert calls == ["stt"]


def test_cancel_listen_skips_post_capture_transcribe(monkeypatch):
    transcribed = []
    monkeypatch.setattr(stt, "_transcribe", lambda audio: transcribed.append(audio) or "stale")
    monkeypatch.setattr(stt, "_baseline_threshold", None)
    class _NoDuck:
        def __enter__(self):
            return self

        def __exit__(self, *_e):
            return False

    monkeypatch.setattr(stt.audio_duck, "ducked", lambda: _NoDuck())

    class FakeMic(sr.AudioSource):
        SAMPLE_RATE = 16000
        SAMPLE_WIDTH = 2
        CHUNK = 512

        def __init__(self):
            self.stream = self

        def read(self, _size):
            return b"\x00" * 1024

        def __enter__(self):
            return self

        def __exit__(self, *_e):
            return False

    monkeypatch.setattr(stt, "_microphone", lambda: FakeMic())

    def fake_recognize_listen(mic, phrase_time_limit=4, timeout=5):
        stt.cancel_listen()
        return sr.AudioData(b"\x01\x00" * 100, 16000, 2)

    monkeypatch.setattr(stt._recognizer, "listen", fake_recognize_listen)
    out = stt.listen()
    assert out is None
    assert stt.last_status == "cancelled"
    assert transcribed == []
    stt._cancel_requested.clear()


# ---------------------------------------------------------------------------
# UI: Hub Chat live voice / mic / barge-in status & toggle
# ---------------------------------------------------------------------------


def test_hub_chat_surfaces_live_voice_barge_in_and_mic_status(monkeypatch):
    _app()
    NikkiAppWindow._instance = None
    bus = EventBus()
    state = NikkiState()
    state.bus = bus
    state.threads = threads.ThreadStore()
    worker = SimpleNamespace(
        state=state,
        bus=bus,
        conversation_mode=True,
        level_meter=SimpleNamespace(level=0.0),
    )

    monkeypatch.setattr(tts, "voice_backend", lambda: "kokoro")
    monkeypatch.setenv("NIKKI_MIC", "Yeti Nano")
    monkeypatch.setenv("NIKKI_VOICE_INTERRUPT", "true")
    monkeypatch.setattr(stt, "list_microphones", lambda: [(0, "Yeti Nano")])
    monkeypatch.setattr(tts, "list_speakers", lambda: [(0, "Speakers")])
    monkeypatch.setattr("nikki.core.settings.save", lambda k, v: monkeypatch.setenv(k, "true" if v else "false"))
    synced = []
    monkeypatch.setattr(tts, "sync_voice_interrupt", lambda: synced.append(vi.enabled()))

    win = NikkiAppWindow(worker=worker)
    try:
        win.tabs.setCurrentIndex(0)
        assert "Voice: Kokoro" in win._voice_status_lbl.text()
        assert "Mic: Yeti Nano" in win._voice_status_lbl.text()
        assert "Barge-in: On" in win._voice_status_lbl.text()

        win._on_toggle_voice_interrupt(False)
        assert synced == [False]
        assert "Barge-in: Off" in win._voice_status_lbl.text()

        state.meeting = "Standup"
        win._refresh_voice_status()
        assert "Meeting quiet" in win._voice_status_lbl.text()

        state.meeting = None
        win._on_voice_interrupted_ui("voice")
        assert "Barge-in heard" in win._voice_status_lbl.text()
    finally:
        win.close()
        NikkiAppWindow._instance = None
