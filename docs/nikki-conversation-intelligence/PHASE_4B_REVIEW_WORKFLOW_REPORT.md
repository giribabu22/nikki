# Nikki Phase 4B — Human Review Workflow Validation Report

Date: 2026-12-21  
Dataset: `datasets/conversation_intelligence/v4/`  
Review tool: [scripts/conversation_dataset_review.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py)  
Gate checker: [scripts/dialogue_classifier.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py)  
Status: **`NOT APPROVED`** *(fix H-1 and H-2 before starting real human/native-speaker review on `v4`)*

> **Compliance confirmation:** No real pending examples were approved, no human approvals were fabricated, no AI pre-review flags exist or were treated as human review, no models were trained, no production `nikki/` code was modified, no packages were installed, no frozen evaluation datasets or `v1`–`v4` files were altered, and nothing was committed or pushed. All workflow mutation tests ran exclusively inside isolated `tempfile.TemporaryDirectory()` fixtures.

---

## 1. Review Workflow Audit

### 1.1 `v4` Queue & Count Verification
Read-only inspection confirms the `v4` dataset counts exactly match the Phase 4B specification:

| Metric | Expected | Observed | Verdict |
|---|---:|---:|---|
| `review_queue.jsonl` total | 348 | **348** (100% `source: "synthetic"`, 0 `verified_existing`, 0 `human_approved`) | PASS |
| Pending human review (`en` / `en-IN`) | 316 | **316** (`en`: 299, `en-IN`: 17) | PASS |
| Pending native-speaker review (`hi-en` / `te-en`) | 32 | **32** (`hi-en`: 17, `te-en`: 15) | PASS |
| Approved training rows (`train_approved.jsonl`) | 105 | **105** (`verified_existing`, all `en`, 0 synthetic) | PASS |
| New `v4` synthetic candidates | 12 | **12** (`ci-v4-0296`–`ci-v4-0307`: 5 `no_action`, 4 `safe_cancel`, 3 `repeat_request`; 9 `en`, 3 `en-IN`; all `pending_human_review`) | PASS |
| `train_candidate.jsonl` total | 307 | **307** (105 verified, 184 pending human, 18 pending native) | PASS |
| `review_history.jsonl` | absent / 0 | **Does not exist** (0 decisions recorded) | PASS |
| `pre_review_triage.jsonl` | optional | **Does not exist** (handled cleanly as `none:none`) | PASS |

**Split breakdown of `v4/review_queue.jsonl` (348 rows):**
- `train_candidate`: 202 (184 human + 18 native)
- `validation`: 47 (43 human + 4 native)
- `frozen_test`: 45 (41 human + 4 native)
- `fresh_unseen`: 54 (48 human + 6 native)

**Alignment & leakage check:**
- `review_queue.jsonl` matches the exact ordered list of all non-approved rows across `train_candidate`, `validation`, `frozen_test`, and `fresh_unseen` (348 unique IDs).
- Cross-split `group_id` overlaps across all 4 placed splits: **0**.
- Context depth across `review_queue.jsonl`: `0` turns = 236, `1` turn = 29, `2` turns = 75, `3` turns = 3, `4` turns = 5 (**83 rows have >1 turn of preceding context**).
- Coarse class ceiling in `v4/train_candidate.jsonl` (ALL / EN-only): `action` 139/133, `chat` 85/81, `clarify_or_confirm` 54/49, `no_action_or_cancel` 29/26.
- Current gate status (`dialogue_classifier.py gate-check --dataset v4`): **`TRAINING GATE: LOCKED`** (`action=100`, `chat=4`, `clarify_or_confirm=1`, `no_action_or_cancel=0`, 0 hash/leakage/provenance errors).

### 1.2 Functional Capabilities Check
| Capability | Interactive (`review`) | Preview (`next`) | Batch (`export-batch` / `apply`) | Export (`export-approved`) |
|---|---|---|---|---|
| Preceding conversation context | **PASS** — prints every turn in `row["context"]` | **FAIL (M-1)** — prints only `row["context"][-1]`, hiding earlier turns on 83/112 contextual rows | **PASS** — preserves full `context` list | N/A (preserves row) |
| Approve example | **PASS** (`a`) | N/A | **PASS** (`decision: "approve"`) | **PASS** |
| Reject example | **PASS** (`r`, non-empty notes enforced) | N/A | **PASS** (`decision: "reject"`, non-empty notes enforced) | Excluded |
| Request correction (`revise`) | **PASS** (`v`, non-empty notes enforced) | N/A | **PASS** (`decision: "revise"`, non-empty notes enforced) | Excluded |
| Add review notes | **PASS** (optional on approve, required on reject/revise) | N/A | **PASS** | Stored in `review_history.jsonl` (not copied to `train_approved.jsonl`) |
| Skip / quit | **PASS** (`s` / empty / `q`) | N/A | N/A | N/A |

---

## 2. Security and Provenance Checks

### 2.1 Defects Found

| ID | Severity | Location | Finding |
|---|---|---|---|
| **H-1** | **HIGH** | [conversation_dataset_review.py:248](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L248) | **Silent auto-promotion to `native` role in `cmd_apply`.** `role = entry.get("reviewer_role") or role_for_row(row)` defaults omitted, `None`, or `""` `reviewer_role` to `"native"` for `hi-en`/`te-en` rows *before* the native-role guard on line 249 runs. Reproduced: a batch file omitting `reviewer_role` or setting `""` on `hi-en` and `te-en` rows exited `0` and recorded `"reviewer_role": "native"` for both. |
| **H-2** | **HIGH** | [conversation_dataset_review.py:31](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L31), [dialogue_classifier.py:43](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py#L43) | **Exact-match `FORBIDDEN_REVIEWERS` bypass.** Only exact lowercase strings in `{"assistant", "ai", "bot", "auto", "script", "system"}` are blocked. Reproduced: all 14 tested variants bypassed `append_decision`: `ai-reviewer`, `ai_1`, `assistant-1`, `bot1`, `auto-review`, `chatgpt`, `gpt-4`, `gemini`, `claude`, `llm`, `copilot`, `nikki-bot`, `automated`, `agent`. |
| **M-1** | **MEDIUM** | [conversation_dataset_review.py:143-145](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L143-L145) | **`cmd_next` truncates multi-turn context.** Only `row["context"][-1]` is printed, omitting earlier turns on **83 of 112** contextual rows in `v4/review_queue.jsonl` (up to 4 turns). |
| **M-2** | **MEDIUM** | [conversation_dataset_review.py:242-258](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L242-L258) | **`cmd_apply` is non-atomic and accepts arbitrary `reviewer_role` values.** Valid entry #1 is persisted to `review_history.jsonl` even when entry #2 fails validation (`rc=1`, 1 row persisted). On `en`/`en-IN` rows, invalid role `"not_a_role"` exited `0`. |
| **M-3** | **MEDIUM** | [conversation_dataset_review.py:262-290](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L262-L290) | **`cmd_validate` provenance gaps.** Does not verify `reviewed_at` is present/valid ISO format, does not validate `reviewer_role in {"human", "native"}` for `en`/`en-IN` rows, and does not check that `utterance`/`split`/`language`/`original_review_status` match `review_queue.jsonl`. Reproduced: tampered record passed with `rc=0`. |
| **M-4** | **MEDIUM** | [conversation_dataset_review.py:326](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L326) | **`cmd_export_approved` skips empty-reviewer check.** It checks `lower() in FORBIDDEN_REVIEWERS` without rejecting `""` / whitespace. Reproduced: tampered `review_history.jsonl` row with `"reviewer": ""` was exported. Downstream `dialogue_classifier.verify_dataset_gates` **does** block it (`missing valid human reviewer`). |
| **M-5** | **MEDIUM** | [dialogue_classifier.py:245-254](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py#L245-L254) | **`verify_dataset_gates` skips identity/date equality check.** Verifies `review_history.jsonl` has `decision == "approve"` and valid reviewer, but does not verify `train_approved.jsonl`'s `reviewer`, `reviewer_role`, or `reviewed_at` match the `review_history.jsonl` entry. Reproduced: mismatched `OTHER_HR` / `2026-12-21` vs `REAL_HR` / `2026-12-20` returned `ready: True`. |
| **L-1** | **LOW** | [conversation_dataset_review.py:179](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L179) | **Date-only timestamp.** `reviewed_at` records `dt.date.today().isoformat()` (`YYYY-MM-DD`) without time-of-day or timezone offset. Same-day decision transitions rely on JSONL line order. |
| **L-2** | **LOW** | [conversation_dataset_review.py:134, 198, 300](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L134) | **No re-review workflow for `revise` rows.** Once a row has a `revise` decision in `review_history.jsonl`, `r["id"] not in latest` removes it from `next`, `review`, and `export-batch`. |
| **L-3** | **LOW** | [conversation_dataset_review.py:3, 34, 336, 348](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py#L3) | **Default drift & minor CLI polish.** `main()` defaults `--dataset` to `"v4"`, while the docstring and `dataset_paths()` still default to `"v3"`. `datasets/conversation_intelligence/v4/REVIEW_WORKFLOW.md` does not exist yet (only `v3/REVIEW_WORKFLOW.md`). `cmd_export_approved` does not create missing parent dirs for `--out` and does not print counts of excluded `revise`/`reject` rows. |

### 2.2 Controls Verified Working
- `append_decision` strictly blocks non-native (`reviewer_role="human"`) decisions on both `hi-en` and `te-en` rows.
- `cmd_apply` strictly blocks explicit `reviewer_role="human"` on `hi-en`/`te-en` rows.
- Exact forbidden reviewer names (`assistant`, `AI`, `bot`, ` auto `, `Script`, `SYSTEM`) and empty/whitespace strings are rejected in `append_decision` and `cmd_review`.
- Recorded history entries include all 12 fields: `category`, `decision`, `group_id`, `id`, `language`, `notes`, `original_review_status`, `reviewed_at`, `reviewer`, `reviewer_role`, `split`, `utterance`.
- Training export (`cmd_export_approved`) reads `train_candidate.jsonl` only (so approved `validation`/`frozen_test`/`fresh_unseen` rows cannot leak into training), evaluates only the *latest* decision per ID (so `approve → revise` and `approve → reject` are excluded), blocks `FORBIDDEN_REVIEWERS` and non-native `hi-en`/`te-en` approvals, and copies `review_status="human_approved"`, `reviewer`, `reviewer_role`, and `reviewed_at`.
- Default overwrite of `train_approved.jsonl` without updating `MANIFEST.json` fails closed in `dialogue_classifier.verify_dataset_gates` (`SHA-256 mismatch or missing file: train_approved.jsonl`).

---

## 3. Test Results

### 3.1 Isolated Temporary-Fixture Harness
Executed against monkeypatched `conversation_dataset_review.DATASETS_ROOT` in `tempfile.TemporaryDirectory()` (zero writes to repository datasets):  
**22 checks total — 11 PASS, 8 FAIL, 3 WARN.**

| Test | Status | Observed Result |
|---|---|---|
| `next_multiturn_context` | **FAIL** | `rc=0 turn1_shown=False turn4_shown=True` (M-1) |
| `review_multiturn_context` | **PASS** | `rc=0 all_4_turns_shown=True` |
| `interactive_decisions_and_required_notes` | **PASS** | `recorded_decisions=['approve', 'reject', 'revise'] skipped_empty_notes=True` |
| `recorded_metadata_fields` | **PASS** | All 12 expected metadata keys present, `missing=[]` |
| `timestamp_precision` | **WARN** | `reviewed_at='2026-12-21'` (date-only, no time-of-day/timezone) (L-1) |
| `revised_row_hidden_from_next` | **WARN** | `revised_id=fx-0008 still_visible_in_next=False` (L-2) |
| `append_blocks_non_native_hi_te` | **PASS** | `hi_blocked=True te_blocked=True` |
| `apply_blocks_explicit_human_on_hi_en` | **PASS** | `rc=1 ERROR: fx-0005 (hi-en) requires reviewer_role='native'` |
| `apply_omitted_role_auto_promotes_native` | **FAIL** | `rc=0 recorded_roles=['native', 'native']` (H-1) |
| `apply_accepts_invalid_role_on_en` | **FAIL** | `rc=0` on `reviewer_role="not_a_role"` (M-2) |
| `exact_forbidden_reviewers_blocked` | **PASS** | All 8 exact/case/whitespace/empty cases blocked |
| `variant_automated_names_blocked` | **FAIL** | `bypassed=14` (`ai-reviewer`, `ai_1`, `assistant-1`, `bot1`, `auto-review`, `chatgpt`, `gpt-4`, `gemini`, `claude`, `llm`, `copilot`, `nikki-bot`, `automated`, `agent`) (H-2) |
| `apply_is_atomic_on_error` | **FAIL** | `rc=1 persisted_rows_after_error=1` (M-2) |
| `validate_checks_timestamp_role_and_utterance` | **FAIL** | `rc=0 review_history.jsonl valid (1 decision(s) recorded).` on tampered record (M-3) |
| `export_only_latest_approved_eligible_train` | **PASS** | `exported=['fx-0001', 'fx-0005', 'fx-0007']` (`approve→revise`, `approve→reject`, `reject`, and `frozen_test` excluded) |
| `export_preserves_provenance` | **PASS** | `fx-0005={status=human_approved, reviewer=NS, role=native, at=2026-12-21}` |
| `export_blocks_tampered_history` | **FAIL** | `fx-0005`/`fx-0006` blocked; `fx-0002` with `reviewer=""` exported (M-4) |
| `gate_catches_empty_reviewer_downstream` | **PASS** | `ready=False errors=['fx-0002: human_approved missing valid human reviewer']` |
| `stale_manifest_fails_closed_after_export` | **PASS** | `ready=False errors=['SHA-256 mismatch or missing file: train_approved.jsonl']` |
| `gate_checks_history_identity_match` | **FAIL** | `ready=True errors=[]` despite reviewer/date mismatch (M-5) |
| `cli_default_vs_docstring` | **WARN** | `main()` defaults to `'v4'`; docstring & `dataset_paths()` default to `'v3'` (L-3) |
| `export_batch_preserves_full_context` | **PASS** | `rc=0 fx-0002_ctx_len=4` |

### 3.2 Existing Automated Tests & Integrity Verification
- `tests/test_dialogue_classifier_scaffold.py`: **20 passed, 0 failed**.
- `scripts/conversation_dataset_v4.py check`: **`v4 dataset checks passed`** (`approved gate status: LOCKED`).
- `scripts/conversation_dataset_review.py status --dataset v4`: **348 pending** (`human: 316`, `native: 32`, `decisions: 0`).
- `scripts/conversation_dataset_review.py validate --dataset v4`: **`review_history.jsonl valid (0 decision(s) recorded).`**
- `scripts/dialogue_classifier.py gate-check --dataset v4`: **`TRAINING GATE: LOCKED`** (exit code `2`, expected).
- **SHA-256 integrity checks:**
  - `datasets/conversation_intelligence/v1/MANIFEST.json`: **ALL OK**
  - `datasets/conversation_intelligence/v2/MANIFEST.json`: **ALL OK**
  - `datasets/conversation_intelligence/v3/MANIFEST.json`: **ALL OK**
  - `datasets/conversation_intelligence/v4/MANIFEST.json`: **9/9 files OK**
    - `deferred_issues.jsonl`: `f863648aa09155e9...`
    - `excluded_pending_review.jsonl`: `8b715df2f6dc745e...`
    - `fresh_unseen.jsonl`: `dad819849e5be1e6...`
    - `frozen_test.jsonl`: `c5ff6c5279368c05...`
    - `intent_seed_catalog.jsonl`: `d24379303a82bbc7...`
    - `review_queue.jsonl`: `507af001fd365396...`
    - `train_approved.jsonl`: `87bf5ebf091e98d5...`
    - `train_candidate.jsonl`: `11ff64303ac9193b...`
    - `validation.jsonl`: `0209024d55dbb2d1...`
  - Legacy frozen evaluation files (`tests/fixtures/conversation_benchmark/FROZEN.json`): **3/3 files OK**
    - `tests/fixtures/ai_routing_cases.jsonl`: `9c29ae7316ce1084c0488c04f47a47c8b5ad87cc858052a0ca2f9686d3069489`
    - `tests/fixtures/conversation_benchmark/unseen_v1.jsonl`: `500d204f1143b9c972bddc87f5b87ad8e81eead4bca35a8375d338542cea8557`
    - `tests/fixtures/routing_cases.jsonl`: `d9eb8aa19bc8340e64b046cd0283407c1b31041333b988feaf500c864224cb2a`

---

## 4. Remaining Limitations

1. **No authenticated reviewer identity or native-speaker registry:** The CLI relies on self-attested `--reviewer` initials and `--role native` flags. It cannot cryptographically prove a reviewer is human or a qualified `hi-en`/`te-en` native speaker; operational sign-off and git-tracked review history remain mandatory.
2. **No built-in correction application tool:** Rows marked `revise` require manual editing into a new dataset version (e.g. `v5`) or an explicit correction log (as done in `v3/correction_log.jsonl`), plus a re-review pass.
3. **No `v4` triage or workflow doc:** `v4/pre_review_triage.jsonl` and `v4/REVIEW_WORKFLOW.md` do not exist yet, so prioritization uses category + split order only.
4. **Manual manifest refresh after `export-approved`:** Overwriting `v4/train_approved.jsonl` intentionally invalidates `v4/MANIFEST.json` until an authorized refresh updates `sha256["train_approved.jsonl"]`.
5. **Untracked local `review_history.jsonl`:** Because `review_history.jsonl` is not listed in `MANIFEST.json`, external tampering outside `cmd_apply`/`cmd_review` relies on `cmd_validate` and `dialogue_classifier.verify_dataset_gates` (which currently have gaps M-3, M-4, M-5).

---

## 5. Exact Commands Executed

```powershell
# 1. Dataset integrity, leakage, and gate checks (read-only)
.venv\Scripts\python.exe scripts/conversation_dataset_v4.py check
.venv\Scripts\python.exe scripts/conversation_dataset_review.py status --dataset v4
.venv\Scripts\python.exe scripts/conversation_dataset_review.py validate --dataset v4
.venv\Scripts\python.exe scripts/dialogue_classifier.py gate-check --dataset v4

# 2. Preview prioritized pending rows (read-only)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py next --dataset v4 --role human --limit 3
.venv\Scripts\python.exe scripts/conversation_dataset_review.py next --dataset v4 --role native --limit 2

# 3. Scaffold regression tests (read-only)
.venv\Scripts\python.exe -m pytest tests/test_dialogue_classifier_scaffold.py -q --tb=short

# 4. Isolated temporary-fixture workflow validation (no repo dataset writes)
.venv\Scripts\python.exe C:\Users\durga\.gemini\antigravity\brain\a8448955-1887-45c6-91b5-4a6dfa259222\scratch\test_review_workflow.py

# 5. SHA-256 verification of v1–v4 manifests and 3 legacy frozen files (read-only)
#    (Verified all v1/v2/v3/v4 manifest entries and FROZEN.json entries match)
```

---

## 6. Recommendation

**`NOT APPROVED`** *(for production/batch human review sign-off on `v4` until **H-1** and **H-2** are fixed and re-verified).*

**Minimum fixes required before approving real `v4` examples:**
1. **Fix H-1:** In `cmd_apply`, require explicit `reviewer_role in {"human", "native"}` on every entry — never default/infer `"native"` when omitted or empty.
2. **Fix H-2:** Strengthen `FORBIDDEN_REVIEWERS` in both `conversation_dataset_review.py` and `dialogue_classifier.py` to reject automated/AI/LLM/agent tokens and variants (or enforce an explicit human reviewer allowlist).
3. **Recommended alongside H-1/H-2:** Fix **M-1** (print all context turns in `cmd_next`), **M-2** (validate all `cmd_apply` entries before writing atomically), **M-3** (`cmd_validate` timestamp/role/utterance checks), **M-4** (reject empty `reviewer` in `cmd_export_approved`), **M-5** (match `reviewer`/`reviewer_role`/`reviewed_at` against `review_history.jsonl` in `verify_dataset_gates`), **L-1** (full ISO-8601 UTC timestamp for `reviewed_at`), and add `v4/REVIEW_WORKFLOW.md` + update the CLI docstring default (**L-3**).

Stopping here. No dataset examples have been approved and Phase 4C has not been started. Wait for the fixes above and genuine human / native-speaker reviewers before approving `v4` examples or starting Phase 4C.
