"""Tests for Day 6: Proactive Timing, Focus Restraint, Situation Resume, and Weekly Reflection."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.ai import character_brain, context as context_module, intelligence, llm, threads
from nikki.ai.agenda import Agenda, Availability
from nikki.ai.session_journal import JournalEntry, SessionJournal
from nikki.automation import commands
from nikki.companion import daily
from nikki.core import permissions, speech_arbiter
from nikki.core.bus import EventBus
from nikki.core.speech_arbiter import SpeechArbiter, SpeechRequest, SpeechSignals
from nikki.interaction import tts
from nikki.mind import insights, situation, triggers, work_prefs
from nikki.mind.digests import DigestStore
from nikki.mind.user_goals import GoalStore


def _brain_signals(**overrides) -> character_brain.BrainSignals:
    defaults = dict(
        status="idle",
        dragging=False,
        focus_mode="normal",
        app="vs code",
        affection_level="friend",
        curiosity=90.0,
        last_reaction_at=0.0,
        cooldown_s=60.0,
        now=1000.0,
        roll=0.0,
        current_goal=None,
        app_seen_recently=False,
        in_meeting=False,
        muted=False,
        input_quiet_s=10.0,
        away=False,
        idle=False,
        since_unprompted_s=1e9,
        chatter_ok=True,
        deep_focus=False,
    )
    defaults.update(overrides)
    return character_brain.BrainSignals(**defaults)


# ---------------------------------------------------------------------------
# D6.1: Focus restraint, BrainSignals completeness & intentional silence
# ---------------------------------------------------------------------------


def test_decide_app_focus_respects_explicit_llm_silence_without_canned_fallback(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "is_interactive_busy", lambda: False)

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return '{"should_speak": false, "speech": "", "emotion": null}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    state = SimpleNamespace(mood="content", muted=False, availability=Availability())
    decision = character_brain.decide_app_focus(_brain_signals(app="vs code"), state=state)
    assert decision is None
    assert len(calls) == 1  # no second LLM call, no canned APP_REACTIONS fallback


@pytest.mark.parametrize(
    "field,val",
    [
        ("in_meeting", True),
        ("muted", True),
        ("away", True),
        ("idle", True),
        ("input_quiet_s", 0.3),
        ("deep_focus", True),
    ],
)
def test_decide_app_focus_makes_zero_llm_calls_when_unavailable_or_focused(monkeypatch, field, val):
    calls = []
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "is_interactive_busy", lambda: False)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(1) or '{"should_speak": true, "speech": "hi"}')

    sigs = _brain_signals(**{field: val})
    assert character_brain.decide_app_focus(sigs, state=SimpleNamespace(muted=False)) is None
    assert calls == []


def test_speech_arbiter_holds_non_urgent_in_deep_focus_and_allows_debug_override():
    arb = SpeechArbiter()
    sigs = SpeechSignals(now=100.0, deep_focus=True)

    non_urgent = arb.evaluate(SpeechRequest(kind="agenda", text="Take a break?", source="break_offer", urgency=0.6), sigs)
    assert non_urgent.allow is False
    assert non_urgent.code == "user_focused"

    quip = arb.evaluate(SpeechRequest(kind="quip", text="Nice weather!", source="quip"), sigs)
    assert quip.allow is False
    assert quip.code == "user_focused"

    stuck = arb.evaluate(
        SpeechRequest(kind="agenda", text="Build failed 3 times.", source="debug_offer", urgency=0.5, allow_during_focus=True),
        sigs,
    )
    assert stuck.allow is True


def test_triggers_propose_logged_respects_deep_focus_and_meeting():
    st_deep = SimpleNamespace(
        muted=False,
        agenda=Agenda(),
        situation=SimpleNamespace(focus_state="deep"),
    )
    assert triggers.propose_logged(st_deep, "break_offer", "Break?", 0.6, 1200.0, "work", threads.BREAK_OFFER) is False
    assert st_deep.agenda.pending() == []

    st_meet = SimpleNamespace(muted=False, agenda=Agenda(), meeting="Standup")
    assert triggers.propose_logged(st_meet, "break_offer", "Break?", 0.6, 1200.0, "work", threads.BREAK_OFFER) is False


def test_evaluate_proactive_opportunity_aligns_with_focus_and_typing_checks(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "is_interactive_busy", lambda: False)
    monkeypatch.setattr(llm, "chat", lambda *a, **k: calls.append(1) or '{"should_speak": true, "speech": "hi"}')

    state = SimpleNamespace(muted=False, availability=Availability())
    assert intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "youtube", "focus_mode": "video"}) is None
    assert intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "vs code", "focus_mode": "coding"}) is None
    assert intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "notepad", "input_quiet_s": 0.5}) is None
    assert calls == []


def test_on_app_focused_populates_full_brain_signals(monkeypatch):
    from nikki.ui import bubble as ui

    seen = []
    monkeypatch.setattr(character_brain, "decide_app_focus", lambda sigs, **kw: seen.append(sigs) or None)

    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b._drag_offset = None
    b._personality = SimpleNamespace(app_reaction_cooldown_factor=lambda: 1.0)
    b._last_app_reaction = 0.0
    b._last_ambient_speech_at = 10.0
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode="coding"),
        state=SimpleNamespace(
            affection=SimpleNamespace(level="friend"),
            needs=SimpleNamespace(get=lambda n: 80.0),
            reminders=SimpleNamespace(check_app_trigger=lambda a: []),
            daily_life=SimpleNamespace(current_goal="EXPLORE"),
            availability=SimpleNamespace(away=False, idle=True),
            situation=SimpleNamespace(focus_state="deep"),
            meeting="Sync",
            muted=True,
            agenda=Agenda(),
        ),
    )
    b._on_app_focused(app="vs code")
    assert len(seen) == 1
    sig = seen[0]
    assert sig.in_meeting is True
    assert sig.muted is True
    assert sig.idle is True
    assert sig.away is False
    assert sig.deep_focus is True
    assert isinstance(sig.chatter_ok, bool)


# ---------------------------------------------------------------------------
# D6.2: situation._current across _RESUME & context.snapshot()
# ---------------------------------------------------------------------------


def test_situation_retains_app_project_and_deep_focus_across_lock_and_idle_resume():
    t0 = 1_000_000.0
    entries = [
        JournalEntry(t0, "context", "focused vs code", {"app": "vs code", "project": "nikki"}),
        JournalEntry(t0 + 28 * 60, "segment", "screen locked", {}),
        JournalEntry(t0 + 33 * 60, "segment", "screen unlocked", {}),
        JournalEntry(t0 + 34 * 60, "segment", "went idle", {}),
        JournalEntry(t0 + 35 * 60, "segment", "back from idle", {}),
    ]
    s = situation.assess(entries, t0 + 36 * 60)
    assert s.app == "vs code"
    assert s.project == "nikki"
    assert s.focus_state == "deep"
    assert s.minutes_in_app == pytest.approx(30.0)


def test_context_snapshot_reads_real_journal_and_availability(tmp_path):
    journal = SessionJournal(directory=tmp_path / "j", now=1000.0)
    journal.record("context", "focused vs code", {"app": "vs code"}, now=1000.0)
    avail = Availability()
    avail.idle = True
    state = SimpleNamespace(
        mood="curious",
        meeting="Design Review",
        availability=avail,
        journal=journal,
        daily_life=SimpleNamespace(current_goal="SUPPORT_FOCUS"),
        threads=None,
    )
    snap = context_module.snapshot(state=state, context=None)
    assert snap.in_meeting is True
    assert snap.availability == "in_meeting"
    assert snap.current_goal == "SUPPORT_FOCUS"
    assert len(snap.recent_journal) == 1
    assert snap.recent_journal[0]["summary"] == "focused vs code"

    state_idle = SimpleNamespace(mood="content", meeting=None, availability=avail, journal=journal)
    snap2 = context_module.snapshot(state=state_idle, context=None)
    assert snap2.in_meeting is False
    assert snap2.availability == "idle"


# ---------------------------------------------------------------------------
# D6.3: DailyAnnouncer, SessionTracker & Qt thread marshalling
# ---------------------------------------------------------------------------


def test_daily_announcer_evening_window_daytime_briefing_and_expiry_retry(tmp_path):
    bus = EventBus()
    published = []
    bus.subscribe("morning_briefing_due", lambda **_: published.append("morning"))
    bus.subscribe("evening_recap_due", lambda **_: published.append("evening"))

    ann = daily.DailyAnnouncer(bus=bus, path=tmp_path / "ann.json")
    # Pre-dawn (02:00) must NOT fire evening recap
    ann.check(datetime(2026, 12, 14, 2, 0))
    assert published == []

    # Late morning (11:30) can still propose morning briefing if missed earlier
    agenda = Agenda()
    t1 = datetime(2026, 12, 14, 11, 30)
    ann.check(t1, agenda=agenda)
    assert published == ["morning"]

    # Simulate expiry before delivery -> re-propose on next tick inside window
    agenda.propose("briefing", "Morning!", 0.7, 120.0, now=t1.timestamp())
    ann.check(t1 + timedelta(minutes=1), agenda=agenda)
    assert published == ["morning"]  # still pending in agenda

    ann.check(t1 + timedelta(minutes=3), agenda=agenda)  # expired from agenda
    assert published == ["morning", "morning"]

    # Once delivered, never re-fires the same day
    ann.mark_delivered("briefing", t1)
    ann.check(t1 + timedelta(minutes=30), agenda=agenda)
    assert published == ["morning", "morning"]

    # Evening (20:00) fires evening recap
    ann.check(datetime(2026, 12, 14, 20, 0), agenda=agenda)
    assert published[-1] == "evening"


def test_session_tracker_pauses_when_away_or_idle_persists_and_honors_work_prefs(tmp_path, monkeypatch):
    monkeypatch.setattr(work_prefs, "PREFS_FILE", tmp_path / "wp.json")
    work_prefs.save(work_prefs.WorkPrefs(break_every_min=3), path=tmp_path / "wp.json")

    avail = Availability()
    bus = EventBus()
    breaks = []
    bus.subscribe("break_suggested", lambda minutes=0, **_: breaks.append(minutes))

    path = tmp_path / "sess.json"
    tracker = daily.SessionTracker(
        bus=bus,
        interval_min=90,
        path=path,
        availability=avail,
        factor=1.0,
        respect_work_prefs=True,
    )
    assert tracker.tick() is False  # 1
    assert tracker._ticks == 1

    # Pause while away/locked or idle
    avail.locked = True
    assert tracker.tick() is False
    assert tracker._ticks == 1
    avail.locked = False
    avail.idle = True
    assert tracker.tick() is False
    assert tracker._ticks == 1
    avail.idle = False

    # Persists across restart and clamps cleanly
    reloaded = daily.SessionTracker(
        bus=bus,
        interval_min=90,
        path=path,
        availability=avail,
        factor=1.0,
        respect_work_prefs=True,
    )
    assert reloaded._ticks == 1
    assert reloaded.tick() is False  # 2
    assert reloaded.tick() is True   # 3 (from work_prefs.break_every_min=3)
    assert breaks == [3]


def test_ui_emotion_and_routine_phase_marshal_via_post_to_ui():
    from nikki.ui import bubble as ui

    b = ui.Bubble.__new__(ui.Bubble)
    posted = []
    b._post_to_ui = lambda fn: posted.append(fn) or True
    b.status = "idle"
    b._drag_offset = None
    b._idle_since = 0.0
    b._last_check_at = 0.0
    b._unanswered_checks = 0
    b._os_idle_napping = True
    b._night_sleeping = False
    b._forced_action = None
    b._ambient_gate_open = lambda: True
    b.worker = SimpleNamespace(
        state=SimpleNamespace(
            availability=SimpleNamespace(idle=True, away=False),
            agenda=Agenda(),
            routine=None,
            mood="content",
        )
    )

    b._on_check_on_user_tick()
    assert len(posted) == 1
    # UI state has not mutated on caller thread yet
    assert b._os_idle_napping is True

    b._on_routine_phase_changed(to_phase="evening")
    assert len(posted) == 2


# ---------------------------------------------------------------------------
# D6.4: Enriched weekly insights, weekly_highlights in LLM context, review answers & tidy_offer
# ---------------------------------------------------------------------------


def test_insights_weekly_reports_enriched_stats_with_journal_fallback(tmp_path):
    now = datetime(2026, 12, 13, 19, 0)
    day_ts = datetime(2026, 12, 12, 10, 0).timestamp()
    journal = SessionJournal(directory=tmp_path / "j", now=day_ts)
    journal.record("context", "focused vs code", {"app": "vs code", "project": "nikki"}, now=day_ts)
    journal.record("context", "focused chrome", {"app": "chrome"}, now=day_ts + 40 * 60)
    journal.record("action", "took_break", {"intent": "took_break", "detail": ""}, now=day_ts + 41 * 60)
    journal.record("event", "meeting started: Standup", {"event": "meeting_started"}, now=day_ts + 42 * 60)
    journal.record("episode", "python interview", {"event": "interview_ended", "topic": "python", "score": 88}, now=day_ts + 45 * 60)
    journal.record("feeling", "felt nervous: tired", {"mood": "nervous", "cause": "user_expressed_tired"}, now=day_ts + 50 * 60)

    # Empty DigestStore (e.g. NIKKI_ACTIVITY_INSIGHTS=false / no digests) -> falls back to SessionJournal
    digests = DigestStore(tmp_path / "d")
    s = insights.weekly(digests, None, None, now, journal=journal, water=3)
    assert s["coding_minutes"] == pytest.approx(40.0)
    assert s["breaks"] == 1
    assert s["meetings"] == 1
    assert s["interviews"] == 1
    assert s["tough_days"] == 1
    assert s["water"] == 3
    text = insights.describe_weekly(s)
    assert "1 break" in text and "1 meeting" in text and "1 tough day" in text and "3 glasses of water" in text
    assert any("Highlights:" in line for line in insights.report_lines(s))

    # Digest with include_activity=False (0 segments/project_minutes) still backfills coding_minutes from journal
    digests.refresh(journal, now=day_ts + 60 * 60, include_activity=False)
    s2 = insights.weekly(digests, None, None, now, journal=journal)
    assert s2["coding_minutes"] == pytest.approx(40.0)


def test_llm_build_context_exposes_weekly_highlights_and_weekly_review_answers(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))

    goals = GoalStore(tmp_path / "g.json")
    goals.set("week", "ship day 6")
    digests = DigestStore(tmp_path / "d")
    digests.save({"day": datetime.now().date().isoformat(), "project_minutes": {"nikki": 90.0}, "breaks": 2, "tough_day": False})

    state = SimpleNamespace(
        goals=goals,
        digests=digests,
        notes=None,
        learning=None,
        journal=None,
        threads=threads.ThreadStore(),
        needs=SimpleNamespace(snapshot=lambda: {}),
        personality=SimpleNamespace(traits=lambda: {}, owner_name=lambda: "Boss"),
        recent_events=SimpleNamespace(active=lambda: []),
        affection=SimpleNamespace(level="friend", unlocked_for=lambda *_: True),
        availability=Availability(),
        emotion=None,
        mood="content",
        conversation=None,
        semantic_memory=None,
        episodic_memory=None,
        relationship_memory=None,
        reminders=None,
        memory=None,
        daily_life=None,
        plan_store=None,
        projects=None,
        context=None,
        session=None,
        daily_announcer=None,
        bus=None,
    )

    ctx = llm.build_context(state, query="how was my week?")
    assert ctx["weekly_highlights"] is not None
    assert "nikki" in ctx["weekly_highlights"]
    assert "2 breaks" in ctx["weekly_highlights"]

    # Keep weekly goals via AI_QUESTION thread
    state.threads.open(threads.AI_QUESTION, "Keep, change, or drop?", {"source": "weekly_review"})
    assert commands._resolve_open_thread("keep them", state) is True
    assert [g.text for g in goals.active("week")] == ["ship day 6"]

    # Drop weekly goals via AI_QUESTION thread
    state.threads.open(threads.AI_QUESTION, "Keep, change, or drop?", {"source": "weekly_review"})
    assert commands._resolve_open_thread("drop them", state) is True
    assert goals.active("week") == []


def test_triggers_build_context_populates_tidy_folder_when_consented(tmp_path, monkeypatch):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    for i in range(12):
        (downloads / f"file_{i}.txt").write_text("x", encoding="utf-8")

    monkeypatch.setattr(work_prefs, "load", lambda path=None: work_prefs.WorkPrefs(9.0, 18.0))
    monkeypatch.setattr("nikki.companion.meetings.all_today_agenda", lambda now=None: [])
    state = SimpleNamespace(tidy_dir=downloads)

    monkeypatch.setattr(permissions, "is_granted", lambda name: True)
    ctx = triggers.build_context(state, datetime(2026, 12, 14, 14, 0))
    assert ctx.tidy_folder == "Downloads"
    assert ctx.tidy_file_count == 12
    offer = triggers.tidy_offer(ctx)
    assert offer is not None and offer.kind == "tidy_offer"

    monkeypatch.setattr(permissions, "is_granted", lambda name: False)
    ctx_denied = triggers.build_context(state, datetime(2026, 12, 14, 14, 0))
    assert ctx_denied.tidy_folder is None
    assert ctx_denied.tidy_file_count == 0
