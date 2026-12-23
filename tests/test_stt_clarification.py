"""Tests for Day 1 STT confidence, clarification guard, and routing/signature parity."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
import speech_recognition as sr

from nikki.ai import character, intelligence, llm
from nikki.ai.conversation import ConversationContext
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.automation import commands
from nikki.core.intents import REGISTRY
from nikki.interaction import stt, stt_filter, tts


@pytest.fixture(autouse=True)
def _reset_stt_state(monkeypatch):
    monkeypatch.setattr(stt, "last_status", None)
    monkeypatch.setattr(stt, "last_confidence", None)
    monkeypatch.setattr(stt, "last_avg_logprob", None)
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "_whisper_model", None)
    monkeypatch.setattr(stt, "_whisper_failed", None)
    yield


def _audio():
    return sr.AudioData(b"\x01\x00" * 1600, 16_000, 2)


def test_whisper_exposes_last_avg_logprob_and_low_confidence(monkeypatch):
    seg_low = SimpleNamespace(text="open some thing", no_speech_prob=0.1, avg_logprob=-1.35, compression_ratio=1.1)
    model = SimpleNamespace(transcribe=lambda *a, **k: ([seg_low], None))
    monkeypatch.setattr(stt, "_load_whisper", lambda: model)

    out = stt._transcribe(_audio())
    assert out == "open some thing"
    assert stt.last_confidence == "low"
    assert stt.last_avg_logprob == pytest.approx(-1.35)
    assert stt.is_low_confidence() is True

    seg_high = SimpleNamespace(text="open notepad", no_speech_prob=0.05, avg_logprob=-0.25, compression_ratio=1.1)
    model_hi = SimpleNamespace(transcribe=lambda *a, **k: ([seg_high], None))
    monkeypatch.setattr(stt, "_load_whisper", lambda: model_hi)

    out_hi = stt._transcribe(_audio())
    assert out_hi == "open notepad"
    assert stt.last_confidence == "high"
    assert stt.last_avg_logprob == pytest.approx(-0.25)
    assert stt.is_low_confidence() is False


def test_transcribe_resets_confidence_on_google_empty_and_errors(monkeypatch):
    monkeypatch.setattr(stt, "last_confidence", "low")
    monkeypatch.setattr(stt, "last_avg_logprob", -1.4)
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda a, **_kw: "what time is it")

    assert stt._transcribe(_audio()) == "what time is it"
    assert stt.last_confidence is None
    assert stt.last_avg_logprob is None
    assert stt.is_low_confidence() is False

    # Empty audio resets confidence/avg_logprob and marks unclear
    monkeypatch.setattr(stt, "last_confidence", "low")
    monkeypatch.setattr(stt, "last_avg_logprob", -1.3)
    assert stt._transcribe(sr.AudioData(b"", 16_000, 2)) is None
    assert stt.last_status == "unclear"
    assert stt.last_confidence is None
    assert stt.last_avg_logprob is None

    # Google UnknownValueError resets confidence/avg_logprob
    monkeypatch.setattr(stt, "last_confidence", "low")
    monkeypatch.setattr(stt, "last_avg_logprob", -1.3)
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda a, **_kw: (_ for _ in ()).throw(sr.UnknownValueError()))
    assert stt._transcribe(_audio()) is None
    assert stt.last_status == "unclear"
    assert stt.last_confidence is None
    assert stt.last_avg_logprob is None

    # Google RequestError resets confidence/avg_logprob
    monkeypatch.setattr(stt, "last_confidence", "low")
    monkeypatch.setattr(stt, "last_avg_logprob", -1.3)
    monkeypatch.setattr(tts, "say", lambda *a, **k: None)
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda a, **_kw: (_ for _ in ()).throw(sr.RequestError("offline")))
    assert stt._transcribe(_audio()) is None
    assert stt.last_status == "network"
    assert stt.last_confidence is None
    assert stt.last_avg_logprob is None

    # Whisper transcribe exception resets confidence/avg_logprob
    monkeypatch.setattr(stt, "STT_BACKEND", "whisper")
    monkeypatch.setattr(stt, "last_confidence", "low")
    monkeypatch.setattr(stt, "last_avg_logprob", -1.3)
    broken = SimpleNamespace(transcribe=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(stt, "_load_whisper", lambda: broken)
    assert stt._transcribe(_audio()) is None
    assert stt.last_status == "unclear"
    assert stt.last_confidence is None
    assert stt.last_avg_logprob is None


def test_default_stt_prompt_includes_english_apps_and_hinglish_tokens():
    prompt_lower = stt.DEFAULT_STT_PROMPT.lower()
    for token in ("nikki", "flipkart", "youtube", "haan", "achha", "theek hai", "yaar"):
        assert token in prompt_lower


def _make_state(tmp_path):
    events = []
    bus = SimpleNamespace(publish=lambda name, **kw: events.append((name, kw)))
    return SimpleNamespace(
        muted=False,
        focus_until=None,
        mood="content",
        bus=bus,
        events=events,
        semantic_memory=SemanticMemoryStore(path=tmp_path / "semantic.json"),
        conversation=ConversationContext(tmp_path / "conv.jsonl"),
        threads=None,
        journal=None,
    )


def test_low_confidence_voice_asks_clarification_without_polluting_state(tmp_path, monkeypatch):
    recorded = []
    dispatched = []
    performed = []
    monkeypatch.setattr(commands.history, "record", lambda text: recorded.append(text))
    monkeypatch.setenv("NIKKI_PASSIVE_MEMORY", "true")
    monkeypatch.setattr(commands.REGISTRY, "dispatch", lambda *a, **k: dispatched.append(a))
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion)))
    monkeypatch.setattr(stt, "last_confidence", "low")
    monkeypatch.setattr(stt, "last_avg_logprob", -1.45)

    state = _make_state(tmp_path)
    commands.handle("my name is Bob open notepad", None, state, source="voice")

    assert recorded == []
    assert state.semantic_memory.facts() == []
    assert state.conversation.build_history() == []
    assert dispatched == []
    assert not any(name == "user_said" for name, _ in state.events)
    assert len(performed) == 1
    assert performed[0][1] == "curious"
    assert any(word in performed[0][0].lower() for word in ("again", "repeat", "confirm", "catch"))


@pytest.mark.parametrize("noise", ["uh", "hmm", "umm", "a", "..."])
def test_stray_single_token_noise_asks_clarification_and_skips_memory(tmp_path, monkeypatch, noise):
    recorded = []
    performed = []
    monkeypatch.setattr(commands.history, "record", lambda text: recorded.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion)))

    state = _make_state(tmp_path)
    commands.handle(noise, None, state, source="voice")

    assert stt_filter.is_stray_noise(noise) is True
    assert recorded == []
    assert state.conversation.build_history() == []
    assert len(performed) == 1
    assert performed[0][1] == "curious"


def test_typed_input_bypasses_stale_low_stt_confidence(tmp_path, monkeypatch):
    recorded = []
    said = []
    monkeypatch.setattr(commands.history, "record", lambda text: recorded.append(text))
    monkeypatch.setattr(tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(stt, "last_confidence", "low")

    state = _make_state(tmp_path)
    commands.handle("what time is it", None, state, source="typed")

    assert recorded == ["what time is it"]
    assert any(name == "user_said" for name, _ in state.events)
    assert said  # time command ran


def test_mute_wake_and_crisis_priority_over_low_confidence(tmp_path, monkeypatch):
    said = []
    performed = []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion)))
    monkeypatch.setattr(stt, "last_confidence", "low")

    # Muted + garbled noise -> stays muted and silent
    state = _make_state(tmp_path)
    state.muted = True
    commands.handle("blah garbled", None, state, source="voice")
    assert state.muted is True
    assert said == [] and performed == []

    # Muted + wake word -> wakes up even when low confidence
    commands.handle("nikki", None, state, source="voice")
    assert state.muted is False
    assert any("back" in text.lower() for text, _ in performed)

    # Unmuted + crisis phrase -> immediate crisis response even when low confidence
    performed.clear()
    commands.handle("I want to kill myself", None, state, source="voice")
    assert any("988" in text or "helpline" in text.lower() for text, _ in performed)


def test_delegate_conversational_publishes_llm_emotion_and_avoids_offline_double_call(tmp_path, monkeypatch):
    performed = []
    said = []
    ai_reply_calls = []
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion, kw.get("body"))))
    monkeypatch.setattr(tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(commands, "_ai_reply", lambda *a, **k: ai_reply_calls.append(a) or False)
    monkeypatch.setattr(llm, "available", lambda: False)

    state = _make_state(tmp_path)

    # 1. Online structured reply publishes llm_emotion on bus
    monkeypatch.setattr(
        intelligence,
        "generate_conversational_response",
        lambda *a, **k: intelligence.ConversationalResponse(
            speech="You are very welcome!", emotion="grateful", body_action="jump"
        ),
    )
    REGISTRY.dispatch(state, "thank you")
    assert ("llm_emotion", {"emotion": "grateful"}) in state.events
    assert performed == [("You are very welcome!", "grateful", "jump")]
    assert ai_reply_calls == []

    # 2. Offline reply (offline=True) does NOT double-call _ai_reply / LLM
    state.events.clear()
    performed.clear()
    said.clear()
    gen_calls = []

    def offline_gen(*a, **k):
        gen_calls.append(1)
        return intelligence.ConversationalResponse(
            speech="My local brain is offline right now.", emotion="sleepy", body_action="turn", offline=True
        )

    monkeypatch.setattr(intelligence, "generate_conversational_response", offline_gen)
    REGISTRY.dispatch(state, "how is our relationship")
    assert len(gen_calls) == 1
    assert ai_reply_calls == []
    assert said or performed


def test_thinking_lines_sync_with_character_signature_phrases(monkeypatch):
    expected = tuple(character.NIKKI.signature_phrases["thinking"])
    assert tuple(commands._thinking_lines()) == expected
    assert tuple(commands._THINKING_LINES) == expected

    # Safe fallback when signature_phrases["thinking"] is empty
    monkeypatch.setattr(character, "NIKKI", SimpleNamespace(signature_phrases={"thinking": ()}))
    assert commands._thinking_lines() == commands._FALLBACK_THINKING_LINES
