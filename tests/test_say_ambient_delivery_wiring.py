"""Regression test: nikki/ui_speech.py's _say_ambient now passes mood/
personality traits through to tts.say (Character 2.0 Phase 10) instead of
a bare tts.say(text). tts.say itself is stubbed so no real audio model
ever loads."""
import time
from types import SimpleNamespace

from nikki import tts, ui


def _bare_bubble(mood="excited"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "speaking"
    b.mood = mood
    b._personality = SimpleNamespace(traits=lambda: {"mischievous": 0.7})
    b._last_ambient_speech_at = 0.0
    b.worker = SimpleNamespace(bus=SimpleNamespace(publish=lambda *a, **k: None))
    return b


def test_say_ambient_passes_mood_and_traits_to_tts(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "say", lambda text, mood=None, traits=None: calls.append((text, mood, traits)))
    b = _bare_bubble(mood="excited")
    b._say_ambient("Woo!")
    time.sleep(0.05)  # spoken on a daemon thread
    assert calls == [("Woo!", "excited", {"mischievous": 0.7})]
