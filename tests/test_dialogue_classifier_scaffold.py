"""Deterministic unit tests for Phase 4A dialogue classifier scaffold.

Does NOT train on v3 and does NOT modify any dataset or production code.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import dialogue_classifier as dc  # noqa: E402

V3 = ROOT / "datasets" / "conversation_intelligence" / "v3"


def _row(rid, utt, beh="respond_chat", split="train_candidate", status="human_approved", lang="en", ctx=None, group="g1", stt=None):
    return {
        "id": rid,
        "group_id": group,
        "split": split,
        "language": lang,
        "review_status": status,
        "utterance": utt,
        "expected_behavior": beh,
        "context": ctx or [],
        "stt": stt,
    }


@pytest.mark.parametrize(("beh", "expected"), [
    ("run_action", "action"),
    ("respond_chat", "chat"),
    ("acknowledge", "chat"),
    ("answer_pending_question", "chat"),
    ("ask_clarification", "clarify_or_confirm"),
    ("ask_confirmation", "clarify_or_confirm"),
    ("no_action", "no_action_or_cancel"),
    ("safe_cancel", "no_action_or_cancel"),
    ("repeat_request", "no_action_or_cancel"),
])
def test_coarse_label_mapping(beh, expected):
    assert dc.coarse_label({"id": "x", "expected_behavior": beh}) == expected


def test_coarse_label_rejects_unknown():
    with pytest.raises(ValueError):
        dc.coarse_label({"id": "x", "expected_behavior": "magic"})


def test_context_features_are_deterministic_and_never_invent_confidence():
    sample = _row(
        "r1",
        "no i meant open",
        ctx=[{"role": "nikki", "text": "Open Notepad?"}],
        stt={"confidence": None},
    )
    f1 = dc.extract_context_features(sample)
    f2 = dc.extract_context_features(sample)
    assert f1 == f2
    assert len(f1) == 10
    assert f1[0] == 1.0  # has_context
    assert f1[1] == 1.0  # last_turn_is_nikki_question
    assert f1[4] == 1.0  # has_negation_token
    assert f1[5] == 1.0  # has_correction_cue
    assert f1[8] == 0.0 and f1[9] == 0.0  # confidence=None never faked

    telugu = _row("r2", "నమస్కారం నిక్కీ")
    assert dc.extract_context_features(telugu)[7] == 1.0
    hindi = _row("r3", "मुझे गाना चला दो")
    assert dc.extract_context_features(hindi)[7] == 2.0


def test_v3_gate_check_currently_locks_training():
    status = dc.verify_dataset_gates(V3)
    assert status["ready"] is False
    assert status["train_approved_count"] == 105
    assert status["class_counts"] == {
        "chat": 4,
        "action": 100,
        "clarify_or_confirm": 1,
        "no_action_or_cancel": 0,
    }
    assert any("class 'chat'" in e for e in status["errors"])
    assert any("class 'clarify_or_confirm'" in e for e in status["errors"])
    assert any("class 'no_action_or_cancel'" in e for e in status["errors"])


def test_gate_blocks_unreviewed_native_and_leakage(tmp_path):
    for name in ("validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl"):
        (tmp_path / name).write_text(
            json.dumps(_row("e1", "tell me about solar eclipses", split=name.removesuffix(".jsonl"), group="g_eval")) + "\n",
            encoding="utf-8",
        )
    bad_train = [
        _row("t1", "hello there", status="pending_human_review", group="g1"),
        _row("t2", "chrome khol do", lang="hi-en", status="verified_existing", group="g2"),
        _row("t3", "tell me about solar eclipses", status="human_approved", group="g3"),
        _row("t4", "unrelated phrase", status="human_approved", group="g_eval"),
    ]
    (tmp_path / "train_approved.jsonl").write_text(
        "\n".join(json.dumps(r) for r in bad_train) + "\n",
        encoding="utf-8",
    )
    status = dc.verify_dataset_gates(tmp_path, min_per_class=1, check_manifest=False, require_frozen=False, check_legacy_text=False)
    assert status["ready"] is False
    joined = "\n".join(status["errors"])
    assert "unapproved review_status" in joined
    assert "code-mixed hi-en" in joined
    assert "exact utterance leak" in joined
    assert "group_id overlap" in joined
    assert "missing valid human reviewer" in joined
    assert "no matching entry in review_history.jsonl" in joined


def test_h1_abstention_fails_closed_on_nan_inf_negative_and_mismatch():
    classes = ["chat", "action"]
    assert dc.predict_with_abstention(classes, [float("nan"), 0.1]) == ("abstain", {})
    assert dc.predict_with_abstention(classes, [float("inf"), 0.1]) == ("abstain", {})
    assert dc.predict_with_abstention(classes, [-0.2, 0.9]) == ("abstain", {})
    assert dc.predict_with_abstention(classes, [0.9]) == ("abstain", {})
    assert dc.predict_with_abstention([], []) == ("abstain", {})


def test_h2_short_exact_leak_caught_only_when_context_matches(tmp_path):
    for name in ("validation.jsonl", "fresh_unseen.jsonl"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "frozen_test.jsonl").write_text(
        json.dumps(_row("e1", "open chrome", beh="run_action", split="frozen_test", group="ge")) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "train_approved.jsonl").write_text(
        json.dumps(_row("t1", "open chrome", beh="run_action", status="verified_existing", group="gt")) + "\n",
        encoding="utf-8",
    )
    leak = dc.verify_dataset_gates(tmp_path, min_per_class=0, check_manifest=False, require_frozen=False, check_legacy_text=False)
    assert leak["ready"] is False
    assert any("exact utterance leak" in e for e in leak["errors"])

    # Different context on short utterance is permitted.
    (tmp_path / "train_approved.jsonl").write_text(
        json.dumps(_row("t1", "open chrome", beh="run_action", status="verified_existing", group="gt",
                        ctx=[{"role": "nikki", "text": "Which browser?"}])) + "\n",
        encoding="utf-8",
    )
    ok = dc.verify_dataset_gates(tmp_path, min_per_class=0, check_manifest=False, require_frozen=False, check_legacy_text=False)
    assert ok["ready"] is True


def test_h3_empty_manifest_and_missing_frozen_fail_closed(tmp_path):
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"sha256": {}}), encoding="utf-8")
    (tmp_path / "train_approved.jsonl").write_text(
        json.dumps(_row("t1", "open notepad", beh="run_action", status="verified_existing", group="g1")) + "\n",
        encoding="utf-8",
    )
    status = dc.verify_dataset_gates(tmp_path, min_per_class=0, frozen_json=tmp_path / "missing.json")
    assert status["ready"] is False
    joined = "\n".join(status["errors"])
    assert "sha256 map is missing or empty" in joined
    assert "Missing FROZEN.json" in joined


def test_h4_human_approved_requires_history_and_native_role(tmp_path):
    for name in ("validation.jsonl", "frozen_test.jsonl", "fresh_unseen.jsonl"):
        (tmp_path / name).write_text("", encoding="utf-8")
    row = _row("t1", "chrome khol do", beh="run_action", lang="hi-en", status="human_approved", group="g1")
    row["reviewer"] = "RK"
    row["reviewed_at"] = "2026-12-21T10:00:00Z"
    row["reviewer_role"] = "human"  # NOT native!
    (tmp_path / "train_approved.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (tmp_path / "review_history.jsonl").write_text(
        json.dumps({"id": "t1", "reviewer": "RK", "reviewer_role": "human", "reviewed_at": "2026-12-21T10:00:00Z", "decision": "approve"}) + "\n",
        encoding="utf-8",
    )
    status = dc.verify_dataset_gates(tmp_path, min_per_class=0, check_manifest=False, require_frozen=False, check_legacy_text=False)
    assert status["ready"] is False
    assert any("requires reviewer_role='native'" in e for e in status["errors"])

    row["reviewer_role"] = "native"
    (tmp_path / "train_approved.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (tmp_path / "review_history.jsonl").write_text(
        json.dumps({"id": "t1", "reviewer": "RK", "reviewer_role": "native", "reviewed_at": "2026-12-21T10:00:00Z", "decision": "approve"}) + "\n",
        encoding="utf-8",
    )
    ok = dc.verify_dataset_gates(tmp_path, min_per_class=0, check_manifest=False, require_frozen=False, check_legacy_text=False)
    assert ok["ready"] is True


def test_m2_l1_l2_precision_split_empty_gate_and_negation_punct():
    empty = dc.evaluate_predictions([], [])
    assert empty["gates"]["zero_false_actions"] is False
    assert "per_class_precision" in empty and "by_split" in empty

    neg_punct = dc.extract_context_features(_row("n1", "no, don't."))
    assert neg_punct[4] == 1.0

    rows = [_row("a", "hi", beh="respond_chat", split="frozen_test", ctx=[{"role": "user", "text": "hey"}])]
    res = dc.evaluate_predictions(rows, ["action"])
    assert res["by_split"]["frozen_test"]["false_actions"] == 1
    assert res["by_language"]["en"]["false_actions"] == 1
    assert res["misses"][0]["context"] == [{"role": "user", "text": "hey"}]


def test_predict_with_abstention_enforces_asymmetric_chat_threshold():
    classes = ["chat", "action", "clarify_or_confirm", "no_action_or_cancel"]
    label, _ = dc.predict_with_abstention(classes, [0.65, 0.25, 0.05, 0.05])
    assert label == "abstain"  # chat requires >= 0.75
    label_ok, _ = dc.predict_with_abstention(classes, [0.80, 0.10, 0.05, 0.05])
    assert label_ok == "chat"
    label_margin, _ = dc.predict_with_abstention(classes, [0.58, 0.40, 0.01, 0.01], min_margin=0.20)
    assert label_margin == "abstain"


def test_evaluate_predictions_flags_false_actions_and_slices():
    rows = [
        _row("a", "hi", beh="respond_chat", lang="en"),
        _row("b", "open paint", beh="run_action", lang="en"),
        _row("c", "don't open it", beh="no_action", lang="en"),
        _row("d", "open it", beh="ask_clarification", lang="en-IN"),
    ]
    perfect = dc.evaluate_predictions(rows, ["chat", "action", "no_action_or_cancel", "clarify_or_confirm"])
    assert perfect["false_actions"] == 0
    assert perfect["gates"]["zero_false_actions"] is True
    assert perfect["macro_f1"] == 1.0
    assert perfect["by_language"]["en-IN"] == {"total": 1, "correct": 1}

    bad = dc.evaluate_predictions(rows, ["action", "action", "no_action_or_cancel", "clarify_or_confirm"])
    assert bad["false_actions"] == 1
    assert bad["gates"]["zero_false_actions"] is False
    assert len(bad["misses"]) == 1 and bad["misses"][0]["id"] == "a"
