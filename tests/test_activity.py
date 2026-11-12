"""P2.1: activity segments and switch rate from seeded journal entries."""
from nikki.ai.session_journal import JournalEntry, summarize_day
from nikki.mind import activity

T0 = 1_000_000.0


def _ctx(offset_min, app, **extra):
    return JournalEntry(T0 + offset_min * 60, "context", f"focused {app}", {"app": app, **extra})


def _seg(offset_min, what):
    return JournalEntry(T0 + offset_min * 60, "segment", what, {})


def test_stretches_end_at_next_focus_and_lock():
    entries = [_ctx(0, "vs code"), _ctx(20, "chrome"), _seg(30, "screen locked"), _ctx(40, "vs code")]
    segs = activity.segments_from_journal(entries, until=T0 + 50 * 60)
    assert [(s.app, round(s.minutes)) for s in segs] == [("vs code", 20), ("chrome", 10), ("vs code", 10)]


def test_stretch_is_capped_and_open_tail_needs_until():
    entries = [_ctx(0, "vs code")]
    assert activity.segments_from_journal(entries) == []
    segs = activity.segments_from_journal(entries, until=T0 + 5 * 3600)
    assert round(segs[0].minutes) == 30


def test_project_carried_from_context_data():
    segs = activity.segments_from_journal([_ctx(0, "vs code", project="nikki")], until=T0 + 600)
    assert segs[0].project == "nikki"
    assert activity.minutes_by(segs, "project") == {"nikki": 10.0}


def test_minutes_match_summarize_day():
    entries = [_ctx(0, "vs code"), _ctx(12, "chrome"), _seg(20, "went idle"), _ctx(25, "vs code")]
    until = T0 + 40 * 60
    mine = activity.minutes_by(activity.segments_from_journal(entries, until=until))
    theirs = summarize_day(entries, until=until)["app_minutes"]
    assert mine == theirs


def test_switch_rate_counts_app_changes_not_resumes():
    entries = [_ctx(0, "vs code"), _ctx(5, "terminal"), _ctx(10, "vs code"), _ctx(15, "chrome")]
    segs = activity.segments_from_journal(entries, until=T0 + 20 * 60)
    # 3 changes inside 20 minutes -> 9 per hour
    assert activity.switch_rate(segs, 20, T0 + 20 * 60) == 9.0
    assert activity.switch_rate(segs[:1], 20, T0 + 5 * 60) == 0.0
