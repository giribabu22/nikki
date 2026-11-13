"""Routing quality: a labelled phrase set the router must get right, plus the
behaviours behind the fixes it drove (timer, 'please open chrome', stop the
music). See nikki/automation/routing_eval.py."""
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.automation import commands, routing_eval
from nikki.automation.route_preview import preview
from nikki.core.intents import REGISTRY

CASES = Path(__file__).parent / "fixtures" / "routing_cases.jsonl"


def test_every_labelled_phrase_routes_correctly():
    results = routing_eval.evaluate(routing_eval.load_cases(CASES))
    wrong = [r for r in results if not r.ok]
    assert not wrong, routing_eval.summary(results)


def test_without_an_ai_brain_commands_still_resolve_to_the_same_intents():
    """The deterministic fast path must not depend on the model being up."""
    for text, intent in [("check the weather", "WEATHER_CURRENT"), ("stop the music", "STOP_MUSIC"),
                         ("set a timer for ten minutes", "TIMER_SET"), ("open notepad", "OPEN_APP")]:
        route = preview(text, ai=False)
        assert (route.stage, route.detail) == ("intent", intent), text


@pytest.mark.parametrize("text", ["please", "yes please", "please do", "yes"])
def test_a_bare_please_is_still_a_yes(text):
    assert REGISTRY.match(text)[0].name == "CONFIRM"


def test_a_request_containing_please_is_not_a_yes():
    assert REGISTRY.match("please open chrome")[0].name == "OPEN_APP"


@pytest.fixture
def timer_state(monkeypatch):
    said, added = [], []
    monkeypatch.setattr(commands.tts, "say", lambda text, *_a, **_k: said.append(text))
    monkeypatch.setattr(commands, "_action_done", lambda *_a, **_k: None)
    state = SimpleNamespace(reminders=SimpleNamespace(add=lambda what, due: added.append((what, due))))
    return state, said, added


def test_timer_sets_a_reminder_and_says_how_long(timer_state):
    state, said, added = timer_state
    REGISTRY.dispatch(state, "set a timer for ten minutes", source="test")
    assert added == [("your timer is up", timedelta(minutes=10))]
    assert said == ["Timer set for 10 minutes."]


def test_short_timer_is_spoken_in_seconds(timer_state):
    state, said, added = timer_state
    REGISTRY.dispatch(state, "set a timer for 30 seconds", source="test")
    assert added[0][1] == timedelta(seconds=30)
    assert said == ["Timer set for 30 seconds."]


def test_timer_without_a_duration_asks_instead_of_guessing(timer_state):
    state, said, added = timer_state
    assert preview("set a timer").stage != "intent" or REGISTRY.match("set a timer")[0].name != "TIMER_SET"
    assert not added
