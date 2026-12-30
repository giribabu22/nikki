"""P6-R6 remediation: regression tests for defects found in final validation."""
import logging
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from nikki.agent import shell
from nikki.ai import intelligence, local_brain, threads
from nikki.companion import gold_opportunity
from nikki.core import orchestrator, permissions
from nikki.core.lifecycle import State, lifecycle
from nikki.interaction import tts
from nikki.mind import triggers
from nikki.ai.agenda import Agenda


@pytest.mark.parametrize("cmd", [
    r"Remove-Item -Recurse -Force C:\Users",
    r"Remove-Item -Recurse -Force C:\Users\someone",
    r"Remove-Item -Recurse -Force 'C:\Users\someone\'",
    r"Remove-Item -Recurse ~",
    r"Remove-Item -Recurse $HOME\*",
    r"Remove-Item -Recurse $env:USERPROFILE",
    r"rm -r -fo $HOME",
    r"del /s /q %USERPROFILE%\*",
    r"rd /s /q C:\Users\someone",
    r'Remove-Item -Recurse "C:\Program Files"',
    r'Remove-Item -Recurse "C:\Program Files (x86)"',
    r"echo hi; Remove-Item -Recurse -Force C:/Users/someone",
])
def test_s2_recursive_delete_of_a_user_or_program_root_is_forbidden(cmd):
    assert shell.classify_shell_command(cmd) == "forbidden"


@pytest.mark.parametrize("cmd,expected", [
    (r"Remove-Item -Recurse -Force C:\Users\someone\proj\build", "system"),
    (r"Remove-Item .\build -Recurse", "system"),
    ("rm ~/notes.txt", "system"),
    (r"Get-ChildItem C:\Users", "read"),
    (r"dir C:\Program Files", "read"),
])
def test_s2_subfolder_deletes_stay_approval_gated_and_reads_stay_reads(cmd, expected):
    assert shell.classify_shell_command(cmd) == expected


def test_s4_a_failing_revoke_listener_is_logged_and_the_rest_still_run(monkeypatch, caplog):
    seen = []

    def broken(_revoked):
        raise RuntimeError("listener broke")

    monkeypatch.setattr(permissions, "_revoke_listeners", [broken, seen.append])
    with caplog.at_level(logging.WARNING, logger=permissions.__name__):
        permissions._notify_revoked(["shell"])
    assert seen == [["shell"]]
    assert any("revoke listener" in r.getMessage() and r.exc_info for r in caplog.records)


class _ExitedProcess:
    def poll(self):
        return 1


@pytest.fixture
def brain_enabled(monkeypatch):
    monkeypatch.setattr(local_brain, "enabled", lambda: True)
    monkeypatch.setattr(local_brain, "_process", None)
    local_brain._ready.clear()
    before = lifecycle.get("local_model").state
    lifecycle.set("local_model", State.INITIALIZING)
    yield
    lifecycle.set("local_model", before)


def _state():
    return SimpleNamespace(bus=SimpleNamespace(publish=lambda *a, **k: None))


@pytest.mark.usefixtures("brain_enabled")
def test_f04_a_starting_brain_still_says_it_is_warming_up():
    assert local_brain.failed() is False
    speech = intelligence.honest_offline_response(_state()).speech
    assert speech in intelligence._OFFLINE_STARTING_LINES


@pytest.mark.usefixtures("brain_enabled")
def test_f04_a_brain_whose_start_failed_is_not_reported_as_initializing():
    lifecycle.set("local_model", State.FAILED)
    assert local_brain.failed() is True
    speech = intelligence.honest_offline_response(_state()).speech
    assert speech in intelligence._OFFLINE_FAILED_LINES
    assert "initializing" not in speech.lower() and "warming" not in speech.lower()


@pytest.mark.usefixtures("brain_enabled")
def test_f04_a_brain_process_that_exited_is_reported_as_failed(monkeypatch):
    monkeypatch.setattr(local_brain, "_process", _ExitedProcess())
    assert local_brain.failed() is True
    assert intelligence.honest_offline_response(_state()).speech in intelligence._OFFLINE_FAILED_LINES


def test_f04_a_disabled_brain_is_never_called_failed(monkeypatch):
    monkeypatch.setattr(local_brain, "enabled", lambda: False)
    assert local_brain.failed() is False


def test_f06_no_voice_is_claimed_without_an_audio_output_module(monkeypatch):
    monkeypatch.setattr(tts, "_LIGHT_VOICE", True)
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    assert tts.voice_available() is False


def test_f06_a_voice_with_an_output_module_is_available(monkeypatch):
    monkeypatch.setattr(tts, "_LIGHT_VOICE", True)
    monkeypatch.setattr(tts, "_playback_available", lambda: True)
    assert tts.voice_available() is True


@pytest.fixture
def placeholder_gold(monkeypatch, network_lookup_permission):
    monkeypatch.setattr(gold_opportunity, "fetch_live_hyderabad_gold_price", lambda **_k: None)


@pytest.mark.usefixtures("placeholder_gold")
def test_f05_a_placeholder_price_gets_no_buy_score_or_advice():
    summary = gold_opportunity.gold_opportunity_summary_text()
    assert "placeholder" in summary and gold_opportunity.PLACEHOLDER_NOTE in summary
    for claim in ("Smart Buy Score", "30-day low", "dropped", "buying alerts", gold_opportunity.SIMULATION_NOTE):
        assert claim not in summary


@pytest.mark.usefixtures("placeholder_gold")
def test_f05_a_placeholder_cost_estimate_says_it_uses_the_placeholder():
    summary = gold_opportunity.gold_opportunity_summary_text(weight_grams=8.0, carat="22k")
    assert "At that placeholder rate, 8g of 22K jewellery" in summary
    assert "Smart Buy Score" not in summary


@pytest.mark.usefixtures("placeholder_gold")
def test_f05_the_watcher_raises_no_buy_alert_from_a_placeholder_price():
    published, called = [], []
    watcher = gold_opportunity.GoldWatcher(
        bus=SimpleNamespace(publish=lambda *a, **k: published.append(a)),
        target_price=10_000_000.0,
        on_alert_callback=lambda *a: called.append(a),
    )
    analysis = watcher.check_now()
    assert analysis["price_is_live"] is False and analysis["has_active_alerts"] is True
    assert published == [] and called == []


def test_f05_the_watcher_still_alerts_on_a_live_price(monkeypatch):
    monkeypatch.setattr(gold_opportunity, "fetch_live_hyderabad_gold_price", lambda **_k: 8000.0)
    published = []
    watcher = gold_opportunity.GoldWatcher(
        bus=SimpleNamespace(publish=lambda *a, **k: published.append(a)), target_price=10_000_000.0
    )
    assert watcher.check_now()["price_is_live"] is True
    assert published and published[0][0] == "gold_alert"


_NIGHT = datetime(2026, 12, 24, 3, 0).timestamp()


@pytest.fixture
def at_night(monkeypatch):
    monkeypatch.setattr(time, "time", lambda: _NIGHT)


@pytest.mark.usefixtures("at_night")
@pytest.mark.parametrize("extra", [
    {"muted": True},
    {"meeting": "Standup"},
    {"situation": SimpleNamespace(focus_state="deep")},
    {"availability": SimpleNamespace(away=True)},
])
def test_f08_a_cadence_offer_at_night_still_honours_mute_meeting_focus_and_away(extra):
    state = SimpleNamespace(**{"muted": False, "agenda": Agenda(), **extra})
    assert triggers.propose_logged(state, "break_offer", "Break?", 0.6, 1200.0, "work", threads.BREAK_OFFER) is False
    assert state.agenda.pending() == []


@pytest.mark.usefixtures("at_night")
def test_f08_a_cadence_offer_at_night_waits_for_the_end_of_quiet_hours():
    state = SimpleNamespace(muted=False, agenda=Agenda())
    assert triggers.propose_logged(state, "break_offer", "Break?", 0.6, 1200.0, "work", threads.BREAK_OFFER) is False
    assert state.agenda.pending() == []


def test_f08_an_explicit_night_stamp_is_still_held_by_quiet_hours():
    state = SimpleNamespace(muted=False, agenda=Agenda())
    assert triggers.propose_logged(
        state, "break_offer", "Break?", 0.6, 1200.0, "work", threads.BREAK_OFFER, now=_NIGHT
    ) is False
    assert orchestrator.proactive_guards_ok(state, _NIGHT) == (False, "quiet_hours")
    assert orchestrator.proactive_guards_ok(state, _NIGHT, ignore_quiet_hours=True) == (True, "")
