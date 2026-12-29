"""Tests for what commands.handle() announces on the bus (M1): user_said for
every utterance, action_done for actions with a lasting effect, and game
names on game_win/game_loss -- the events the session journal records."""
from types import SimpleNamespace

import pytest

from nikki.automation import commands


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))

    def named(self, name):
        return [payload for event, payload in self.events if event == name]


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "perform", lambda *_a, **_k: None)
    bus = _Bus()
    added = []
    state = SimpleNamespace(
        muted=False,
        bus=bus,
        level_meter=None,
        reminders=SimpleNamespace(add=lambda what, due: added.append(what)),
        affection=SimpleNamespace(record=lambda *_a, **_k: None, unlocked_for=lambda _tier: True),
    )
    return state, bus, added


def test_every_utterance_publishes_user_said(setup):
    state, bus, _ = setup
    commands.handle("what time is it", None, state)
    assert bus.named("user_said") == [{"text": "what time is it"}]


def test_plain_lookup_is_not_an_action(setup):
    state, bus, _ = setup
    commands.handle("what time is it", None, state)
    assert bus.named("action_done") == []


def test_setting_a_reminder_is_announced(setup):
    state, bus, added = setup
    commands.handle("remind me in 10 minutes to stretch", None, state)
    assert added == ["stretch"]
    assert bus.named("action_done") == [{"intent": "set_reminder", "detail": "stretch", "ok": True}]


def test_opening_an_app_is_announced_only_once_its_window_is_seen(setup, monkeypatch, engine):
    from nikki.agent.agent_common import AgentError

    state, bus, _ = setup
    spoken = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: spoken.append(text))
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda _t: False)
    windows = []
    window = {"hwnd": 7, "pid": 70, "title": "New Tab - Google Chrome", "process": "chrome", "process_name": "chrome.exe"}
    engine.list_windows = lambda *a, **k: {"windows": list(windows), "count": len(windows)}
    engine.open_app = lambda app, **_kw: windows.append(window) or {"sent": True, "verified": False, "app": app}
    commands.handle("open chrome", None, state)
    assert [(e["intent"].lower(), e["ok"]) for e in bus.named("action_done")] == [("open_app", True)]

    def missing(app, **_kw):
        raise AgentError("target_not_found", "No exact installed application match.")

    engine.open_app = missing
    commands.handle("open notepad", None, state)
    assert "couldn't find an installed app" in spoken[-1]
    assert len(bus.named("action_done")) == 1


def test_game_results_carry_the_game_name(setup, monkeypatch):
    state, bus, _ = setup
    monkeypatch.setattr(commands.games, "trivia", lambda *_a, **_k: 2)
    monkeypatch.setattr(commands.games, "word_guess", lambda *_a, **_k: False)
    commands.handle("play trivia", None, state)
    commands.handle("word guess", None, state)
    assert bus.named("game_win") == [{"game": "trivia"}]
    assert bus.named("game_loss") == [{"game": "word guess"}]


def test_say_speaks_through_the_orchestrator_when_state_has_one():
    from types import SimpleNamespace

    calls = []
    state = SimpleNamespace(orchestrator=SimpleNamespace(
        say=lambda text, **kw: calls.append(("say", text, kw)),
        perform=lambda text, emotion, **kw: calls.append(("perform", text, emotion, kw)),
    ))

    commands._say(state, "Plain line")
    commands._say(state, "I'm back, Boss.", "happy")

    assert calls == [("say", "Plain line", {}), ("perform", "I'm back, Boss.", "happy", {})]


def test_say_falls_back_to_plain_tts_without_an_orchestrator(monkeypatch):
    from types import SimpleNamespace

    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text: said.append(("say", text)))
    monkeypatch.setattr(commands.tts, "perform", lambda text, emotion: said.append(("perform", text, emotion)))
    state = SimpleNamespace()

    commands._say(state, "Plain line")
    commands._say(state, "I'm back, Boss.", "happy")

    assert said == [("say", "Plain line"), ("perform", "I'm back, Boss.", "happy")]
