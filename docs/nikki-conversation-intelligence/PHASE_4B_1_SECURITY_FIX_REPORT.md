# Nikki Phase 4B.1 — Human Review Workflow Security Corrections Report

Date: 2026-12-21  
Previous audit: [PHASE_4B_REVIEW_WORKFLOW_REPORT.md](file:///c:/Users/durga/Desktop/my-world/nikki/docs/nikki-conversation-intelligence/PHASE_4B_REVIEW_WORKFLOW_REPORT.md)  
Files modified:
- [scripts/dialogue_classifier.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py)
- [scripts/conversation_dataset_review.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py)
- [tests/test_dialogue_classifier_scaffold.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_dialogue_classifier_scaffold.py) *(timestamp fixture updated to full UTC ISO-8601 to match M-5)*
- [tests/test_review_workflow.py](file:///c:/Users/durga/Desktop/my-world/nikki/tests/test_review_workflow.py) *(new: 87 tests)*

Final decision: **`APPROVED`** *(workflow is hardened and ready for genuine human & native-speaker review on `v4`; Phase 4C training remains `LOCKED`)*

> **Compliance confirmation:** No real pending examples were approved, no human or native-speaker reviews were fabricated, no frozen evaluation files or `v1`–`v4` dataset files were changed, no models were trained, no production `nikki/` code was modified, no packages were installed, and nothing was committed or pushed.

---

## 1. Findings & Corrections

| ID | Severity | Correction Applied |
|---|---|---|
| **H-1** | **HIGH** | **Explicit native reviewer role enforcement.** Removed `entry.get("reviewer_role") or role_for_row(row)` fallback in `cmd_apply`. `check_reviewer_role()` now requires an explicit string in `VALID_REVIEWER_ROLES = {"human", "native"}` on every row and strictly requires `"native"` for `hi-en`/`te-en` rows. `cmd_apply` rejects omitted `"reviewer_role"` keys, `None`, `""`, whitespace, wrong-case (`"NATIVE"`), and invalid values. `cmd_review` now sets `--role` as `required=True`. |
| **H-2** | **HIGH** | **Shared AI/bot/model reviewer identity validation.** Implemented `validate_reviewer_name()` and `is_forbidden_reviewer()` in `scripts/dialogue_classifier.py` (reused directly by `scripts/conversation_dataset_review.py` — single source of truth). Applies NFKC normalization, letter requirement, collapsed alpha/alnum exact matching (catching `a.i.`, `a-i`, `a i`, `b0t`, `gpt-4`, zero-width spaces, fullwidth `ＡＩ`), and token matching across an expanded `FORBIDDEN_REVIEWERS` set (51 terms covering AI, assistant, bot, auto, automated, script, system, agent, model, robot, LLM/model names, and compounds) **without** blocking legitimate human names containing substrings (verified for `Sai Krishna`, `Aishwarya M`, `Kailash`, `Chaitanya`, `Claire Bennett`, `Robert Talbot`, `John Abbott`, `Jai Sharma`, `Sainath`, `Botero`, `Rainer`, `S. Rao`, `RK`, `JD`, etc.). |
| **M-1** | **MEDIUM** | **Full conversation context in `cmd_next`.** Replaced last-turn-only truncation (`row["context"][-1]`) with `_format_context_lines()`, printing every preceding turn indexed `[1] role: text`, `[2] role: text`, etc. Verified against all **83** multi-turn rows (`len(context) > 1`) in `v4/review_queue.jsonl`. |
| **M-2** | **MEDIUM** | **Atomic review updates, locking & duplicate protection.** `cmd_apply` now validates the entire batch in memory before writing (zero partial persistence on error), rejects duplicate IDs inside a batch, and validates `reviewer_role` on every language. Writes use an exclusive stdlib cross-process lock file (`<history>.lock` via `O_CREAT \| O_EXCL`) plus atomic temp-file write (`flush` + `os.fsync` + `os.replace`) with cleanup on error. Duplicate writes to finalized `approve`/`reject` rows are rejected unless `--allow-update` is passed; follow-up decisions on `revise` rows are permitted. `cmd_review` reloads history inside the lock before committing. |
| **M-3** | **MEDIUM** | **Strict review history validation.** Added `load_jsonl_strict()` and `validate_history_record()`. `cmd_validate` now catches malformed JSON, non-object lines, unknown IDs, invalid decisions, missing/AI reviewer names, invalid/non-native roles, missing/date-only/naive/malformed UTC timestamps, non-string or empty `notes` (for `reject`/`revise`), provenance/content mismatches (`group_id`, `split`, `category`, `language`, `utterance`, `original_review_status`), exact duplicate records, and non-monotonic `reviewed_at` timestamps per ID. |
| **M-4** | **MEDIUM** | **Safe approved export (`cmd_export_approved`).** Fails hard (`rc=1`) on malformed JSON in `review_history.jsonl`. Strictly validates each latest `approve` record via `validate_history_record()` (rejecting empty/AI reviewer, bad role, non-native `hi-en`/`te-en`, malformed/date-only timestamp, or provenance mismatch). Only exports `split == "train_candidate"` rows, blocks code-mixed `verified_existing` rows, respects later `reject`/`revise` entries, writes atomically (creating missing parent dirs), preserves `review_notes`, and logs exported/skipped counts. |
| **M-5** | **MEDIUM** | **Review history integrity in `dialogue_classifier.verify_dataset_gates`.** Strictly parses `review_history.jsonl` (catching malformed JSON, exact duplicates, non-monotonic timestamps) and enforces exact equality of `reviewer`, `reviewer_role`, and full UTC `reviewed_at` between `train_approved.jsonl` and `review_history.jsonl`, plus `utterance`/`language`/`split`/`group_id` matches when present in history, and flags any `verified_existing` row overridden by `reject`/`revise`. |
| **Cleanup** | **LOW** | **UTC timestamps, `revise` visibility & `v4` defaults.** Added `utc_now_iso()` (`YYYY-MM-DDTHH:MM:SSZ`) and strict `parse_iso_timestamp()` (using a `_UNSET` sentinel in `build_decision_record` / `cmd_apply` so explicit `"reviewed_at": null` is rejected rather than overwritten). Kept `revise` rows visible in `cmd_next`, `cmd_review`, and `cmd_export_batch` (default `--status all`, tagged `[NEEDS_REVISION]` with prior reviewer/timestamp/notes) while strictly excluding them from `cmd_export_approved`. Updated docstring, CLI usage examples, `dataset_paths(version="v4")`, `DEFAULT_DATASET`, and `gate-check --dataset` default to `v4`. |

---

## 2. Before / After Comparison

| Check | Phase 4B (Before) | Phase 4B.1 (After) |
|---|---|---|
| `cmd_apply` omitted/empty `reviewer_role` on `hi-en`/`te-en` | **FAIL** — auto-promoted to `"native"` (`rc=0`) | **PASS** — rejected (`rc=1`, nothing written) |
| `cmd_apply` invalid `reviewer_role` on `en`/`en-IN` | **FAIL** — accepted `"not_a_role"` (`rc=0`) | **PASS** — rejected (`rc=1`, nothing written) |
| 14 AI/bot/model reviewer variants (`ai-reviewer`, `gpt-4`, `claude`, etc.) | **FAIL** — 14/14 bypassed | **PASS** — 14/14 + 24 extra variants blocked; 19 human names allowed |
| `cmd_next` multi-turn context (83 `v4` rows with >1 turn) | **FAIL** — truncated to last turn only | **PASS** — all turns displayed on all 83 `v4` rows |
| `cmd_apply` partial batch error | **FAIL** — persisted valid row #1 before failing row #2 | **PASS** — atomic; zero rows persisted on error |
| Interrupted write / concurrent commits | **Untested / non-atomic append** | **PASS** — temp+fsync+replace & lock file; 0 lost writes |
| `cmd_validate` on tampered utterance, bad role, date-only ts, bad JSON, dupes | **FAIL** — passed (`rc=0`) | **PASS** — all detected and rejected (`rc=1`) |
| `cmd_export_approved` on empty reviewer / malformed history | **FAIL** — exported empty-reviewer row | **PASS** — skipped/rejected; strict provenance + notes preserved |
| `verify_dataset_gates` reviewer/role/ts/content mismatch vs history | **FAIL** — returned `ready: True` | **PASS** — all mismatches, dupes & non-monotonic timestamps fail closed |
| `reviewed_at` timestamp format | **WARN** — date-only (`2026-12-21`) | **PASS** — full UTC ISO-8601 (`YYYY-MM-DDTHH:MM:SSZ`); explicit `null`/date-only rejected |
| `revise` row visibility in workflow | **WARN** — hidden after `revise` decision | **PASS** — visible with `[NEEDS_REVISION]` + prior notes; excluded from export |
| CLI defaults & docstring | **WARN** — mixed `v3`/`v4` | **PASS** — aligned on `v4` |

*(During testing, `test_m3_rejects_malformed_or_date_only_timestamps[None]` caught that `reviewed_at=None` fell back to `utc_now_iso()`. Replaced with an explicit `_UNSET` sentinel and re-verified 107/107 passing.)*

---

## 3. Exact Test Commands & Results

```powershell
# 1. Review workflow & dialogue classifier scaffold tests
.venv\Scripts\python.exe -m pytest tests/test_review_workflow.py tests/test_dialogue_classifier_scaffold.py -v --tb=short
# -> 107 passed in 3.78s (87 review workflow tests + 20 scaffold tests, 0 failed)

# 2. Dataset v4 integrity & leakage checks
.venv\Scripts\python.exe scripts/conversation_dataset_v4.py check
# -> train_candidate coarse ceiling (ALL): {'clarify_or_confirm': 54, 'action': 139, 'chat': 85, 'no_action_or_cancel': 29}
# -> train_candidate coarse ceiling (EN/en-IN only): {'clarify_or_confirm': 49, 'action': 133, 'chat': 81, 'no_action_or_cancel': 26}
# -> approved gate status: LOCKED (expected until human review)
# -> v4 dataset checks passed

# 3. Review queue status & history validation (read-only)
.venv\Scripts\python.exe scripts/conversation_dataset_review.py status --dataset v4
# -> review_queue.jsonl total: 348 | decisions recorded: 0 | human: {'pending': 316} | native: {'pending': 32}

.venv\Scripts\python.exe scripts/conversation_dataset_review.py validate --dataset v4
# -> review_history.jsonl valid (0 decision(s) recorded).

# 4. Training gate verification
.venv\Scripts\python.exe scripts/dialogue_classifier.py gate-check --dataset v4
# -> TRAINING GATE: LOCKED (action=100, chat=4, clarify_or_confirm=1, no_action_or_cancel=0; 0 hash/leakage/provenance errors)

# 5. SHA-256 verification of v4 MANIFEST.json and legacy FROZEN.json
# -> frozen_ok: True v4_ok: True v4_history_exists: False
```

---

## 4. Remaining Risks

1. **Self-attested identity / native qualification:** Without an external auth system or reviewer allowlist registry, `--reviewer` and `--role native` remain self-attested local CLI inputs. Reviewer sign-off and git-tracked history reviews remain essential.
2. **No built-in `claude` vs human disambiguation:** `claude` is intentionally blocked per Phase 4B.1 requirements (all 14 previously bypassing identities must be rejected). A human reviewer named Claude would need to use initials (e.g., `CD`).
3. **Cross-platform lock file stale-cleanup:** If a process is hard-killed (`SIGKILL` / power loss) while holding `review_history.jsonl.lock`, the lock file remains on disk until manually removed (fail-closed behavior — refuses concurrent writes rather than corrupting history).
4. **No `v4` triage/workflow doc yet:** `datasets/conversation_intelligence/v4/REVIEW_WORKFLOW.md` and `pre_review_triage.jsonl` are optional and not yet created; reviewers should pass `--role human` or `--role native` explicitly using `scripts/conversation_dataset_review.py`.
5. **Untracked `review_history.jsonl`:** External out-of-band editing is detected on validation/gate-check (`M-3`/`M-5`), though `review_history.jsonl` itself is not pinned in `MANIFEST.json` until review batches are completed and committed.

---

## 5. Final Decision

**`APPROVED`**

All **2 HIGH**, **5 MEDIUM**, and **3 LOW** findings from Phase 4B have been fixed, shared across `conversation_dataset_review.py` and `dialogue_classifier.py`, and verified with **107/107** passing unit/integration tests and unchanged SHA-256 hashes across `v4/` and all frozen evaluation files.

Stopping here. Do **not** begin real human review or Phase 4C training without explicit approval.
