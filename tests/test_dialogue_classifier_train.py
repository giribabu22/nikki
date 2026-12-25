"""Deterministic unit and integration tests for Step 4 dialogue-act classifier."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import dialogue_classifier as dc  # noqa: E402

V4 = ROOT / "datasets" / "conversation_intelligence" / "v4"
V5 = ROOT / "datasets" / "conversation_intelligence" / "v5"
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    path.write_bytes(body.encode("utf-8"))


def _make_mini_dataset(ds_dir: Path, per_class: int = 8) -> Path:
    ds_dir.mkdir(parents=True, exist_ok=True)
    templates = {
        "chat": ("respond_chat", "chat", "tell me a fun fact about space number {i}"),
        "action": ("run_action", "OPEN_APP", "open calculator app session {i}"),
        "clarify_or_confirm": ("ask_clarification", "clarify", "delete the draft file number {i}"),
        "no_action_or_cancel": ("no_action", "none", "do not run alarm task number {i}"),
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
                text = tmpl.format(i=offset + i) + f" variant {split}"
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
    manifest = {
        "version": "mini",
        "sha256": {
            fn: _sha256(ds_dir / fn)
            for fn in ("train_approved.jsonl", "validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl")
        },
    }
    (ds_dir / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    return ds_dir


def test_v5_gate_ready_and_v4_remains_locked_and_untouched():
    v4_status = dc.verify_dataset_gates(V4)
    assert v4_status["ready"] is False
    v4_m = json.loads((V4 / "MANIFEST.json").read_text(encoding="utf-8"))
    for fn, dg in v4_m["sha256"].items():
        assert _sha256(V4 / fn) == dg

    v5_status = dc.verify_dataset_gates(V5)
    assert v5_status["ready"] is True
    assert v5_status["errors"] == []
    assert v5_status["train_approved_count"] == 223
    for cls in dc.COARSE_CLASSES:
        assert v5_status["class_counts"][cls] >= dc.MIN_APPROVED_PER_CLASS
    # No code-mixed rows promoted into v5 train_approved.jsonl.
    ta = dc.load_jsonl(V5 / "train_approved.jsonl")
    assert all(r["language"] not in dc.CODE_MIXED_LANGS for r in ta)
    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    for rel, dg in frozen["files"].items():
        assert _sha256(ROOT / rel) == dg


def test_train_refuses_locked_v4_dataset(tmp_path: Path):
    with pytest.raises(RuntimeError, match="TRAINING GATE LOCKED"):
        dc.train_and_evaluate(V4, "blocked-test", tmp_path / "blocked", use_minilm=False)
    assert not (tmp_path / "blocked" / "model.joblib").exists()


def test_evaluate_predictions_reports_confusion_abstention_and_brier():
    rows = [
        {"id": "1", "split": "validation", "category": "everyday", "language": "en", "review_status": "verified_existing", "expected_behavior": "respond_chat", "utterance": "hi"},
        {"id": "2", "split": "validation", "category": "safety_ambiguity", "language": "en", "review_status": "human_approved", "expected_behavior": "no_action", "utterance": "don't delete"},
        {"id": "3", "split": "validation", "category": "everyday", "language": "en", "review_status": "verified_existing", "expected_behavior": "run_action", "utterance": "open calc"},
    ]
    preds = ["chat", "action", "abstain"]
    probs = [
        {"chat": 0.9, "action": 0.05, "clarify_or_confirm": 0.03, "no_action_or_cancel": 0.02},
        {"chat": 0.1, "action": 0.7, "clarify_or_confirm": 0.1, "no_action_or_cancel": 0.1},
        {"chat": 0.25, "action": 0.25, "clarify_or_confirm": 0.25, "no_action_or_cancel": 0.25},
    ]
    ev = dc.evaluate_predictions(rows, preds, probs)
    assert ev["abstained"] == 1
    assert ev["abstention_rate"] == round(1 / 3, 4)
    assert ev["accuracy"] == round(1 / 3, 4)
    assert ev["accuracy_answered"] == 0.5
    assert ev["false_actions"] == 1
    assert ev["gates"]["zero_false_actions"] is False
    assert ev["confusion_matrix"]["no_action_or_cancel"]["action"] == 1
    assert ev["confusion_matrix"]["action"]["abstain"] == 1
    assert ev["brier_score"] is not None and ev["brier_score"] > 0
    assert "safety_ambiguity" in ev["by_category"]


def test_action_threshold_abstains_uncertain_action():
    classes = ["chat", "action", "clarify_or_confirm", "no_action_or_cancel"]
    label, _ = dc.predict_with_abstention(
        classes, [0.10, 0.62, 0.20, 0.08],
        threshold=0.45, min_margin=0.05, chat_threshold=0.75, action_threshold=0.70,
    )
    assert label == "abstain"


def test_train_save_load_determinism_and_tamper_detection(tmp_path: Path):
    ds = _make_mini_dataset(tmp_path / "mini_ds", per_class=8)
    out1 = tmp_path / "art1"
    out2 = tmp_path / "art2"
    r1 = dc.train_and_evaluate(
        ds, "mini-v1", out1, min_per_class=6, require_frozen=False, use_minilm=False, random_state=42
    )
    r2 = dc.train_and_evaluate(
        ds, "mini-v1", out2, min_per_class=6, require_frozen=False, use_minilm=False, random_state=42
    )
    assert r1["manifest"]["selected_candidate"] == r2["manifest"]["selected_candidate"]
    assert r1["eval_report"]["validation"]["macro_f1"] == r2["eval_report"]["validation"]["macro_f1"]
    assert r1["manifest"]["deployment_status"] == "shadow_candidate_only"
    assert r1["manifest"]["approval_status"] == "pending_owner_approval"
    safety = r1["manifest"]["action_safety"]
    thr = r1["manifest"]["thresholds"]
    assert safety["out_of_fold_used"] is True
    assert thr["action_disabled"] is (thr["action_threshold"] is None)
    if thr["action_threshold"] is not None:
        assert thr["action_threshold"] >= safety["min_action_threshold"]
    assert r1["eval_report"]["validation"]["calibration"]["n"] > 0
    assert r1["eval_report"]["action_safety"] == r2["eval_report"]["action_safety"]

    # Shadow predict works on clean artifact.
    sp = dc.shadow_predict(out1, "do not run alarm task 99")
    assert sp["error"] is None
    assert sp["mode"] == "shadow_only"

    # Tampered model.joblib fails closed!
    model_path = out1 / "model.joblib"
    model_path.write_bytes(model_path.read_bytes() + b"tamper")
    with pytest.raises(ValueError, match="Artifact integrity check failed"):
        dc.load_artifact(out1)

    # Shadow predict fails closed to 'abstain' instead of crashing.
    sp_bad = dc.shadow_predict(out1, "open calculator")
    assert sp_bad["label"] == "abstain"
    assert sp_bad["error"] is not None
