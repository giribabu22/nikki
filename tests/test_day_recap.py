from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai.session_journal import SessionJournal
from nikki.automation import commands
from nikki.core.intents import REGISTRY
from nikki.interaction import tts
from nikki.mind import day_recap, situation
from nikki.mind.digests import DigestStore

DAY = date(2026, 11, 12)
NOON = datetime(2026, 11, 12, 12, 0).timestamp()


def _at(hh, mm=0, day=DAY):
    return datetime.combine(day, datetime.min.time()).timestamp() + hh * 3600 + mm * 60


def _journal(tmp_path):
    j = SessionJournal(directory=tmp_path / "journal", now=NOON)
    j.record("context", "focused vs code", {"app": "vs code", "project": "nikki"}, now=_at(9))
    j.record("context", "focused chrome", {"app": "chrome"}, now=_at(10, 0))
    j.record("context", "focused vs code", {"app": "vs code", "project": "nikki-sim"}, now=_at(10, 20))
    j.record("action", "plan", {"intent": "plan_today", "detail": "finish the recap."}, now=_at(9, 1))
    j.record("action", "open", {"intent": "open_app", "detail": "Slack."}, now=_at(11))
    j.record("action", "open", {"intent": "open_app", "detail": "slack"}, now=_at(11, 1))
    j.record("action", "music", {"intent": "play_music", "detail": ""}, now=_at(11, 2))
    j.record("action", "notes", {"intent": "planner_list_notes", "detail": "show my notes"}, now=_at(11, 3))
    j.record("action", "fail", {"intent": "open_app", "detail": "Ghost", "ok": False}, now=_at(11, 4))
    return j


class _Notes:
    def __init__(self, items):
        self.items = items

    def list_items(self):
        return list(self.items)


def _state(tmp_path, notes=()):
    digests = DigestStore(tmp_path / "digests")
    digests.add_accomplishment("the ONNX recall", now=_at(11, 30))
    return SimpleNamespace(journal=_journal(tmp_path), digests=digests, notes=_Notes(list(notes)))


def test_gather_counts_projects_apps_actions_plan_and_what_is_open_now(tmp_path):
    facts = day_recap.gather(_state(tmp_path), DAY, now=_at(12))
    assert {k: round(v) for k, v in facts.project_minutes.items()} == {"nikki": 60, "nikki-sim": 100}
    assert {k: round(v) for k, v in facts.app_minutes.items()} == {"vs code": 160, "chrome": 20}
    assert facts.plan == "finish the recap"
    assert facts.did_with_me == ["opened Slack", "played music"]
    assert facts.other_actions == 1
    assert facts.accomplishments == ["the ONNX recall"]
    assert (facts.now_app, facts.now_project) == ("vs code", "nikki-sim")


def test_notes_and_todos_are_counted_on_their_own_day(tmp_path):
    today, other = "2026-11-12T10:00:00", "2026-11-10T10:00:00"
    notes = [
        {"kind": "note", "text": "ask Ravi about the API", "created_at": today},
        {"kind": "note", "text": "old idea", "created_at": other},
        {"kind": "todo", "text": "write tests", "created_at": today, "done": False},
        {"kind": "todo", "text": "fix login", "created_at": other, "done": True, "done_at": today},
    ]
    facts = day_recap.gather(_state(tmp_path, notes), DAY, now=_at(12))
    assert facts.notes == ["ask Ravi about the API"]
    assert facts.todos_added == 1
    assert facts.todos_done == ["fix login"]


def test_describe_reads_like_a_day(tmp_path):
    facts = day_recap.gather(_state(tmp_path), DAY, now=_at(12))
    text = day_recap.describe(facts, today=DAY)
    assert text.startswith("Today you've worked about 1.5 hours on nikki-sim and about 1 hour on nikki.")
    assert "By app: about 2.5 hours in VS Code and about 20 minutes in Chrome." in text
    assert "Your plan was: finish the recap." in text
    assert "Together we opened Slack, played music and did one other thing." in text
    assert "You finished the ONNX recall." in text
    assert text.endswith("Right now you're on nikki-sim in VS Code.")


def test_a_few_seconds_in_an_app_is_not_reported_as_five_minutes():
    facts = day_recap.DayFacts(day=DAY, is_today=True, app_minutes={"chrome": 25.0, "kiri-win": 0.25})
    text = day_recap.describe(facts, today=DAY)
    assert "Kiri-win" not in text and "kiri-win" not in text
    assert text == "Today you've spent about 25 minutes in Chrome."


def test_yesterday_is_told_in_the_past_tense():
    facts = day_recap.DayFacts(day=DAY - timedelta(days=1), is_today=False, project_minutes={"nikki": 95.0})
    assert day_recap.describe(facts, today=DAY) == "Yesterday you worked about 1.5 hours on nikki."


def test_an_empty_day_says_so():
    assert day_recap.describe(day_recap.DayFacts(day=DAY, is_today=True), today=DAY) == (
        "I haven't seen any activity today yet."
    )


def test_totals_line_feeds_the_model_as_an_observed_fact(tmp_path):
    facts = day_recap.gather(_state(tmp_path), DAY, now=_at(12))
    line = day_recap.totals_line(facts)
    assert line == ("today so far: about 1.5 hours on nikki-sim, about 1 hour on nikki "
                    "(apps: VS Code about 2.5 hours, Chrome about 20 minutes)")
    lines = situation.model_lines(situation.Situation(observed=("VS Code on nikki",), today=line))
    assert lines["observed"] == ["VS Code on nikki", line]


@pytest.mark.parametrize("said", [
    "what did we work on today",
    "how much time did I spend on each project",
    "summarize my day",
    "what did I do yesterday",
])
def test_the_new_phrasings_reach_the_day_recap(said):
    intent, _ = REGISTRY.match(said)
    assert intent.name == "WHAT_DID_I_DO"


def test_asking_about_yesterday_reads_yesterdays_journal(tmp_path, monkeypatch):
    journal = SessionJournal(directory=tmp_path)
    yesterday = date.today() - timedelta(days=1)
    journal.record("context", "focused vs code", {"app": "vs code", "project": "planzy"}, now=_at(9, day=yesterday))
    journal.record("segment", "screen locked", {}, now=_at(10, 30, day=yesterday))
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    commands.handle("what did I do yesterday", None, SimpleNamespace(muted=False, bus=None, journal=journal))
    assert said[-1] == "Yesterday you worked about 1.5 hours on planzy. By app: about 1.5 hours in VS Code."
