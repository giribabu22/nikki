"""Deterministic tests for scripts/conversation_training_pipeline.py."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import conversation_training_pipeline as ctp  # noqa: E402
import dialogue_classifier as dc  # noqa: E402

V4 = ROOT / "datasets" / "conversation_intelligence" / "v4"
V5 = ROOT / "datasets" / "conversation_intelligence" / "v5"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    path.write_bytes(body.encode("utf-8"))


def _make_mini_ds(ds_dir: Path, per_class: int = 8) -> Path:
    ds_dir.mkdir(parents=True, exist_ok=True)
    templates = {
        "chat": ("respond_chat", "chat", "tell me a story about planet {i}"),
        "action": ("run_action", "OPEN_APP", "open notepad window {i}"),
        "clarify_or_confirm": ("ask_clarification", "clarify", "delete temporary draft {i}"),
        "no_action_or_cancel": ("no_action", "none", "do not start timer {i}"),
    }
    train, val, ft, fr = [], [], [], []
    for cls, (beh, intent, tmpl) in templates.items():
        for i in range(per_class):
            train.append({
                "id": f"tr-{cls}-{i}", "group_id": f"g-tr-{cls}-{i}", "split": "train_candidate",
                "category": "everyday", "language": "en", "review_status": "verified_existing",
                "utterance": tmpl.format(i=i), "normalized": tmpl.format(i=i),
                "context": [], "dialogue_act": "chat", "expected_behavior": beh,
                "intent": intent, "risk": "low", "source": "existing", "source_ref": "fixture",
            })
        for bucket, prefix, split, offset in (
            (val, "va", "validation", 100),
            (ft, "ft", "frozen_test", 200),
            (fr, "fr", "fresh_unseen", 300),
        ):
            for i in range(2):
                text = tmpl.format(i=offset + i) + f" eval {split}"
                bucket.append({
                    "id": f"{prefix}-{cls}-{i}", "group_id": f"g-{prefix}-{cls}-{i}", "split": split,
                    "category": "everyday", "language": "en", "review_status": "verified_existing",
                    "utterance": text, "normalized": text,
                    "context": [], "dialogue_act": "chat", "expected_behavior": beh,
                    "intent": intent, "risk": "low", "source": "existing", "source_ref": "fixture",
                })
    _write_jsonl(ds_dir / "train_approved.jsonl", train)
    _write_jsonl(ds_dir / "validation.jsonl", val)
    _write_jsonl(ds_dir / "frozen_test.jsonl", ft)
    _write_jsonl(ds_dir / "fresh_unseen.jsonl", fr)
    (ds_dir / "MANIFEST.json").write_text(json.dumps({
        "version": ds_dir.name,
        "sha256": {
            fn: _sha256(ds_dir / fn)
            for fn in ("train_approved.jsonl", "validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl")
        },
    }), encoding="utf-8")
    return ds_dir


def test_latest_dataset_detection_and_validation():
    latest = ctp.detect_latest_dataset()
    assert latest == "v7"
    policy = ctp.load_policy()
    v4_val = ctp.validate_dataset_full(V4, policy)
    assert v4_val["ready"] is False
    v5_val = ctp.validate_dataset_full(V5, policy)
    assert v5_val["ready"] is True
    assert v5_val["errors"] == []
    v7_val = ctp.validate_dataset_full(ROOT / "datasets" / "conversation_intelligence" / "v7", policy)
    assert v7_val["ready"] is True
    assert v7_val["errors"] == []


def test_contradictory_review_note_blocks_dataset_validation(tmp_path: Path):
    ds = _make_mini_ds(tmp_path / "v9", per_class=6)
    row = dc.load_jsonl(ds / "train_approved.jsonl")[0]
    row["review_status"] = "pending_human_review"
    _write_jsonl(ds / "review_queue.jsonl", [row])
    _write_jsonl(ds / "review_history.jsonl", [{
        "id": row["id"], "group_id": row["group_id"], "split": row["split"],
        "category": row["category"], "language": row["language"],
        "original_review_status": "pending_human_review",
        "reviewer": "Prem", "reviewer_role": "human", "reviewed_at": "2026-12-21T10:00:00Z",
        "decision": "approve", "notes": "reject", "utterance": row["utterance"],
    }])
    policy = ctp.load_policy()
    policy["classifier"]["min_approved_per_class"] = 6
    res = ctp.validate_dataset_full(ds, policy, require_frozen=False)
    assert res["ready"] is False
    assert any("contradictory approve note" in e for e in res["errors"])


def test_duplicate_run_trigger_guard_and_delta_threshold(tmp_path: Path):
    ds = _make_mini_ds(tmp_path / "v1", per_class=6)
    policy = ctp.load_policy()
    policy["classifier"]["min_approved_per_class"] = 6
    policy["classifier"]["min_new_approved_for_retrain"] = 10
    reg_path = tmp_path / "registry.json"

    res1 = dc.train_and_evaluate(ds, "dc-test-1", tmp_path / "a1", min_per_class=6, require_frozen=False, use_minilm=False)
    ctp.register_candidate(res1["manifest"], tmp_path / "a1", dataset_dir=ds, policy=policy, registry_path=reg_path)
    reg = ctp.load_registry(reg_path)

    # Identical dataset/policy fingerprint is blocked.
    elig_same = ctp.check_retrain_eligibility(ds, policy, reg)
    assert elig_same["eligible"] is False
    assert "duplicate_run_blocked" in elig_same["reason"]

    # Adding only 1 row (< min_new_approved_for_retrain=10) still blocks automatic retrain.
    rows = dc.load_jsonl(ds / "train_approved.jsonl")
    extra = dict(rows[0])
    extra["id"] = "tr-extra-1"
    extra["group_id"] = "g-extra-1"
    extra["utterance"] = "completely different extra story about mars"
    rows.append(extra)
    _write_jsonl(ds / "train_approved.jsonl", rows)
    m = json.loads((ds / "MANIFEST.json").read_text(encoding="utf-8"))
    m["sha256"]["train_approved.jsonl"] = _sha256(ds / "train_approved.jsonl")
    (ds / "MANIFEST.json").write_text(json.dumps(m), encoding="utf-8")

    elig_small = ctp.check_retrain_eligibility(ds, policy, reg)
    assert elig_small["eligible"] is False
    assert "insufficient_new_approved_examples" in elig_small["reason"]

    # --force overrides trigger guard cleanly.
    elig_force = ctp.check_retrain_eligibility(ds, policy, reg, force=True)
    assert elig_force["eligible"] is True


def test_registry_approval_enforcement_and_rollback(tmp_path: Path):
    policy = ctp.load_policy()
    reg_path = tmp_path / "registry.json"
    ds = _make_mini_ds(tmp_path / "v1", per_class=6)

    def _entry(ver: str, fa: int, f1: float) -> dict:
        return {
            "model_name": "nikki_dialogue_act_classifier",
            "model_family": "minilm_ctx_lr",
            "model_version": ver,
            "dataset_version": "v1",
            "train_approved_count": 24,
            "validation_summary": {"false_actions": fa, "macro_f1": f1},
            "frozen_test_summary": {"false_actions": fa, "macro_f1": f1},
            "fresh_unseen_summary": {"false_actions": fa, "macro_f1": f1},
            "resources": {"single_turn_latency_ms": {"p90_ms": 3.0}},
        }

    # Approve v1 (passes all gates).
    ctp.register_candidate(_entry("v1", 0, 0.90), tmp_path / "a1", dataset_dir=ds, policy=policy, registry_path=reg_path)
    with pytest.raises(ValueError, match="Invalid approver identity"):
        ctp.approve_model_version("v1", "ai-bot", policy=policy, registry_path=reg_path)
    with pytest.raises(ValueError, match="Invalid approver identity"):
        ctp.approve_model_version("v1", "YOUR REAL NAME", policy=policy, registry_path=reg_path)
    approved1 = ctp.approve_model_version("v1", "Prem", policy=policy, registry_path=reg_path)
    assert approved1["approval_status"] == "approved"

    # Cannot overwrite an already-approved version.
    with pytest.raises(ValueError, match="Refusing to overwrite approved"):
        ctp.register_candidate(_entry("v1", 0, 0.91), tmp_path / "a1", dataset_dir=ds, policy=policy, registry_path=reg_path)

    # Cannot approve a model with false_actions > 0 even with --allow-shadow-only!
    ctp.register_candidate(_entry("v2-bad", 1, 0.95), tmp_path / "a2", dataset_dir=ds, policy=policy, registry_path=reg_path)
    with pytest.raises(RuntimeError, match="non-zero false actions"):
        ctp.approve_model_version("v2-bad", "Prem", policy=policy, registry_path=reg_path, allow_shadow_approval=True)

    # Cannot approve a low-F1 model for production, but comparison marks hold_shadow_candidate_only.
    ctp.register_candidate(_entry("v2-low", 0, 0.50), tmp_path / "a3", dataset_dir=ds, policy=policy, registry_path=reg_path)
    with pytest.raises(RuntimeError, match="failed gates"):
        ctp.approve_model_version("v2-low", "Prem", policy=policy, registry_path=reg_path)

    # Approve v3 and rollback cleanly to v1!
    ctp.register_candidate(_entry("v3", 0, 0.92), tmp_path / "a4", dataset_dir=ds, policy=policy, registry_path=reg_path)
    ctp.approve_model_version("v3", "Prem", policy=policy, registry_path=reg_path)
    reg_mid = ctp.load_registry(reg_path)
    assert reg_mid["active_approved"]["nikki_dialogue_act_classifier"] == "v3"

    rb = ctp.rollback_model("nikki_dialogue_act_classifier", "Prem", registry_path=reg_path)
    assert rb["rolled_back_from"] == "v3"
    assert rb["active_now"] == "v1"


def test_compare_models_flags_false_action_regression():
    policy = ctp.load_policy()
    base = {
        "model_version": "b1",
        "evaluation_results": {
            "validation": {"false_actions": 0, "macro_f1": 0.90},
            "frozen_test": {"false_actions": 0, "macro_f1": 0.90},
            "fresh_unseen": {"false_actions": 0, "macro_f1": 0.90},
        },
        "resources": {"single_turn_latency_ms": {"p90_ms": 3.0}},
    }
    cand = {
        "model_version": "c2",
        "evaluation_results": {
            "validation": {"false_actions": 0, "macro_f1": 0.95},
            "frozen_test": {"false_actions": 1, "macro_f1": 0.95},
            "fresh_unseen": {"false_actions": 0, "macro_f1": 0.95},
        },
        "resources": {"single_turn_latency_ms": {"p90_ms": 3.0}},
    }
    res = ctp.compare_model_entries(cand, base, policy)
    assert res["regressed_false_actions"] is True
    assert res["recommendation"] == "hold_shadow_candidate_only"


def test_qlora_readiness_reports_missing_deps_instead_of_silently_continuing():
    policy = ctp.load_policy()
    readiness = ctp.check_qlora_readiness(policy)
    assert readiness["ready"] is False
    assert readiness["installed_packages"]["torch"] is False
    assert readiness["installed_packages"]["datasets_hf"] is False
    assert readiness["gemma_finetuning_enabled"] is False
    assert len(readiness["blockers"]) >= 1
