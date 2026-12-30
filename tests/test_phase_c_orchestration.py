"""Phase C tests: Unified Live Computer Session FSM, Host/App Orchestrator, and live Paint corrections."""
from __future__ import annotations

import pytest

from nikki.agent.desktop_orchestrator import (
    APP_PROFILES,
    HostOrchestrator,
    SharedTaskState,
    select_app_profile,
)
from nikki.agent.live_session import (
    IllegalSessionTransition,
    LiveComputerSession,
    SessionState,
    format_live_narration,
    normalize_session_input,
)
from nikki.agent.nuace import Blocked
from nikki.agent.policy import AgentPolicy
from nikki.agent.skills.paint import Paint, parse_live_correction, understand


# ---------------------------------------------------------------------------
# Unified Live Computer Session FSM & Concise Narration
# ---------------------------------------------------------------------------


def test_c1_session_fsm_lifecycle_takeover_pause_and_invalid_transitions():
    seen = []
    sess = LiveComputerSession()
    sess.subscribe(lambda prev, cur, reason: seen.append((prev.value, cur.value)))
    assert sess.state == SessionState.IDLE

    inp = normalize_session_input("voice", "  Open   Paint  ", target={"app": "Paint", "secret": "drop"})
    assert inp.modality == "voice"
    assert inp.text == "Open Paint"
    assert "secret" not in inp.target

    assert sess.accept_input(inp) == SessionState.UNDERSTANDING
    sess.transition(SessionState.PLANNING, "decompose")
    sess.transition(SessionState.AUTHORIZING, "gateway")
    sess.transition(SessionState.EXECUTING, "draw")
    assert sess.request_takeover("mouse_move") == SessionState.USER_TAKEOVER
    assert sess.return_control("user_done") == SessionState.CONTINUING
    assert sess.pause("hold") == SessionState.PAUSED
    assert sess.resume("go") == SessionState.CONTINUING
    sess.transition(SessionState.EXECUTING, "step")
    assert sess.interrupt("stop") == SessionState.INTERRUPTED
    sess.transition(SessionState.IDLE, "reset")
    assert len(seen) >= 10

    with pytest.raises(IllegalSessionTransition):
        sess.transition(SessionState.VERIFYING, "bad")


def test_c1_live_narration_is_concise_and_redacts_secrets_and_urls():
    msg = format_live_narration(
        "executing",
        "Opening https://example.com/private?token=abc password123 C:\\Users\\me\\secret.txt",
    )
    assert len(msg) <= 80
    assert "example.com" not in msg
    assert "password123" not in msg
    assert "secret.txt" not in msg


def test_c1_normalize_session_input_rejects_bad_modality():
    with pytest.raises(ValueError):
        normalize_session_input("telepathy", "open paint")


# ---------------------------------------------------------------------------
# UFO²-inspired Host / App Orchestrator
# ---------------------------------------------------------------------------


def test_c2_host_orchestrator_decomposes_cross_app_goal_and_tracks_handoffs():
    orch = HostOrchestrator("Open Paint and draw a house then switch to my browser and find the Domains link then rename the file")
    assert orch.is_cross_app() is True
    assert orch.requires_gateway() is True
    first = orch.current_subtask()
    assert first is not None and first.app == "paint"
    assert orch.active_profile() is APP_PROFILES["paint"]
    assert orch.active_profile().supports_live_corrections is True

    nxt = orch.mark_current("done", verdict="verified")
    assert nxt is not None and nxt.app == "browser"
    assert orch.state.active_app == "browser"
    assert len(orch.state.handoffs) >= 2
    assert "visited=paint,browser" in orch.state.summary_for_prompt()


def test_c2_select_app_profile_and_shared_state_bounds():
    assert select_app_profile("Open Excel and create a table").name == "office"
    assert select_app_profile("Compute 12 + 34 in Calculator").name == "calculator"
    assert select_app_profile("Open Notepad and write notes").name == "notepad"
    assert select_app_profile("Move report.pdf to Archive folder").name == "files"
    assert select_app_profile("Do something custom").name == "generic_uia"

    st = SharedTaskState(goal="multi")
    for i in range(30):
        st.switch_app(f"app{i}", f"step {i}")
        st.add_note(f"note {i}")
    assert len(st.visited_apps) <= 16
    assert len(st.handoffs) <= 24
    assert len(st.notes) <= 12


# ---------------------------------------------------------------------------
# Live parameterized Paint corrections
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text,expected_kind", [
    ("make the roof red", "colour"),
    ("change colour to blue", "colour"),
    ("no, make it a little smaller", "scale"),
    ("make it bigger", "scale"),
    ("use a thicker brush", "brush_size"),
])
def test_c3_parse_live_correction_accepts_safe_deltas(text, expected_kind):
    parsed = parse_live_correction(text)
    assert parsed is not None and parsed["kind"] == expected_kind


@pytest.mark.parametrize("text", [
    "delete the file",
    "open browser and search cats",
    "save and close paint",
    "make it purple",  # unsupported colour outside _COLOURS allowlist
    "type password123",
])
def test_c3_parse_live_correction_rejects_unsafe_or_unsupported(text):
    assert parse_live_correction(text) is None


def test_c3_paint_apply_correction_updates_colour_scale_and_brush_safely():
    goal = understand("open paint and draw a house")
    skill = Paint(goal, AgentPolicy())
    orig_lines = skill.lines
    orig_span = max(x for seg in orig_lines for x in (seg[0], seg[2])) - min(
        x for seg in orig_lines for x in (seg[0], seg[2])
    )

    assert "red" in skill.apply_correction(parse_live_correction("make the roof red"))
    assert skill._active_colour == "red"
    assert skill.goal.colour == "red"
    assert skill.goal.element == "roof"

    msg_scale = skill.apply_correction(parse_live_correction("no, make it a little smaller"))
    assert "80%" in msg_scale
    new_span = max(x for seg in skill.lines for x in (seg[0], seg[2])) - min(
        x for seg in skill.lines for x in (seg[0], seg[2])
    )
    assert new_span < orig_span

    assert "brush size" in skill.apply_correction(parse_live_correction("thicker"))
    assert skill.goal.brush_size == 5

    with pytest.raises(Blocked):
        skill.apply_correction({"kind": "scale", "factor": 9.0})
