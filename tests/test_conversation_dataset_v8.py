import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import conversation_dataset_v8 as v8  # noqa: E402


def _row(rid, split, beh="respond_chat", lang="en", status="pending_human_review"):
    return {
        "id": rid,
        "group_id": f"g-{rid}",
        "split": split,
        "category": "everyday",
        "language": lang,
        "utterance": f"utterance {rid}",
        "normalized": f"utterance {rid}",
        "context": [],
        "dialogue_act": "chat",
        "expected_behavior": beh,
        "intent": "chat",
        "risk": "low",
        "review_status": status,
    }


def _dec(row, decision="approve", role="human", ts="2026-12-22T10:00:00Z", notes=""):
    return {
        "id": row["id"],
        "group_id": row["group_id"],
        "split": row["split"],
        "category": row["category"],
        "language": row["language"],
        "utterance": row["utterance"],
        "original_review_status": row["review_status"],
        "reviewer": "Prem",
        "reviewer_role": role,
        "reviewed_at": ts,
        "decision": decision,
        "notes": notes,
    }


def _write(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _make_src(tmp_path, eval_decided=True, native_role="native"):
    src = tmp_path / "v7"
    src.mkdir()
    verified = _row("t-verified", "train_candidate", beh="run_action", status="verified_existing")
    t_ok = _row("t-ok", "train_candidate")
    t_rej = _row("t-rej", "train_candidate", beh="ask_confirmation")
    t_pend = _row("t-pend", "train_candidate", beh="no_action")
    val = _row("e-val", "validation")
    val_verified = _row("e-val-verified", "validation", beh="run_action", status="verified_existing")
    frz = _row("e-frz", "frozen_test", beh="ask_clarification")
    fresh = _row("e-fresh", "fresh_unseen", lang="hi-en", status="pending_native_speaker_review")
    queue = [t_ok, t_rej, t_pend, val, frz, fresh]
    history = [_dec(t_ok), _dec(t_rej, "reject", notes="wrong label")]
    if eval_decided:
        history += [_dec(val), _dec(frz, "revise", notes="needs context"), _dec(fresh, role=native_role)]
    files = {
        "train_candidate.jsonl": [verified, t_ok, t_rej, t_pend],
        "validation.jsonl": [val, val_verified],
        "frozen_test.jsonl": [frz],
        "fresh_unseen.jsonl": [fresh],
        "review_queue.jsonl": queue,
        "review_history.jsonl": history,
        "excluded_pending_review.jsonl": [],
        "deferred_issues.jsonl": [],
        "intent_seed_catalog.jsonl": [],
        "train_approved.jsonl": [verified],
    }
    for name, rows in files.items():
        _write(src / name, rows)
    sha = {n: hashlib.sha256((src / n).read_bytes()).hexdigest() for n in files}
    (src / "MANIFEST.json").write_text(json.dumps({"sha256": sha}), encoding="utf-8")
    return src


def test_plan_promotes_approved_and_counts_pending_eval(tmp_path):
    p = v8.plan(_make_src(tmp_path, eval_decided=False))
    assert p["errors"] == []
    assert sorted(r["id"] for r in p["approved_rows"]) == ["t-ok", "t-verified"]
    assert p["skipped"] == {"reject": 1, "pending": 1}
    assert p["pending_eval"] == 3
    assert [(l["id"], l["decision"]) for l in p["eval_labels"]] == [("e-val-verified", "verified_existing")]
    assert "reviewer" not in p["eval_labels"][0]


def test_plan_hold_excludes_row_and_rejects_unknown_hold(tmp_path):
    src = _make_src(tmp_path)
    p = v8.plan(src, frozenset({"t-ok"}))
    assert [r["id"] for r in p["approved_rows"]] == ["t-verified"]
    assert p["skipped"]["owner_hold"] == 1
    bad = v8.plan(src, frozenset({"e-val"}))
    assert any("--hold" in e for e in bad["errors"])


def test_plan_rejects_code_mixed_decision_without_native_role(tmp_path):
    p = v8.plan(_make_src(tmp_path, native_role="human"))
    assert any("native" in e for e in p["errors"])


def test_plan_detects_modified_source_file(tmp_path):
    src = _make_src(tmp_path)
    with (src / "frozen_test.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(_row("e-extra", "frozen_test")) + "\n")
    assert any("frozen_test.jsonl" in e for e in v8.plan(src)["errors"])


def test_build_refuses_while_eval_pending(tmp_path):
    dst = tmp_path / "v8"
    assert v8.build(_make_src(tmp_path, eval_decided=False), dst) == 1
    assert not dst.exists()


def test_build_writes_snapshot_with_eval_labels_and_identical_eval_splits(tmp_path):
    src = _make_src(tmp_path)
    dst = tmp_path / "v8"
    assert v8.build(src, dst) == 0
    for split in v8.EVAL_SPLITS:
        assert (dst / f"{split}.jsonl").read_bytes() == (src / f"{split}.jsonl").read_bytes()
    train_ids = {json.loads(l)["id"] for l in (dst / "train_approved.jsonl").read_text(encoding="utf-8").splitlines()}
    assert train_ids == {"t-ok", "t-verified"}
    labels = [json.loads(l) for l in (dst / "eval_review_labels.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {l["id"]: l["decision"] for l in labels} == {"e-val": "approve", "e-val-verified": "verified_existing", "e-frz": "revise", "e-fresh": "approve"}
    assert next(l for l in labels if l["id"] == "e-fresh")["reviewer_role"] == "native"
    manifest = json.loads((dst / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["eval_excluded_ids"] == ["e-frz"]
    assert manifest["derived_from"] == "v7"
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((dst / name).read_bytes()).hexdigest() == digest
    assert v8.build(src, dst) == 1


@pytest.mark.parametrize("split", ["validation", "frozen_test", "fresh_unseen"])
def test_real_v7_eval_splits_never_written_by_plan(split):
    path = ROOT / "datasets" / "conversation_intelligence" / "v7" / f"{split}.jsonl"
    if not path.exists():
        pytest.skip("v7 dataset not present")
    before = path.read_bytes()
    v8.plan()
    assert path.read_bytes() == before


def test_build_with_allow_pending_eval_records_unreviewed_rows(tmp_path):
    src = _make_src(tmp_path, eval_decided=False)
    dst = tmp_path / "v8"
    assert v8.build(src, dst, allow_pending_eval=True) == 0
    manifest = json.loads((dst / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["eval_review_complete"] is False
    assert manifest["eval_pending_ids"] == ["e-fresh", "e-frz", "e-val"]
    labels = [json.loads(l) for l in (dst / "eval_review_labels.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(l["id"], l["decision"]) for l in labels] == [("e-val-verified", "verified_existing")]
    history = (dst / "review_history.jsonl").read_bytes()
    assert history == (src / "review_history.jsonl").read_bytes()


def test_build_complete_review_marks_manifest_complete(tmp_path):
    dst = tmp_path / "v8"
    assert v8.build(_make_src(tmp_path), dst) == 0
    manifest = json.loads((dst / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["eval_review_complete"] is True
    assert manifest["eval_pending_ids"] == []
