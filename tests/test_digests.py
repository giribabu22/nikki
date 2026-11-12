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
    j = _journal(tmp_path, day_offset=-1)  # entries land on yesterday
    store = DigestStore(tmp_path / "digests")
    store.refresh(j, now=NOON)
    assert store.days() == [YESTERDAY]
    first = store.load(YESTERDAY)
    j.record("user_said", "late", {}, now=NOON - 86400 + 60)
    store.refresh(j, now=NOON)  # yesterday already final: not rewritten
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
    j.prune_old(now=NOON + 40 * 86400)  # raw journal gone...
    assert store.load(YESTERDAY) is not None  # ...digest stays
    j2 = _journal(tmp_path)
    store.refresh(j2, now=NOON)
    assert store.forget_today(now=NOON) == 1
    assert store.days() == [YESTERDAY]
    assert store.forget_all() == 1 and store.days() == []
