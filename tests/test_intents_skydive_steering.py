from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.agent import control, everyday, intents
from nikki.ai import llm, request_router as rr
from nikki.automation import commands
from nikki.core import settings
from nikki.core.bus import EventBus
from nikki.core.intents import REGISTRY


@pytest.fixture
def skydive_env(monkeypatch):
    said: list[str] = []
    monkeypatch.setattr(commands.tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(everyday, "enabled", lambda: False)
    monkeypatch.setattr(llm, "available", lambda: False)
    monkeypatch.setattr(llm, "detect_distress", lambda _t: None)
    monkeypatch.setattr(rr, "enabled", lambda: False)
    bus = EventBus()
    state = SimpleNamespace(
        bus=bus,
        threads=None,
        muted=False,
        focus_until=None,
        conversation=None,
        emotion=None,
        reflector=None,
        journal=None,
        orchestrator=None,
        dialogue_history=None,
    )
    return SimpleNamespace(said=said, bus=bus, state=state)


@pytest.mark.parametrize("phrase", ["undo that", "undo", "revert that", "cancel last step"])
def test_undo_phrases_route_to_control_undo_last_when_task_active_or_recent(skydive_env, monkeypatch, phrase):
    fake_runner = SimpleNamespace(active=True, task_type="interactive", goal="edit file")
    monkeypatch.setattr(control, "active_runner", lambda: fake_runner)
    monkeypatch.setattr(control, "recent_runner", lambda: fake_runner)

    undone: list[object] = []
    monkeypatch.setattr(
        control,
        "undo_last",
        lambda state=None: (undone.append(state), (True, "Undid last step."))[1],
        raising=False,
    )

    matched = REGISTRY.match(phrase)
    assert matched is not None and matched[0].name == "AGENT_GO_BACK"

    res = REGISTRY.dispatch(skydive_env.state, phrase, source="voice")
    assert res is not None and res.ok is True
    assert undone == [skydive_env.state]
    assert "Undid last step." in skydive_env.said

    # Also ensure match_file_tidy does not reject when a task is active/recent
    assert intents.match_file_tidy("undo that") == {"goal": "undo that", "kind": "undo"}


def test_undo_without_task_and_without_file_word_stays_unmatched(monkeypatch):
    monkeypatch.setattr(control, "active_runner", lambda: None)
    monkeypatch.setattr(control, "recent_runner", lambda: None)
    assert intents.match_file_tidy("undo that") is None
    assert intents.match_undo("undo that") is False
    assert intents.match_file_tidy("undo the last file change") is not None


def test_mid_task_steering_works_on_research_and_long_redirects(skydive_env, monkeypatch):
    research_runner = SimpleNamespace(active=True, task_type="research", goal="research budget headphones")
    monkeypatch.setattr(control, "active_runner", lambda: research_runner)
    monkeypatch.setattr(control, "recent_runner", lambda: research_runner)

    steered: list[tuple[str, object, str]] = []
    monkeypatch.setattr(
        control,
        "steer",
        lambda text, state=None, mode="append": (steered.append((text, state, mode)), (True, "Redirecting task."))[1],
    )
    monkeypatch.setattr(control, "start", lambda *a, **k: pytest.fail("should steer instead of starting a new task"))

    long_redirect = (
        "actually search on flipkart instead and compare sony and jbl wireless headphones "
        "under five thousand rupees sorted by customer rating"
    )
    assert len(long_redirect.split()) > 14

    matched = REGISTRY.match(long_redirect)
    assert matched is not None and matched[0].name == "AGENT_STEER"
    assert rr.pre_route(long_redirect) == "fast"

    commands.handle(long_redirect, None, skydive_env.state, source="text")
    assert steered == [(long_redirect, skydive_env.state, "redirect")]
    assert "Redirecting task." in skydive_env.said

    # Bare new task still stays AGENT_TASK (not hijacked by steer)
    assert REGISTRY.match("research cake shops")[0].name == "AGENT_TASK"


def test_mid_task_steer_remains_backwards_compatible_with_one_arg_steer(skydive_env, monkeypatch):
    runner = SimpleNamespace(active=True, task_type="research", goal="research laptops")
    monkeypatch.setattr(control, "active_runner", lambda: runner)
    monkeypatch.setattr(control, "recent_runner", lambda: runner)
    seen: list[str] = []
    monkeypatch.setattr(control, "steer", lambda text: (seen.append(text), (True, "Okay."))[1])

    res = REGISTRY.dispatch(skydive_env.state, "click the reviews tab", source="voice")
    assert res is not None and res.ok is True
    assert seen == ["click the reviews tab"]


def test_quick_controls_cursor_speed_overlay_and_mic_mute(skydive_env, monkeypatch):
    for key in (
        "NIKKI_AGENT_CURSOR_SPEED",
        "NIKKI_OVERLAY_ENABLED",
        "NIKKI_OVERLAY_TEXT_COLOR",
        "NIKKI_OVERLAY_BG_COLOR",
    ):
        monkeypatch.delenv(key, raising=False)
    saved: list[tuple[str, object]] = []
    monkeypatch.setattr(settings, "save", lambda name, val: saved.append((name, val)) or True)

    bus_events: list[tuple[str, dict]] = []
    for ev_name in ("cursor_speed_changed", "coaching_overlay_config", "coaching_overlay_clear", "mute_changed"):
        skydive_env.bus.subscribe(ev_name, lambda _e=ev_name, **kw: bus_events.append((_e, kw)))

    # 1. Cursor speed quick control (does NOT break gesture tuning's "make the cursor faster")
    assert rr.pre_route("set cursor speed to fast") == "fast"
    commands.handle("set cursor speed to fast", None, skydive_env.state, source="text")
    assert ("cursor_speed_changed", {"speed": "fast"}) in bus_events
    assert REGISTRY.match("make the cursor faster")[0].name == "GESTURE_TUNE"

    # 2. Overlay text and background colors
    commands.handle("set overlay text color to cyan", None, skydive_env.state, source="voice")
    assert ("coaching_overlay_config", {"text_color": "#06B6D4"}) in bus_events

    commands.handle("change overlay background color to #112233", None, skydive_env.state, source="text")
    assert ("coaching_overlay_config", {"bg_color": "#112233"}) in bus_events

    # 3. Clear / hide overlay
    commands.handle("hide the overlay", None, skydive_env.state, source="voice")
    assert ("coaching_overlay_clear", {}) in bus_events

    # 4. Mic mute toggle (works both ways, even when already muted!)
    commands.handle("mute the mic", None, skydive_env.state, source="voice")
    assert skydive_env.state.muted is True
    assert ("mute_changed", {"muted": True}) in bus_events

    commands.handle("toggle mic mute", None, skydive_env.state, source="voice")
    assert skydive_env.state.muted is False
    assert ("mute_changed", {"muted": False}) in bus_events


def test_streaming_clause_handle_calls_early_start_or_append_and_prewarm(skydive_env, monkeypatch, network_lookup_permission):
    events: list[tuple] = []
    monkeypatch.setattr(control, "prewarm", lambda state=None: events.append(("prewarm", state)), raising=False)
    monkeypatch.setattr(
        control,
        "early_start_or_append",
        lambda state, clause, finalize=False, source="voice": (
            events.append(("early", clause, finalize, source)),
            (True, "On it." if finalize else ""),
        )[1],
        raising=False,
    )

    commands.handle("open amazon.com", None, skydive_env.state, source="voice", streaming_clause=True, finalize=False)
    commands.handle("and search for wireless earbuds", None, skydive_env.state, source="voice", streaming_clause=True, finalize=True)

    assert ("prewarm", skydive_env.state) in events
    assert ("early", "open amazon.com", False, "voice") in events
    assert ("early", "and search for wireless earbuds", True, "voice") in events
    assert "On it." in skydive_env.said

    # Immediate interrupt during streaming bypasses early_start_or_append
    fake_runner = SimpleNamespace(active=True, task_type="interactive", goal="shop")
    monkeypatch.setattr(control, "active_runner", lambda: fake_runner)
    monkeypatch.setattr(control, "recent_runner", lambda: fake_runner)
    undone: list[object] = []
    monkeypatch.setattr(control, "undo_last", lambda state=None: (undone.append(state), (True, "Undone."))[1], raising=False)
    events.clear()
    commands.handle("undo that", None, skydive_env.state, source="voice", streaming_clause=True, finalize=False)
    assert undone == [skydive_env.state]
    assert events == []


def test_preserved_uncommitted_diffs_in_intents_and_request_router(skydive_env, monkeypatch):
    cancelled: list[bool] = []
    monkeypatch.setattr(everyday, "cancel", lambda: cancelled.append(True) or False)
    monkeypatch.setattr(control, "stop_everything", lambda state=None, via="voice": (True, "Stopped everything."))

    res = REGISTRY.dispatch(skydive_env.state, "stop everything", source="voice")
    assert res is not None and res.ok is True
    assert cancelled == [True]

    d = rr.Decision(
        "tool",
        "run_task",
        {"goal": "best budget earbuds", "kind": "research"},
        calls=[("run_task", {"goal": "best budget earbuds", "kind": "research"}), ("open_app", {"app_name": ""})],
    )
    plans = rr.plan_all("Research the best budget earbuds, then open the second link", d)
    assert len(plans) == 1 and plans[0].intent == "AGENT_TASK" and plans[0].args["kind"] == "interactive"


def test_real_control_contract_integration_for_steer_undo_and_streaming(skydive_env, monkeypatch):
    # Verify our intents/commands integrate with the real control.py signatures without TypeError
    started: list[tuple] = []
    monkeypatch.setattr(control, "start", lambda st, goal, kind=None, urls=None: (started.append((goal, kind)), (True, "On it."))[1])
    monkeypatch.setattr(control, "prewarm", lambda st=None: None)
    monkeypatch.setattr(control, "active_runner", lambda: None)

    commands.handle("open amazon and search for headphones", None, skydive_env.state, source="voice", streaming_clause=True, finalize=False)
    assert started == [("open amazon and search for headphones", None)]

    # Verify real control.steer works on a research runner via intents
    steered_calls: list[tuple] = []

    class _FakeResearchRunner:
        active = True
        task_type = "research"
        goal = "research laptops"

        def steer(self, text, mode="append"):
            steered_calls.append((text, mode))
            return True

    fake_r = _FakeResearchRunner()
    monkeypatch.setattr(control, "active_runner", lambda: fake_r)
    monkeypatch.setattr(control, "recent_runner", lambda: fake_r)
    res = REGISTRY.dispatch(
        skydive_env.state,
        "actually search flipkart instead and compare laptops with sixteen gigabytes of ram under sixty thousand",
        source="voice",
    )
    assert res is not None and res.ok is True
    assert steered_calls and steered_calls[0][1] == "redirect"
