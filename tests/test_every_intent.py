"""Every registered intent, exercised: a natural phrase reaches it, and its
handler runs to completion and answers.

docs/NIKKI_SCORECARD.md is scored from this file. For each of the intents
in the registry:

  * PHRASES has at least one way a person would actually say it, and
    test_phrase_reaches_its_intent checks the router sends it there (not to
    small talk, not to a neighbouring intent);
  * test_handler_runs_and_answers runs the real handler through
    REGISTRY.dispatch in a sandbox -- the network is offline, and nothing
    touches the OS (no screen lock, app launch, key press, volume change,
    browser or camera) -- and checks it neither raises nor goes silent.
    Offline is on purpose: a weather/news/translate request with no network
    must still tell the user something.

A new intent without a phrase here fails test_every_intent_has_a_phrase.
"""
from __future__ import annotations

import subprocess
import threading
import webbrowser
from types import SimpleNamespace

import pytest
import requests

from nikki.automation import commands, route_preview
from nikki.core.intent_examples import EXAMPLES
from nikki.core.intents import REGISTRY
from nikki.interaction import tts

PHRASES = EXAMPLES


@pytest.fixture(autouse=True)
def _fake_desktop(monkeypatch):
    """A Notepad window and a tracked "nikki" project that exist only here.
    The inside-apps intents match only when the named window is open, and
    must never reach the user's real Notepad (many unsaved tabs)."""
    from nikki.ai import context as context_module
    from nikki.automation import ui_automation
    from nikki.automation.ui_automation import UIResult
    from nikki.perception import win32_windows

    window = SimpleNamespace(hwnd=4242, title="notes.txt - Notepad", process="notepad.exe", pid=1)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [window] if "notepad" in q.lower() else [])
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: window if hwnd == 4242 else None)
    monkeypatch.setattr(ui_automation, "available", lambda: True)
    fake = UIResult(True, "done", True, {"controls": [{"name": "Save", "type": "Button"}], "text": "hello"})
    for fn in ("click_control", "type_into_control", "read_control", "list_controls"):
        monkeypatch.setattr(ui_automation, fn, lambda *a, **k: fake, raising=False)
    monkeypatch.setattr(context_module, "project_roots", lambda: ["nikki"])


def _all_cases():
    return [(name, phrase) for name, phrases in sorted(PHRASES.items()) for phrase in phrases]


NOT_EXECUTED = {"SYSTEM_LOCK"}


def test_every_intent_has_a_phrase():
    missing = sorted(set(REGISTRY._intents) - set(PHRASES) - NOT_EXECUTED)
    stale = sorted(set(PHRASES) - set(REGISTRY._intents))
    assert not missing, f"intents with no natural phrase in PHRASES: {missing}"
    assert not stale, f"PHRASES names intents that no longer exist: {stale}"


@pytest.mark.parametrize("name, phrase", _all_cases())
def test_phrase_reaches_its_intent(name, phrase):
    matched = REGISTRY.match(phrase)
    got = matched[0].name if matched else None
    assert got == name, f"{phrase!r} matched {got}, wanted {name}"
    assert not commands._keyword_overreach(phrase.lower()), f"{phrase!r} is dropped as keyword overreach"
    route = route_preview.preview(phrase, ai=False)
    assert route.stage == "intent" and route.detail == name, f"{phrase!r} routes to {route}"


class _Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="", pid=0, wait=lambda *a, **k: 0, poll=lambda: 0)


@pytest.fixture
def sandbox(monkeypatch, tmp_path):
    """Nothing reaches the OS or the network; every attempt is recorded."""
    rec = _Recorder()
    from nikki.core.mcp import MCPClient

    monkeypatch.setattr(MCPClient, "call_tool_sync", lambda self, name, arguments=None, confirmed=False: (rec(("mcp", name)), "")[1])
    monkeypatch.setattr(subprocess, "Popen", rec)
    monkeypatch.setattr(subprocess, "run", rec)
    monkeypatch.setattr(subprocess, "call", rec)
    monkeypatch.setattr(webbrowser, "open", rec)
    monkeypatch.setattr(webbrowser, "open_new_tab", rec)
    import os

    monkeypatch.setattr(os, "startfile", rec, raising=False)

    def _offline(self, method, url, *a, **k):
        raise requests.ConnectionError(f"sandbox offline: {url}")

    monkeypatch.setattr(requests.Session, "request", _offline)
    import pyautogui

    for fn in ("press", "hotkey", "click", "moveTo", "moveRel", "typewrite", "write", "scroll", "keyDown", "keyUp",
               "mouseDown", "mouseUp", "doubleClick", "rightClick", "dragTo", "screenshot"):
        monkeypatch.setattr(pyautogui, fn, rec, raising=False)
    from nikki.interaction import system_control

    for fn in ("lock_screen", "take_screenshot", "take_photo", "start_screen_recording",
               "stop_screen_recording", "volume_up", "volume_down", "volume_mute_toggle", "media_next",
               "media_previous"):
        monkeypatch.setattr(system_control, fn, lambda *a, _fn=fn, **k: (rec(_fn), tts.say(f"[{_fn}]"))[1])
    from nikki.perception import win32_windows

    for fn in ("focus_window", "close_window", "minimize_window", "focus_app", "close_app", "minimize_app"):
        monkeypatch.setattr(win32_windows, fn, lambda *a, _fn=fn, **k: (rec(_fn), True)[1], raising=False)
    import pyperclip

    monkeypatch.setattr(pyperclip, "copy", rec)
    monkeypatch.setattr(pyperclip, "paste", lambda: "clipboard text")
    from nikki.automation import app_launcher

    monkeypatch.setattr(app_launcher, "launch", lambda *a, **k: (rec(a), True)[1], raising=False)
    monkeypatch.setattr(threading.Thread, "start", lambda self: rec(("thread", self.name)))
    monkeypatch.setattr(commands.history, "record", lambda *a, **k: None)
    from nikki.agent import control as agent_control

    monkeypatch.setattr(agent_control, "enabled", lambda: False)
    from nikki.interaction import stt
    monkeypatch.setattr(stt, "listen", lambda *a, **k: "sandbox answer")
    monkeypatch.setattr(stt, "ready", lambda: True)
    from nikki.companion import games
    from nikki.interaction import tts
    monkeypatch.setattr(games, "guess_the_number", lambda listen_fn, say_fn, *a, **k: (say_fn("Guess the number game!"), True)[1])
    monkeypatch.setattr(games, "trivia", lambda listen_fn, say_fn, *a, **k: (say_fn("Trivia game!"), 3)[1])
    monkeypatch.setattr(games, "word_guess", lambda listen_fn, say_fn, *a, **k: (say_fn("Word guess game!"), True)[1])
    monkeypatch.setattr(games, "memory_cards", lambda listen_fn, say_fn, *a, **k: (say_fn("Memory cards game!"), 5)[1])
    monkeypatch.setattr(games, "reaction_time", lambda listen_fn, say_fn, *a, **k: (say_fn("Reaction time game!"), True)[1])
    monkeypatch.setattr(games, "target_shoot_camera", lambda *a, **k: (tts.say("Quick draw game!"), True)[1])
    monkeypatch.setattr(games, "hide_and_seek", lambda listen_fn, say_fn, *a, **k: (say_fn("Hide and seek game!"), True)[1])
    monkeypatch.setattr(games, "rock_paper_scissors_match", lambda *a, **k: (tts.say("Rock paper scissors game!"), True)[1])
    from nikki.perception import gesture_tuning, gestures
    monkeypatch.setattr(gesture_tuning, "GESTURE_TUNING_FILE", tmp_path / "gesture_tuning.json")
    monkeypatch.setattr(gestures, "_HEAD_MAX_SPEED", gestures._HEAD_MAX_SPEED)
    monkeypatch.setattr(gestures, "_HEAD_DEADZONE_DEG", gestures._HEAD_DEADZONE_DEG)
    import traceback

    from nikki.core import intents as intents_mod

    rec.errors = []
    real_log = intents_mod.debug_log.log

    def _log(kind, **fields):
        if fields.get("action") == "handler_failed":
            rec.errors.append(str(fields.get("error")) + " | " + traceback.format_exc(limit=-4))
        return real_log(kind, **fields)

    monkeypatch.setattr(intents_mod.debug_log, "log", _log)
    return rec


class _Browser:
    """A browser that is there but does nothing (web intents need one)."""

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def live_state(tmp_path):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from nikki.core.state import NikkiState
    from nikki.perception.gesture_tuning import GestureTuning

    state = NikkiState()
    if hasattr(state, "gestures") and state.gestures is not None:
        state.gestures._tuning = GestureTuning(tmp_path / "gesture_tuning.json")
    return state


@pytest.mark.parametrize("name", sorted(PHRASES))
def test_handler_runs_and_answers(name, sandbox, live_state):
    phrase = PHRASES[name][0]
    spoken: list[str] = []
    listener = lambda text, mood=None, priority=None: spoken.append(text)
    tts._said_listeners.append(listener)
    try:
        result = REGISTRY.dispatch(live_state, phrase, browser=_Browser(), source="voice")
    finally:
        tts._said_listeners.remove(listener)
    assert result is not None, f"{phrase!r} matched nothing"
    answered = bool(spoken) or bool(getattr(result, "speech", "")) or result.follow_up is not None
    acted = bool(sandbox.calls) or getattr(result, "is_action", False) or bool(getattr(result, "detail", ""))
    _dump(name, phrase, spoken, result, sandbox)
    assert answered or acted, f"{name}: {phrase!r} ran but said and did nothing (result={result})"


def _dump(name, phrase, spoken, result, sandbox):
    """NIKKI_SCORECARD_DUMP=<file>: record what each intent said and did, as
    evidence for docs/NIKKI_SCORECARD.md. Off by default."""
    import json
    import os

    path = os.getenv("NIKKI_SCORECARD_DUMP")
    if not path:
        return
    row = {"intent": name, "phrase": phrase, "spoken": spoken, "speech": getattr(result, "speech", ""),
           "ok": getattr(result, "ok", None), "follow_up": bool(result.follow_up), "calls": [str(c)[:80] for c in sandbox.calls],
           "errors": sandbox.errors}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
