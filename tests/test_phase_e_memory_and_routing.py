"""Phase E unit tests: executable workflow procedures, replay validation, and model-tier routing."""
from __future__ import annotations

import pytest

from nikki.agent.model_router import (
    ModelTier,
    build_hierarchical_plan,
    classify_task_complexity,
    select_model_tier,
)
from nikki.agent.visual_grounding import build_screen_representation
from nikki.agent.workflow_procedures import (
    compile_demonstration,
    deserialize_procedure,
    serialize_procedure,
    validate_procedure_for_replay,
)


def test_e2_compile_demonstration_enforces_review_secrets_and_risk_guards():
    raw = [
        {"tool": "mouse_move", "args": {"x": 10, "y": 10}},  # noise -> filtered
        {
            "tool": "app_click",
            "args": {"window": "Notepad", "control": "Format"},
            "expected_role": "btn",
            "expected_label": "Format",
            "expected_bbox": [10, 10, 90, 40],
        },
        {
            "tool": "app_hotkey",
            "args": {"window": "Notepad", "keys": "ctrl+s"},
            "risk_class": "consequential",
        },
    ]

    with pytest.raises(ValueError, match="reviewed"):
        compile_demonstration("Format and save", "notepad", raw, user_reviewed=False)

    proc = compile_demonstration("Format and save", "notepad", raw, user_reviewed=True, context_version="11")
    assert len(proc.steps) == 2
    assert proc.steps[0].tool == "app_click"
    assert proc.steps[1].requires_approval is True

    # JSON round-trip
    restored = deserialize_procedure(serialize_procedure(proc))
    assert restored == proc

    # Secret or destructive recordings are rejected.
    with pytest.raises(ValueError, match="secret"):
        compile_demonstration(
            "Bad login",
            "edge",
            [{"tool": "app_type", "args": {"text": "api_key=sk-1234567890abcdef"}}],
            user_reviewed=True,
        )
    with pytest.raises(ValueError, match="blocked risk class"):
        compile_demonstration(
            "Bad delete",
            "explorer",
            [{"tool": "recycle_file", "risk_class": "destructive", "args": {"path": "a.txt"}}],
            user_reviewed=True,
        )


def test_e3_validate_procedure_for_replay_checks_app_perms_and_live_drift():
    proc = compile_demonstration(
        "Click Format",
        "notepad",
        [
            {
                "id": "s1",
                "tool": "app_click",
                "args": {"window": "Notepad", "control": "Format"},
                "expected_role": "btn",
                "expected_label": "Format",
                "expected_bbox": [10, 10, 90, 40],
            }
        ],
        user_reviewed=True,
    )

    assert validate_procedure_for_replay(proc, active_app="notepad", granted_permissions=()).status == "missing_permission"
    assert validate_procedure_for_replay(proc, active_app="paint", granted_permissions=("win_control",)).status == "app_mismatch"

    same_screen = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": [{"id": "e1", "role": "btn", "name": "Format", "rect": [10, 10, 90, 40]}]},
        min_uia_controls=0,
    )
    ok_check = validate_procedure_for_replay(proc, active_app="notepad", live_screen=same_screen, granted_permissions=("win_control",))
    assert ok_check.ok is True and ok_check.needs_reauth is False

    moved_screen = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": [{"id": "e1", "role": "btn", "name": "Format", "rect": [400, 10, 480, 40]}]},
        min_uia_controls=0,
    )
    drift_check = validate_procedure_for_replay(proc, active_app="notepad", live_screen=moved_screen, granted_permissions=("win_control",))
    assert drift_check.ok is True and drift_check.needs_reauth is True

    empty_screen = build_screen_representation({"active_window": {"hwnd": 1}, "elements": []}, min_uia_controls=0)
    miss_check = validate_procedure_for_replay(proc, active_app="notepad", live_screen=empty_screen, granted_permissions=("win_control",))
    assert miss_check.ok is False and miss_check.status == "missing_target"


def test_e4_model_router_enforces_deterministic_and_local_privacy():
    assert classify_task_complexity("Open Notepad") == "trivial"
    assert select_model_tier("Open Notepad").tier == ModelTier.DETERMINISTIC
    assert select_model_tier("Create a monthly Excel report", matched_workflow=True).tier == ModelTier.DETERMINISTIC
    assert select_model_tier("Draw a village in Paint", cloud_opt_in=True).tier == ModelTier.CLOUD_OPT_IN
    assert select_model_tier("Draw a village in Paint", cloud_opt_in=False, has_local_strong=True).tier == ModelTier.LOCAL_STRONG
    # Hard privacy invariant: sensitive tasks NEVER go to cloud even with cloud_opt_in=True.
    sens = select_model_tier("Check my bank password report", cloud_opt_in=True, has_local_strong=True)
    assert sens.is_sensitive is True and sens.tier == ModelTier.LOCAL_STRONG
    sens_fast = select_model_tier("Summarize my tax salary spreadsheet", cloud_opt_in=True, has_local_strong=False)
    assert sens_fast.is_sensitive is True and sens_fast.tier == ModelTier.LOCAL_FAST


def test_e1_hierarchical_plan_links_cross_app_dependencies_and_tiers():
    plan = build_hierarchical_plan(
        "Open Paint then switch to my browser and research hotels then organize files",
        cloud_opt_in=True,
    )
    assert plan.is_cross_app is True
    assert len(plan.nodes) == 3
    assert plan.nodes[0].app == "paint" and plan.nodes[0].tier == ModelTier.DETERMINISTIC
    assert plan.nodes[1].depends_on == ("host_1",) and plan.nodes[1].tier == ModelTier.CLOUD_OPT_IN
    assert plan.nodes[2].depends_on == ("host_2",) and "done:host_2" in plan.nodes[2].preconditions
