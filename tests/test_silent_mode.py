from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from nikki.automation import commands, route_preview, silent_mode
from nikki.core import keystore
from nikki.core.env_file import read_env
from nikki.interaction import tts


@pytest.fixture(autouse=True)
def _voice_on(monkeypatch):
    monkeypatch.setenv(tts.SILENT_SETTING, "false")
    monkeypatch.setattr(tts, "_silent_line", "")
    monkeypatch.setattr(tts, "_silent_at", float("-inf"))
    monkeypatch.setattr(tts, "last_said", None)


@pytest.mark.parametrize("said", [
    "silent mode", "Silent mode on.", "turn on silent mode", "Nikki, go into silent mode.",
    "switch to no speaking mode", "no speaking mode", "enable no-speech mode", "text only mode",
    "don't speak, just do what I say", "do not talk but keep doing what I ask",
    "don't speak anything, only do what I tell you", "work silently", "do everything silently",
    "reply in text", "answer me in text only", "turn off your voice", "mute your voice",
    "turn off your voice but keep listening", "can you go to silent mode please", "silent mode, just do the tasks",
    "do it without speaking",
])
def test_ways_to_turn_silent_mode_on(said):
    assert silent_mode.silent_request(said) == "on"


@pytest.mark.parametrize("said", [
    "silent mode off", "turn off silent mode", "exit silent mode", "stop silent mode", "speak again",
    "you can talk again", "start talking again", "voice mode on", "turn your voice back on", "use your voice",
    "speak out loud", "no speaking mode off", "can you speak again", "turn silent mode off", "Nikki, leave silent mode.",
])
def test_ways_to_turn_silent_mode_off(said):
    assert silent_mode.silent_request(said) == "off"


@pytest.mark.parametrize("said", [
    "be quiet", "mute", "stop talking please", "shut up", "what is silent mode", "is silent mode on",
    "don't speak again", "can you say that again", "open notepad", "put my phone in silent mode",
    "set my phone to silent mode", "I like the silent mode in my car", "stop talking and listen to me",
    "go silent", "can you silent for some time", "talk to me", "type hello in notepad", "mute the volume",
])
def test_sentences_that_are_not_about_silent_mode(said):
    assert silent_mode.silent_request(said) is None


def test_silent_say_shows_text_without_touching_the_voice(monkeypatch):
    heard = []
    monkeypatch.setattr(tts, "_ensure_worker", lambda: pytest.fail("the voice worker must not start"))
    monkeypatch.setattr(tts, "_said_listeners", [lambda text, mood, priority: heard.append(text)])
    tts.set_silent(True)
    assert tts.say("Opening Notepad.") is None
    assert tts.say("Hmm, let me think.", record_as="") is None
    assert tts.last_said == "Opening Notepad."
    assert heard == ["Opening Notepad."]
    assert tts.is_busy() is False


def test_streamed_sentences_join_into_one_bubble(monkeypatch):
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.set_silent(True)
    tts.perform("Paris is the capital of France.", "happy", wait=False)
    tts.perform("It sits on the Seine.", "happy", wait=False)
    assert tts.last_said == "Paris is the capital of France. It sits on the Seine."
    clock = [tts._silent_at + 60.0]
    monkeypatch.setattr(tts.time, "monotonic", lambda: clock[0])
    tts.say("Reminder: stretch.")
    assert tts.last_said == "Reminder: stretch."


def test_a_line_already_queued_is_shown_not_spoken_once_silent(monkeypatch):
    generated = []

    class _Model:
        def generate(self, **kwargs):
            generated.append(kwargs.get("text"))
            raise AssertionError("silent mode must not synthesize")

    monkeypatch.setattr(tts, "_load_model", lambda: _Model())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda *a, **k: object())
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.set_silent(True)
    done = tts._Done(said=("Done, the file is saved.", "Done, the file is saved.", None, None))
    with tts._in_flight_lock:
        tts._in_flight += 1
    tts._queue.put(("Done, the file is saved.", 1.0, 1.0, None, None, None, 1.0, done))
    threading.Thread(target=tts._worker, daemon=True).start()
    assert done.wait(timeout=5.0)
    assert generated == []
    assert tts.last_said == "Done, the file is saved."


def _state():
    bus = SimpleNamespace(events=[])
    bus.publish = lambda name, **kw: bus.events.append((name, kw))
    return SimpleNamespace(muted=False, focus_until=None, conversation=None, bus=bus, threads=None)


def test_saying_silent_mode_turns_it_on_and_she_keeps_listening(monkeypatch):
    said = []
    monkeypatch.setattr(commands, "_say", lambda state, text, *a, **k: said.append(text))
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    state = _state()
    commands.handle("Nikki, no speaking mode", None, state)
    assert tts.silent() is True
    assert state.muted is False
    assert said == [commands.SILENT_ON_LINE]
    assert ("silent_mode_changed", {"on": True}) in state.bus.events
    assert read_env(keystore.ENV_PATH)[tts.SILENT_SETTING] == "true"

    commands.handle("speak again", None, state)
    assert tts.silent() is False
    assert said[-1] == commands.SILENT_OFF_LINE
    assert read_env(keystore.ENV_PATH)[tts.SILENT_SETTING] == "false"


def test_speak_again_is_left_alone_when_she_is_not_silent(monkeypatch):
    said = []
    monkeypatch.setattr(commands, "_say", lambda state, text, *a, **k: said.append(text))
    assert commands._handle_silent_mode(_state(), "speak again") is False
    assert commands._handle_silent_mode(_state(), "silent mode off") is True
    assert said == [commands.SILENT_NOT_ON_LINE]


def test_be_quiet_still_mutes_and_does_not_switch_silent_mode(monkeypatch):
    monkeypatch.setattr(commands, "_say", lambda *a, **k: None)
    monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)
    state = _state()
    commands.handle("be quiet", None, state)
    assert state.muted is True
    assert tts.silent() is False


def test_route_preview_names_the_silent_mode_stage():
    assert route_preview.preview("silent mode") == route_preview.Route("silent_mode", "ON")
    assert route_preview.preview("silent mode off") == route_preview.Route("silent_mode", "OFF")
    assert route_preview.preview("be quiet").stage == "mute"
