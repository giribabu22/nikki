"""Regression test: nikki/ui/ui_speech.py's _say_ambient passes mood/
personality traits AND the Performance Controller's body action + priority
through to tts.say (Character 2.0 Phase 10 + the performance-sync work)
instead of a bare tts.say(text). tts.say itself is stubbed so no real
audio model ever loads."""
import time
from types import SimpleNamespace

from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble(mood="excited"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "speaking"
    b.mood = mood
    b._personality = SimpleNamespace(traits=lambda: {"mischievous": 0.7})
    b._last_ambient_speech_at = 0.0
    b.worker = SimpleNamespace(bus=SimpleNamespace(publish=lambda *a, **k: None))
    return b


def _record_say(calls):
    return lambda text, mood=None, traits=None, body=None, priority=None, intensity=None: calls.append(
        (text, mood, traits, body, priority, intensity)
    )


def test_say_ambient_passes_mood_and_traits_to_tts(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "say", _record_say(calls))
    b = _bare_bubble(mood="excited")
    b._say_ambient("Woo!")
    time.sleep(0.05)  # spoken on a daemon thread
    # The emotion selects the whole performance: voice mood, the matrix's
    # body action (excited -> cheer), its priority tier, and its intensity.
    assert calls == [("Woo!", "excited", {"mischievous": 0.7}, "cheer", "reacting", 0.9)]


def test_say_ambient_mood_override_wins_for_that_one_line(monkeypatch):
    """A caller can override the persistent mood for a single line (a
    reaction's own emotion) -- delivery, body, priority, and intensity all
    follow the override, not the ambient mood."""
    calls = []
    monkeypatch.setattr(tts, "say", _record_say(calls))
    b = _bare_bubble(mood="happy")  # ambient mood: happy
    b._say_ambient("Gotcha!", mood="excited")
    time.sleep(0.05)
    assert calls == [("Gotcha!", "excited", {"mischievous": 0.7}, "cheer", "reacting", 0.9)]
