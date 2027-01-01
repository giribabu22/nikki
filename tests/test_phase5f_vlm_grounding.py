"""Phase 5F unit tests: optional Tier 3 local VLM pack manager and escalation gating."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from nikki.agent import vlm_pack
from nikki.agent.visual_grounding import (
    VISION_MODEL_EVALUATION,
    build_screen_representation,
    run_tier3_grounding,
    should_escalate_to_tier3,
)


def test_only_apache2_compact_packs_are_installable_and_never_bundled():
    bundled = [m for m in VISION_MODEL_EVALUATION if m["bundle_default"]]
    assert len(bundled) == 1 and "Windows OCR" in bundled[0]["name"]

    qwen25 = next(m for m in VISION_MODEL_EVALUATION if "Qwen2.5-VL-3B" in m["name"])
    assert "Research License" in qwen25["license"]
    assert qwen25["pack_id"] is None

    assert set(vlm_pack.VLM_PACKS) == {"ui-tars-2b-q4", "qwen2-vl-2b-q4"}
    for spec in vlm_pack.VLM_PACKS.values():
        assert spec.license == "Apache-2.0"
        assert spec.bundle_default is False


def test_pack_status_is_offline_and_verifies_sha256(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NIKKI_VLM_PACK_ENABLED", raising=False)
    monkeypatch.delenv("NIKKI_AGENT_CLOUD_ESCALATE", raising=False)

    missing = vlm_pack.pack_status("ui-tars-2b-q4", base_dir=tmp_path)
    assert missing["installed"] is False
    assert missing["verified"] is False
    assert missing["enabled"] is False
    assert missing["bundle_default"] is False

    target = tmp_path / vlm_pack.VLM_PACKS["ui-tars-2b-q4"].filename
    data = b"dummy-gguf-bytes"
    target.write_bytes(data)
    good_sha = hashlib.sha256(data).hexdigest()

    ok = vlm_pack.pack_status("ui-tars-2b-q4", base_dir=tmp_path, expected_sha256=good_sha)
    assert ok["installed"] is True and ok["verified"] is True

    bad = vlm_pack.pack_status("ui-tars-2b-q4", base_dir=tmp_path, expected_sha256="0" * 64)
    assert bad["installed"] is True and bad["verified"] is False


def test_tier3_escalation_requires_sparse_uia_ocr_miss_and_opt_in():
    rich_uia = build_screen_representation(
        {
            "active_window": {"hwnd": 1},
            "elements": [
                {"id": "e1", "role": "btn", "name": "Open", "rect": [0, 0, 60, 30]},
                {"id": "e2", "role": "btn", "name": "Save", "rect": [70, 0, 130, 30]},
            ],
        },
        min_uia_controls=2,
    )
    assert should_escalate_to_tier3(rich_uia, query="crop", pack_enabled=True) == (False, "uia_sufficient")

    sparse_with_ocr = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": []},
        ocr_boxes=[{"text": "Crop Tool", "rect": [10, 10, 90, 40]}],
        min_uia_controls=2,
    )
    assert should_escalate_to_tier3(sparse_with_ocr, query="crop", pack_enabled=True) == (False, "ocr_hit")

    sparse_miss = build_screen_representation(
        {"active_window": {"hwnd": 1}, "elements": []},
        ocr_boxes=[{"text": "File", "rect": [10, 10, 50, 30]}],
        min_uia_controls=2,
    )
    assert should_escalate_to_tier3(sparse_miss, query="crop", pack_enabled=False, cloud_escalate=False) == (
        False,
        "disabled",
    )
    assert should_escalate_to_tier3(sparse_miss, query="crop", pack_enabled=True, cloud_escalate=True) == (
        True,
        "local_vlm",
    )
    assert should_escalate_to_tier3(sparse_miss, query="crop", pack_enabled=False, cloud_escalate=True) == (
        True,
        "cloud",
    )


def test_run_tier3_grounding_sanitizes_and_never_runs_when_disabled():
    calls = []

    class _FakeGrounder:
        def detect(self, image_bytes, *, width, height, query=""):
            calls.append((width, height, query))
            return [
                {"label": "Gear icon", "bbox": [10, 10, 40, 40], "confidence": 0.88},
                {"label": "Password icon", "bbox": [50, 10, 80, 40], "confidence": 0.90},
                {"label": "Bad box", "bbox": [90, 90, 20, 20], "confidence": 0.70},
            ]

    sparse = build_screen_representation({"active_window": {"hwnd": 1}, "elements": []}, min_uia_controls=2)
    assert (
        run_tier3_grounding(
            b"png", width=800, height=600, query="gear", screen=sparse, grounder=_FakeGrounder(),
            pack_enabled=False, cloud_escalate=False,
        )
        == []
    )
    assert calls == []

    detections = run_tier3_grounding(
        b"png", width=800, height=600, query="gear", screen=sparse, grounder=_FakeGrounder(),
        pack_enabled=True, cloud_escalate=False,
    )
    assert len(calls) == 1
    assert len(detections) == 1  # bad bbox & secret label dropped
    assert detections[0]["label"] == "Gear icon"
    assert detections[0]["source"] == "vision_model"


def test_ollama_local_vlm_grounder_rejects_cloud_tags_and_clamps_boxes(monkeypatch):
    g_cloud = vlm_pack.OllamaLocalVlmGrounder(model="qwen2-vl:cloud")
    with pytest.raises(RuntimeError, match="Refused cloud model"):
        g_cloud.detect(b"img", width=100, height=100, query="gear")

    g = vlm_pack.OllamaLocalVlmGrounder(model="ui-tars-2b:q4")

    def fake_post(route, payload):
        if route == "show":
            return {"capabilities": ["vision"], "model_info": {"arch": "qwen2vl"}}
        return {
            "response": json.dumps({
                "elements": [
                    {"label": "Crop", "bbox": [-5, 10, 150, 60], "confidence": 1.7},
                ]
            })
        }

    monkeypatch.setattr(g, "_post", fake_post)
    found = g.detect(b"img", width=100, height=80, query="crop")
    assert found == [
        {"label": "Crop", "bbox": [0, 10, 100, 60], "confidence": 1.0, "role": "icon", "source": "vision_model"}
    ]
