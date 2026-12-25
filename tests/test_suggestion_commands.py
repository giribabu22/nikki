"""P7.3/P7.5: stop / resume / report commands and "why did you suggest that"."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from nikki.ai.agenda import Agenda
from nikki.automation import commands
from nikki.core import speech_arbiter
from nikki.core.bus import EventBus
from nikki.core.orchestrator import CompanionOrchestrator
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.mind import suggestions, triggers
from nikki.mind.suggestions import Suggestion, SuggestionLog
from tests.test_speech_arbiter import _assert_one_sentence, _disable_real_tts

T = 1_000_000.0
H = 3600.0


@pytest.fixture
def run(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    log = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    state = SimpleNamespace(muted=False, bus=None, suggestions=log, agenda=Agenda())

    def go(text):
        commands.handle(text, None, state)
        return said[-1]

    go.state, go.log = state, log
    return go


def _shown(log, kind, now, outcome=None):
    sid = log.record_proposed(Suggestion(kind, "x", 0.5, ("e",)), now)
    log.mark_shown(sid, now + 1)
    if outcome:
        log.record_outcome(sid, outcome)
    return sid


def test_stop_suggesting_that_mutes_the_last_shown_kind_for_a_week(run):
    assert run("stop suggesting that") == "I haven't suggested anything yet that I could stop."
    _shown(run.log, "focus_offer", T - 40 * H)
    _shown(run.log, "debug_offer", T - 30 * H)
    assert run("stop suggesting that") == "Okay, no more debug offer suggestions for a week."
    import time

    assert run.log.blocked("debug_offer", time.time() + 6 * 86400) == "muted_kind"
    assert run.log.blocked("focus_offer", time.time() + 6 * 86400) != "muted_kind"
    assert "no more debug offer" in run("don't suggest that again")


def test_stop_all_and_resume(run):
    assert "stop making suggestions" in run("stop all suggestions")
    assert run.log.blocked("debug_offer", T) == "muted"
    assert "again" in run("resume suggestions")
    assert run.log.blocked("debug_offer", T) is None


def test_stop_all_survives_a_restart(run, tmp_path):
    run("stop all suggestions")
    again = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    assert again.blocked("debug_offer", T) == "muted"


def test_helpfulness_report_in_words(run):
    assert run("how helpful are your suggestions") == "I haven't made any suggestions in the last month."
    import time

    now = time.time() - 3600
    _shown(run.log, "focus_offer", now - 3 * H, "accepted")
    _shown(run.log, "focus_offer", now - 2 * H, "dismissed")
    _shown(run.log, "focus_offer", now - H, "accepted")
    _shown(run.log, "debug_offer", now, "ignored")
    assert run("how helpful are your suggestions") == (
        "In the last month, focus offer: 3 made, 2 taken, 1 declined; debug offer: 1 made, 1 ignored.")


def test_describe_report_edge_cases():
    assert suggestions.describe_report({}) == "I haven't made any suggestions in the last month."
    waiting = {"focus_offer": {"shown": 1, "accepted": 0, "dismissed": 0, "snoozed": 1, "ignored": 0, "waiting": 0}}
    assert suggestions.describe_report(waiting) == "In the last month, focus offer: 1 made, 1 put off."


def test_why_did_you_suggest_that_gives_the_evidence_in_one_sentence(monkeypatch, tmp_path):
    spoken = _disable_real_tts(monkeypatch)
    state = NikkiState()
    state.suggestions = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    orch = CompanionOrchestrator(state=state, bus=EventBus())
    state.orchestrator = orch
    try:
        sit = SimpleNamespace(focus_state="switching", observed=("switched apps about 15 times an hour lately",),
                              stuck_signals=(), project=None)
        state.situation = sit
        chosen = triggers.run_tick(state, datetime(2026, 11, 12, 11, 0))
        assert chosen.kind == "focus_offer"
        proposal = state.agenda.pending(datetime(2026, 11, 12, 11, 0).timestamp())[0]
        cause = speech_arbiter.agenda_cause([proposal], proposal.created_at + 1.0)
        orch.arbiter.evaluate(
            speech_arbiter.SpeechRequest(kind="reply", text=proposal.text, source=proposal.source, cause=cause),
            speech_arbiter.SpeechSignals(),
        )
        tts.perform(proposal.text, None)
        commands.handle("why did you suggest that", browser=None, state=state)
        answer = spoken[-1]
        _assert_one_sentence(answer)
        assert "switched apps about 15 times an hour lately" in answer and answer.lower().startswith("i suggested that because")
    finally:
        orch.close()
