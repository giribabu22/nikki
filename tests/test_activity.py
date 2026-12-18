"""P2.1: activity segments and switch rate from seeded journal entries."""
import time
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
    assert round(segs[0].minutes) == 180


def test_idle_and_lock_pause_the_app_and_coming_back_resumes_it():
    entries = [
        _ctx(0, "vs code", project="nikki"), _seg(50, "went idle"), _seg(60, "back from idle"),
        _seg(120, "screen locked"), _seg(130, "screen unlocked"),
    ]
    segs = activity.segments_from_journal(entries, until=T0 + 140 * 60)
    assert [(s.app, s.project, round(s.minutes)) for s in segs] == [
        ("vs code", "nikki", 50), ("vs code", "nikki", 60), ("vs code", "nikki", 10),
    ]
    assert activity.minutes_by(segs, "project") == {"nikki": 120.0}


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


def _build(offset_min, ok):
    return JournalEntry(T0 + offset_min * 60, "event", "build passed" if ok else "build failed", {})


def test_build_loop_counts_failures_since_last_pass_in_window():
    entries = [_build(0, False), _build(5, True), _build(10, False), _build(15, False), _build(20, False)]
    assert activity.build_loop(entries, 30, T0 + 21 * 60) == 3
    assert activity.build_loop(entries, 8, T0 + 21 * 60) == 2
    assert activity.build_loop(entries + [_build(21, True)], 30, T0 + 22 * 60) == 0


def test_build_events_reach_the_journal_from_the_bus(tmp_path):
    from nikki.ai.session_journal import SessionJournal
    from nikki.core.bus import EventBus

    bus, journal = EventBus(), SessionJournal(directory=tmp_path)
    journal.subscribe_to(bus)
    bus.publish("build_failure")
    bus.publish("build_failure")
    assert activity.build_loop(journal.recent(10), 5, time.time()) == 2


def test_coding_list_is_shared_with_focus_classification():
    from nikki.ai import context, session_journal

    assert session_journal._CODING_APPS is context.CODING_APPS
    for app in ("vs code", "windowsterminal", "pycharm64", "cursor"):
        assert context.classify_focus(app, None, False, False) == "coding"
    assert context.classify_focus("chrome", None, False, False) == "normal"


def test_switch_rate_counts_app_changes_not_resumes():
    entries = [_ctx(0, "vs code"), _ctx(5, "terminal"), _ctx(10, "vs code"), _ctx(15, "chrome")]
    segs = activity.segments_from_journal(entries, until=T0 + 20 * 60)
    assert activity.switch_rate(segs, 20, T0 + 20 * 60) == 9.0
    assert activity.switch_rate(segs[:1], 20, T0 + 5 * 60) == 0.0
