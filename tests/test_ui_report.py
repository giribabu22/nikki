"""Tests for nikki/ai/ui_report.py (M9 Phase 8 metrics): counted from the
journal entries ui_intents actually writes, with a real SessionJournal."""
import time
from types import SimpleNamespace

import pytest

from nikki.ai import ui_report
from nikki.ai.session_journal import SessionJournal
from nikki.automation import commands, ui_intents
from nikki.automation.ui_automation import UIResult
from nikki.interaction import tts
from nikki.perception.win32_windows import WindowInfo

WIN = WindowInfo(1, "x - Notepad", "notepad.exe", 7, "Notepad", False)


@pytest.fixture
def journal(tmp_path):
    return SessionJournal(tmp_path)  # its own folder: nothing carries over between tests


def _log(journal, intent, ok, verified=False, error=None, ms=500):
    """Write an entry exactly as ui_intents does."""
    state = SimpleNamespace(journal=journal)
    started = time.monotonic() - ms / 1000
    ui_intents._record(state, intent, WIN, UIResult(ok, "", verified, {"error": error} if error else {}),
                       started, "voice")


def test_day_stats_from_recorded_actions(journal):
    _log(journal, "UI_CLICK_CONTROL", True, verified=True, ms=400)
    _log(journal, "UI_CLICK_CONTROL", True, verified=False, ms=600)
    _log(journal, "UI_TYPE_INTO", False, error="has_text", ms=300)
    _log(journal, "UI_CLICK_CONTROL", False, error="destructive", ms=200)
    _log(journal, "UI_CLICK_CONTROL", False, error="timeout", ms=8000)
    _log(journal, "UI_LIST_CONTROLS", True, verified=True, ms=900)
    _log(journal, "UI_READ_CONTROL", False, error="not_found", ms=700)
    journal.record("action", "opened notepad", {"intent": "OPEN_APP"})  # not UI: ignored

    (_, stats), = ui_report.report(journal, days=1)
    assert stats["requests"] == 7
    assert stats["actions"] == 5
    assert (stats["done"], stats["unverified"]) == (1, 1)
    assert stats["refused"] == 2  # has_text + destructive
    assert stats["timeouts"] == 1 and stats["not_found"] == 1
    assert stats["median_ms"] in range(550, 750)
    assert 850 <= stats["p90_ms"] < 8000  # the 900 ms entry (timed off a real clock)


def test_describe_in_plain_words(journal):
    _log(journal, "UI_CLICK_CONTROL", True, verified=True, ms=800)
    _log(journal, "UI_CLICK_CONTROL", True, verified=False, ms=800)
    _log(journal, "UI_CLICK_CONTROL", False, error="window_chrome", ms=800)
    text = ui_report.describe(ui_report.report(journal, days=1))
    assert text.startswith("Inside your apps today: 3 requests, 3 of them clicks or typing.")
    assert "1 worked and I saw the result, 1 I couldn't confirm." in text
    assert "I said no 1 time to keep things safe." in text
    assert "about 0.8 seconds" in text


def test_nothing_yet():
    assert ui_report.describe([]) == "I haven't done anything inside your apps yet."


def test_spoken_report_intent(monkeypatch, journal):
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, **_k: spoken.append(text))
    _log(journal, "UI_LIST_CONTROLS", True, verified=True)
    state = SimpleNamespace(bus=None, threads=None, muted=False, journal=journal)
    commands.handle("inside apps report", None, state)
    assert spoken[-1].startswith("Inside your apps today: 1 request,")
