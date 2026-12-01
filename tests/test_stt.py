"""Tests for nikki/interaction/stt.py -- specifically that a missing/unavailable
microphone degrades gracefully (returns None, same as every other listen
failure mode) instead of raising and crashing the worker thread. PyAudio
(underneath sr.Microphone) can raise OSError either from the constructor or
from __enter__ (when it actually opens the audio stream), depending on the
backend/driver -- both are covered."""
import speech_recognition as sr

from nikki.interaction import stt


class _NoDeviceOnEnter:
    """No mic present: sr.Microphone() constructs fine, but opening the
    stream in __enter__ is where PyAudio actually fails."""

    def __enter__(self):
        raise OSError("No Default Input Device Available")

    def __exit__(self, *exc_info):
        return False


def _broken_microphone_ctor(*_args, **_kwargs):
    raise OSError("No Default Input Device Available")


def test_listen_returns_none_when_stream_open_fails(monkeypatch, capsys):
    monkeypatch.setattr(sr, "Microphone", lambda: _NoDeviceOnEnter())
    assert stt.listen() is None
    assert "no microphone" in capsys.readouterr().out.lower()


def test_listen_returns_none_when_microphone_constructor_fails(monkeypatch, capsys):
    monkeypatch.setattr(sr, "Microphone", _broken_microphone_ctor)
    assert stt.listen() is None
    assert "no microphone" in capsys.readouterr().out.lower()


# -- listening behaviour, driven with a synthetic microphone ---------------------

import numpy as np  # noqa: E402
import pytest  # noqa: E402

_RATE, _CHUNK = 16_000, 512


@pytest.fixture(autouse=True)
def _isolated_recognizer(monkeypatch):
    """Each test gets the recognizer's threshold, last_status and the mic
    lookup cache back as they were -- they're module state shared by every
    listen() call site."""
    monkeypatch.setattr(stt, "last_status", None)
    monkeypatch.setattr(stt, "_device_index", None)
    monkeypatch.setattr(stt, "_device_resolved", False)
    monkeypatch.setattr(stt._recognizer, "energy_threshold", stt._recognizer.energy_threshold)
    monkeypatch.setattr(stt, "_baseline_threshold", None)
    # The Google path (stubbed) unless a test installs a fake local model;
    # preload() is a no-op so nothing can start loading the real one.
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt, "_whisper_model", None)
    monkeypatch.setattr(stt, "_whisper_failed", None)
    monkeypatch.setattr(stt, "_preload_started", True)
    monkeypatch.setattr(stt, "last_transcribe_s", None)


class _FakeMic(sr.AudioSource):
    """Room noise at `noise_rms`, with a 0.6 s spoken answer (a 220 Hz tone at
    speech loudness) starting `answer_at` seconds after the mic opens."""

    def __init__(self, answer_at=None, noise_rms=60.0, total_s=12.0):
        rng = np.random.default_rng(0)
        signal = rng.normal(0, noise_rms, int(total_s * _RATE))
        if answer_at is not None:
            start, end = int(answer_at * _RATE), int((answer_at + 0.6) * _RATE)
            signal[start:end] += np.sin(2 * np.pi * 220 * np.arange(end - start) / _RATE) * 2000
        self._data = np.clip(signal, -32768, 32767).astype("<i2").tobytes()
        self._pos = 0
        self.SAMPLE_RATE, self.SAMPLE_WIDTH, self.CHUNK = _RATE, 2, _CHUNK
        self.stream = self

    def read(self, size):
        out = self._data[self._pos:self._pos + size * 2]
        self._pos += size * 2
        return out

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _answer_loudness_in(audio):
    samples = np.frombuffer(audio.frame_data, "<i2").astype(float)
    blocks = samples[: len(samples) // 800 * 800].reshape(-1, 800)
    return (np.sqrt((blocks ** 2).mean(axis=1)) > 1000).sum() * 800 / _RATE  # seconds of answer captured


def test_a_prompt_answer_is_heard_in_full(monkeypatch):
    # Regression: every listen() used to spend its first 0.4 s calibrating
    # to "background noise" -- an answer given right after Nikki's question
    # was swallowed by that and raised the threshold above the speaker's
    # own voice, so it was never heard (games, the interview, quick taps).
    captured = []
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(answer_at=0.0))
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio: captured.append(audio) or "mars")
    assert stt.listen(phrase_time_limit=6, timeout=5) == "mars"
    assert stt.last_status == "heard"
    assert _answer_loudness_in(captured[0]) == pytest.approx(0.6, abs=0.06)


def test_listen_reports_silence_when_nobody_speaks(monkeypatch):
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic())
    assert stt.listen(timeout=1) is None
    assert stt.last_status == "silence"


def test_listen_reports_speech_it_could_not_make_out(monkeypatch):
    def _unintelligible(audio):
        raise sr.UnknownValueError()

    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(answer_at=0.2))
    monkeypatch.setattr(stt._recognizer, "recognize_google", _unintelligible)
    assert stt.listen() is None
    assert stt.last_status == "unclear"


def test_listen_says_so_on_a_network_error(monkeypatch):
    def _offline(audio):
        raise sr.RequestError("no route")

    said = []
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(answer_at=0.2))
    monkeypatch.setattr(stt._recognizer, "recognize_google", _offline)
    monkeypatch.setattr(stt.tts, "say", said.append)
    assert stt.listen() is None
    assert stt.last_status == "network"
    assert said and "network" in said[0]


def test_no_microphone_is_reported_as_no_mic(monkeypatch):
    monkeypatch.setattr(sr, "Microphone", _broken_microphone_ctor)
    assert stt.listen() is None
    assert stt.last_status == "no_mic"


def test_the_speech_threshold_stays_within_sane_bounds():
    stt._recognizer.energy_threshold = 0.01  # e.g. dragged down by a noise-gated headset's silence
    assert stt._recognizer.energy_threshold == stt._MIN_ENERGY
    stt._recognizer.energy_threshold = 1e6  # e.g. pushed up by music during the last listen
    assert stt._recognizer.energy_threshold == stt._MAX_ENERGY


def test_a_near_silent_mic_still_ends_a_phrase_promptly(monkeypatch):
    # Noise-suppressing headsets send almost exact silence between words.
    # Without a threshold floor, the dynamic adjustment sank to ~0, any
    # flicker counted as speech, and every listen ran its full time limit.
    captured = []
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(answer_at=0.5, noise_rms=0.5))
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio: captured.append(audio) or "yes")
    assert stt.listen(phrase_time_limit=6, timeout=5) == "yes"
    assert len(captured[0].frame_data) / 2 / _RATE < 3.0


def test_calibrate_sets_the_threshold_from_the_room(monkeypatch, capsys):
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(noise_rms=100.0))
    monkeypatch.setattr(stt, "microphone_name", lambda: "Test Mic")
    ambient = stt.calibrate()
    assert ambient == pytest.approx(100.0, rel=0.1)
    assert stt._recognizer.energy_threshold == pytest.approx(ambient * stt._recognizer.dynamic_energy_ratio)
    assert "Test Mic" in capsys.readouterr().out


def test_calibrate_warns_when_the_mic_sends_silence(monkeypatch, capsys):
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(noise_rms=0.0))
    monkeypatch.setattr(stt, "microphone_name", lambda: "Muted Mic")
    stt.calibrate()
    assert "silence" in capsys.readouterr().out
    assert stt._recognizer.energy_threshold == stt._MIN_ENERGY


def test_calibrate_without_a_microphone_returns_none(monkeypatch):
    monkeypatch.setattr(sr, "Microphone", _broken_microphone_ctor)
    assert stt.calibrate() is None


# -- picking the microphone (NIKKI_MIC) --------------------------------------------


class _FakePyAudio:
    DEVICES = [
        {"name": "Microsoft Sound Mapper - Input", "maxInputChannels": 2},
        {"name": "Headset Microphone (Samsung USB", "maxInputChannels": 2},
        {"name": "Microphone Array (Realtek(R) Au", "maxInputChannels": 2},
        {"name": "Speakers (Realtek(R) Audio)", "maxInputChannels": 0},
    ]

    def get_device_count(self):
        return len(self.DEVICES)

    def get_device_info_by_index(self, i):
        return self.DEVICES[i]

    def terminate(self):
        pass


@pytest.mark.parametrize(
    "setting, expected",
    [("", None), ("realtek", 2), ("Headset", 1), ("2", 2), ("speakers", None), ("no such mic", None)],
)
def test_nikki_mic_picks_an_input_device_by_name_or_index(monkeypatch, setting, expected):
    import sys
    from types import SimpleNamespace

    monkeypatch.setitem(sys.modules, "pyaudio", SimpleNamespace(PyAudio=_FakePyAudio))
    monkeypatch.setattr(stt, "MIC_DEVICE", setting)
    assert stt._resolve_device() == expected


def test_a_configured_mic_is_the_one_opened(monkeypatch):
    opened = []
    monkeypatch.setattr(stt, "_resolve_device", lambda: 2)
    monkeypatch.setattr(sr, "Microphone", lambda **kwargs: opened.append(kwargs) or _NoDeviceOnEnter())
    stt.listen()
    assert opened == [{"device_index": 2}]


# -- local recognition (faster-whisper), with a fake model --------------------------

import sys  # noqa: E402
import threading  # noqa: E402
from types import SimpleNamespace  # noqa: E402


class _FakeWhisper:
    def __init__(self, segments):
        self.segments = segments
        self.calls = []

    def transcribe(self, samples, **kwargs):
        self.calls.append((samples, kwargs))
        return iter(self.segments), None


def _seg(text, no_speech_prob=0.05):
    return SimpleNamespace(text=text, no_speech_prob=no_speech_prob)


def _local(monkeypatch, segments):
    model = _FakeWhisper(segments)
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "_whisper_model", model)
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(answer_at=0.0))
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio: pytest.fail("went to Google"))
    return model


def test_the_local_model_hears_the_phrase_as_16k_float_audio(monkeypatch):
    model = _local(monkeypatch, [_seg(" open"), _seg(" chrome ")])
    assert stt.listen(phrase_time_limit=6, timeout=5) == "open chrome"
    assert stt.last_status == "heard"
    samples, kwargs = model.calls[0]
    assert samples.dtype == np.float32 and float(np.abs(samples).max()) <= 1.0
    assert 0.5 * _RATE < len(samples) < 4 * _RATE  # the captured phrase, not the whole 12 s
    assert kwargs["language"] == "en" and kwargs["vad_filter"] is True
    assert stt.last_transcribe_s is not None and stt.last_transcribe_s >= 0


def test_a_segment_the_model_doubts_was_speech_is_dropped(monkeypatch):
    _local(monkeypatch, [_seg(" Thank you.", no_speech_prob=0.9)])
    assert stt.listen() is None
    assert stt.last_status == "unclear"


def test_nothing_recognized_locally_is_unclear(monkeypatch):
    _local(monkeypatch, [])
    assert stt.listen() is None
    assert stt.last_status == "unclear"


def test_when_the_local_model_cannot_load_google_is_used(monkeypatch):
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "_whisper_failed", "RuntimeError: no model")
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(answer_at=0.0))
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio: "mars")
    assert stt.listen() == "mars"
    assert stt.ready() is True  # nothing left to wait for


def test_a_missing_package_is_reported_once_and_remembered(monkeypatch, capsys):
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # `from faster_whisper import` raises ImportError
    monkeypatch.setitem(sys.modules, "torch", None)
    assert stt._load_whisper() is None
    assert "isn't installed" in stt._whisper_failed
    assert stt._load_whisper() is None
    assert capsys.readouterr().out.count("Google Web Speech") == 1


def test_the_gpu_is_tried_first_and_the_cpu_is_the_fallback(monkeypatch, capsys):
    tried = []

    class Model:
        def __init__(self, name, device, compute_type):
            tried.append((name, device, compute_type))
            self.device = device

        def transcribe(self, samples, **kwargs):
            if self.device == "cuda":
                raise RuntimeError("cudnn_ops64_9.dll missing")  # the real failure comes at first use
            return iter(()), None

    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "STT_DEVICE", "cuda")  # the GPU is opt-in
    monkeypatch.setattr(stt, "STT_MODEL", "tiny.en")
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Model))
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setattr(stt, "_has_nvidia_gpu", lambda: True)
    model = stt._load_whisper()
    assert model.device == "cpu"
    assert tried == [("tiny.en", "cuda", "float16"), ("tiny.en", "cpu", "int8")]
    assert "tiny.en on cpu" in capsys.readouterr().out
    assert stt._whisper_model is model and stt.ready() is True


def test_by_default_the_cpu_is_used_even_with_an_nvidia_gpu_and_torch_is_never_imported(monkeypatch):
    """STT_DEVICE "cpu" (the default): importing torch only to lend its CUDA
    DLLs to CTranslate2 cost ~0.5 GB of RAM and ~4.5 GB of mapped libraries."""
    tried = []

    class Model:
        def __init__(self, name, device, compute_type):
            tried.append((name, device, compute_type))

        def transcribe(self, samples, **kwargs):
            return iter(()), None

    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "STT_DEVICE", "cpu")
    monkeypatch.setattr(stt, "STT_MODEL", "base.en")
    monkeypatch.setattr(stt, "_whisper_model", None)
    monkeypatch.setattr(stt, "_whisper_failed", None)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(stt, "_has_nvidia_gpu", lambda: True)
    imported = []
    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

    def spy(name, *args, **kwargs):
        if name == "torch":
            imported.append(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", spy)
    assert stt._load_whisper() is not None
    assert tried == [("base.en", "cpu", "int8")]
    assert imported == []


@pytest.mark.parametrize(
    ("device", "tiny", "profile", "expected"),
    [
        ("cpu", False, "balanced", "base.en"),
        ("cpu", False, "high", "base.en"),
        ("cpu", False, "low", "tiny.en"),
        ("cpu", True, "low", "tiny.en"),
        ("cuda", False, "balanced", "small.en"),
        ("cuda", False, "low", "base.en"),
    ],
)
def test_default_model_suits_where_it_runs(monkeypatch, device, tiny, profile, expected):
    from nikki.core import config, resources

    monkeypatch.setattr(resources, "tiny_machine", lambda: tiny)
    monkeypatch.setattr(resources, "profile", lambda: profile)
    assert config.default_stt_model(device) == expected


def test_ready_starts_the_load_once_and_reports_when_it_is_usable(monkeypatch):
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "_preload_started", False)
    loads = []
    done = threading.Event()
    monkeypatch.setattr(stt, "_load_whisper", lambda: (loads.append(1), done.set()))

    assert stt.ready() is False
    assert stt.ready() is False  # a second tap doesn't start a second load
    assert done.wait(2) and loads == [1]

    monkeypatch.setattr(stt, "_whisper_model", object())
    assert stt.ready() is True


def test_ready_is_immediate_on_the_google_backend():
    assert stt.ready() is True


def test_calibrate_kicks_off_the_model_load(monkeypatch):
    started = []
    monkeypatch.setattr(stt, "preload", lambda: started.append(1))
    monkeypatch.setattr(stt, "_microphone", lambda: _FakeMic(noise_rms=100.0))
    monkeypatch.setattr(stt, "microphone_name", lambda: "Test Mic")
    stt.calibrate()
    assert started == [1]


def test_without_an_nvidia_driver_neither_the_gpu_nor_torch_is_touched(monkeypatch):
    tried = []

    class Model:
        def __init__(self, name, device, compute_type):
            tried.append((name, device, compute_type))

        def transcribe(self, samples, **kwargs):
            return iter(()), None

    class _NoTorch(dict):
        """sys.modules stand-in check: importing torch here would be the bug."""

    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "STT_MODEL", "tiny.en")
    monkeypatch.setattr(stt, "_whisper_model", None)
    monkeypatch.setattr(stt, "_whisper_failed", None)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(stt, "_has_nvidia_gpu", lambda: False)
    imported = []
    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

    def spy(name, *args, **kwargs):
        if name == "torch":
            imported.append(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", spy)
    assert stt._load_whisper() is not None
    assert tried == [("tiny.en", "cpu", "int8")]
    assert imported == []
