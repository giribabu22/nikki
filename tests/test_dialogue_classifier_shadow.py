"""Tests for read-only shadow logging (nikki/ai/dialogue_classifier_shadow.py) and v6 prep."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import dialogue_classifier as dc  # noqa: E402
from nikki.ai import dialogue_classifier_shadow as dcs  # noqa: E402

V5 = ROOT / "datasets" / "conversation_intelligence" / "v5"
V6 = ROOT / "datasets" / "conversation_intelligence" / "v6"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_shadow_default_off_and_refuses_on_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("NIKKI_DIALOGUE_CLASSIFIER", raising=False)
    monkeypatch.setattr(dcs, "_SHADOW_LOG_FILE", tmp_path / "shadow.jsonl")
    assert dcs.mode() == "off"
    assert dcs.enabled() is False
    assert dcs.observe("open chrome") is None
    assert not (tmp_path / "shadow.jsonl").exists()

    # Even setting "on" stays strictly "off" (no autonomous decision-making allowed).
    monkeypatch.setenv("NIKKI_DIALOGUE_CLASSIFIER", "on")
    assert dcs.mode() == "off"
    assert dcs.observe("open chrome") is None
    assert not (tmp_path / "shadow.jsonl").exists()


def test_shadow_features_and_abstention_match_trainer_exactly():
    samples = [
        {"id": "1", "utterance": "don't delete my files", "context": []},
        {"id": "2", "utterance": "now disable it", "context": [{"role": "nikki", "text": "Enable mode?"}]},
        {"id": "3", "utterance": "actually wait", "context": [{"role": "user", "text": "hi"}]},
        {"id": "4", "utterance": "open the", "context": []},
        {"id": "5", "utterance": "what time is it?", "context": []},
    ]
    for s in samples:
        assert dcs.extract_context_features(s["utterance"], s["context"]) == dc.extract_context_features(s)

    classes = ["chat", "action", "clarify_or_confirm", "no_action_or_cancel"]
    for row in (
        [0.8, 0.1, 0.05, 0.05],
        [0.1, 0.65, 0.15, 0.10],
        [float("nan"), 0.1, 0.1, 0.1],
    ):
        assert dcs.predict_with_abstention(classes, row, threshold=0.4, min_margin=0.05, chat_threshold=0.55, action_threshold=0.7) == dc.predict_with_abstention(
            classes, row, threshold=0.4, min_margin=0.05, chat_threshold=0.55, action_threshold=0.7
        )


def test_shadow_logs_telemetry_without_raw_text_and_fails_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_file = tmp_path / "shadow.jsonl"
    monkeypatch.setattr(dcs, "_SHADOW_LOG_FILE", log_file)
    monkeypatch.setenv("NIKKI_DIALOGUE_CLASSIFIER", "shadow")
    dcs._reset_cache_for_tests()

    # Valid dc-v1-en artifact (real CPU ONNX shadow run, read-only).
    secret_phrase = "don't delete my private tax files"
    ev = dcs.observe(secret_phrase, source="test")
    assert ev is not None
    assert ev["mode"] == "shadow"
    assert ev["model_version"] == "dc-v1-en"
    assert ev["error"] is None
    assert secret_phrase not in log_file.read_text(encoding="utf-8")
    assert len(ev["text_sha256_12"]) == 12

    # Missing/corrupted artifact fails closed to abstain without raising.
    monkeypatch.setenv("NIKKI_DIALOGUE_CLASSIFIER_ARTIFACT", str(tmp_path / "missing_art"))
    dcs._reset_cache_for_tests()
    ev_bad = dcs.observe("hello nikki", source="test")
    assert ev_bad is not None
    assert ev_bad["label"] == "abstain"
    assert ev_bad["error"] is not None


def test_v6_fixes_ev04_holds_out_reconfirm_and_preserves_v5():
    v5_m = json.loads((V5 / "MANIFEST.json").read_text(encoding="utf-8"))
    for fn, dg in v5_m["sha256"].items():
        assert _sha256(V5 / fn) == dg

    status = dc.verify_dataset_gates(V6, check_manifest=False)
    assert status["ready"] is True
    assert status["train_approved_count"] == 222
    assert status["errors"] == []

    v7 = ROOT / "datasets" / "conversation_intelligence" / "v7"
    v7_status = dc.verify_dataset_gates(v7, check_manifest=False)
    assert v7_status["ready"] is True
    assert v7_status["train_approved_count"] == 304
    assert v7_status["errors"] == []
    superseded = dc.verify_dataset_gates(v7)
    assert superseded["ready"] is False
    assert superseded["errors"] == ["SHA-256 mismatch or missing file: review_history.jsonl"]

    ta = dc.load_jsonl(V6 / "train_approved.jsonl")
    assert all(r["id"] != "ci-v4-0045" for r in ta)
    assert all(r["language"] not in dc.CODE_MIXED_LANGS for r in ta)

    tc_by_id = {r["id"]: r for r in dc.load_jsonl(V6 / "train_candidate.jsonl")}
    assert any(t["role"] == "nikki" for t in tc_by_id["ci-v4-0045"]["context"])
    assert tc_by_id["ci-v4-0045"]["review_status"] == "pending_human_review"

    pilots = V6 / "pilots"
    assert len(dc.load_jsonl(pilots / "v6_remaining_human_63.jsonl")) == 63
    assert len(dc.load_jsonl(pilots / "v6_reconfirm_0045_fixed.jsonl")) == 1
    native_18 = dc.load_jsonl(pilots / "v6_remaining_native_18.jsonl")
    assert len(native_18) == 18
    assert all(r["language"] in dc.CODE_MIXED_LANGS for r in native_18)
