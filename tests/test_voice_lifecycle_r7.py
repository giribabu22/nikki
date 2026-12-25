"""P5-R7 tests: Kokoro and Whisper CPU thread bounds, safe idle unload,
low-profile prewarm gating, and missing-backend resilience."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import speech_recognition as sr

from nikki.core import resources
from nikki.interaction import kokoro_voice as kv
from nikki.interaction import stt, tts


def _profile(name: str):
    return resources.execution_profile_for(ram_gb=16.0, forced_profile=name)


@pytest.fixture(autouse=True)
def _reset_lifecycle_state(monkeypatch):
    monkeypatch.setattr(tts, "_kokoro_model", None)
    monkeypatch.setattr(tts, "_kokoro_active", 0)
    monkeypatch.setattr(tts, "_last_kokoro_use", 0.0)
    monkeypatch.setattr(tts, "_kokoro_unload_requested", False)
    monkeypatch.setattr(stt, "_whisper_model", None)
    monkeypatch.setattr(stt, "_whisper_failed", None)
    monkeypatch.setattr(stt, "_whisper_active", 0)
    monkeypatch.setattr(stt, "_last_whisper_use", 0.0)
    monkeypatch.setattr(stt, "_preload_started", True)
    monkeypatch.delenv("NIKKI_TTS_CPU_THREADS", raising=False)
    monkeypatch.delenv("NIKKI_TTS_IDLE_UNLOAD_S", raising=False)
    monkeypatch.delenv("NIKKI_VOICE_UNLOAD_MINUTES", raising=False)
    monkeypatch.delenv("NIKKI_STT_CPU_THREADS", raising=False)
    monkeypatch.delenv("NIKKI_STT_IDLE_UNLOAD_S", raising=False)
    monkeypatch.delenv("NIKKI_TTS_BACKEND", raising=False)
    yield


def _fake_kokoro(calls: list[str] | None = None):
    seen = calls if calls is not None else []

    class FakeKokoro:
        def generate(self, text, **_kwargs):
            seen.append(text)
            return [np.zeros(240, dtype=np.float32)]

    return FakeKokoro(), seen


@pytest.mark.parametrize(
    ("profile_name", "cpus", "expected"),
    [
        ("low", 1, 1),
        ("low", 4, 2),
        ("low", 16, 2),
        ("balanced", 4, 2),
        ("balanced", 12, 4),
        ("high", 16, 4),
    ],
)
def test_bounded_cpu_threads_follow_profile(monkeypatch, profile_name, cpus, expected):
    monkeypatch.setattr(resources, "execution_profile", lambda: _profile(profile_name))
    monkeypatch.setattr("os.cpu_count", lambda: cpus)
    assert tts.kokoro_cpu_threads() == expected
    assert stt.whisper_cpu_threads() == expected


def test_cpu_thread_env_overrides_and_caps(monkeypatch):
    monkeypatch.setenv("NIKKI_TTS_CPU_THREADS", "3")
    monkeypatch.setenv("NIKKI_STT_CPU_THREADS", "99")
    assert tts.kokoro_cpu_threads() == 3
    assert stt.whisper_cpu_threads() == 16

    monkeypatch.setenv("NIKKI_TTS_CPU_THREADS", "0")
    monkeypatch.setenv("NIKKI_STT_CPU_THREADS", "bad")
    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("balanced"))
    monkeypatch.setattr("os.cpu_count", lambda: 8)
    assert tts.kokoro_cpu_threads() == 4
    assert stt.whisper_cpu_threads() == 4


def test_build_kokoro_session_sets_bounded_onnx_options(monkeypatch):
    captured = {}

    class FakeOpts:
        def __init__(self):
            self.entries = {}
            self.inter_op_num_threads = None
            self.intra_op_num_threads = None

        def add_session_config_entry(self, key, value):
            self.entries[key] = value

    class FakeOrt:
        SessionOptions = FakeOpts

        @staticmethod
        def InferenceSession(path, sess_options=None, providers=None):
            captured["path"] = path
            captured["opts"] = sess_options
            captured["providers"] = providers
            return "SESSION"

    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("low"))
    monkeypatch.setattr("os.cpu_count", lambda: 16)
    monkeypatch.setitem(sys.modules, "onnxruntime", FakeOrt)
    assert tts._build_kokoro_session(Path("kokoro.onnx")) == "SESSION"
    assert captured["providers"] == ["CPUExecutionProvider"]
    assert captured["opts"].entries["session.intra_op.allow_spinning"] == "0"
    assert captured["opts"].inter_op_num_threads == 1
    assert captured["opts"].intra_op_num_threads == 2


def test_whisper_load_passes_bounded_cpu_threads_on_cpu_only(monkeypatch):
    calls = []

    class CpuAwareWhisper:
        def __init__(self, model_name, device, compute_type, cpu_threads=0):
            calls.append((model_name, device, compute_type, cpu_threads))
            self.device = device

        def transcribe(self, _samples, **_kwargs):
            if self.device == "cuda":
                raise RuntimeError("no cuda runtime")
            return iter(()), None

    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("low"))
    monkeypatch.setattr("os.cpu_count", lambda: 12)
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "STT_MODEL", "tiny")
    monkeypatch.setattr(stt, "STT_DEVICE", "cuda")
    monkeypatch.setattr(stt, "_has_nvidia_gpu", lambda: True)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=CpuAwareWhisper))
    monkeypatch.setitem(sys.modules, "torch", None)

    model = stt._load_whisper()
    assert model is not None and model.device == "cpu"
    assert calls == [
        ("tiny", "cuda", "float16", 0),
        ("tiny", "cpu", "int8", 2),
    ]
    assert stt._last_whisper_use > 0


def test_idle_unload_s_resolution_for_tts_and_stt(monkeypatch):
    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("low"))
    assert tts.idle_unload_s() == 300.0
    assert stt.idle_unload_s() == 300.0

    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("balanced"))
    assert tts.idle_unload_s() == 1200.0
    assert stt.idle_unload_s() == 900.0

    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("high"))
    assert tts.idle_unload_s() == 0.0
    assert stt.idle_unload_s() == 0.0

    monkeypatch.setenv("NIKKI_VOICE_UNLOAD_MINUTES", "2")
    assert tts.idle_unload_s() == 120.0
    monkeypatch.setenv("NIKKI_TTS_IDLE_UNLOAD_S", "45")
    assert tts.idle_unload_s() == 45.0
    monkeypatch.setenv("NIKKI_TTS_IDLE_UNLOAD_S", "nope")
    assert tts.idle_unload_s() == 0.0

    monkeypatch.setenv("NIKKI_STT_IDLE_UNLOAD_S", "75")
    assert stt.idle_unload_s() == 75.0
    monkeypatch.setenv("NIKKI_STT_IDLE_UNLOAD_S", "invalid")
    assert stt.idle_unload_s() == 0.0


def test_unload_kokoro_respects_idle_and_never_unloads_mid_synthesis(monkeypatch):
    freed = []
    monkeypatch.setattr(tts, "_free_voice_memory", lambda: freed.append(1))
    assert tts.unload_kokoro(force=True) is False

    fake, _ = _fake_kokoro()
    monkeypatch.setattr(tts, "_kokoro_model", fake)
    monkeypatch.setattr(tts, "_last_kokoro_use", time.monotonic())

    # Not idle long enough
    assert tts.unload_kokoro(idle_s=60.0) is False
    assert tts._kokoro_model is fake

    # Disabled by default on high profile
    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("high"))
    monkeypatch.setattr(tts, "_last_kokoro_use", time.monotonic() - 9999.0)
    assert tts.unload_kokoro() is False
    assert tts._kokoro_model is fake

    # Never unloads mid-synthesis, even when forced
    monkeypatch.setattr(tts, "_kokoro_active", 1)
    assert tts.unload_kokoro(idle_s=0.0) is False
    assert tts.unload_kokoro(force=True) is False
    assert tts._kokoro_model is fake
    assert freed == []

    # Unloads once idle and inactive
    monkeypatch.setattr(tts, "_kokoro_active", 0)
    assert tts.unload_kokoro(idle_s=30.0) is True
    assert tts._kokoro_model is None
    assert tts._kokoro_unload_requested is True
    assert freed == [1]


def test_unload_whisper_respects_idle_and_never_unloads_mid_transcription(monkeypatch):
    assert stt.unload_whisper(force=True) is False

    started = threading.Event()
    release = threading.Event()

    class BlockingWhisper:
        def transcribe(self, _samples, **_kwargs):
            started.set()
            release.wait(2.0)
            seg = SimpleNamespace(text="namaste", no_speech_prob=0.05, avg_logprob=-0.2, compression_ratio=1.1)
            return [seg], None

    model = BlockingWhisper()
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "_whisper_model", model)
    monkeypatch.setattr(stt, "_last_whisper_use", time.monotonic() - 9999.0)
    monkeypatch.setattr(stt, "_preload_started", True)

    result: list[str | None] = []
    audio = sr.AudioData(b"\x01\x00" * 1600, 16_000, 2)
    worker = threading.Thread(target=lambda: result.append(stt._transcribe(audio)), daemon=True)
    worker.start()
    assert started.wait(2.0)

    assert stt.unload_whisper(idle_s=0.0) is False
    assert stt.unload_whisper(force=True) is False
    assert stt._whisper_model is model

    release.set()
    worker.join(timeout=2.0)
    assert result == ["namaste"]

    # Too soon right after transcription
    assert stt.unload_whisper(idle_s=60.0) is False
    assert stt._whisper_model is model

    # Disabled on high profile
    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("high"))
    monkeypatch.setattr(stt, "_last_whisper_use", time.monotonic() - 9999.0)
    assert stt.unload_whisper() is False
    assert stt._whisper_model is model

    # Unloads cleanly once idle
    assert stt.unload_whisper(idle_s=30.0) is True
    assert stt._whisper_model is None
    assert stt._preload_started is False


def test_low_profile_skips_eager_kokoro_prewarm_unless_explicit(monkeypatch):
    orig_session = kv._onnx_session
    monkeypatch.setattr(kv, "files_present", lambda which=None, model_dir=None: True)

    # Low profile without explicit backend skips warm-up synthesis
    fake, calls = _fake_kokoro()
    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("low"))
    monkeypatch.setattr(kv, "load", lambda progress_cb=None, which=None: fake)
    assert tts._load_kokoro() is fake
    assert calls == []
    assert tts._kokoro_model is fake
    assert kv._onnx_session is orig_session

    # Low profile with NIKKI_TTS_BACKEND=kokoro performs warm-up synthesis
    fake2, calls2 = _fake_kokoro()
    monkeypatch.setenv("NIKKI_TTS_BACKEND", "kokoro")
    monkeypatch.setattr(kv, "load", lambda progress_cb=None, which=None: fake2)
    assert tts._load_kokoro() is fake2
    assert calls2 == ["Hi."]
    assert kv._onnx_session is orig_session

    # Balanced profile performs warm-up synthesis by default
    fake3, calls3 = _fake_kokoro()
    monkeypatch.delenv("NIKKI_TTS_BACKEND", raising=False)
    monkeypatch.setattr(resources, "execution_profile", lambda: _profile("balanced"))
    monkeypatch.setattr(kv, "load", lambda progress_cb=None, which=None: fake3)
    assert tts._load_kokoro() is fake3
    assert calls3 == ["Hi."]
    assert kv._onnx_session is orig_session


def test_missing_backend_resilience_and_session_restore(monkeypatch):
    orig_session = kv._onnx_session
    monkeypatch.setattr(kv, "files_present", lambda which=None, model_dir=None: False)

    def _boom_load(progress_cb=None, which=None):
        raise kv.KokoroUnavailable("onnxruntime missing")

    monkeypatch.setattr(kv, "load", _boom_load)
    with pytest.raises(tts.VoiceStackUnavailable, match="onnxruntime missing"):
        tts._load_kokoro()
    assert kv._onnx_session is orig_session
    assert tts._kokoro_model is None

    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    assert stt._load_whisper() is None
    assert stt._whisper_failed is not None
    assert stt.unload_whisper(force=True) is False


@pytest.mark.parametrize("lang", ["en", "hi", "te"])
def test_whisper_pass_preserves_multilingual_decode_options(monkeypatch, lang):
    seen = {}

    class SpyWhisper:
        def transcribe(self, _samples, **kwargs):
            seen.update(kwargs)
            seg = SimpleNamespace(text="hello", no_speech_prob=0.05, avg_logprob=-0.2, compression_ratio=1.1)
            return [seg], SimpleNamespace(language=lang)

    samples = np.zeros(1600, dtype=np.float32)
    cleaned, _lp = stt._whisper_pass(SpyWhisper(), samples, lang)
    assert cleaned == "hello"
    assert seen["language"] == lang
    assert seen["vad_filter"] is True
    assert seen["condition_on_previous_text"] is False
    assert "beam_size" not in seen
