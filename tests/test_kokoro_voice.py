"""Kokoro, the default voice: model-file handling, voices, text batching,
and how tts.py picks it, loads it and falls back from it -- all offline,
with a fake ONNX session and phonemizer (no model files, no network)."""
from __future__ import annotations

import hashlib
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from nikki.interaction import kokoro_voice as kv
from nikki.interaction import tts

VOCAB = {c: i for i, c in enumerate(" .,!?abcdefghijklmnopqrstuvwxyz", start=1)}


class FakeSession:
    """Returns 100 samples of 0.5 per token (silence-padded both ends),
    shortened by `speed` like the real model, and records each feed."""

    def __init__(self, token_input: str = "tokens") -> None:
        self.feeds: list[dict] = []
        self._inputs = [
            SimpleNamespace(name=token_input, type="tensor(int64)"),
            SimpleNamespace(name="style", type="tensor(float)"),
            SimpleNamespace(name="speed", type="tensor(float)"),
        ]

    def get_inputs(self):
        return self._inputs

    def run(self, _outputs, feed):
        self.feeds.append(feed)
        tokens = next(v for k, v in feed.items() if k in ("tokens", "input_ids"))
        n = int(round((tokens.shape[1] - 2) * 100 / float(feed["speed"][0])))
        pad = np.zeros(4096, dtype=np.float32)
        return [np.concatenate([pad, np.full(n, 0.5, dtype=np.float32), pad])[None, :]]


def _voices() -> dict[str, np.ndarray]:
    table = lambda v: np.full((kv.MAX_PHONEMES, 1, 4), v, dtype=np.float32)  # noqa: E731
    return {"af_heart": table(1.0), "af_sky": table(3.0), "bf_emma": table(5.0)}


def _voice(session=None, phonemize=None) -> kv.KokoroVoice:
    return kv.KokoroVoice(
        session=session or FakeSession(),
        voices=_voices(),
        phonemize=phonemize or (lambda text, lang: text.lower()),
        vocab=VOCAB,
    )


# -- wanted / installed -----------------------------------------------------

@pytest.mark.parametrize(
    ("backend", "installed", "tiny", "expected"),
    [
        ("", True, False, True),  # auto, installed: the default voice
        ("", True, True, False),  # auto on a tiny machine: the light voice
        ("", False, False, False),  # not installed
        ("kokoro", True, True, True),  # asked for outright
        ("kokoro", False, False, False),  # asked for but missing
        ("omnivoice", True, False, False),
        ("light", True, False, False),
    ],
)
def test_wanted_follows_backend_install_and_machine(monkeypatch, backend, installed, tiny, expected):
    monkeypatch.setenv("NIKKI_TTS_BACKEND", backend)
    monkeypatch.setattr(kv, "installed", lambda: installed)
    monkeypatch.setattr(kv.resources, "tiny_machine", lambda: tiny)
    assert kv.wanted() is expected


def test_variant_defaults_to_fp32_and_accepts_int8(monkeypatch):
    monkeypatch.delenv("NIKKI_KOKORO_MODEL", raising=False)
    assert kv.variant() == "fp32"
    monkeypatch.setenv("NIKKI_KOKORO_MODEL", "INT8")
    assert kv.variant() == "int8"
    monkeypatch.setenv("NIKKI_KOKORO_MODEL", "bogus")
    assert kv.variant() == "fp32"


# -- download -----------------------------------------------------------------

def _pin(monkeypatch, payloads: dict[str, bytes]) -> None:
    """Point the model specs at small fake payloads with matching hashes."""
    files = {
        "fp32": kv.ModelFile("model.onnx", hashlib.sha256(payloads["model.onnx"]).hexdigest(), 1),
        "int8": kv.ModelFile("model.int8.onnx", "0" * 64, 1),
    }
    monkeypatch.setattr(kv, "MODEL_FILES", files)
    monkeypatch.setattr(kv, "VOICES_FILE", kv.ModelFile("voices.bin", hashlib.sha256(payloads["voices.bin"]).hexdigest(), 1))


def test_download_fetches_missing_files_and_verifies_them(monkeypatch, tmp_path):
    payloads = {"model.onnx": b"m" * 3000, "voices.bin": b"v" * 1000}
    _pin(monkeypatch, payloads)
    fetched: list[str] = []

    def fetch(url):
        name = url.rsplit("/", 1)[-1]
        fetched.append(name)
        data = payloads[name]
        yield data[:500]
        yield data[500:]

    progress: list[int] = []
    kv.download(lambda pct, _msg: progress.append(pct), which="fp32", model_dir=tmp_path, fetch=fetch)
    assert sorted(fetched) == ["model.onnx", "voices.bin"]
    assert kv.files_present("fp32", tmp_path)
    assert progress[-1] == 100 and progress == sorted(progress)
    assert not list(tmp_path.glob("*.part"))

    fetched.clear()
    kv.download(which="fp32", model_dir=tmp_path, fetch=fetch)  # nothing missing: no network at all
    assert fetched == []


def test_download_rejects_a_bad_checksum_and_keeps_nothing(monkeypatch, tmp_path):
    payloads = {"model.onnx": b"m" * 100, "voices.bin": b"v" * 100}
    _pin(monkeypatch, payloads)
    with pytest.raises(kv.KokoroUnavailable, match="checksum"):
        kv.download(which="fp32", model_dir=tmp_path, fetch=lambda url: iter([b"tampered"]))
    assert list(tmp_path.iterdir()) == []


def test_download_failure_mid_stream_leaves_no_partial_file(monkeypatch, tmp_path):
    payloads = {"model.onnx": b"m" * 100, "voices.bin": b"v" * 100}
    _pin(monkeypatch, payloads)

    def broken(url):
        yield b"half"
        raise ConnectionError("network went away")

    with pytest.raises(kv.KokoroUnavailable, match="network went away"):
        kv.download(which="fp32", model_dir=tmp_path, fetch=broken)
    assert list(tmp_path.iterdir()) == []


def test_load_without_files_or_packages_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(kv, "installed", lambda: False)
    with pytest.raises(kv.KokoroUnavailable, match="isn't installed"):
        kv.load()
    with pytest.raises(kv.KokoroUnavailable, match="aren't downloaded"):
        kv.KokoroVoice(model_dir=tmp_path)


# -- voices -------------------------------------------------------------------

def test_parse_voice_single_and_blend():
    assert kv.parse_voice("af_heart") == [("af_heart", 1.0)]
    assert kv.parse_voice("af_heart:70, af_sky:30") == [("af_heart", 0.7), ("af_sky", 0.3)]
    for bad in ("", "af_heart:0", "af_heart:-1", " , "):
        with pytest.raises(ValueError):
            kv.parse_voice(bad)


def test_style_blends_presets_by_weight_and_picks_language():
    voice = _voice()
    blend = voice.style("af_heart:75,af_sky:25")
    assert np.allclose(blend.table, 0.75 * 1.0 + 0.25 * 3.0)
    assert blend.lang == "en-us"
    assert voice.style("bf_emma").lang == "en-gb"
    assert voice.style("af_heart") is voice.style("af_heart")  # cached


def test_unknown_voice_falls_back_to_the_default():
    voice = _voice()
    assert np.allclose(voice.style("zz_nobody").table, 1.0)
    assert np.allclose(voice.style("not a : valid spec:x").table, 1.0)


# -- text batching and audio helpers ------------------------------------------

def test_short_text_is_one_batch():
    assert kv.split_phonemes("  hello   there. ") == ["hello there."]
    assert kv.split_phonemes("   ") == []


def test_long_text_splits_at_sentences_within_the_limit_and_keeps_everything():
    text = " ".join(f"sentence number {i} goes here." for i in range(40))
    batches = kv.split_phonemes(text, limit=100)
    assert all(0 < len(b) <= 100 for b in batches)
    assert " ".join(batches) == " ".join(text.split())
    assert all(b.endswith(".") for b in batches)  # cut at sentence ends, not mid-sentence


def test_an_unbroken_run_is_sliced_rather_than_dropped():
    batches = kv.split_phonemes("x" * 250, limit=100)
    assert [len(b) for b in batches] == [100, 100, 50]


def test_trim_silence_drops_quiet_edges_only():
    audio = np.concatenate([np.zeros(8000), np.full(4800, 0.5), np.zeros(8000)]).astype(np.float32)
    trimmed = kv.trim_silence(audio)
    assert 4800 <= len(trimmed) < len(audio)
    assert np.all(trimmed[2048:-2048] == 0.5)
    assert len(kv.trim_silence(np.zeros(10000, dtype=np.float32))) == 0


def test_shift_pitch_resamples_by_the_factor():
    audio = np.linspace(-1, 1, 10600).astype(np.float32)
    assert len(kv.shift_pitch(audio, 1.06)) == 10000
    assert kv.shift_pitch(audio, 1.0) is audio


# -- generate -----------------------------------------------------------------

def test_generate_returns_float32_audio_with_padded_tokens_and_style_row():
    session = FakeSession()
    voice = _voice(session)
    style = voice.style("af_sky")
    audio = voice.generate("hello there.", speed=1.0, voice_clone_prompt=style, num_step=16)
    assert isinstance(audio, list) and len(audio) == 1
    assert audio[0].dtype == np.float32 and len(audio[0]) > 0
    feed = session.feeds[0]
    tokens = feed["tokens"][0].tolist()
    assert tokens[0] == 0 and tokens[-1] == 0 and len(tokens) == len("hello there.") + 2
    assert np.allclose(feed["style"], 3.0)  # af_sky's row
    assert float(feed["speed"][0]) == 1.0


def test_generate_uses_the_newer_input_ids_name_when_the_model_has_it():
    session = FakeSession(token_input="input_ids")
    _voice(session).generate("hi.")
    assert "input_ids" in session.feeds[0]


def test_mood_pitch_instruct_keeps_the_length_and_slows_the_model():
    session = FakeSession()
    voice = _voice(session)
    plain = voice.generate("good morning.", speed=1.0)[0]
    higher = voice.generate("good morning.", speed=1.0, instruct="high pitch")[0]
    assert float(session.feeds[1]["speed"][0]) == pytest.approx(1.0 / 1.06)
    # The speech itself (not the trimmed silence around it) lasts as long.
    spoken = lambda audio: int(np.count_nonzero(np.abs(audio) > 0.25))  # noqa: E731
    assert abs(spoken(higher) - spoken(plain)) <= 0.02 * spoken(plain)


def test_speed_is_clamped_to_what_the_model_accepts():
    session = FakeSession()
    _voice(session).generate("fast.", speed=5.0)
    assert float(session.feeds[0]["speed"][0]) == 2.0


def test_text_with_nothing_speakable_gives_empty_audio():
    audio = _voice(phonemize=lambda text, lang: "###").generate("###")
    assert audio[0].dtype == np.float32 and len(audio[0]) == 0


def test_long_text_is_synthesized_in_batches_with_pauses():
    session = FakeSession()
    voice = _voice(session)
    text = " ".join(["this sentence is long enough to need a few batches."] * 20)
    audio = voice.generate(text)[0]
    assert len(session.feeds) > 1
    assert all(f["tokens"].shape[1] - 2 <= kv.MAX_PHONEMES for f in session.feeds)
    assert len(audio) > 0


def test_generate_is_serialized_across_threads():
    inside = []
    overlap = []

    class SlowSession(FakeSession):
        def run(self, outputs, feed):
            inside.append(1)
            if len(inside) > 1:
                overlap.append(True)
            threading.Event().wait(0.02)
            inside.pop()
            return super().run(outputs, feed)

    voice = _voice(SlowSession())
    threads = [threading.Thread(target=voice.generate, args=("hello there.",)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert overlap == []


def test_importing_tts_loads_none_of_kokoros_packages():
    """kokoro_voice is imported by tts (and so at startup); onnxruntime and
    the espeak front end must wait until her first line."""
    import subprocess
    import sys

    code = (
        "import sys; import nikki.interaction.tts;"
        "print('HEAVY=' + ','.join(m for m in ('onnxruntime', 'phonemizer', 'espeakng_loader', 'torch') if m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    assert [line for line in out.stdout.splitlines() if line.startswith("HEAVY=")] == ["HEAVY="]


# -- tts.py: picking, loading, falling back -------------------------------------

def test_every_avatar_voice_has_a_valid_kokoro_spec():
    for name, voice in tts.VOICES.items():
        assert kv.parse_voice(voice.kokoro), name
        assert 0.8 <= voice.kokoro_pitch <= 1.2, name


def test_voice_backend_precedence(monkeypatch):
    monkeypatch.setattr(tts, "_KOKORO_VOICE", True)
    monkeypatch.setattr(tts, "_LIGHT_VOICE", True)
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    assert tts.voice_backend() == "kokoro" and tts.voice_available()
    monkeypatch.setattr(tts, "_KOKORO_VOICE", False)
    assert tts.voice_backend() == "light"
    monkeypatch.setattr(tts, "_LIGHT_VOICE", False)
    assert tts.voice_backend() == "omnivoice"
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    assert tts.voice_backend() == "none" and not tts.voice_available()


def test_kokoro_voice_counts_as_available(monkeypatch):
    monkeypatch.setattr(tts, "_KOKORO_VOICE", True)
    assert tts.voice_available() is True


def test_load_model_prefers_kokoro_and_warms_it_up(monkeypatch):
    voice = _voice()
    calls = []
    monkeypatch.setattr(tts, "_KOKORO_VOICE", True)
    monkeypatch.setattr(tts, "_LIGHT_VOICE", True)
    monkeypatch.setattr(kv, "files_present", lambda which=None, model_dir=None: True)
    monkeypatch.setattr(kv, "load", lambda progress_cb=None, which=None: calls.append("load") or voice)
    assert tts._load_model() is voice
    assert calls == ["load"]
    assert voice._session.feeds  # the warm-up line ran


def test_load_model_turns_kokoro_failure_into_voice_stack_unavailable(monkeypatch):
    monkeypatch.setattr(tts, "_KOKORO_VOICE", True)
    monkeypatch.setattr(kv, "files_present", lambda which=None, model_dir=None: False)

    def no_network(progress_cb=None, which=None):
        raise kv.KokoroUnavailable("couldn't download kokoro-v1.0.onnx: offline")

    monkeypatch.setattr(kv, "load", no_network)
    with pytest.raises(tts.VoiceStackUnavailable, match="offline"):
        tts._load_model()


def test_each_avatar_gets_its_own_kokoro_style():
    voice = _voice()
    michelle = tts._load_or_bootstrap_voice(voice, tts.VOICES["michelle"])
    robot = tts._load_or_bootstrap_voice(voice, tts.VOICES["robot"])
    assert isinstance(michelle, kv.KokoroStyle) and isinstance(robot, kv.KokoroStyle)
    assert robot.pitch == tts.VOICES["robot"].kokoro_pitch
    nikki = tts._load_or_bootstrap_voice(voice)  # the default voice
    assert nikki.pitch == tts.VOICES[tts.DEFAULT_VOICE].kokoro_pitch


def test_worker_falls_back_to_the_light_voice_when_kokoro_cannot_load(monkeypatch):
    """No network on the first run: she speaks with Windows' voice instead
    of not at all, and Kokoro is switched off so it isn't retried per line."""
    monkeypatch.setattr(tts, "_KOKORO_VOICE", True)
    monkeypatch.setattr(tts, "_LIGHT_VOICE", False)
    monkeypatch.setattr(tts.light_voice, "installed", lambda: True)
    loaded = []

    class FakeLight:
        def __init__(self, rate):
            loaded.append(rate)

    monkeypatch.setattr(tts.light_voice, "LightVoice", FakeLight)
    monkeypatch.setattr(tts, "_load_kokoro", lambda progress_cb=None: (_ for _ in ()).throw(tts.VoiceStackUnavailable("offline")))
    monkeypatch.setattr(tts.voice_interrupt, "enabled", lambda: False)
    monkeypatch.setattr(tts, "_queue", __import__("queue").Queue())
    tts._queue.put(None)  # stop as soon as it's ready
    tts._worker()
    assert loaded == [tts._SAMPLE_RATE]
    assert tts._KOKORO_VOICE is False and tts._LIGHT_VOICE is True
