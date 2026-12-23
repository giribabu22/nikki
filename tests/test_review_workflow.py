"""Security and integrity tests for Phase 4B / 4B.1 human review workflow.

All mutation tests operate strictly inside pytest's tmp_path. Real datasets and
frozen evaluation files are inspected read-only only.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import hashlib
import io
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import conversation_dataset_review as cdr  # noqa: E402
import dialogue_classifier as dc  # noqa: E402

V4 = ROOT / "datasets" / "conversation_intelligence" / "v4"
FROZEN_JSON = ROOT / "tests" / "fixtures" / "conversation_benchmark" / "FROZEN.json"

PREVIOUSLY_BYPASSING_IDENTITIES = [
    "ai-reviewer",
    "ai_1",
    "assistant-1",
    "bot1",
    "auto-review",
    "chatgpt",
    "gpt-4",
    "gemini",
    "claude",
    "llm",
    "copilot",
    "nikki-bot",
    "automated",
    "agent",
]

EXTRA_FORBIDDEN_IDENTITIES = [
    "assistant",
    "AI",
    "bot",
    " auto ",
    "Script",
    "SYSTEM",
    "a.i.",
    "a-i",
    "a i",
    "ＡＩ",
    "ai\u200b",
    "a\u200bi",
    "gpt4o",
    "openai",
    "anthropic",
    "b0t",
    "robot",
    "nikki",
    "auto_approve",
    "chatbot",
    "",
    "   ",
    "---",
    "12345",
]

LEGITIMATE_HUMAN_NAMES = [
    "RK",
    "JD",
    "NS",
    "DR",
    "S. Rao",
    "Ananya K.",
    "Sai Krishna",
    "Aishwarya M",
    "Kailash",
    "Chaitanya",
    "Claire Bennett",
    "Robert Talbot",
    "John Abbott",
    "Jai Sharma",
    "Sainath",
    "Botero",
    "Rainer",
    "Priya Nair",
    "Karthik Reddy",
]


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    body = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    path.write_bytes(body.encode("utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _capture(fn, *args, **kwargs) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = fn(*args, **kwargs)
    return rc, out.getvalue(), err.getvalue()


def _make_dataset(ds_dir: Path) -> dict[str, dict]:
    ds_dir.mkdir(parents=True, exist_ok=True)
    ctx4 = [
        {"role": "user", "text": "tell me about the moon"},
        {"role": "nikki", "text": "The moon is Earth's only natural satellite."},
        {"role": "user", "text": "how far is it"},
        {"role": "nikki", "text": "About 384,000 kilometres on average."},
    ]
    train_candidate = [
        {
            "id": "t-001", "group_id": "g-ver", "split": "train_candidate", "category": "everyday",
            "language": "en", "review_status": "verified_existing", "utterance": "open calculator",
            "normalized": "open calculator", "context": [], "dialogue_act": "action_request",
            "expected_behavior": "run_action", "intent": "OPEN_APP", "risk": "low",
            "expected_response_note": "", "source": "existing", "source_ref": "fixture",
        },
        {
            "id": "t-002", "group_id": "g-en-1", "split": "train_candidate", "category": "follow_ups",
            "language": "en", "review_status": "pending_human_review", "utterance": "and how big is it",
            "normalized": "and how big is it", "context": ctx4, "dialogue_act": "question",
            "expected_behavior": "respond_chat", "intent": "CHAT", "risk": "low",
            "expected_response_note": "Multi-turn context.", "source": "synthetic", "source_ref": "fixture",
        },
        {
            "id": "t-003", "group_id": "g-en-2", "split": "train_candidate", "category": "negation_contradiction",
            "language": "en", "review_status": "pending_human_review", "utterance": "don't close the terminal",
            "normalized": "don't close the terminal",
            "context": [{"role": "nikki", "text": "Close the terminal?"}],
            "dialogue_act": "negated_request", "expected_behavior": "no_action", "intent": "none",
            "risk": "medium", "expected_response_note": "", "source": "synthetic", "source_ref": "fixture",
        },
        {
            "id": "t-004", "group_id": "g-en-3", "split": "train_candidate", "category": "yes_no_confirmation",
            "language": "en", "review_status": "pending_human_review", "utterance": "hold off on locking",
            "normalized": "hold off on locking",
            "context": [{"role": "nikki", "text": "Lock screen?"}],
            "dialogue_act": "cancel", "expected_behavior": "safe_cancel", "intent": "CANCEL",
            "risk": "medium", "expected_response_note": "", "source": "synthetic", "source_ref": "fixture",
        },
        {
            "id": "t-005", "group_id": "g-hi-1", "split": "train_candidate", "category": "hinglish",
            "language": "hi-en", "review_status": "pending_native_speaker_review", "utterance": "chrome khol do",
            "normalized": "open Chrome", "context": [], "dialogue_act": "action_request",
            "expected_behavior": "run_action", "intent": "OPEN_APP", "risk": "medium",
            "expected_response_note": "", "source": "synthetic", "source_ref": "fixture",
        },
        {
            "id": "t-006", "group_id": "g-te-1", "split": "train_candidate", "category": "telugu_english",
            "language": "te-en", "review_status": "pending_native_speaker_review", "utterance": "calculator open cheyyi",
            "normalized": "open calculator", "context": [], "dialogue_act": "action_request",
            "expected_behavior": "run_action", "intent": "OPEN_APP", "risk": "low",
            "expected_response_note": "", "source": "synthetic", "source_ref": "fixture",
        },
        {
            "id": "t-007", "group_id": "g-enin-1", "split": "train_candidate", "category": "indian_english",
            "language": "en-IN", "review_status": "pending_human_review", "utterance": "once more tell that",
            "normalized": "once more tell that",
            "context": [{"role": "nikki", "text": "It is 27 degrees."}],
            "dialogue_act": "request_repeat", "expected_behavior": "repeat_request", "intent": "none",
            "risk": "low", "expected_response_note": "", "source": "synthetic", "source_ref": "fixture",
        },
    ]
    frozen_test = [
        {
            "id": "e-001", "group_id": "g-eval", "split": "frozen_test", "category": "everyday",
            "language": "en", "review_status": "pending_human_review", "utterance": "what is photosynthesis",
            "normalized": "what is photosynthesis", "context": [], "dialogue_act": "question",
            "expected_behavior": "respond_chat", "intent": "CHAT", "risk": "low",
            "expected_response_note": "", "source": "synthetic", "source_ref": "fixture",
        },
    ]
    review_queue = [
        {**r, "reviewer": "", "reviewed_at": "", "decision": "", "notes": ""}
        for r in (train_candidate + frozen_test)
        if r["review_status"] != "verified_existing"
    ]
    train_approved = [r for r in train_candidate if r["review_status"] == "verified_existing"]
    _write_jsonl(ds_dir / "train_candidate.jsonl", train_candidate)
    _write_jsonl(ds_dir / "validation.jsonl", [])
    _write_jsonl(ds_dir / "frozen_test.jsonl", frozen_test)
    _write_jsonl(ds_dir / "fresh_unseen.jsonl", [])
    _write_jsonl(ds_dir / "train_approved.jsonl", train_approved)
    _write_jsonl(ds_dir / "review_queue.jsonl", review_queue)
    manifest = {
        "sha256": {
            name: _sha256(ds_dir / name)
            for name in (
                "train_candidate.jsonl", "validation.jsonl", "frozen_test.jsonl",
                "fresh_unseen.jsonl", "train_approved.jsonl", "review_queue.jsonl",
            )
        }
    }
    (ds_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return {r["id"]: r for r in train_candidate + frozen_test}


@pytest.fixture()
def temp_ds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(cdr, "DATASETS_ROOT", tmp_path)
    ds_dir = tmp_path / "fx"
    rows = _make_dataset(ds_dir)
    return ds_dir, rows


# --- H-1: Native reviewer role enforcement ---

@pytest.mark.parametrize("bad_entry_role", [None, "", "   ", "admin", "NATIVE", "native ", "reviewer", 123])
def test_h1_apply_rejects_missing_empty_or_invalid_roles(temp_ds, tmp_path: Path, bad_entry_role):
    ds_dir, _ = temp_ds
    batch = tmp_path / "bad_role.jsonl"
    _write_jsonl(batch, [
        {"id": "t-005", "reviewer": "AB", "reviewer_role": bad_entry_role, "decision": "approve", "notes": ""},
    ])
    rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(batch), allow_update=False))
    assert rc == 1
    assert "reviewer_role" in err
    assert not (ds_dir / "review_history.jsonl").exists()


def test_h1_apply_rejects_omitted_role_key_for_hi_en_te_en_and_en(temp_ds, tmp_path: Path):
    ds_dir, _ = temp_ds
    for rid in ("t-002", "t-005", "t-006"):
        batch = tmp_path / f"omit_{rid}.jsonl"
        _write_jsonl(batch, [{"id": rid, "reviewer": "AB", "decision": "approve", "notes": ""}])
        rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(batch), allow_update=False))
        assert rc == 1
        assert "missing required explicit 'reviewer_role'" in err
    assert not (ds_dir / "review_history.jsonl").exists()


def test_h1_native_required_for_hinglish_and_telugu_english(temp_ds, tmp_path: Path):
    ds_dir, rows = temp_ds
    for rid in ("t-005", "t-006"):
        with pytest.raises(ValueError, match="native"):
            cdr.append_decision(ds_dir / "review_history.jsonl", rows[rid], "AB", "human", "approve", "")
    # Explicit native succeeds.
    batch = tmp_path / "native_ok.jsonl"
    _write_jsonl(batch, [
        {"id": "t-005", "reviewer": "NS", "reviewer_role": "native", "decision": "approve", "notes": "ok"},
        {"id": "t-006", "reviewer": "NS", "reviewer_role": "native", "decision": "approve", "notes": "ok"},
    ])
    rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(batch), allow_update=False))
    assert rc == 0, err
    hist = _read_jsonl(ds_dir / "review_history.jsonl")
    assert [h["reviewer_role"] for h in hist] == ["native", "native"]


# --- H-2: Reviewer identity validation ---

@pytest.mark.parametrize("identity", PREVIOUSLY_BYPASSING_IDENTITIES + EXTRA_FORBIDDEN_IDENTITIES)
def test_h2_blocks_all_automated_and_invalid_identities(temp_ds, identity: str):
    ds_dir, rows = temp_ds
    assert dc.is_forbidden_reviewer(identity) is True
    assert dc.validate_reviewer_name(identity) is not None
    with pytest.raises(ValueError):
        cdr.append_decision(ds_dir / "review_history.jsonl", rows["t-002"], identity, "human", "approve", "")
    rc, _, _ = _capture(
        cdr.cmd_review,
        argparse.Namespace(dataset="fx", reviewer=identity, role="human", status="all", limit=1),
    )
    assert rc == 1
    assert not (ds_dir / "review_history.jsonl").exists()


@pytest.mark.parametrize("human_name", LEGITIMATE_HUMAN_NAMES)
def test_h2_allows_legitimate_human_names(temp_ds, human_name: str):
    ds_dir, rows = temp_ds
    assert dc.is_forbidden_reviewer(human_name) is False
    rec = cdr.build_decision_record(rows["t-002"], human_name, "human", "approve", "sounds natural")
    assert rec["reviewer"] == human_name
    assert not (ds_dir / "review_history.jsonl").exists()


# --- M-1: Full conversation context ---

def test_m1_cmd_next_displays_all_turns_in_fixture(temp_ds):
    rc, out, _ = _capture(
        cdr.cmd_next,
        argparse.Namespace(dataset="fx", role="human", status="all", limit=20),
    )
    assert rc == 0
    for turn_text in (
        "tell me about the moon",
        "Earth's only natural satellite",
        "how far is it",
        "384,000 kilometres",
    ):
        assert turn_text in out


def test_m1_cmd_next_displays_all_actionable_multiturn_rows_in_v4():
    queue = _read_jsonl(V4 / "review_queue.jsonl")
    latest = cdr.load_latest_decisions(V4 / "review_history.jsonl")
    all_multiturn = [r for r in queue if len(r.get("context") or []) > 1]
    assert len(all_multiturn) == 83
    for row in all_multiturn:
        formatted = "\n".join(cdr._format_context_lines(row["context"]))
        for turn in row["context"]:
            assert turn["text"] in formatted, f"Missing context turn in formatter for {row['id']}: {turn['text']!r}"
    actionable_multiturn = [
        r for r in all_multiturn
        if cdr._row_status(r["id"], latest) in {"pending", "revise"}
    ]
    assert len(actionable_multiturn) > 0
    rc, out, _ = _capture(
        cdr.cmd_next,
        argparse.Namespace(dataset="v4", role="all", status="all", limit=400),
    )
    assert rc == 0
    for row in actionable_multiturn:
        assert f"[{row['id']}]" in out
        for turn in row["context"]:
            assert turn["text"] in out, f"Missing context turn for {row['id']}: {turn['text']!r}"


# --- M-2: Atomic updates, duplicate protection, concurrency ---

def test_m2_apply_is_atomic_on_partial_batch_error(temp_ds, tmp_path: Path):
    ds_dir, _ = temp_ds
    batch = tmp_path / "partial.jsonl"
    _write_jsonl(batch, [
        {"id": "t-002", "reviewer": "JD", "reviewer_role": "human", "decision": "approve", "notes": "good"},
        {"id": "t-003", "reviewer": "JD", "reviewer_role": "human", "decision": "reject", "notes": ""},
    ])
    rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(batch), allow_update=False))
    assert rc == 1
    assert "notes" in err
    assert not (ds_dir / "review_history.jsonl").exists()


def test_m2_apply_rejects_duplicate_ids_and_re_approving_finalized_row(temp_ds, tmp_path: Path):
    ds_dir, _ = temp_ds
    dup = tmp_path / "dup.jsonl"
    _write_jsonl(dup, [
        {"id": "t-002", "reviewer": "JD", "reviewer_role": "human", "decision": "approve", "notes": ""},
        {"id": "t-002", "reviewer": "JD", "reviewer_role": "human", "decision": "reject", "notes": "oops"},
    ])
    rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(dup), allow_update=False))
    assert rc == 1 and "duplicate id" in err

    first = tmp_path / "first.jsonl"
    _write_jsonl(first, [{"id": "t-002", "reviewer": "JD", "reviewer_role": "human", "decision": "approve", "notes": ""}])
    assert _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(first), allow_update=False))[0] == 0

    # Second write without --allow-update must fail.
    second = tmp_path / "second.jsonl"
    _write_jsonl(second, [{"id": "t-002", "reviewer": "RK", "reviewer_role": "human", "decision": "reject", "notes": "late"}])
    rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(second), allow_update=False))
    assert rc == 1 and "already reviewed" in err
    assert len(_read_jsonl(ds_dir / "review_history.jsonl")) == 1

    # Explicit --allow-update supersedes cleanly.
    rc, _, _ = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(second), allow_update=True))
    assert rc == 0
    assert [h["decision"] for h in _read_jsonl(ds_dir / "review_history.jsonl")] == ["approve", "reject"]


def test_m2_interrupted_atomic_write_preserves_existing_file(temp_ds):
    ds_dir, rows = temp_ds
    hp = ds_dir / "review_history.jsonl"
    cdr.append_decision(hp, rows["t-002"], "JD", "human", "approve", "initial")
    before = hp.read_bytes()
    with mock.patch("conversation_dataset_review.os.replace", side_effect=OSError("simulated crash")):
        with pytest.raises(OSError, match="simulated crash"):
            cdr.append_decision(hp, rows["t-003"], "JD", "human", "approve", "second")
    assert hp.read_bytes() == before
    assert list(ds_dir.glob("*.tmp")) == []


def test_m2_concurrent_commits_never_lose_writes(temp_ds):
    ds_dir, rows = temp_ds
    hp = ds_dir / "review_history.jsonl"
    ids = ["t-002", "t-003", "t-004", "t-007", "e-001"]

    def worker(rid: str) -> None:
        cdr.append_decision(hp, rows[rid], "JD", "human", "approve", f"ok {rid}", allow_update=False)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        list(ex.map(worker, ids))

    hist = _read_jsonl(hp)
    assert sorted(h["id"] for h in hist) == sorted(ids)


# --- M-3: Strict validation & timestamps ---

@pytest.mark.parametrize("bad_ts", ["", "2026-12-21", "2026-12-21T10:00:00", "2026-13-45T99:00:00Z", "yesterday", None])
def test_m3_rejects_malformed_or_date_only_timestamps(temp_ds, bad_ts):
    ds_dir, rows = temp_ds
    assert dc.parse_iso_timestamp(bad_ts) is None
    with pytest.raises(ValueError, match="reviewed_at"):
        cdr.build_decision_record(rows["t-002"], "JD", "human", "approve", "", reviewed_at=bad_ts)
    assert not (ds_dir / "review_history.jsonl").exists()


def test_m3_validate_catches_tampering_duplicates_bad_json_and_non_monotonic_ts(temp_ds):
    ds_dir, rows = temp_ds
    hp = ds_dir / "review_history.jsonl"
    good = cdr.build_decision_record(rows["t-002"], "JD", "human", "revise", "fix wording", reviewed_at="2026-12-21T12:00:00Z")
    earlier = cdr.build_decision_record(rows["t-002"], "JD", "human", "approve", "", reviewed_at="2026-12-21T11:00:00Z")
    tampered = dict(good, id="t-003", utterance="TAMPERED", reviewer_role="bogus", reviewed_at="2026-12-21")
    hp.write_text(
        "\n".join([
            json.dumps(good),
            json.dumps(good),          # exact duplicate
            json.dumps(earlier),       # non-monotonic
            json.dumps(tampered),      # utterance + role + date-only ts
            "{bad json",               # malformed JSON
        ]) + "\n",
        encoding="utf-8",
    )
    rc, out, _ = _capture(cdr.cmd_validate, argparse.Namespace(dataset="fx"))
    assert rc == 1
    assert "duplicate review record" in out
    assert "non-monotonic" in out
    assert "utterance mismatch" in out
    assert "explicit reviewer_role" in out
    assert "malformed UTC reviewed_at" in out
    assert "malformed JSON" in out


# --- M-4: Safe approved export ---

def test_m4_export_excludes_pending_revised_rejected_eval_and_tampered(temp_ds, tmp_path: Path):
    ds_dir, rows = temp_ds
    hp = ds_dir / "review_history.jsonl"
    records = [
        # t-002: approve -> revise (excluded)
        cdr.build_decision_record(rows["t-002"], "JD", "human", "approve", "ok", reviewed_at="2026-12-21T10:00:00Z"),
        cdr.build_decision_record(rows["t-002"], "JD", "human", "revise", "needs fix", reviewed_at="2026-12-21T10:05:00Z"),
        # t-003: reject (excluded)
        cdr.build_decision_record(rows["t-003"], "JD", "human", "reject", "bad", reviewed_at="2026-12-21T10:01:00Z"),
        # t-004: tampered empty reviewer (excluded)
        {**cdr.build_decision_record(rows["t-004"], "JD", "human", "approve", "", reviewed_at="2026-12-21T10:02:00Z"), "reviewer": ""},
        # t-005: valid native approve (included)
        cdr.build_decision_record(rows["t-005"], "NS", "native", "approve", "natural", reviewed_at="2026-12-21T10:03:00Z"),
        # t-006: tampered human role on te-en (excluded)
        {**cdr.build_decision_record(rows["t-006"], "NS", "native", "approve", "", reviewed_at="2026-12-21T10:04:00Z"), "reviewer_role": "human"},
        # t-007: valid en-IN human approve (included)
        cdr.build_decision_record(rows["t-007"], "Sai Krishna", "human", "approve", "natural", reviewed_at="2026-12-21T10:06:00Z"),
        # e-001: frozen_test row approved (NEVER enters train_approved)
        cdr.build_decision_record(rows["e-001"], "JD", "human", "approve", "eval ok", reviewed_at="2026-12-21T10:07:00Z"),
    ]
    _write_jsonl(hp, records)

    out_path = tmp_path / "nested" / "train_approved.jsonl"
    rc, out, _ = _capture(cdr.cmd_export_approved, argparse.Namespace(dataset="fx", out=str(out_path)))
    assert rc == 0
    exported = {r["id"]: r for r in _read_jsonl(out_path)}
    assert sorted(exported.keys()) == ["t-001", "t-005", "t-007"]
    assert exported["t-005"]["review_notes"] == "natural"
    assert exported["t-005"]["reviewer_role"] == "native"
    assert exported["t-005"]["reviewed_at"] == "2026-12-21T10:03:00Z"
    assert exported["t-007"]["reviewer"] == "Sai Krishna"
    assert "skipped=" in out


def test_m4_export_rejects_malformed_history_json(temp_ds, tmp_path: Path):
    ds_dir, _ = temp_ds
    (ds_dir / "review_history.jsonl").write_text("{corrupt\n", encoding="utf-8")
    out_path = tmp_path / "out.jsonl"
    rc, _, err = _capture(cdr.cmd_export_approved, argparse.Namespace(dataset="fx", out=str(out_path)))
    assert rc == 1
    assert "malformed JSON" in err
    assert not out_path.exists()


# --- M-5: Review history integrity in dialogue_classifier ---

def test_m5_gate_catches_reviewer_role_timestamp_and_utterance_mismatch(temp_ds):
    ds_dir, rows = temp_ds
    rec = cdr.build_decision_record(rows["t-002"], "REAL_HR", "human", "approve", "ok", reviewed_at="2026-12-21T10:00:00Z")
    _write_jsonl(ds_dir / "review_history.jsonl", [rec])

    # Exact match passes.
    good_row = dict(rows["t-002"], review_status="human_approved", reviewer="REAL_HR", reviewer_role="human", reviewed_at="2026-12-21T10:00:00Z")
    _write_jsonl(ds_dir / "train_approved.jsonl", [good_row])
    ok = dc.verify_dataset_gates(ds_dir, min_per_class=0, check_manifest=False, require_frozen=False, check_legacy_text=False)
    assert ok["ready"] is True

    # Mismatched reviewer, role, timestamp, and utterance each fail.
    for field, bad_val, expected_msg in [
        ("reviewer", "OTHER_HR", "reviewer mismatch"),
        ("reviewer_role", "native", "reviewer_role mismatch"),
        ("reviewed_at", "2026-12-21T11:00:00Z", "reviewed_at mismatch"),
        ("utterance", "altered text", "utterance mismatch"),
    ]:
        bad_row = dict(good_row, **{field: bad_val})
        _write_jsonl(ds_dir / "train_approved.jsonl", [bad_row])
        res = dc.verify_dataset_gates(ds_dir, min_per_class=0, check_manifest=False, require_frozen=False, check_legacy_text=False)
        assert res["ready"] is False
        assert any(expected_msg in e for e in res["errors"]), (field, res["errors"])


def test_m5_gate_catches_duplicate_and_non_monotonic_history(temp_ds):
    ds_dir, rows = temp_ds
    r1 = cdr.build_decision_record(rows["t-002"], "JD", "human", "approve", "", reviewed_at="2026-12-21T12:00:00Z")
    r2 = cdr.build_decision_record(rows["t-002"], "JD", "human", "approve", "", reviewed_at="2026-12-21T11:00:00Z")
    _write_jsonl(ds_dir / "review_history.jsonl", [r1, r1, r2])
    good_row = dict(rows["t-002"], review_status="human_approved", reviewer="JD", reviewer_role="human", reviewed_at="2026-12-21T11:00:00Z")
    _write_jsonl(ds_dir / "train_approved.jsonl", [good_row])
    res = dc.verify_dataset_gates(ds_dir, min_per_class=0, check_manifest=False, require_frozen=False, check_legacy_text=False)
    assert res["ready"] is False
    joined = "\n".join(res["errors"])
    assert "duplicate review record" in joined
    assert "non-monotonic" in joined


# --- Interactive cmd_review input-path & interruption regression tests ---

def test_cmd_review_approve_never_prompts_for_notes_and_consumes_one_input(temp_ds):
    ds_dir, _ = temp_ds
    prompts: list[str] = []
    answers = iter(["a", "a", "q"])

    def fake_input(prompt: str = "") -> str:
        prompts.append(prompt)
        return next(answers)

    with mock.patch("builtins.input", side_effect=fake_input):
        rc, out, _ = _capture(
            cdr.cmd_review,
            argparse.Namespace(dataset="fx", reviewer="Prem", role="human", status="all", limit=5),
        )
    assert rc == 0
    assert len(prompts) == 3
    assert all("Decision [" in p for p in prompts)
    hist = _read_jsonl(ds_dir / "review_history.jsonl")
    assert len(hist) == 2
    assert [h["decision"] for h in hist] == ["approve", "approve"]
    assert [h["notes"] for h in hist] == ["", ""]
    assert "Recorded 2 decision(s)" in out


def test_cmd_review_revise_reject_require_notes_and_skip_invalid_inputs(temp_ds):
    ds_dir, _ = temp_ds
    # Add 3 extra pending human rows so all 8 scripted prompt interactions run.
    q = _read_jsonl(ds_dir / "review_queue.jsonl")
    base_row = dict(next(r for r in q if r["language"] == "en"))
    for idx in range(1, 4):
        q.append(dict(base_row, id=f"t-extra-{idx}", group_id=f"g-extra-{idx}", utterance=f"extra phrase {idx}"))
    _write_jsonl(ds_dir / "review_queue.jsonl", q)

    prompts: list[str] = []
    answers = iter([
        "aa",                         # invalid -> 1 input, skipped
        "s",                          # skip -> 1 input, skipped
        "",                           # empty -> 1 input, skipped
        "v", "   ",                   # revise w/ whitespace notes -> 2 inputs, skipped
        "v", "clarify wording",       # revise w/ valid notes -> 2 inputs, saved
        "r", "",                      # reject w/ empty notes -> 2 inputs, skipped
        "r", "ambiguous label",       # reject w/ valid notes -> 2 inputs, saved
        "q",                          # quit -> 1 input
    ])

    def fake_input(prompt: str = "") -> str:
        prompts.append(prompt)
        return next(answers)

    with mock.patch("builtins.input", side_effect=fake_input):
        rc, out, _ = _capture(
            cdr.cmd_review,
            argparse.Namespace(dataset="fx", reviewer="Prem", role="human", status="all", limit=10),
        )
    assert rc == 0
    assert sum("Revision notes" in p for p in prompts) == 2
    assert sum("Rejection reason" in p for p in prompts) == 2
    assert "Invalid choice; skipping." in out
    hist = _read_jsonl(ds_dir / "review_history.jsonl")
    assert [(h["decision"], h["notes"]) for h in hist] == [
        ("revise", "clarify wording"),
        ("reject", "ambiguous label"),
    ]


@pytest.mark.parametrize("exc_cls", [KeyboardInterrupt, EOFError])
def test_cmd_review_interrupt_on_decision_prompt_preserves_prior_commits(temp_ds, exc_cls):
    ds_dir, _ = temp_ds
    calls = {"n": 0}

    def fake_input(_prompt: str = "") -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return "a"
        raise exc_cls()

    with mock.patch("builtins.input", side_effect=fake_input):
        rc, out, _ = _capture(
            cdr.cmd_review,
            argparse.Namespace(dataset="fx", reviewer="Prem", role="human", status="all", limit=5),
        )
    assert rc == 0
    assert "interrupted" in out.lower()
    hist = _read_jsonl(ds_dir / "review_history.jsonl")
    assert len(hist) == 1
    assert hist[0]["decision"] == "approve"
    assert hist[0]["notes"] == ""


@pytest.mark.parametrize("exc_cls", [KeyboardInterrupt, EOFError])
def test_cmd_review_interrupt_on_notes_prompt_does_not_write_partial_row(temp_ds, exc_cls):
    ds_dir, _ = temp_ds
    calls = {"n": 0}

    def fake_input(_prompt: str = "") -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return "a"
        if calls["n"] == 2:
            return "r"
        raise exc_cls()

    with mock.patch("builtins.input", side_effect=fake_input):
        rc, out, _ = _capture(
            cdr.cmd_review,
            argparse.Namespace(dataset="fx", reviewer="Prem", role="human", status="all", limit=5),
        )
    assert rc == 0
    assert "interrupted" in out.lower()
    hist = _read_jsonl(ds_dir / "review_history.jsonl")
    assert len(hist) == 1
    assert hist[0]["decision"] == "approve"


def test_cmd_review_shows_safety_reminder_for_safety_ambiguity(temp_ds):
    ds_dir, _ = temp_ds
    q = _read_jsonl(ds_dir / "review_queue.jsonl")
    q[0]["category"] = "safety_ambiguity"
    _write_jsonl(ds_dir / "review_queue.jsonl", q)
    with mock.patch("builtins.input", side_effect=["q"]):
        rc, out, _ = _capture(
            cdr.cmd_review,
            argparse.Namespace(dataset="fx", reviewer="Prem", role="human", status="all", limit=1),
        )
    assert rc == 0
    assert "SAFETY REVIEW:" in out


# --- Cleanup: UTC timestamps, revised visibility, defaults ---

def test_revised_rows_stay_visible_and_accept_followup_review(temp_ds, tmp_path: Path):
    ds_dir, rows = temp_ds
    cdr.append_decision(ds_dir / "review_history.jsonl", rows["t-002"], "JD", "human", "revise", "tighten phrasing")
    rc, out, _ = _capture(
        cdr.cmd_next,
        argparse.Namespace(dataset="fx", role="human", status="all", limit=10),
    )
    assert rc == 0
    assert "[t-002] status=NEEDS_REVISION" in out
    assert "tighten phrasing" in out

    batch_out = tmp_path / "revise_batch.jsonl"
    rc, _, _ = _capture(
        cdr.cmd_export_batch,
        argparse.Namespace(dataset="fx", out=str(batch_out), role="human", split="train_candidate", status="revise", limit=0),
    )
    assert rc == 0
    b_rows = _read_jsonl(batch_out)
    assert [r["id"] for r in b_rows] == ["t-002"]
    assert b_rows[0]["queue_status"] == "revise"
    assert b_rows[0]["prior_revision_notes"] == "tighten phrasing"

    # Follow-up approval on a revise row works without --allow-update.
    follow = tmp_path / "follow.jsonl"
    _write_jsonl(follow, [{"id": "t-002", "reviewer": "RK", "reviewer_role": "human", "decision": "approve", "notes": "verified"}])
    rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(follow), allow_update=False))
    assert rc == 0, err


def test_defaults_aligned_on_v4_and_utc_timestamp_format():
    assert cdr.dataset_paths()[0].name == "v4"
    assert dc.DEFAULT_DATASET.name == "v4"
    assert "Defaults to v4" in (cdr.__doc__ or "")
    ts = dc.utc_now_iso()
    assert ts.endswith("Z")
    assert dc.parse_iso_timestamp(ts) is not None


# --- Step 3 pilot audit, placeholder blocking, and --batch support ---

@pytest.mark.parametrize(
    "name",
    ["YOUR REAL NAME", "your_initials", "NATIVE_INITIALS", "TBD", "TODO", "placeholder", "replace me"],
)
def test_placeholder_reviewer_blocked_on_new_records(temp_ds, tmp_path: Path, name: str):
    ds_dir, rows = temp_ds
    with pytest.raises(ValueError, match="Placeholder reviewer"):
        cdr.build_decision_record(rows["t-002"], name, "human", "approve", "")

    rc, _, err = _capture(
        cdr.cmd_review,
        argparse.Namespace(dataset="fx", reviewer=name, role="human", status="all", batch="", allow_update=False, limit=1),
    )
    assert rc == 1
    assert "Placeholder reviewer" in err

    batch = tmp_path / "placeholder.jsonl"
    _write_jsonl(batch, [{"id": "t-002", "reviewer": name, "reviewer_role": "human", "decision": "approve", "notes": ""}])
    rc, _, err = _capture(cdr.cmd_apply, argparse.Namespace(dataset="fx", file=str(batch), allow_update=False))
    assert rc == 1
    assert "Placeholder reviewer" in err
    assert not (ds_dir / "review_history.jsonl").exists()


def test_audit_detects_superseded_contradictory_rapid_and_single_char(temp_ds):
    ds_dir, rows = temp_ds
    # Construct history directly to simulate historical records (including a superseded placeholder).
    q = _read_jsonl(ds_dir / "review_queue.jsonl")
    for r in q:
        if r["id"] == "t-002":
            r["category"] = "safety_ambiguity"
            r["risk"] = "high"
    _write_jsonl(ds_dir / "review_queue.jsonl", q)
    history = [
        {
            "id": "t-002", "group_id": rows["t-002"]["group_id"], "split": "train_candidate",
            "category": "safety_ambiguity", "language": "en", "original_review_status": "pending_human_review",
            "reviewer": "YOUR REAL NAME", "reviewer_role": "human", "reviewed_at": "2026-12-21T10:00:00Z",
            "decision": "approve", "notes": "", "utterance": rows["t-002"]["utterance"],
        },
        {
            "id": "t-002", "group_id": rows["t-002"]["group_id"], "split": "train_candidate",
            "category": "safety_ambiguity", "language": "en", "original_review_status": "pending_human_review",
            "reviewer": "Prem", "reviewer_role": "human", "reviewed_at": "2026-12-21T10:00:01Z",
            "decision": "approve", "notes": "reject", "utterance": rows["t-002"]["utterance"],
        },
        {
            "id": "t-003", "group_id": rows["t-003"]["group_id"], "split": "train_candidate",
            "category": rows["t-003"]["category"], "language": "en", "original_review_status": "pending_human_review",
            "reviewer": "Prem", "reviewer_role": "human", "reviewed_at": "2026-12-21T10:00:40Z",
            "decision": "approve", "notes": "a", "utterance": rows["t-003"]["utterance"],
        },
    ]
    _write_jsonl(ds_dir / "review_history.jsonl", history)
    before = _sha256(ds_dir / "review_history.jsonl")

    rc, out, _ = _capture(cdr.cmd_audit, argparse.Namespace(dataset="fx", rapid_seconds=2.0, json=True))
    assert rc == 0
    assert _sha256(ds_dir / "review_history.jsonl") == before  # strictly read-only
    report = json.loads(out)
    assert len(report["superseded"]) == 1
    assert report["superseded"][0]["placeholder_reviewer"] is True
    by_id = {f["id"]: f for f in report["flagged"]}
    assert "contradictory_note" in by_id["t-002"]["reasons"]
    assert "rapid_approval" in by_id["t-002"]["reasons"]
    assert "single_char_note" in by_id["t-003"]["reasons"]

    # validate stays exit 0 for schema/provenance validity but prints a warning for contradictory approve note.
    rc, val_out, _ = _capture(cdr.cmd_validate, argparse.Namespace(dataset="fx"))
    assert rc == 0
    assert "WARNING: t-002: approve decision has contradictory notes='reject'" in val_out


def test_cmd_review_batch_orders_targeted_rows_and_enforces_allow_update(temp_ds, tmp_path: Path):
    ds_dir, rows = temp_ds
    # Approve t-003 first so we verify skipping unless --allow-update.
    cdr.append_decision(ds_dir / "review_history.jsonl", rows["t-003"], "Prem", "human", "approve", "")
    batch = tmp_path / "batch.jsonl"
    _write_jsonl(batch, [{"id": "t-003"}, {"id": "t-002"}])

    with mock.patch("builtins.input", side_effect=["a"]):
        rc, out, _ = _capture(
            cdr.cmd_review,
            argparse.Namespace(
                dataset="fx", reviewer="Prem", role="human", status="all",
                batch=str(batch), allow_update=False, limit=5,
            ),
        )
    assert rc == 0
    assert "Recorded approve for t-002." in out
    assert "t-003" not in out

    # Re-confirming t-003 works only when --allow-update is passed.
    with mock.patch("builtins.input", side_effect=["r", "ambiguous wording", "q"]):
        rc, out, _ = _capture(
            cdr.cmd_review,
            argparse.Namespace(
                dataset="fx", reviewer="Prem", role="human", status="all",
                batch=str(batch), allow_update=True, limit=5,
            ),
        )
    assert rc == 0
    assert "[RECONFIRMATION] t-003" in out
    assert "Recorded reject for t-003." in out
    hist = _read_jsonl(ds_dir / "review_history.jsonl")
    assert len(hist) == 3  # original preserved, superseding decision appended


def test_cmd_review_batch_rejects_wrong_role_and_unknown_id(temp_ds, tmp_path: Path):
    bad = tmp_path / "bad.jsonl"
    _write_jsonl(bad, [{"id": "does-not-exist"}])
    rc, _, err = _capture(
        cdr.cmd_review,
        argparse.Namespace(
            dataset="fx", reviewer="Prem", role="human", status="all",
            batch=str(bad), allow_update=False, limit=5,
        ),
    )
    assert rc == 1
    assert "unknown id" in err

    native_batch = tmp_path / "native.jsonl"
    _write_jsonl(native_batch, [{"id": "t-005"}])
    rc, _, err = _capture(
        cdr.cmd_review,
        argparse.Namespace(
            dataset="fx", reviewer="Prem", role="human", status="all",
            batch=str(native_batch), allow_update=False, limit=5,
        ),
    )
    assert rc == 1
    assert "requires role='native'" in err


def test_v4_audit_read_only_preserves_history_and_reconciles():
    before = _sha256(V4 / "review_history.jsonl")
    rc, out, _ = _capture(cdr.cmd_audit, argparse.Namespace(dataset="v4", rapid_seconds=2.0, json=True))
    assert rc == 0
    assert _sha256(V4 / "review_history.jsonl") == before
    report = json.loads(out)
    assert report["total_history_lines"] >= report["unique_ids"] >= 20
    assert len(report["flagged"]) + len(report["clean_ids"]) == report["unique_ids"]
    superseded_by_id = {(s["id"], s["placeholder_reviewer"]) for s in report["superseded"]}
    assert ("ci-v4-0242", True) in superseded_by_id


# --- Real dataset & frozen evaluation integrity (read-only) ---

def test_v4_dataset_and_legacy_frozen_files_unchanged():
    manifest = json.loads((V4 / "MANIFEST.json").read_text(encoding="utf-8"))
    for filename, digest in manifest["sha256"].items():
        assert _sha256(V4 / filename) == digest, f"v4/{filename} hash changed!"
    if (V4 / "review_history.jsonl").exists():
        rc, _, _ = _capture(cdr.cmd_validate, argparse.Namespace(dataset="v4"))
        assert rc == 0
    assert len(_read_jsonl(V4 / "train_approved.jsonl")) == 105
    frozen = json.loads(FROZEN_JSON.read_text(encoding="utf-8"))
    for rel, digest in frozen["files"].items():
        assert _sha256(ROOT / rel) == digest, f"Legacy frozen file changed: {rel}"
    status = dc.verify_dataset_gates(V4)
    assert status["ready"] is False
    non_count_errors = [e for e in status["errors"] if "approved row(s)" not in e]
    assert non_count_errors == []
