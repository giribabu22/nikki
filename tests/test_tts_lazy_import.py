"""tts.py must not import torch/OmniVoice at module load: that costs seconds
on the main thread and hundreds of MB before she has said a word. They load
on the voice worker's thread, the first time a line is synthesized."""
import queue
import subprocess
import sys
import threading
from pathlib import Path

from nikki.interaction import tts

ROOT = Path(__file__).resolve().parent.parent


def test_importing_tts_and_stt_does_not_import_torch():
    code = (
        "import sys\n"
        "import nikki.interaction.tts, nikki.interaction.stt\n"
        "print('torch' in sys.modules, 'omnivoice' in sys.modules)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.stdout.strip().endswith("False False"), out.stdout + out.stderr


def test_a_voice_stack_that_fails_to_import_releases_queued_lines(monkeypatch):
    monkeypatch.setattr(tts.light_voice, "installed", lambda: False)  # no light voice to fall back on
    monkeypatch.setattr(tts, "torch", None)
    monkeypatch.setattr(tts, "OmniVoice", None)
    monkeypatch.setattr(tts, "VoiceClonePrompt", None)
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    monkeypatch.setitem(sys.modules, "torch", None)  # "import torch" now raises ImportError
    waiting = tts._Done(said=None)
    with tts._in_flight_lock:
        monkeypatch.setattr(tts, "_in_flight", tts._in_flight + 1)
    tts._queue.put(("hello", 1.0, 1.0, None, None, None, 1.0, waiting))

    worker = threading.Thread(target=tts._worker, daemon=True)
    worker.start()
    worker.join(timeout=10)

    assert not worker.is_alive()
    assert waiting.is_set()  # nobody is left waiting on a line that can't be spoken
    assert tts._HAS_OMNIVOICE is False  # say() takes its no-voice path from here on
    assert not tts.is_busy()


def test_stand_ins_are_not_overwritten_by_the_real_modules(monkeypatch):
    fake = object()
    monkeypatch.setattr(tts, "torch", fake)
    monkeypatch.setattr(tts, "OmniVoice", fake)
    monkeypatch.setattr(tts, "VoiceClonePrompt", fake)
    assert tts._import_voice_stack() is True
    assert tts.torch is fake and tts.OmniVoice is fake and tts.VoiceClonePrompt is fake


def test_a_voice_stack_that_fails_to_import_falls_back_to_the_light_voice(monkeypatch):
    import numpy as np

    spoken = []

    class _Light(tts.light_voice.LightVoice):
        def __init__(self, sample_rate):  # no COM: this is only the stand-in
            self.sample_rate = sample_rate

        def generate(self, text, speed=1.0, **_kwargs):
            spoken.append(text)
            return [np.zeros(2400, dtype=np.float32)]

    def instant_playback(playback, _listener):
        while True:
            playback.get()[-1].set()

    monkeypatch.setattr(tts.light_voice, "installed", lambda: True)
    monkeypatch.setattr(tts.light_voice, "LightVoice", _Light)
    monkeypatch.setattr(tts, "torch", None)
    monkeypatch.setattr(tts, "OmniVoice", None)
    monkeypatch.setattr(tts, "VoiceClonePrompt", None)
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    monkeypatch.setattr(tts, "_LIGHT_VOICE", False)
    monkeypatch.setitem(sys.modules, "torch", None)  # "import torch" fails
    monkeypatch.setattr(tts, "_play_loop", instant_playback)
    monkeypatch.setattr(tts, "_queue", queue.Queue())
    monkeypatch.setattr(tts, "_in_flight", 1)
    done = tts._Done(said=None)
    tts._queue.put(("hello", 1.0, 1.0, None, None, None, 1.0, done))

    worker = threading.Thread(target=tts._worker, daemon=True)
    worker.start()
    try:
        assert done.wait(10)
        assert spoken == ["hello"]
        assert tts._LIGHT_VOICE is True and tts.voice_available()
    finally:
        tts._queue.put(None)
        worker.join(timeout=5)
