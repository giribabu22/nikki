"""One whole conversation, end to end, on every avatar.

A tap opens the mic; the phrases are captured and recognized (real
stt.listen, stubbed recognizer); each goes through the real command
handler, the real context builder and the streamed-reply path (model
replaced); every reply is synthesized by the real tts worker (voice model
replaced) in the avatar's own voice and played (speaker replaced). While
each line plays, the avatar driver is fed from the performance tts built,
so the mouth/head/glow are checked against the audio actually played.

The scenario: they say how they feel, she hears the tone; a follow-up
carries the earlier exchange; they cut her off; they type "go on" and she
picks the point back up.
"""
import queue
import threading
import time

import numpy as np
import pytest
import speech_recognition as sr

from nikki.ai import llm, social_cues
from nikki.automation import commands
from nikki.avatar import performance
from nikki.avatar.avatar_3d import AvatarDriver
from nikki.core.orchestrator import Trace
from nikki.core.state import NikkiState
from nikki.interaction import stt, tts
from nikki.ui import bubble
from nikki.ui.ui_avatar_3d import _MODEL_VOICES

RATE = tts._SAMPLE_RATE
WORD_S, GAP_S = 0.15, 0.08


class _VoiceModel:
    """Speech-shaped audio: a tone per word with a short gap between."""

    def generate(self, text, voice_clone_prompt, **_kwargs):
        t = np.arange(int(WORD_S * RATE)) / RATE
        word = (0.4 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
        gap = np.zeros(int(GAP_S * RATE), dtype=np.float32)
        audio = np.concatenate([np.concatenate([word, gap]) for _ in text.split()])
        _VoiceModel.voices.append((text, voice_clone_prompt))
        return (audio,)


class _Mic:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


@pytest.fixture
def world(monkeypatch, tmp_path):
    _VoiceModel.voices = []
    # -- voice: the real worker, a fake model and speaker -----------------
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    monkeypatch.setattr(tts, "_load_model", lambda: _VoiceModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda _m, voice=None: f"prompt:{voice.prompt_file.stem if voice else tts.DEFAULT_VOICE}")
    monkeypatch.setattr(tts, "_worker_thread", None)
    monkeypatch.setattr(tts, "_queue", queue.Queue())
    monkeypatch.setattr(tts.voice_interrupt, "enabled", lambda: False)
    monkeypatch.setattr(tts.sd, "play", lambda *_a: None)
    monkeypatch.setattr(tts.sd, "stop", lambda: None)
    monkeypatch.setattr(tts.sd, "get_stream", lambda: type("S", (), {"latency": 0.0})())
    played = []  # (text, performance, avatar frames while it played)
    hooks = {"during_play": None}

    def wait():
        perf = tts.current_performance
        frames = []
        driver = hooks["driver"]
        for step in range(int(perf.duration_s * 50)):
            at = step / 50
            frames.append((at, driver.frame(
                action="idle", status="idle", facing=1, tilt=0.0, hop=0.0,
                voice_live=True, mouth_open=performance.mouth_open(perf, at), playing=None,
                mouth_level=performance.mouth_level(perf, at),
            )))
        played.append((perf.text, perf, frames))
        if hooks["during_play"] is not None:
            hooks["during_play"](perf.text)

    monkeypatch.setattr(tts.sd, "wait", wait)
    monkeypatch.setattr(commands, "_THINKING_AFTER_S", 30.0)

    # -- ears: real stt.listen, scripted phrases ----------------------------
    phrases = []
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt, "_microphone", lambda: _Mic())

    def hear(source, **_k):
        if not phrases:
            raise sr.WaitTimeoutError()
        return sr.AudioData(b"\0\0" * 1600, 16_000, 2)

    monkeypatch.setattr(stt._recognizer, "listen", hear)
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio: phrases.pop(0))
    monkeypatch.setattr(stt.audio_duck, "ducked", lambda: _Mic())

    # -- brain: the real handler and context, a scripted streamed model -------
    calls = []
    replies = []

    def stream(prompt, context, history):
        calls.append({"prompt": prompt, "context": llm._format_context(context), "history": history})
        script = replies.pop(0)

        def gen():
            for sentence in script:
                yield sentence, "content"
        return gen()

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "stream_complete_with_history", stream)
    monkeypatch.setattr(commands, "AI_TOOLS", False)
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)

    # -- the worker, with a real NikkiState ------------------------------------
    state = NikkiState()
    worker = bubble.BrowserWorker.__new__(bubble.BrowserWorker)
    worker.state = state
    worker.bus = state.bus = type("Bus", (), {"publish": lambda self, *a, **k: None, "subscribe": lambda self, *a, **k: None})()
    worker.level_meter = type("M", (), {"start": lambda self: None, "stop": lambda self: None})()
    worker._needs_reauth = lambda: False
    worker._should_greet = lambda: False
    worker._last_exchange_at = float("-inf")
    worker.conversation_mode = True
    worker._in_conversation = False
    worker._jobs = queue.Queue()
    worker.orchestrator = type("O", (), {"trace": Trace(), "say": lambda self, text, mood=None, **kw: tts.say(text, mood=mood)})()
    listener = state.record_spoken
    tts.add_said_listener(listener)
    yield type("World", (), dict(
        worker=worker, state=state, phrases=phrases, replies=replies, calls=calls, played=played, hooks=hooks,
    ))
    tts.remove_said_listener(listener)
    tts.forget_cut_off()
    tts.clear_interrupt()
    tts._worker_thread = None
    tts.set_voice(None)


@pytest.mark.parametrize("model", ["michelle", "human", "girl", "robot"])
def test_a_whole_conversation_on_every_avatar(world, model):
    voice = tts.set_voice(_MODEL_VOICES[model])
    world.hooks["driver"] = AvatarDriver(model)
    driver_frames_start = len(world.played)

    # 1. Voice: how they feel, then a follow-up in the same tap.
    world.phrases.extend(["I am so stressed about the demo tomorrow", "what do I say first in the talk"])
    world.replies.extend([
        ["That sounds like a lot.", "Tell me what worries you most."],
        ["Open with the problem you solve.", "Then show it working live."],
    ])
    cut = {"done": False}

    def interrupt_once(text):
        if text == "Open with the problem you solve." and not cut["done"]:
            cut["done"] = True
            tts.stop_speaking()  # they talk over her mid-line

    world.hooks["during_play"] = interrupt_once
    world.worker._listen_and_respond(browser=None)

    # She heard the tone, and it reached the model.
    assert "how they sounded just now: expressed stressed" in world.calls[0]["context"]
    # The follow-up carried the first exchange.
    history = world.calls[1]["history"]
    assert {"role": "user", "content": "I am so stressed about the demo tomorrow"} in history
    assert any(m["role"] == "assistant" and "That sounds like a lot." in m["content"] for m in history)
    # The cut: the second sentence never played and is remembered.
    played_texts = [p[0] for p in world.played[driver_frames_start:]]
    assert played_texts == [
        "That sounds like a lot.", "Tell me what worries you most.", "Open with the problem you solve.",
    ]
    assert tts.cut_off_lines() == ["Open with the problem you solve.", "Then show it working live."]

    # 2. Text: they type "go on" -- no mic, and the model picks it back up.
    world.hooks["during_play"] = None
    world.replies.append(["Right, then show it working live."])
    world.worker.submit_typed("go on")
    kind, *rest = world.worker._jobs.get_nowait()
    world.worker._run_job(browser=None, kind=kind, rest=rest)
    assert "they cut you off a moment ago while you were saying: 'Open with the problem you solve.'" in world.calls[2]["context"]
    assert "hadn't said yet: 'Then show it working live.'" in world.calls[2]["context"]
    assert world.played[-1][0] == "Right, then show it working live."
    assert tts.cut_off_lines() == []
    turns = world.state.conversation.build_history()
    assert turns[-2:] == [
        {"role": "user", "content": "go on"},
        {"role": "assistant", "content": "Right, then show it working live."},
    ]

    # 3. Every line was spoken in this avatar's own voice.
    expected = tts.DEFAULT_VOICE if voice == tts.DEFAULT_VOICE else tts.VOICES[voice].prompt_file.stem
    assert {prompt for _text, prompt in _VoiceModel.voices} == {f"prompt:{expected}"}

    # 4. Lip sync: the avatar moves with the audio it played -- head lift
    #    and full glow on words, the head settles in the gaps.
    for text, perf, frames in world.played[driver_frames_start:]:
        assert perf.envelope, text
        bobs = {}
        for at, frame in frames:
            if "talkBob" in frame:
                bobs[at] = frame["talkBob"]
        in_word = [b for at, b in bobs.items() if (at % (WORD_S + GAP_S)) < WORD_S * 0.8]
        assert in_word and max(in_word) > 0, text
        assert 0.0 in bobs.values(), f"the head never settled between words of {text!r}"


def test_feelings_said_the_long_way_are_heard():
    assert social_cues.classify("I am so stressed about tomorrow") == "user_expressed_stressed"
    assert social_cues.classify("you are so sweet") == social_cues.classify("you're so sweet")
    assert social_cues.classify("it is not working again") == "user_expressed_frustrated"
