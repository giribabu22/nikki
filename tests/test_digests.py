"""P2.5: permanent daily digests built from the journal."""
from datetime import datetime, timedelta

from nikki.ai.session_journal import SessionJournal
from nikki.mind.digests import DigestStore, build_digest

NOON = datetime(2026, 11, 12, 12, 0).timestamp()
DAY = datetime(2026, 11, 12).date()
YESTERDAY = DAY - timedelta(days=1)


def _journal(tmp_path, *, day_offset=0):
    j = SessionJournal(directory=tmp_path / "journal", now=NOON)
    base = NOON + day_offset * 86400
    j.record("context", "focused vs code", {"app": "vs code", "project": "nikki"}, now=base - 3600)
    j.record("context", "focused chrome", {"app": "chrome"}, now=base - 2400)
    j.record("context", "focused vs code", {"app": "vs code", "project": "nikki"}, now=base - 1800)
    j.record("user_said", "hello", {}, now=base - 1700)
    j.record("segment", "screen locked", {}, now=base - 600)
    return j


def test_build_digest_counts_minutes_projects_and_switches(tmp_path):
    digest = build_digest(_journal(tmp_path), DAY, now=NOON)
    assert digest["app_minutes"] == {"vs code": 40.0, "chrome": 10.0}
    assert digest["project_minutes"] == {"nikki": 40.0}
    assert digest["segments"] == 3 and digest["switches"] == 2
    assert digest["exchanges"] == 1


def test_no_entries_means_no_digest(tmp_path):
    assert build_digest(SessionJournal(directory=tmp_path / "j", now=NOON), DAY, now=NOON) is None


def test_refresh_writes_today_and_finalises_yesterday_once(tmp_path):
    j = _journal(tmp_path, day_offset=-1)
    store = DigestStore(tmp_path / "digests")
    store.refresh(j, now=NOON)
    assert store.days() == [YESTERDAY]
    first = store.load(YESTERDAY)
    j.record("user_said", "late", {}, now=NOON - 86400 + 60)
    store.refresh(j, now=NOON)
    assert store.load(YESTERDAY) == first


def test_rewrite_keeps_confirmed_accomplishments(tmp_path):
    j = _journal(tmp_path)
    store = DigestStore(tmp_path / "digests")
    store.refresh(j, now=NOON)
    digest = store.load(DAY)
    digest["accomplishments"] = ["finished P2.1"]
    store.save(digest)
    store.refresh(j, now=NOON + 60)
    assert store.load(DAY)["accomplishments"] == ["finished P2.1"]


def test_forget_today_and_all_and_journal_prune_leaves_digests(tmp_path):
    j = _journal(tmp_path, day_offset=-1)
    store = DigestStore(tmp_path / "digests")
    store.refresh(j, now=NOON)
    j.prune_old(now=NOON + 40 * 86400)
    assert store.load(YESTERDAY) is not None
    j2 = _journal(tmp_path)
    store.refresh(j2, now=NOON)
    assert store.forget_today(now=NOON) == 1
    assert store.days() == [YESTERDAY]
    assert store.forget_all() == 1 and store.days() == []


def test_tough_day_matches_user_expressed_social_cues(tmp_path):
    import pytest

    for cause in ("user_expressed_sad", "user_expressed_tired", "user_expressed_stressed", "user_expressed_frustrated"):
        j = SessionJournal(directory=tmp_path / cause, now=NOON)
        j.record("feeling", f"user sounded {cause}", {"mood": "nervous", "cause": cause}, now=NOON - 600)
        digest = build_digest(j, DAY, now=NOON)
        assert digest is not None and digest["tough_day"] is True


def test_refresh_with_include_activity_false_gates_minutes_only(tmp_path):
    j = _journal(tmp_path)
    j.record("action", "plan", {"intent": "plan_today", "detail": "ship tests"}, now=NOON - 1200)
    j.record("feeling", "user expressed tired", {"mood": "sleepy", "cause": "user_expressed_tired"}, now=NOON - 900)
    j.record("event", "meeting started: standup", {}, now=NOON - 800)
    j.record("action", "reminder done", {"intent": "reminder_done", "detail": "water"}, now=NOON - 700)
    j.record("episode", "interview ended", {"event": "interview_ended", "topic": "dsa", "score": 80}, now=NOON - 600)

    store = DigestStore(tmp_path / "digests")
    store.add_accomplishment("finished triage", now=NOON)
    store.refresh(j, now=NOON, include_activity=False)
    digest = store.load(DAY)
    assert digest is not None
    assert digest["app_minutes"] == {}
    assert digest["project_minutes"] == {}
    assert digest["coding_minutes"] == 0.0
    assert digest["plan"] == "ship tests"
    assert digest["tough_day"] is True
    assert digest["meetings"] == ["standup"]
    assert digest["interviews"] == [{"topic": "dsa", "score": 80}]
    assert digest["reminders_done"] == ["water"]
    assert digest["exchanges"] == 1
    assert digest["accomplishments"] == ["finished triage"]
