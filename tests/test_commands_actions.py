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


def test_opening_an_app_reports_success_or_failure(setup, monkeypatch):
    state, bus, _ = setup
    monkeypatch.setattr(commands.app_launcher, "open_common_folder", lambda _t: False)
    monkeypatch.setattr(commands.app_launcher, "open_app", lambda target: target == "chrome")
    commands.handle("open chrome", None, state)
    commands.handle("open nonexistentapp", None, state)
    assert bus.named("action_done") == [
        {"intent": "open_app", "detail": "chrome", "ok": True},
        {"intent": "open_app", "detail": "nonexistentapp", "ok": False},
    ]


def test_game_results_carry_the_game_name(setup, monkeypatch):
    state, bus, _ = setup
    monkeypatch.setattr(commands.games, "trivia", lambda *_a, **_k: 2)  # 2 correct -> a win
    monkeypatch.setattr(commands.games, "word_guess", lambda *_a, **_k: False)
    commands.handle("play trivia", None, state)
    commands.handle("word guess", None, state)
    assert bus.named("game_win") == [{"game": "trivia"}]
    assert bus.named("game_loss") == [{"game": "word guess"}]
