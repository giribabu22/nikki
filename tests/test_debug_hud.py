"""Tests for the Character 2.0 Phase 14 live debug HUD: MenuMixin.
_debug_hud_lines (pure -- no Qt) and _poll_debug_hud's guard around the
optional DebugHUD widget. Same "construct via __new__, no real Qt widgets"
approach as the other ui_reactions.py/ui_menu.py regression tests --
DebugHUD itself (the QWidget) is exercised only through a stub here,
consistent with the rest of the suite treating nikki.ui as import-safe but
not Qt-display-tested."""
from types import SimpleNamespace

from nikki.core.orchestrator import Trace
from nikki.avatar import performance
from nikki.core import debug_log
from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble():
    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "idle"
    b.mood = "content"
    b.worker = SimpleNamespace(
        context=SimpleNamespace(focus_mode="normal"),
        orchestrator=SimpleNamespace(trace=Trace(), say=lambda text, mood=None, **kw: ui.tts.say(text, mood=mood, **kw), perform=lambda text, emotion=None, **kw: ui.tts.perform(text, emotion, **kw)),
        state=SimpleNamespace(
            needs=SimpleNamespace(
                snapshot=lambda: {"energy": 67.0, "curiosity": 82.0, "stress": 18.0},
            ),
            affection=SimpleNamespace(score=47.4, level="friend"),
            daily_life=SimpleNamespace(current_goal="OBSERVE"),
        ),
    )
    return b


def _clear():
    debug_log.recent.clear()


def test_debug_hud_lines_includes_the_plans_header_and_core_fields():
    _clear()
    b = _bare_bubble()
    lines = b._debug_hud_lines()
    assert lines[0] == "NIKKI DEBUG"
    assert "State: IDLE" in lines
    assert "Mood: Content" in lines
    assert "Energy: 67" in lines
    assert "Curiosity: 82" in lines
    assert "Stress: 18" in lines
    assert "Affection: 47" in lines
    assert "Relationship: Friend" in lines
    assert "Goal: Observe" in lines


def test_debug_hud_lines_surfaces_the_live_performance():
    """While a line is playing, the HUD shows the ONE decision that drove
    it -- emotion, body action, tier, intensity, and the spoken text -- so
    the controller can be watched live. Falls back to dashes once playback
    ends (and never touches the bare bubble's missing attributes)."""
    _clear()
    b = _bare_bubble()
    tts.current_performance = performance.build_performance(
        "Yes! Nailed it! Victory is yours!", 2.0, mood="excited", body="cheer", priority="reacting", intensity=0.9
    )
    tts.playback_started_at = tts.time.monotonic()
    try:
        lines = b._debug_hud_lines()
    finally:
        tts.current_performance = None
        tts.playback_started_at = None
    assert "Performance:" in lines
    # HUD lines pack several fields per row, so match by substring across
    # the block rather than exact element equality.
    start = lines.index("Performance:")
    block = lines[start : start + 5]
    assert any("Emotion: Excited" in l for l in block)
    assert any("Intensity: 0.90" in l for l in block)
    assert any("Body: cheer" in l for l in block)
    assert any("Tier: reacting" in l for l in block)
    assert any("Nailed it" in l for l in block)  # the line text is shown


def test_debug_hud_lines_performance_dashes_when_idle():
    _clear()
    tts.current_performance = None
    tts.playback_started_at = None
    b = _bare_bubble()
    lines = b._debug_hud_lines()
    perf_idx = lines.index("Performance:")
    # Dashes for every live-only field; the Sprite line still renders.
    assert "Emotion: -" in lines[perf_idx + 1]
    assert "Intensity: -" in lines[perf_idx + 1]
    assert "Sprite:" in lines[perf_idx + 3]


def test_debug_hud_lines_goal_none_reads_as_none():
    _clear()
    b = _bare_bubble()
    b.worker.state.daily_life.current_goal = None
    lines = b._debug_hud_lines()
    assert "Goal: None" in lines


def test_debug_hud_lines_surfaces_last_event_and_decision():
    _clear()
    b = _bare_bubble()
    debug_log.log("reaction", event="app_focused", selected=True, reason="curiosity=80 app='vscode'")
    lines = b._debug_hud_lines()
    last_event_idx = lines.index("Last Event:") + 1
    decision_idx = lines.index("Decision:") + 1
    reason_idx = lines.index("Reason:") + 1
    assert "app_focused" in lines[last_event_idx]
    assert lines[decision_idx] == "app_focused"
    assert "curiosity=80" in lines[reason_idx]


def test_debug_hud_lines_reason_falls_back_when_nothing_logged():
    _clear()
    b = _bare_bubble()
    lines = b._debug_hud_lines()
    reason_idx = lines.index("Reason:") + 1
    assert lines[reason_idx] == "(none yet)"


def test_poll_debug_hud_is_a_noop_when_hud_disabled():
    b = _bare_bubble()
    b._debug_hud = None
    b._poll_debug_hud()  # must not raise -- NIKKI_DEBUG off is the default/common case


def test_poll_debug_hud_refreshes_an_enabled_hud():
    b = _bare_bubble()
    shown = []
    b._debug_hud = SimpleNamespace(show_lines=lambda lines: shown.append(lines))
    b._poll_debug_hud()
    assert len(shown) == 1
    assert shown[0][0] == "NIKKI DEBUG"


def test_debug_hud_lines_show_the_turn_latencies():
    from nikki.core import latency

    _clear()
    latency.reset()
    try:
        latency.record("stt", 0.42)
        latency.record("tts", 1.26)
        lines = _bare_bubble()._debug_hud_lines()
        assert "  Latency: stt 0.4s/0.4s  llm --  tts 1.3s/1.3s  turn --" in lines
    finally:
        latency.reset()
