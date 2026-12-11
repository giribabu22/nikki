"""Phase 1: the Companion Orchestrator's trace -- every job the worker runs
becomes a turn, every spoken line is attributed to the open turn (or kept as
an unprompted line), and the HUD gets one line saying what just happened."""
import threading

import pytest

from nikki.core import debug_log
from nikki.core.orchestrator import CompanionOrchestrator, Trace
from nikki.interaction import tts


def test_a_turn_collects_what_was_heard_and_said():
    trace = Trace()
    turn = trace.begin("tap")
    trace.heard("what time is it", "heard")
    trace.note("greeted")
    trace.said("It's 3 PM.")
    ended = trace.end()

    assert ended is turn
    assert turn.heard == ["what time is it"] and turn.said == ["It's 3 PM."] and turn.notes == ["greeted"]
    assert turn.outcome == "replied" and turn.seconds is not None and turn.seconds >= 0
    assert trace.current is None
    assert trace.describe_last().startswith('#1 tap "what time is it" -> replied (')


@pytest.mark.parametrize("status, outcome", [("silence", "silence"), ("unclear", "unclear"), (None, "quiet")])
def test_a_turn_with_nothing_heard_reports_why(status, outcome):
    trace = Trace()
    trace.begin("tap")
    trace.heard(None, status)
    assert trace.end().outcome == outcome


def test_a_failed_turn_is_an_error_even_if_something_was_said():
    trace = Trace()
    trace.begin("command")
    trace.said("Opening Chrome")
    trace.failed(RuntimeError("boom"))
    turn = trace.end()
    assert turn.outcome == "error" and turn.error == "RuntimeError: boom"


def test_a_line_with_no_open_turn_is_kept_as_unprompted():
    trace = Trace()
    trace.said("Reminder: call the dentist.", "calm")
    assert trace.recent() == []
    assert [text for _ts, text, _mood in trace.unprompted()] == ["Reminder: call the dentist."]
    assert trace.describe_last() == "(no turn yet)"
    assert trace.end() is None


def test_the_trace_keeps_only_the_newest_turns():
    trace = Trace(keep=3)
    for i in range(5):
        trace.begin(f"t{i}")
        trace.end()
    assert [t.trigger for t in trace.recent()] == ["t2", "t3", "t4"]


def test_turns_are_announced_on_the_debug_log():
    debug_log.recent.clear()
    trace = Trace()
    trace.begin("tap")
    trace.said("hi")
    trace.end()
    events = [e for e in debug_log.recent if e["category"] == "turn"]
    assert [e["event"] for e in events] == ["begin", "end"]
    assert events[-1]["outcome"] == "replied" and events[-1]["said"] == 1


def test_the_orchestrator_hears_every_spoken_line_through_the_said_listener(monkeypatch):
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()
    orch = CompanionOrchestrator(state=None, bus=None)
    try:
        orch.trace.begin("tap")
        tts.say("Inside the turn")
        orch.trace.end()
        tts.say("Between turns")
    finally:
        orch.close()
    assert orch.trace.recent()[-1].said == ["Inside the turn"]
    assert [t for _ts, t, _m in orch.trace.unprompted()] == ["Between turns"]
    assert tts._said_listeners == []


def test_recording_from_several_threads_loses_nothing():
    trace = Trace()
    trace.begin("tap")

    def talk(n):
        for i in range(200):
            trace.said(f"{n}-{i}")

    threads = [threading.Thread(target=talk, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(trace.end().said) == 800


from PySide6.QtCore import QCoreApplication

from nikki.core.orchestrator import ScheduleCoordinator


@pytest.fixture
def qapp():
    return QCoreApplication.instance() or QCoreApplication([])


def test_schedule_fires_submit_tick_on_its_interval(qapp):
    calls = []
    sched = ScheduleCoordinator(lambda: calls.append(1), interval_ms=10_000)
    assert sched.running is False

    sched.start()
    try:
        assert sched.running is True
        assert sched._timer.interval() == 10_000
        sched._timer.timeout.emit()
        assert len(calls) == 1
    finally:
        sched.stop()
    assert sched.running is False


def test_starting_twice_keeps_the_first_timer(qapp):
    sched = ScheduleCoordinator(lambda: None, interval_ms=10_000)
    sched.start()
    first = sched._timer
    sched.start()
    assert sched._timer is first
    sched.stop()


def test_stopping_before_starting_is_harmless():
    ScheduleCoordinator(lambda: None).stop()


def test_the_orchestrator_only_has_a_schedule_when_given_a_submit_tick():
    from nikki.core.orchestrator import CompanionOrchestrator

    with_tick = CompanionOrchestrator(state=None, bus=None, submit_tick=lambda: None)
    without = CompanionOrchestrator(state=None, bus=None)
    try:
        assert isinstance(with_tick.schedule, ScheduleCoordinator)
        assert without.schedule is None
    finally:
        with_tick.close()
        without.close()


def test_closing_the_orchestrator_stops_its_schedule(qapp):
    from nikki.core.orchestrator import CompanionOrchestrator

    orch = CompanionOrchestrator(state=None, bus=None, submit_tick=lambda: None)
    orch.schedule.start()
    assert orch.schedule.running is True
    orch.close()
    assert orch.schedule.running is False


def test_say_without_a_mood_forwards_to_plain_tts_say(monkeypatch):
    from nikki.core.orchestrator import CompanionOrchestrator

    calls = []
    monkeypatch.setattr(tts, "say", lambda text, **kw: calls.append(("say", text, kw)))
    monkeypatch.setattr(tts, "perform", lambda *a, **kw: calls.append(("perform", a, kw)))
    orch = CompanionOrchestrator(state=None, bus=None)
    try:
        orch.say("Hello there")
    finally:
        orch.close()
    assert calls == [("say", "Hello there", {"mood": None})]


def test_say_never_calls_perform_even_with_a_mood(monkeypatch):
    """tts.say(text, mood=X) is delivery pacing only -- no body action. A
    caller that wants the mood's body/priority/intensity resolved must call
    perform(), not say(): collapsing the two into one branching method would
    make a migrated call site silently gain a body flourish it never had."""
    from nikki.core.orchestrator import CompanionOrchestrator

    calls = []
    monkeypatch.setattr(tts, "say", lambda text, **kw: calls.append(("say", text, kw)))
    monkeypatch.setattr(tts, "perform", lambda *a, **kw: calls.append(("perform", a, kw)))
    orch = CompanionOrchestrator(state=None, bus=None)
    try:
        orch.say("Current time is 3 PM.", mood="curious")
    finally:
        orch.close()
    assert calls == [("say", "Current time is 3 PM.", {"mood": "curious"})]


def test_perform_forwards_to_tts_perform(monkeypatch):
    from nikki.core.orchestrator import CompanionOrchestrator

    calls = []
    monkeypatch.setattr(tts, "say", lambda text, **kw: calls.append(("say", text, kw)))
    monkeypatch.setattr(tts, "perform", lambda text, emotion, **kw: calls.append(("perform", text, emotion, kw)))
    orch = CompanionOrchestrator(state=None, bus=None)
    try:
        orch.perform("Welcome back, Giri.", "happy")
    finally:
        orch.close()
    assert calls == [("perform", "Welcome back, Giri.", "happy", {})]


def test_bubbles_own_lines_go_through_the_gateway(monkeypatch):
    """BrowserWorker._reverify, _listen_and_respond etc. now call
    self.orchestrator.say/perform instead of tts directly -- every line it
    speaks still reaches the trace exactly as before (the said-listener
    hook is unchanged), confirming the migration changed the door, not the
    result."""
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()
    from nikki.core.orchestrator import CompanionOrchestrator

    orch = CompanionOrchestrator(state=None, bus=None)
    try:
        orch.trace.begin("tap")
        orch.say("I don't recognize you, so I can't help with that right now.")
        orch.perform("Welcome back, Giri.", "happy")
        turn = orch.trace.end()
    finally:
        orch.close()
    assert turn.said == ["I don't recognize you, so I can't help with that right now.", "Welcome back, Giri."]


def test_proactive_guards_block_quiet_hours_focus_meeting_and_away():
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from nikki.core.orchestrator import proactive_guards_ok

    day = datetime(2026, 11, 12, 14, 0).timestamp()
    night = datetime(2026, 11, 12, 2, 30).timestamp()

    assert proactive_guards_ok(SimpleNamespace(muted=False), day) == (True, "")
    assert proactive_guards_ok(SimpleNamespace(muted=False), night) == (False, "quiet_hours")
    assert proactive_guards_ok(SimpleNamespace(muted=True), day) == (False, "muted")
    assert proactive_guards_ok(SimpleNamespace(focus_until=datetime(2026, 11, 12, 15, 0)), day) == (False, "focus_until")
    assert proactive_guards_ok(SimpleNamespace(meeting="Standup"), day) == (False, "in_meeting")
    assert proactive_guards_ok(SimpleNamespace(availability=SimpleNamespace(away=True)), day) == (False, "away")
    assert proactive_guards_ok(SimpleNamespace(focus_mode="fullscreen"), day) == (False, "quiet_focus_mode")
    deep_state = SimpleNamespace(situation=SimpleNamespace(focus_state="deep"))
    assert proactive_guards_ok(deep_state, day) == (False, "deep_focus")
    assert proactive_guards_ok(deep_state, day, allow_during_focus=True) == (True, "")


def test_orchestrator_everyday_steps_and_task_runner_respect_gates(monkeypatch):
    from datetime import datetime
    from types import SimpleNamespace
    from nikki.agent import control, everyday
    from nikki.ai.threads import ThreadStore
    from nikki.core.bus import EventBus
    from nikki.core.intents import REGISTRY, Intent, Risk
    from nikki.mind.decide import ProactivePlan
    from nikki.mind.suggestions import Suggestion

    monkeypatch.setattr(tts, "say", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "perform", lambda *_a, **_k: None)
    bus = EventBus()
    events = []
    bus.subscribe("proactive_everyday", lambda **kw: events.append(("everyday", kw)))
    bus.subscribe("proactive_task", lambda **kw: events.append(("task", kw)))
    state = SimpleNamespace(muted=False, bus=bus, threads=ThreadStore())
    orch = CompanionOrchestrator(state=state, bus=bus)
    state.orchestrator = orch
    try:
        # Register temporary test intents at LOW / MEDIUM / HIGH risk.
        monkeypatch.setitem(REGISTRY._intents, "TEST_LOW", Intent("TEST_LOW", "low step", Risk.LOW, 90, matcher=["test low step"]))
        monkeypatch.setitem(REGISTRY._intents, "TEST_MED", Intent("TEST_MED", "medium step", Risk.MEDIUM, 90, matcher=["test med step"]))
        monkeypatch.setitem(REGISTRY._intents, "TEST_HIGH", Intent("TEST_HIGH", "high step", Risk.HIGH, 90, matcher=["test high step"]))
        REGISTRY._sorted_intents = None

        ran = []
        monkeypatch.setattr(
            everyday, "run_steps",
            lambda st, steps, **kw: ran.append(steps) or [everyday.StepResult("TEST_LOW", "test low step", "ok")],
        )
        res_low = orch.run_everyday_steps([("TEST_LOW", "test low step")], source="mind")
        assert res_low["status"] == "ran" and res_low["ok"] is True and len(ran) == 1
        assert events[-1][0] == "everyday"

        # Medium risk pauses for confirmation with remaining_steps preserved.
        res_med = orch.run_everyday_steps(
            [("TEST_MED", "test med step"), ("TEST_LOW", "test low step")],
            source="mind",
            confirmed=False,
        )
        assert res_med["status"] == "confirm_pending" and len(ran) == 1
        active = state.threads.active()
        assert active is not None and active.context["pending_intent"] == "TEST_MED"
        assert len(active.context["remaining_steps"]) == 1
        state.threads.clear()

        # High risk is always refused even if confirmed=True.
        res_high = orch.run_everyday_steps([("TEST_HIGH", "test high step")], confirmed=True)
        assert res_high["status"] == "refused" and res_high["reason"] == "high_risk"

        # TaskRunner permission gate blocks launch before touching control.start.
        started = []
        monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (False, "browser_agent", "Web off"))
        monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: started.append((goal, kind)) or (True, "On it."))
        ok, msg = orch.start_autonomous_task("research python", kind="research", confirmed=True)
        assert ok is False and msg == "Web off" and started == []

        # Permitted TaskRunner opens threads.CONFIRM if unconfirmed, launches when confirmed.
        monkeypatch.setattr(control, "_check_permission", lambda goal, kind=None: (True, "", ""))
        monkeypatch.setattr(control, "active_runner", lambda: None)
        day_ts = datetime(2026, 11, 12, 14, 0).timestamp()
        plan = ProactivePlan("task", goal="research python", task_kind="research", requires_confirmation=True)
        d1 = orch.dispatch_proactive(plan, now=day_ts, confirmed=False)
        assert d1["status"] == "confirm_pending" and started == []
        assert state.threads.active().context["tool"] == "run_task"
        state.threads.clear()

        d2 = orch.dispatch_proactive(
            Suggestion("research_offer", "Research?", 0.5, ("free",), action_kind="task", task_goal="research python", task_type="research", autonomous=True, requires_confirmation=False),
            now=day_ts,
            allow_autonomous=True,
        )
        assert d2["status"] == "started" and d2["ok"] is True and started == [("research python", "research")]
        assert events[-1][0] == "task"
    finally:
        REGISTRY._sorted_intents = None
        orch.close()
