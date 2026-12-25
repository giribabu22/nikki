from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import dialogue_classifier as dc  # noqa: E402
from nikki.ai import dialogue_classifier_shadow as dcs  # noqa: E402

CLASSES = ["chat", "action", "clarify_or_confirm", "no_action_or_cancel"]
TUNED = {"threshold": 0.40, "min_margin": 0.10, "chat_threshold": 0.55, "action_threshold": 0.70}
IMPLS = [pytest.param(dc.predict_with_abstention, id="trainer"), pytest.param(dcs.predict_with_abstention, id="shadow")]


def _row(action: float, rest: str = "clarify_or_confirm") -> list[float]:
    left = 1.0 - action
    probs = {c: 0.0 for c in CLASSES}
    probs["action"] = action
    probs[rest] = left * 0.8
    others = [c for c in CLASSES if c not in ("action", rest)]
    for c in others:
        probs[c] = left * 0.2 / len(others)
    return [probs[c] for c in CLASSES]


def _random_rows(n: int, seed: int = 7) -> list[list[float]]:
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        raw = [rng.random() ** rng.choice((1, 2, 4)) for _ in CLASSES]
        total = sum(raw)
        rows.append([x / total for x in raw])
    return rows


@pytest.mark.parametrize("predict", IMPLS)
def test_action_needs_its_own_floor_not_the_base_threshold(predict):
    assert predict(CLASSES, _row(0.69), **TUNED)[0] == "abstain"
    assert predict(CLASSES, _row(0.70), **TUNED)[0] == "action"
    assert predict(CLASSES, _row(0.7007), **TUNED)[0] == "action"


@pytest.mark.parametrize("predict", IMPLS)
def test_missing_action_threshold_never_answers_action(predict):
    cfg = {k: v for k, v in TUNED.items() if k != "action_threshold"}
    assert predict(CLASSES, _row(0.99), **cfg)[0] == "abstain"
    assert predict(CLASSES, _row(0.99), action_threshold=None, **cfg)[0] == "abstain"
    assert predict(CLASSES, [0.90, 0.05, 0.03, 0.02], **cfg)[0] == "chat"


@pytest.mark.parametrize("predict", IMPLS)
def test_margin_gate_blocks_close_action_calls(predict):
    assert predict(CLASSES, [0.0, 0.75, 0.25, 0.0], **{**TUNED, "min_margin": 0.60})[0] == "abstain"
    assert predict(CLASSES, [0.0, 0.5, 0.5, 0.0], **{**TUNED, "action_threshold": 0.5, "min_margin": 0.0})[0] == "abstain"
    assert predict(CLASSES, [0.5, 0.5, 0.0, 0.0], **{**TUNED, "chat_threshold": 0.5, "action_threshold": 0.5, "min_margin": 0.0})[0] == "abstain"


@pytest.mark.parametrize("predict", IMPLS)
@pytest.mark.parametrize(
    "bad",
    [
        {"action_threshold": float("nan")},
        {"action_threshold": float("inf")},
        {"action_threshold": -0.1},
        {"action_threshold": 1.5},
        {"action_threshold": "0.7"},
        {"action_threshold": True},
        {"threshold": float("nan")},
        {"chat_threshold": float("nan")},
        {"min_margin": float("nan")},
        {"min_margin": -0.5},
    ],
)
def test_invalid_threshold_config_fails_closed(predict, bad):
    label, probs = predict(CLASSES, _row(0.99), **{**TUNED, **bad})
    assert label == "abstain"
    assert probs == {}


@pytest.mark.parametrize("predict", IMPLS)
@pytest.mark.parametrize(
    "row",
    [
        [0.0, 1.5, 0.0, 0.0],
        [0.0, 0.9, 0.9, 0.9],
        [0.0, 0.4, 0.1, 0.0],
        [0.0, True, 0.0, 0.0],
        [0.0, "0.9", 0.1, 0.0],
    ],
)
def test_non_probability_rows_fail_closed(predict, row):
    assert predict(CLASSES, row, **TUNED) == ("abstain", {})


@pytest.mark.parametrize("predict", IMPLS)
def test_raising_action_threshold_only_turns_actions_into_abstains(predict):
    rows = _random_rows(400)
    floors = [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
    previous = None
    for floor in floors:
        labels = [predict(CLASSES, r, **{**TUNED, "action_threshold": floor})[0] for r in rows]
        if previous is not None:
            for before, after in zip(previous, labels):
                if before != "action":
                    assert after == before
                else:
                    assert after in {"action", "abstain"}
        previous = labels


@pytest.mark.parametrize("predict", IMPLS)
def test_action_answer_always_meets_floor_and_margin(predict):
    for r in _random_rows(400, seed=11):
        label, probs = predict(CLASSES, r, **TUNED)
        if label != "action":
            continue
        ordered = sorted(probs.values(), reverse=True)
        assert probs["action"] >= TUNED["action_threshold"]
        assert ordered[0] - ordered[1] >= TUNED["min_margin"] - 1e-6


def test_trainer_and_shadow_gates_agree_on_every_case():
    configs = [
        TUNED,
        {**TUNED, "action_threshold": None},
        {**TUNED, "action_threshold": 0.95},
        {**TUNED, "min_margin": 0.0},
        {**TUNED, "threshold": float("nan")},
        {**TUNED, "action_threshold": 1.2},
    ]
    rows = _random_rows(150, seed=3) + [_row(0.7007), [float("nan"), 0.5, 0.5, 0.0], [0.0, 1.5, 0.0, 0.0]]
    for cfg in configs:
        for r in rows:
            assert dc.predict_with_abstention(CLASSES, r, **cfg) == dcs.predict_with_abstention(CLASSES, r, **cfg)


def test_shipped_artifacts_declare_a_valid_action_floor():
    import json

    reports = sorted((ROOT / "artifacts" / "dialogue_classifier").glob("*/evaluation_report.json"))
    if not reports:
        pytest.skip("no dialogue classifier artifacts on disk")
    for path in reports:
        thr = json.loads(path.read_text(encoding="utf-8"))["thresholds"]
        floor = thr.get("action_threshold")
        if thr.get("action_disabled"):
            assert floor is None, path
            continue
        assert isinstance(floor, (int, float)) and 0.0 < floor <= 1.0, path
        assert floor >= thr["threshold"], path


def _val_rows(golds: list[str]) -> list[dict]:
    beh = {"action": "run_action", "chat": "respond_chat", "clarify_or_confirm": "ask_clarification", "no_action_or_cancel": "safe_cancel"}
    return [
        {"id": f"r{i}", "utterance": f"u{i}", "expected_behavior": beh[g], "language": "en", "split": "validation", "category": "c", "review_status": "verified_existing"}
        for i, g in enumerate(golds)
    ]


def _probs(rows: list[tuple[str, float]]) -> list[list[float]]:
    out = []
    for top, p in rows:
        rest = (1.0 - p) / 3
        out.append([p if c == top else rest for c in CLASSES])
    return out


def test_reliability_table_reports_bins_and_ece():
    golds = ["chat", "chat", "action", "action"]
    probs = [{"chat": 0.95, "action": 0.05}, {"chat": 0.95, "action": 0.05}, {"chat": 0.4, "action": 0.6}, {"chat": 0.65, "action": 0.35}]
    table = dc.reliability_table(golds, probs)
    assert table["n"] == 4
    by_low = {b["bin_low"]: b for b in table["bins"]}
    assert by_low[0.9]["n"] == 2 and by_low[0.9]["accuracy"] == 1.0
    assert by_low[0.6]["n"] == 2 and by_low[0.6]["accuracy"] == 0.5
    assert table["ece"] == pytest.approx(0.5 * 0.05 + 0.5 * abs(0.5 - 0.625), abs=1e-4)
    assert dc.reliability_table(["chat"], [{"chat": float("nan")}]) == {"n": 0, "ece": None, "bins": []}


def test_evaluate_predictions_includes_calibration():
    rows = _val_rows(["chat", "action"])
    ev = dc.evaluate_predictions(rows, ["chat", "abstain"], [{c: (0.9 if c == "chat" else 0.1 / 3) for c in CLASSES}, {c: 0.25 for c in CLASSES}])
    assert ev["calibration"]["n"] == 2
    assert ev["calibration"]["ece"] is not None


def test_max_non_action_action_prob_finds_the_riskiest_row():
    golds = ["action", "chat", "clarify_or_confirm"]
    matrix = [[0.0, 0.99, 0.01, 0.0], [0.3, 0.6, 0.1, 0.0], [0.1, 0.7007, 0.2, 0.0]]
    assert dc.max_non_action_action_prob(CLASSES, matrix, golds, ["a", "b", "c"]) == (0.7007, "c")
    assert dc.max_non_action_action_prob(CLASSES, [[0.1, float("nan"), 0.2, 0.0]], ["chat"], ["x"]) == (1.0, "x")


def test_safety_reference_prefers_the_higher_out_of_fold_score():
    val = _val_rows(["chat", "action"])
    train = _val_rows(["clarify_or_confirm", "action"])
    val_p = [[0.4, 0.55, 0.05, 0.0], [0.0, 0.9, 0.1, 0.0]]
    oof_p = [[0.1, 0.72, 0.18, 0.0], [0.0, 0.95, 0.05, 0.0]]
    ref = dc.action_safety_reference(CLASSES, val, val_p, train, oof_p)
    assert ref["reference_source"] == "train_out_of_fold"
    assert ref["reference_p_action"] == pytest.approx(0.72)
    assert ref["min_action_threshold"] == pytest.approx(0.77)
    assert ref["action_disabled"] is False
    hot = dc.action_safety_reference(CLASSES, val, val_p, train, [[0.0, 0.93, 0.07, 0.0], [0.0, 0.95, 0.05, 0.0]])
    assert hot["action_disabled"] is True
    no_oof = dc.action_safety_reference(CLASSES, val, val_p, train, None)
    assert no_oof["reference_source"] == "validation" and no_oof["out_of_fold_used"] is False


def test_tuner_keeps_the_action_floor_above_the_safety_floor():
    golds = ["action"] * 6 + ["chat"] * 4 + ["clarify_or_confirm"] * 2
    val = _val_rows(golds)
    matrix = _probs([("action", 0.92)] * 4 + [("action", 0.8)] * 2 + [("chat", 0.9)] * 3 + [("action", 0.68)] + [("clarify_or_confirm", 0.8)] * 2)
    loose, _ = dc._tune_thresholds_on_validation(val, CLASSES, matrix)
    assert loose["action_threshold"] == 0.70
    floor = dc.action_safety_floor(0.68)
    safe, ev = dc._tune_thresholds_on_validation(val, CLASSES, matrix, min_action_threshold=floor)
    assert safe["action_threshold"] >= floor
    assert safe["action_disabled"] is False
    assert ev["false_actions"] == 0


def test_tuner_disables_action_when_no_floor_is_safe():
    golds = ["action"] * 3 + ["chat"] * 3
    val = _val_rows(golds)
    matrix = _probs([("action", 0.97)] * 3 + [("action", 0.94)] + [("chat", 0.9)] * 2)
    thr, ev = dc._tune_thresholds_on_validation(val, CLASSES, matrix, min_action_threshold=dc.action_safety_floor(0.94))
    assert thr["action_threshold"] is None
    assert thr["action_disabled"] is True
    assert ev["false_actions"] == 0
    assert ev["confusion_matrix"]["action"]["action"] == 0
