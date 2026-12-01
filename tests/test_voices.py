"""Tests for tts.py's per-avatar voices: choosing one, designing (and
re-drawing a bad design), and the robot's effect. No real model is loaded."""
import numpy as np
import pytest

from nikki.interaction import tts
from nikki.ui import ui_avatar_3d

SR = tts._SAMPLE_RATE


def _speech_like(seconds=1.0, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(SR * seconds)) / SR
    return (0.3 * np.sin(2 * np.pi * 300 * t) + 0.05 * rng.standard_normal(len(t))).astype(np.float32)


def _drone(seconds=1.0):
    t = np.arange(int(SR * seconds)) / SR
    return (0.3 * np.sin(2 * np.pi * 20 * t)).astype(np.float32)


@pytest.fixture(autouse=True)
def _restore_voice():
    yield
    tts.set_voice(tts.DEFAULT_VOICE)


def test_set_voice_and_unknown_names():
    assert tts.set_voice("robot") == "robot" and tts.current_voice() == "robot"
    assert tts.set_voice("dragon") == tts.DEFAULT_VOICE
    assert tts.set_voice(None) == tts.DEFAULT_VOICE


def test_every_3d_model_has_a_voice_and_the_anime_nikki_keeps_hers():
    from nikki.avatar.avatar_3d import MODELS
    for model, _label in MODELS:
        assert ui_avatar_3d._MODEL_VOICES[model] in tts.VOICES
    assert ui_avatar_3d._MODEL_VOICES["girl"] == tts.DEFAULT_VOICE
    assert tts.VOICES[tts.DEFAULT_VOICE].prompt_file == tts._VOICE_PROMPT_FILE  # her saved voice, untouched


def test_each_voice_saves_to_its_own_file():
    files = [v.prompt_file for v in tts.VOICES.values()]
    assert len(set(files)) == len(files)


def test_robotize_keeps_length_and_level_but_changes_the_sound():
    x = _speech_like()
    y = tts._robotize(x)
    assert len(y) == len(x) and y.dtype == x.dtype
    assert np.isclose(np.abs(y).max(), np.abs(x).max(), rtol=1e-4)
    assert not np.allclose(x, y)
    assert len(tts._robotize(x[:0])) == 0


def test_speech_check_tells_speech_from_a_drone():
    assert tts._sounds_like_speech(_speech_like())
    assert not tts._sounds_like_speech(_drone())
    assert not tts._sounds_like_speech(_speech_like(0.1))  # too short to judge


class _FakeModel:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        return [self.outputs.pop(0)]

    def create_voice_clone_prompt(self, ref_audio, ref_text):
        return _FakePrompt(ref_audio)


class _FakePrompt:
    def __init__(self, ref_audio):
        self.ref_audio = ref_audio

    def save(self, path):
        open(path, "wb").write(b"prompt")


def test_a_bad_design_is_redrawn_before_it_is_saved(monkeypatch, tmp_path):
    monkeypatch.setattr(tts, "torch", type("T", (), {"from_numpy": staticmethod(lambda a: a)}))
    monkeypatch.setattr(tts, "OmniVoice", _FakeModel)
    monkeypatch.setattr(tts, "VoiceClonePrompt", _FakePrompt)
    voice = tts.Voice("female, young adult, moderate pitch", tmp_path / "v.pt")
    good = _speech_like()
    model = _FakeModel([_drone(), _drone(), good])
    prompt = tts._load_or_bootstrap_voice(model, voice)
    assert len(model.calls) == 3 and model.calls[0]["instruct"] == voice.instruct
    assert prompt.ref_audio[0] is good
    assert voice.prompt_file.exists()


def test_prompts_load_once_per_voice_and_the_default_keeps_its_old_call(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda model, *voice: calls.append(voice) or object())
    cache = {}
    first = tts._prompt_for(None, tts.DEFAULT_VOICE, cache)
    assert tts._prompt_for(None, tts.DEFAULT_VOICE, cache) is first
    tts._prompt_for(None, "robot", cache)
    assert calls == [(), (tts.VOICES["robot"],)]
