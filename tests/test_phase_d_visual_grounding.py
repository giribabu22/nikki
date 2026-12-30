"""Phase D unit tests: hybrid visual grounding, secret scrubbing, and dynamic relocation."""
from __future__ import annotations

from nikki.agent.visual_grounding import (
    PERCEPTION_ORDER,
    VISION_MODEL_EVALUATION,
    VisualElement,
    build_screen_representation,
    verify_or_relocate_target,
)


def test_d1_perception_hierarchy_dedups_lower_trust_boxes_and_scrubs_secrets():
    scene = {
        "active_window": {"hwnd": 42},
        "elements": [
            {"id": "e1", "role": "btn", "name": "Save", "rect": [10, 10, 110, 50], "enabled": True},
            {"id": "e2", "role": "edit", "name": "Enter password", "rect": [10, 70, 200, 100], "enabled": True},
        ],
    }
    ocr_boxes = [
        {"text": "Save", "rect": [12, 12, 108, 48]},  # heavily overlaps UIA e1 -> dropped
        {"text": "Canvas Tool", "rect": [300, 10, 420, 50]},  # unique -> kept on fallback
    ]
    vision_boxes = [
        {"label": "Icon Gear", "rect": [500, 10, 540, 50], "confidence": 0.72},
    ]

    # When UIA already has >= 2 usable controls, fallback is not triggered.
    # Here e2 is protected, so usable_structured == 1 -> fallback triggers.
    rep = build_screen_representation(
        scene,
        ocr_boxes=ocr_boxes,
        vision_boxes=vision_boxes,
        min_uia_controls=2,
        allow_vision_fallback=True,
    )
    assert PERCEPTION_ORDER == ("uia", "app_api", "win32", "ocr", "vision_model")
    assert rep.used_fallback is True
    assert rep.sources_used == ("uia", "ocr", "vision_model")

    labels = [e.label for e in rep.elements]
    assert "Save" in labels
    assert "Canvas Tool" in labels
    assert "Icon Gear" in labels
    assert "Enter password" not in labels
    # UIA Save kept once; overlapping OCR Save deduplicated.
    assert [e for e in rep.elements if e.label == "Save"] == [
        e for e in rep.elements if e.source == "uia" and e.label == "Save"
    ]
    pw_elem = next(e for e in rep.elements if e.id == "e2")
    assert pw_elem.is_protected is True and pw_elem.label == ""


def test_d3_dynamic_relocation_unchanged_safe_drift_reauth_ambiguous_missing():
    expected = VisualElement("e1", "uia", "btn", "Apply", (100, 100, 180, 140))

    same = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": [{"id": "e1", "role": "btn", "name": "Apply", "rect": [100, 100, 180, 140]}]},
        min_uia_controls=0,
    )
    r_same = verify_or_relocate_target(expected, same)
    assert r_same.status == "unchanged" and r_same.needs_reauth is False

    small_move = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": [{"id": "e1", "role": "btn", "name": "Apply", "rect": [120, 110, 200, 150]}]},
        min_uia_controls=0,
    )
    r_small = verify_or_relocate_target(expected, small_move, max_drift_px=64)
    assert r_small.status == "relocated" and r_small.needs_reauth is False and r_small.drift_px < 64

    big_move = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": [{"id": "e1", "role": "btn", "name": "Apply", "rect": [400, 100, 480, 140]}]},
        min_uia_controls=0,
    )
    r_big = verify_or_relocate_target(expected, big_move, max_drift_px=64)
    assert r_big.status == "relocated" and r_big.needs_reauth is True and r_big.drift_px == 300.0

    # Source degraded (uia -> ocr) always demands re-authorization.
    ocr_only = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": []},
        ocr_boxes=[{"text": "Apply", "rect": [100, 100, 180, 140]}],
        min_uia_controls=2,
    )
    r_deg = verify_or_relocate_target(expected, ocr_only)
    assert r_deg.status == "relocated" and r_deg.needs_reauth is True

    ambiguous = build_screen_representation(
        {
            "active_window": {"hwnd": 1},
            "elements": [
                {"id": "e1", "role": "btn", "name": "Apply", "rect": [10, 10, 50, 40]},
                {"id": "e2", "role": "btn", "name": "Apply", "rect": [100, 10, 140, 40]},
            ],
        },
        min_uia_controls=0,
    )
    r_amb = verify_or_relocate_target(expected, ambiguous)
    assert r_amb.status == "ambiguous" and r_amb.target is None

    empty = build_screen_representation({"active_window": {"hwnd": 1}, "elements": []}, min_uia_controls=0)
    assert verify_or_relocate_target(expected, empty).status == "missing"

    protected = VisualElement("e9", "uia", "edit", "Password", (0, 0, 100, 30), is_protected=True)
    assert verify_or_relocate_target(protected, empty).status == "protected"


def test_d4_vision_model_evaluation_has_no_heavy_default_bundle():
    bundled = [m for m in VISION_MODEL_EVALUATION if m["bundle_default"]]
    assert len(bundled) == 1 and "Windows OCR" in bundled[0]["name"]
    names = " ".join(m["name"] for m in VISION_MODEL_EVALUATION)
    assert "OmniParser" in names and "UI-TARS" in names
