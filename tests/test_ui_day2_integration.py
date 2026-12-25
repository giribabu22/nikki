"""Tests for Day 2 UI integration fixes across bubble ticks/weekly review/typed answers,
routine evening suggestion metadata, and Hub Chat open-thread & continuity display."""
from __future__ import annotations

import queue
import threading
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from nikki.ai import agenda as agenda_mod
from nikki.ai import routine, threads
from nikki.companion import daily, special_days
from nikki.core.bus import EventBus
from nikki.core.orchestrator import Trace
from nikki.interaction import stt, tts
from nikki.mind import digests as digests_mod
from nikki.mind import insights as insights_mod
from nikki.ui import bubble as ui
from nikki.ui.ui_app_window import NikkiAppWindow


def _app():
    return QApplication.instance() or QApplication([])


def _noop(*_a, **_k):
    return None


def test_lightweight_tick_refreshes_digests_when_activity_insights_disabled(monkeypatch):
    monkeypatch.setenv("NIKKI_ACTIVITY_INSIGHTS", "false")
    monkeypatch.setattr(special_days, "greet_if_special", lambda say=None: False)
    refreshed = []
    situations = []
    monkeypatch.setattr(ui.situation_module, "refresh", lambda st: situations.append(st))

    class FakeDigests:
        def refresh(self, j, include_activity=True):
            refreshed.append((j, include_activity))

    state = SimpleNamespace(
        bus=SimpleNamespace(publish=_noop),
        affection=SimpleNamespace(last_seen=0, decay_if_ignored=_noop),
        reminders=SimpleNamespace(due=lambda: []),
        focus_until=None,
        muted=False,
        agenda=agenda_mod.Agenda(),
        memory=SimpleNamespace(analyze=_noop),
        semantic_memory=SimpleNamespace(prune_stale=_noop),
        episodic_memory=SimpleNamespace(prune_old=_noop),
        journal=SimpleNamespace(prune_old=_noop),
        digests=FakeDigests(),
        routine=SimpleNamespace(check=_noop),
        daily_announcer=SimpleNamespace(check=_noop),
        uptime_watcher=SimpleNamespace(check=_noop),
    )
    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    w._jobs = queue.Queue()
    w._light_tick_lock = threading.Lock()
    w.state = state
    w.bus = state.bus
    w.context = SimpleNamespace(poll_battery=_noop)
    w.orchestrator = SimpleNamespace(trace=Trace(), say=_noop, perform=_noop)

    w._lightweight_tick()

    assert refreshed == [(state.journal, False)]
    assert situations == []


def test_propose_weekly_review_attaches_ai_question_with_weekly_goals(monkeypatch):
    monkeypatch.setattr(insights_mod, "weekly_due", lambda _now: True)
    monkeypatch.setattr(
        insights_mod,
        "weekly",
        lambda *_a, **_k: {
            "label": "This week",
            "days_with_data": 3,
            "project_minutes": {},
            "tasks_done": ["Ship Day 2"],
            "tasks_open": 1,
            "tasks_carried": 0,
            "goals": [("Finish communication polish", "week", 0.5)],
            "accomplishments": [],
            "learning": {},
        },
    )
    monkeypatch.setattr(insights_mod, "describe_weekly", lambda _s: "This week, you finished 1 task.")
    marked = []
    monkeypatch.setattr(insights_mod, "mark_weekly", lambda now: marked.append(now))

    agenda = agenda_mod.Agenda()
    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    w.state = SimpleNamespace(
        digests=object(),
        notes=object(),
        goals=object(),
        agenda=agenda,
    )
    w._propose_weekly_review()

    pending = agenda.pending()
    assert len(pending) == 1
    assert pending[0].source == "weekly_review"
    assert "keep, change or drop" in pending[0].text
    assert pending[0].thread is not None
    kind, ctx = pending[0].thread
    assert kind == threads.AI_QUESTION
    assert ctx["source"] == "weekly_review"
    assert ctx["goals"] == ["Finish communication polish"]
    assert "keep, change or drop" in ctx["question"]
    assert len(marked) == 1


def test_typed_command_passes_typed_source_and_supports_legacy_3arg_mocks(monkeypatch):
    monkeypatch.setattr(tts, "is_speaking", lambda: False)
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    monkeypatch.setattr(tts, "clear_interrupt", _noop)
    monkeypatch.setattr(stt, "cancel_listen", _noop)

    seen_with_source = []

    def fake_handle(spoken, browser, state, source="voice"):
        seen_with_source.append((spoken, source))

    monkeypatch.setattr(ui, "handle", fake_handle)

    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    w._jobs = queue.Queue()
    w.bus = EventBus()
    w.state = SimpleNamespace(
        muted=False,
        affection=SimpleNamespace(record=_noop),
        relationship_memory=SimpleNamespace(note_conversation=_noop),
    )
    w._needs_reauth = lambda: False
    w.orchestrator = SimpleNamespace(trace=Trace(), say=_noop)

    w.submit_typed("keep")
    kind, *rest = w._jobs.get_nowait()
    w._run_job(None, kind, rest)
    assert seen_with_source == [("keep", "typed")]

    seen_legacy = []
    monkeypatch.setattr(ui, "handle", lambda text, browser, state: seen_legacy.append(text))
    w.submit_typed("drop")
    kind, *rest = w._jobs.get_nowait()
    w._run_job(None, kind, rest)
    assert seen_legacy == ["drop"]


def test_routine_phase_changed_evening_populates_suggestion_kind_and_preserves_existing(monkeypatch):
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "busy"  # skip animation path
    b._drag_offset = None
    b._forced_action = None
    b._night_sleeping = False
    b._ambient_gate_open = lambda: False
    agenda = agenda_mod.Agenda()
    b.worker = SimpleNamespace(
        state=SimpleNamespace(
            agenda=agenda,
            routine=SimpleNamespace(claim_phase_beat=lambda _p, _d: True),
            semantic_memory=None,
        )
    )
    monkeypatch.setattr(daily, "phase_checkin_message", lambda _st, _canon: "Evening check-in!")

    # Case 1: routine_plan_for("evening") lacks kind/suggestion -> ui_reactions fills defaults
    base_plan = routine.routine_plan_for("evening")
    legacy_plan = routine.RoutinePlan(
        phase=base_plan.phase,
        label=base_plan.label,
        summary=base_plan.summary,
        mood=base_plan.mood,
        sleep_mode=base_plan.sleep_mode,
        helper_urgency=base_plan.helper_urgency,
        helper_thread=threads.SUGGESTION,
        helper_thread_ctx={"question": "Want me to help wrap up today's tasks or prep tomorrow?"},
        steps=base_plan.steps,
        care_prompts=base_plan.care_prompts,
        micro_actions=base_plan.micro_actions,
    )
    monkeypatch.setattr(routine, "routine_plan_for", lambda _p: legacy_plan)
    b._on_routine_phase_changed(from_phase="afternoon", to_phase="evening")

    items = agenda.pending()
    assert len(items) == 1
    assert items[0].thread is not None
    kind, ctx = items[0].thread
    assert kind == threads.SUGGESTION
    assert ctx["kind"] == "reschedule_offer"
    assert ctx["suggestion"] == "routine_evening"
    assert ctx["question"]

    # Case 2: routine_plan_for("evening") already specifies kind/suggestion -> preserved
    agenda2 = agenda_mod.Agenda()
    b.worker.state.agenda = agenda2
    custom_plan = routine.RoutinePlan(
        phase=base_plan.phase,
        label=base_plan.label,
        summary=base_plan.summary,
        mood=base_plan.mood,
        sleep_mode=base_plan.sleep_mode,
        helper_urgency=base_plan.helper_urgency,
        helper_thread=threads.SUGGESTION,
        helper_thread_ctx={
            "question": "Wrap up?",
            "kind": "plan_workflow",
            "suggestion": "evening_wrap_custom",
        },
        steps=base_plan.steps,
        care_prompts=base_plan.care_prompts,
        micro_actions=base_plan.micro_actions,
    )
    monkeypatch.setattr(routine, "routine_plan_for", lambda _p: custom_plan)
    b._on_routine_phase_changed(from_phase="afternoon", to_phase="evening")
    _, ctx2 = agenda2.pending()[0].thread
    assert ctx2["kind"] == "plan_workflow"
    assert ctx2["suggestion"] == "evening_wrap_custom"


def test_hub_chat_displays_open_threads_deduplicates_typed_and_surfaces_continuity(monkeypatch, tmp_path):
    app = _app()
    bus = EventBus()
    thread_store = threads.ThreadStore()
    thread_store.attach_bus(bus)

    digests = digests_mod.DigestStore(tmp_path / "digests")
    yesterday = (datetime.now() - timedelta(days=1)).date()
    digests.save({
        "day": yesterday.isoformat(),
        "app_minutes": {},
        "project_minutes": {},
        "coding_minutes": 0,
        "segments": 0,
        "switches": 0,
        "exchanges": 2,
        "meetings": [],
        "interviews": [],
        "reminders_done": [],
        "breaks": 0,
        "plan": "Auth fix",
        "accomplishments": [],
        "tough_day": True,
    })

    state = SimpleNamespace(
        appearance=SimpleNamespace(avatar_3d_model="girl", skin_name="original", size_scale=1.0),
        muted=False,
        gestures=SimpleNamespace(running=False),
        mood="content",
        threads=thread_store,
        digests=digests,
    )
    submitted = []
    worker = SimpleNamespace(
        bus=bus,
        state=state,
        conversation_mode=True,
        submit_typed=lambda text: submitted.append(text),
    )

    monkeypatch.setattr(daily, "peek_first_chat_today", lambda _st=None: True, raising=False)

    win = NikkiAppWindow(worker=worker)
    try:
        win.tabs.setCurrentIndex(0)
        # Continuity banner shows first-chat + yesterday's heavy day
        assert win._continuity_lbl.isVisibleTo(win) or not win._continuity_lbl.isHidden()
        assert "First chat today" in win._continuity_lbl.text()
        assert "Yesterday felt heavy" in win._continuity_lbl.text()

        # Initially no open thread -> banner hidden
        assert win._pending_thread_banner.isHidden()
        assert win._chat_input.placeholderText() == "Message Nikki"

        # Opening a thread surfaces it in Hub Chat
        t = thread_store.open(threads.BREAK_OFFER, "Want a 5-minute stretch?", {"source": "routine"})
        app.processEvents()
        assert not win._pending_thread_banner.isHidden()
        assert "yes / no" in win._pending_thread_lbl.text()
        assert "Want a 5-minute stretch?" in win._pending_thread_lbl.text()
        assert win._chat_input.placeholderText() == "Answer Nikki's question…"

        # Sending a typed answer appends once even when user_said echoes from worker
        win._send_user_message("yes")
        bus.publish("user_said", text="yes")
        app.processEvents()
        assert submitted == ["yes"]
        assert win._chat_history.texts().count("yes") == 1

        # Closing the thread hides the banner and restores the placeholder
        taken = thread_store.take()
        assert taken is t
        thread_store.finish(taken, "yes")
        app.processEvents()
        assert win._pending_thread_banner.isHidden()
        assert win._chat_input.placeholderText() == "Message Nikki"
    finally:
        win.close()
        app.processEvents()
