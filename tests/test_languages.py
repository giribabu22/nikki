"""Telugu and Hindi: what she listens for, how a heard line is kept and
written, which brain answers it and how her voice reads the reply."""
from __future__ import annotations

import os
from types import SimpleNamespace

import numpy as np
import pytest
import speech_recognition as sr

from nikki.ai import llm
from nikki.core import config, language
from nikki.interaction import kokoro_voice as kv
from nikki.interaction import stt, stt_filter

TELUGU = "నమస్కారం నిక్కీ, ఈరోజు నువ్వు ఎలా ఉన్నావు?"
HINDI = "मुझे आज बहुत थकान लग रही है, थोड़ा गाना चला दो।"


@pytest.fixture
def stt_state(monkeypatch):
    for name in ("STT_BACKEND", "STT_MODEL", "STT_DEVICE", "STT_LANGUAGE", "STT_PROMPT",
                 "_whisper_model", "_whisper_failed", "_preload_started"):
        monkeypatch.setattr(stt, name, getattr(stt, name))
    monkeypatch.setattr(config, "STT_MODEL", config.STT_MODEL)
    for key in ("NIKKI_STT_LANGUAGE", "NIKKI_STT_MODEL", "NIKKI_STT_DEVICE", "NIKKI_STT_BACKEND"):
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


@pytest.mark.parametrize(("value", "expected"), [
    ("", ["en"]), ("en", ["en"]), ("te", ["te"]), ("en,te,hi", ["en", "te", "hi"]),
    (" TE, en ,te", ["te", "en"]), ("auto", None), ("any", None), ("12,!!", ["en"]),
])
def test_the_language_setting_lists_codes_first_one_first(value, expected):
    assert language.listen_languages(value) == expected


def test_whisper_picks_the_likeliest_listed_language_or_the_first_when_unsure():
    sure = [("hi", 0.90), ("ur", 0.07), ("en", 0.01), ("te", 0.0)]
    assert language.choose(sure, ["en", "te", "hi"]) == "hi"
    unsure = [("gu", 0.50), ("hi", 0.022), ("te", 0.009), ("en", 0.007)]
    assert language.choose(unsure, ["te", "en", "hi"]) == "te"
    assert language.choose(unsure, ["en", "te", "hi"]) == "en"
    assert language.choose([("fr", 1.0)], ["te", "hi"]) == "te"


def test_a_line_is_told_by_its_script():
    assert language.script_language(TELUGU) == "te"
    assert language.script_language(HINDI) == "hi"
    assert language.script_language("Open యూట్యూబ్ now") == "te"
    assert language.script_language("Hey Nikki, how are you?") is None
    assert language.script_language("a long english line with one stray letter క") is None
    assert language.script_language("") is None


def test_telugu_written_in_devanagari_is_moved_into_telugu_script():
    assert language.from_devanagari("नामास्कार निक्की इरोजु नूवू येला उन्नावू।", "te") == "నామాస్కార నిక్కీ ఇరోజు నూవూ యేలా ఉన్నావూ."
    assert language.from_devanagari("ऑफ़िस", "te") == "ఒఫిస"
    assert language.from_devanagari(HINDI, "hi") == HINDI
    assert language.from_devanagari("खाना", "ta") == "खाना"
    assert language.from_devanagari("hello", "te") == "hello"
    assert language.from_devanagari(HINDI, "") == HINDI


def test_the_brain_is_told_to_answer_in_the_users_language():
    assert "Telugu" in language.reply_note(TELUGU)
    assert "Hindi" in language.reply_note(HINDI)
    assert language.reply_note("how are you?") == ""
    system = llm.conversation_messages(TELUGU, {}, [])[0]["content"]
    assert "reply in the same language and script" in system
    assert "reply in the same language and script" not in llm.conversation_messages("hi there", {}, [])[0]["content"]


def test_telugu_and_hindi_transcripts_are_kept_not_dropped_as_noise():
    assert stt_filter.clean_transcript(TELUGU) == TELUGU
    assert stt_filter.clean_transcript(HINDI) == HINDI
    looped = "धन्यवाद। धन्यवाद। धन्यवाद।"
    assert stt_filter.clean_transcript(looped) == ""
    assert stt_filter.clean_transcript("Thank you for watching.") == ""


@pytest.mark.parametrize(("device", "langs", "expected"), [
    ("cpu", "en,te,hi", "small"), ("cuda", "te", "small"), ("cpu", "auto", "small"),
])
def test_other_languages_get_a_multilingual_model_that_can_follow_them(device, langs, expected):
    assert config.default_stt_model(device, langs) == expected
    assert config.default_stt_model(device, "en").endswith(".en")


@pytest.mark.parametrize(("model", "langs", "expected"), [
    ("base.en", "en", "base.en"), ("base.en", "en,te", "small"), ("tiny", "hi", "small"),
    ("small.en", "te", "small"), ("medium.en", "hi", "medium"), ("large-v3-turbo", "te", "large-v3-turbo"),
    ("distil-large-v3", "hi", "large-v3"), ("distil-small.en", "auto", "small"),
])
def test_an_english_only_model_is_swapped_for_its_multilingual_sibling(model, langs, expected):
    assert config.stt_model_for(model, langs) == expected


class _Detecting:
    def __init__(self, probabilities, multilingual=True, text="", info_language=None):
        self.model = SimpleNamespace(is_multilingual=multilingual)
        self.probabilities = probabilities
        self.text = text
        self.info_language = info_language
        self.kwargs = {}

    def detect_language(self, samples, **_kwargs):
        return self.probabilities[0][0], self.probabilities[0][1], self.probabilities

    def transcribe(self, samples, **kwargs):
        self.kwargs = kwargs
        seg = SimpleNamespace(text=self.text, no_speech_prob=0.02, avg_logprob=-0.4, compression_ratio=1.2)
        return [seg], SimpleNamespace(language=self.info_language)


def _audio():
    return sr.AudioData(b"\x10\x00" * 16_000, 16_000, 2)


def test_whisper_transcribes_in_the_detected_listed_language_without_the_english_prompt(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "en,te,hi")
    model = _Detecting([("te", 0.7), ("kn", 0.2), ("hi", 0.05), ("en", 0.01)], text="नामास्कार निक्की इरोजु")
    assert stt._transcribe_whisper(_audio(), model) == "నామాస్కార నిక్కీ ఇరోజు"
    assert model.kwargs["language"] == "te"
    assert "initial_prompt" not in model.kwargs


def test_english_only_listening_never_detects_and_keeps_the_prompt(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "en")
    model = _Detecting([("te", 1.0)], text="open youtube")
    assert stt._transcribe_whisper(_audio(), model) == "open youtube"
    assert model.kwargs["language"] == "en"
    assert "Flipkart" in model.kwargs.get("initial_prompt", "")


def test_auto_lets_whisper_decide_and_an_english_only_model_stays_english(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "auto")
    model = _Detecting([("hi", 1.0)], text="नमस्ते", info_language="hi")
    assert stt._transcribe_whisper(_audio(), model) == "नमस्ते"
    assert model.kwargs["language"] is None
    stt_state.setattr(stt, "STT_LANGUAGE", "te")
    english_only = _Detecting([("te", 1.0)], multilingual=False, text="hello")
    stt._transcribe_whisper(_audio(), english_only)
    assert english_only.kwargs["language"] == "en"


class _PerLanguage(_Detecting):
    def __init__(self, probabilities, heard):
        super().__init__(probabilities)
        self.heard = heard
        self.asked = []

    def transcribe(self, samples, **kwargs):
        self.asked.append(kwargs["language"])
        text, lp = self.heard[kwargs["language"]]
        seg = SimpleNamespace(text=text, no_speech_prob=0.02, avg_logprob=lp, compression_ratio=1.2)
        return [seg], SimpleNamespace(language=kwargs["language"])


def test_mixed_english_heard_as_unsure_hindi_is_read_again_in_english(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "en,te,hi")
    model = _PerLanguage([("hi", 0.8), ("en", 0.15), ("te", 0.05)], {
        "hi": ("ये लिए तुने चेख्छा सर तास्क मेनेसर", -0.95),
        "en": ("did you check the task manager, Srinivas", -0.35),
    })
    assert stt._transcribe_whisper(_audio(), model) == "did you check the task manager, Srinivas"
    assert model.asked == ["hi", "en"]
    assert stt.last_confidence == "high"


def test_sure_telugu_is_kept_without_a_second_pass(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "en,te,hi")
    model = _PerLanguage([("te", 0.9), ("en", 0.1)], {"te": (TELUGU, -0.3), "en": ("hello nikki", -0.2)})
    assert stt._transcribe_whisper(_audio(), model) == TELUGU
    assert model.asked == ["te"]


def test_unsure_telugu_stays_telugu_when_english_is_no_clearer(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "en,te,hi")
    model = _PerLanguage([("te", 0.9), ("en", 0.1)], {"te": (TELUGU, -0.8), "en": ("how are you today", -0.75)})
    assert stt._transcribe_whisper(_audio(), model) == TELUGU
    assert model.asked == ["te", "en"]


def test_a_failed_detection_falls_back_to_the_first_listed_language(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "hi,en")

    class Broken(_Detecting):
        def detect_language(self, samples, **_kwargs):
            raise ValueError("no speech")

    model = Broken([], text="नमस्ते")
    stt._transcribe_whisper(_audio(), model)
    assert model.kwargs["language"] == "hi"


def test_google_web_speech_hears_the_first_listed_language(stt_state):
    stt_state.setattr(stt, "STT_LANGUAGE", "te,en")
    assert stt._google_language() == {"language": "te-IN"}
    stt_state.setattr(stt, "STT_LANGUAGE", "en,te")
    assert stt._google_language() == {"language": "en-IN"}
    stt_state.setattr(stt, "STT_LANGUAGE", "en")
    assert stt._google_language() == {}
    stt_state.setenv("NIKKI_STT_GOOGLE_LOCALE", "en-GB")
    assert stt._google_language() == {"language": "en-GB"}
    stt_state.delenv("NIKKI_STT_GOOGLE_LOCALE")
    stt_state.setattr(stt, "STT_LANGUAGE", "auto")
    assert stt._google_language() == {}


def test_reload_picks_a_model_that_can_follow_the_new_languages(stt_state):
    stt_state.setenv("NIKKI_STT_LANGUAGE", "en,te,hi")
    stt_state.setenv("NIKKI_STT_MODEL", "base.en")
    stt.reload_config()
    assert stt.STT_LANGUAGE == "en,te,hi"
    assert stt.STT_MODEL == config.STT_MODEL == "small"
    stt_state.delenv("NIKKI_STT_MODEL")
    stt_state.setenv("NIKKI_STT_LANGUAGE", "en")
    stt.reload_config()
    assert stt.STT_MODEL.endswith(".en")


def test_cublas_is_found_in_the_copy_ollama_ships(stt_state, tmp_path):
    folder = tmp_path / "Programs" / "Ollama" / "lib" / "ollama" / "cuda_v12"
    folder.mkdir(parents=True)
    (folder / "cublas64_12.dll").write_bytes(b"")
    for key in [k for k in list(os.environ) if k.upper().startswith("CUDA_PATH")]:
        stt_state.delenv(key)
    stt_state.setenv("LOCALAPPDATA", str(tmp_path))
    stt_state.setattr(stt.shutil, "which", lambda _name: None)
    assert stt._cuda_library_dirs() == [str(folder)]


def test_her_voice_reads_telugu_and_hindi_with_their_own_sounds():
    from tests.test_kokoro_voice import VOCAB, FakeSession, _voices

    langs: list[str] = []

    def phonemize(text, lang):
        langs.append(lang)
        return "abc"

    voice = kv.KokoroVoice(session=FakeSession(), voices=_voices(), phonemize=phonemize, vocab=VOCAB)
    for text in (TELUGU, HINDI, "Hello there, Prem."):
        voice.generate(text)
    assert langs == ["te", "hi", "en-us"]
    assert isinstance(voice.generate(TELUGU)[0], np.ndarray)


def test_the_hub_saves_the_languages_she_listens_for(stt_state):
    from tests.test_settings_persist import _saved, _window

    stt_state.setenv("NIKKI_STT_BACKEND", "whisper")
    win = _window()
    win.tabs.setCurrentIndex(2)
    combo = win._stt_language_combo
    assert combo.currentText() == "English"
    combo.setCurrentIndex(combo.findText("English, Telugu and Hindi"))
    assert _saved()["NIKKI_STT_LANGUAGE"] == "en,te,hi"
    assert stt.STT_LANGUAGE == "en,te,hi" and stt.STT_MODEL == "small"
    assert "English, Telugu, Hindi" in win._stt_language_lbl.text()
    win.close()
