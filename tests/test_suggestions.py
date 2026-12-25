"""P7.1: the suggestion log, outcomes and restraint rules."""
from datetime import datetime

import pytest

from nikki.ai import threads
from nikki.core.bus import EventBus
from nikki.mind import suggestions
from nikki.mind.suggestions import Suggestion, SuggestionLog

T = 1_000_000.0
H = 3600.0


@pytest.fixture
def log(tmp_path):
    return SuggestionLog(tmp_path / "s.jsonl", tmp_path / "state.json")


def _offer(log, kind="focus_offer", now=T, outcome=None, shown=True, key=None):
    sid = log.record_proposed(Suggestion(kind, "x", 0.5, ("evidence",), key=key), now)
    if shown:
        log.mark_shown(sid, now + 5)
    if outcome:
        log.record_outcome(sid, outcome)
    return sid


def test_outcome_mapping():
    answers = ("yes", "done", "no", "cancelled", "later", "snooze", "expired", "ignored", "???", None)
    assert [suggestions.outcome_for(a) for a in answers] == [
        "accepted", "accepted", "dismissed", "dismissed", "snoozed", "snoozed", "ignored", "ignored", "ignored", "ignored"]


def test_thread_closed_records_the_outcome_via_context(log):
    bus = EventBus()
    log.subscribe_to(bus)
    sid = _offer(log)
    bus.publish("thread_closed", thread="suggestion", outcome="no", context={"suggestion": sid})
    assert log.get(sid)["outcome"] == "dismissed"
    bus.publish("thread_closed", thread="suggestion", outcome="yes", context={"suggestion": sid})
    assert log.get(sid)["outcome"] == "dismissed"
    bus.publish("thread_closed", thread="break_offer", outcome="yes")
    other = _offer(log, "break_offer", T + 10 * H)
    bus.publish("thread_closed", thread="break_offer", outcome="yes", context={"suggestion": other})
    assert log.get(other)["outcome"] == "accepted"


def test_real_thread_store_carries_the_suggestion_context(log):
    bus = EventBus()
    log.subscribe_to(bus)
    store = threads.ThreadStore()
    store.attach_bus(bus)
    sid = _offer(log)
    thread = store.open(threads.SUGGESTION, "Want a break?", {"suggestion": sid}, now=T)
    assert store.take(now=T + 1) is thread
    store.finish(thread, "yes")
    assert log.get(sid)["outcome"] == "accepted"
    sid2 = _offer(log, "debug_offer", T + 20 * H)
    store.open(threads.SUGGESTION, "q", {"suggestion": sid2}, now=T)
    assert store.active(now=T + 10_000) is None
    assert log.get(sid2)["outcome"] == "ignored"


def test_threads_without_context_publish_exactly_what_they_always_did():
    events = []
    bus = EventBus()
    bus.subscribe("thread_closed", lambda **kw: events.append(kw))
    store = threads.ThreadStore()
    store.attach_bus(bus)
    store.finish(store.open(threads.BREAK_OFFER, "q", now=T), "yes")
    assert events == [{"thread": "break_offer", "outcome": "yes"}]


def test_sweep_marks_unshown_expired_and_long_unanswered(log):
    never = _offer(log, "debug_offer", T, shown=False)
    stale = _offer(log, "focus_offer", T)
    fresh = _offer(log, "milestone_nudge", T + 2 * H)
    assert log.sweep(T + 25 * 60) == 1 and log.get(never)["outcome"] == "not_shown"
    assert log.sweep(T + 2 * H) == 1 and log.get(stale)["outcome"] == "ignored"
    assert log.get(fresh)["outcome"] is None


def test_two_dismissals_block_a_kind_for_a_day_three_for_three(log):
    _offer(log, "focus_offer", T, "dismissed")
    assert log.blocked("focus_offer", T + 5 * H) is None
    _offer(log, "focus_offer", T + 5 * H, "ignored")
    assert log.blocked("focus_offer", T + 20 * H) == "restraint"
    assert log.blocked("focus_offer", T + 30 * H) is None
    _offer(log, "focus_offer", T + 30 * H, "dismissed")
    assert log.blocked("focus_offer", T + 90 * H) == "restraint"
    assert log.blocked("focus_offer", T + 110 * H) is None


def test_an_accept_resets_the_streak_and_snooze_is_neutral(log):
    _offer(log, "focus_offer", T, "dismissed")
    _offer(log, "focus_offer", T + 5 * H, "dismissed")
    _offer(log, "focus_offer", T + 40 * H, "accepted")
    assert log.blocked("focus_offer", T + 50 * H) is None
    _offer(log, "focus_offer", T + 50 * H, "dismissed")
    _offer(log, "focus_offer", T + 55 * H, "snoozed")
    assert log.blocked("focus_offer", T + 60 * H) is None


def test_gaps_global_per_kind_and_per_key(log):
    _offer(log, "debug_offer", T, "accepted")
    assert log.blocked("focus_offer", T + 10 * 60) == "global_gap"
    assert log.blocked("focus_offer", T + 30 * 60) is None
    assert log.blocked("debug_offer", T + 5 * H) == "kind_gap"
    assert log.blocked("debug_offer", T + 13 * H) is None
    assert log.blocked("debug_offer", T + 5 * H, speech_factor=0.5) == "kind_gap"
    _offer(log, "meeting_prep", T + 20 * H, key="standup@10:00")
    assert log.blocked("meeting_prep", T + 21 * H, key="standup@10:00") == "already_offered"
    assert log.blocked("meeting_prep", T + 21 * H, key="retro@15:00") is None


def test_muting_a_kind_all_suggestions_and_the_env_switch(log, monkeypatch):
    log.mute_kind("focus_offer", T)
    assert log.blocked("focus_offer", T + 6 * 86400) == "muted_kind"
    assert log.blocked("focus_offer", T + 8 * 86400) is None
    log.set_muted_all(True)
    assert log.blocked("debug_offer", T) == "muted"
    log.set_muted_all(False)
    monkeypatch.setenv("NIKKI_SUGGESTIONS", "false")
    assert log.blocked("debug_offer", T) == "muted"


def test_report_counts_shown_outcomes_per_kind(log):
    _offer(log, "focus_offer", T, "accepted")
    _offer(log, "focus_offer", T + 5 * H, "dismissed")
    _offer(log, "focus_offer", T + 10 * H)
    _offer(log, "debug_offer", T + 15 * H, shown=False)
    report = log.report(30, now=T + 16 * H)
    assert report == {"focus_offer": {"shown": 3, "accepted": 1, "dismissed": 1, "snoozed": 0, "ignored": 0, "waiting": 1}}
    assert log.last_shown_kind() == "focus_offer"


def test_persists_and_forgets(tmp_path):
    a = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    _offer(a, "focus_offer", T, "accepted")
    a.mute_kind("debug_offer", T)
    b = SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json")
    assert b.outcomes("focus_offer") == ["accepted"] and b.blocked("debug_offer", T + 1) == "muted_kind"
    assert b.forget_all() == 1
    assert SuggestionLog(tmp_path / "s.jsonl", tmp_path / "st.json").outcomes("focus_offer") == []
    c = SuggestionLog(tmp_path / "s2.jsonl", tmp_path / "st2.json")
    _offer(c, "focus_offer", datetime.now().timestamp())
    assert c.forget_today() == 1


def test_proactive_workflow_fields_keep_log_privacy_safe(log):
    s = Suggestion(
        "research_offer",
        "Want me to research secret project?",
        0.5,
        ("free window",),
        action_kind="task",
        task_goal="research secret private url",
        task_type="research",
        steps=(("TODO_ADD", "add x"),),
        autonomous=True,
        requires_confirmation=True,
    )
    sid = log.record_proposed(s, T)
    row = log.get(sid)
    assert row["kind"] == "research_offer" and row["evidence"] == "free window"
    assert "task_goal" not in row and "steps" not in row and "secret private url" not in str(row)
    assert suggestions.MIN_GAP_S["research_offer"] == 12 * H
    assert suggestions.MIN_GAP_S["tidy_offer"] == 24 * H
