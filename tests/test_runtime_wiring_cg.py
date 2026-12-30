"""Runtime wiring tests confirming Phase C-G modules connect cleanly into control, STT, TaskRunner, tool_registry, and live bar."""
from __future__ import annotations

from nikki.agent import control, live_session, task_runner, tool_registry
from nikki.agent.model_router import ModelTier
from nikki.agent.policy import AgentPolicy
from nikki.agent.schemas import TaskStatus
from nikki.agent.store import AgentStore
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.workflow_procedures import compile_demonstration
from nikki.ui import ui_task_chip


def test_cg_wiring_task_runner_initializes_orchestrator_plan_router_and_controller(tmp_path):
    sess = live_session.LiveComputerSession()
    live_session._shared_session = sess
    store = AgentStore(tmp_path / "cg.db", key=b"w" * 32)
    broker = ApprovalBroker(store)
    runner = task_runner.TaskRunner(
        step_model=lambda *_: task_runner.StepChoice(final="All done.", success=True),
        adapters={},
        store=store,
        broker=broker,
        policy_loader=AgentPolicy,
    )
    try:
        runner.start("Open Paint then switch to my browser and research hotels")
        assert runner.join(8)
        assert runner.orchestrator is not None and runner.orchestrator.is_cross_app() is True
        assert runner.hierarchical_plan is not None and len(runner.hierarchical_plan.nodes) == 2
        assert runner.routing_decision is not None and runner.routing_decision.tier in ModelTier
        assert runner.run_controller is not None
        assert runner.status == TaskStatus.COMPLETED
        assert ui_task_chip.live_session_status()["state"] == "COMPLETED"
        assert control.live_session_snapshot()["active_app"] == "paint"

        # Early safe-step extractor exposed on TaskRunner
        early = runner.extract_early_safe_steps(
            '{"steps":[{"tool":"app_open","args":{"app":"Paint"}},{"tool":"shell_exec","args":{"command":"dir"}}]}'
        )
        assert [s.tool for s in early] == ["app_open"]

        # Procedure validator exposed on TaskRunner
        proc = compile_demonstration(
            "Focus format",
            "notepad",
            [{"tool": "app_click", "args": {"window": "Notepad", "control": "Format"}}],
            user_reviewed=True,
        )
        assert runner.validate_saved_procedure(proc, active_app="notepad").ok is True
        assert runner.validate_saved_procedure(proc, active_app="paint").ok is False
    finally:
        store.close()
        live_session._shared_session = None


def test_cg_wiring_tool_registry_exposes_office_specs_without_breaking_static():
    specs = tool_registry.office_specs()
    assert "excel_build_tsv" in specs
    assert "excel_build_xlsx" in specs
    assert "word_build_docx" in specs
    assert "powerpoint_build_pptx" in specs
    assert "explorer_plan_drop" in specs
    # Static contract unchanged
    assert "excel_build_tsv" not in tool_registry.all_specs()


def test_cg_wiring_control_sync_live_session_handles_pause_takeover_resume_stop():
    sess = live_session.LiveComputerSession()
    live_session._shared_session = sess
    try:
        sess.transition(live_session.SessionState.PLANNING, "test")
        sess.transition(live_session.SessionState.AUTHORIZING, "test")
        sess.transition(live_session.SessionState.EXECUTING, "test")
        assert control._sync_live_session("pause")["state"] == "PAUSED"
        assert control._sync_live_session("take_control")["state"] == "USER_TAKEOVER"
        assert control._sync_live_session("resume")["state"] == "CONTINUING"
        assert control._sync_live_session("steer", "make it red")["last_narration"] == "Updated: make it red."
        assert control._sync_live_session("stop")["state"] == "INTERRUPTED"
    finally:
        live_session._shared_session = None


def test_cg_wiring_streaming_stt_mirrors_voice_interrupts():
    from nikki.interaction import streaming_stt

    sess = live_session.LiveComputerSession()
    live_session._shared_session = sess
    interrupted = []
    try:
        sess.transition(live_session.SessionState.PLANNING, "test")
        sess.transition(live_session.SessionState.AUTHORIZING, "test")
        sess.transition(live_session.SessionState.EXECUTING, "test")
        listener = streaming_stt.ClauseStreamListener(
            on_interrupt=interrupted.append,
            transcribe_fn=lambda *_a, **_k: "pause",
        )
        listener._emit_segment(b"\x00\x00" * 320, 16000, is_final=True)
        assert sess.modality == "voice"
        assert sess.state == live_session.SessionState.PAUSED
        assert interrupted == ["pause"]
    finally:
        live_session._shared_session = None


def test_cg_wiring_task_chip_handles_live_session_changed_event():
    class DummyLabel:
        def __init__(self):
            self.text = ""

        def setText(self, val):
            self.text = val

    chip = ui_task_chip.TaskChip.__new__(ui_task_chip.TaskChip)
    chip._feed_active = True
    chip._feed_text = ""
    chip._label = DummyLabel()
    chip._on_bus_event(
        "live_session_changed",
        {"session_state": "EXECUTING", "last_narration": "Updated: roof set to red."},
    )
    assert chip._live_session_state == "EXECUTING"
    assert chip._live_session_narration == "Updated: roof set to red."
    assert chip._label.text == "Updated: roof set to red."
