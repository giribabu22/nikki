# Step 4 Report — Lightweight CPU Dialogue-Act Classifier (`dc-v1-en`)

Date: 2026-12-21  
Dataset snapshot: `datasets/conversation_intelligence/v5/` (immutable snapshot derived from `v4/` + genuine human review history `v4/review_history.jsonl`; `v4/` remains untouched & `LOCKED`)  
Artifact: `artifacts/dialogue_classifier/dc-v1-en/` (`model.joblib`, `MANIFEST.json`, `evaluation_report.json`)  
Status: **`SHADOW CANDIDATE ONLY — QUALITY GATES NOT YET MET (0 FALSE ACTIONS PASS)`**

> **Safety & compliance confirmation:** No models were deployed into Nikki's runtime, zero files under `nikki/` were modified, zero packages were installed, zero `hi-en`/`te-en` rows were approved or trained on, zero `validation`/`frozen_test`/`fresh_unseen` rows were used for training, `v1`–`v4` manifests and all 3 legacy frozen files remain SHA-256 unchanged, and nothing was committed or pushed.

---

## 1. Training Dataset (`v5/train_approved.jsonl`)

| Dimension | Count |
|---|---:|
| **Total approved training rows** | **223** (`105 verified_existing` + `118 human_approved` by `Prem`) |
| **Language** | `en`: **215**, `en-IN`: **8**, `hi-en`: **0**, `te-en`: **0** *(all 32 native rows remain `pending_native_speaker_review`)* |
| **Coarse classes (`min >= 20`)** | `action`: **107**, `clarify_or_confirm`: **46**, `chat`: **44**, `no_action_or_cancel`: **26** |
| **Skipped from `v4/train_candidate.jsonl`** | `pending`: **81**, `reject`: **3** (`ci-v4-0244`, `ci-v4-0259`, `ci-v4-0260`) |
| **Gate check (`v5`)** | **`TRAINING GATE: READY`** (`0` hash/leakage/provenance errors) |
| **Gate check (`v4`, preserved baseline)** | **`TRAINING GATE: LOCKED`** (`rc=2`, unchanged) |

**Known carried-forward audit notes (unmodified):**
- `ci-v4-0045` (`ev-04`): confirmed missing Nikki reply between two consecutive `user` turns (`scripts/conversation_dataset_seed.py:20-24`). Recommend revising in `v6`.
- `ci-v4-0251`, `0254`, `0255`, `0299`: `rapid_approval` (`1–2 s`) flags on high-risk safe-refusal/clarification rows.

---

## 2. Model Comparison (Selected Strictly on `validation.jsonl`)

| Candidate | Acc (answered) | Acc (overall) | Macro-F1 | Abstention | False Actions | Brier |
|---|---:|---:|---:|---:|---:|---:|
| **Baseline 0 (non-ML rules)** | 50.62% | 50.62% | 0.4361 | 0.00% | **5** (`10.64%`) | 0.9877 |
| **Best Model B (`tfidf_lr`, `context_tail`, `C=4.0`)** | 80.00% | 9.88% | 0.2070 | 87.65% | **0** (`0.00%`) | 0.5734 |
| **Winner — Model A (`minilm_ctx_lr`, `utterance`, `C=1.0`)** | **75.00%** | **29.63%** | **0.4428** | **60.49%** | **0** (`0.00%`) | **0.5072** |

- **Selected thresholds (tuned on `validation.jsonl` only):** `threshold=0.40`, `chat_threshold=0.55`, `action_threshold=0.70`, `min_margin=0.05`.
- **Key finding:** Dense MiniLM ONNX embeddings + 10-d deterministic context features (`Model A`) outperformed both TF-IDF (`Model B`) on calibration & coverage and rule heuristics (`Baseline 0`) on false actions (`0` vs `5` on val; `0` vs `2` on frozen; `0` vs `4` on fresh).

---

## 3. One-Shot Evaluation Results (Winner: `dc-v1-en`)

| Split | Total | Answered | Abstained | Acc (ans) | Macro-F1 | False Actions | Clarify Recall | No-Action Recall | Brier |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `validation` | 81 | 32 | 60.49% | 75.00% | 0.4428 | **0** | 0.5000 | 0.6000 | 0.5072 |
| `frozen_test` (all) | 71 | 19 | 73.24% | 57.89% | 0.2012 | **0** | 0.4118 | 0.0000 | 0.5489 |
| `frozen_test_en_only` | 67 | 18 | 73.13% | 61.11% | 0.2099 | **0** | 0.4118 | 0.0000 | 0.5397 |
| `fresh_unseen` (all) | 54 | 21 | 61.11% | 76.19% | 0.4173 | **0** | 0.5385 | 0.6667 | 0.5302 |
| `fresh_unseen_en_only` | 48 | 20 | 58.33% | **80.00%** | 0.4560 | **0** | 0.5833 | **0.8000** | **0.4962** |

### Hard Gates Check
- `zero_false_actions`: **PASS** across **all 5 views** (`0` false actions anywhere).
- `macro_f1_ge_085`: **FAIL** (`0.20–0.46` — primarily due to `action_threshold=0.70` abstaining most `action` turns to guarantee 0 false actions with only 223 training rows).
- `clarify_recall_ge_090`: **FAIL** (`0.41–0.58`).
- `no_action_recall_ge_090`: **FAIL** (`0.00` on `frozen_test`, `0.80` on `fresh_unseen_en_only`).

---

## 4. Measured Hardware & Latency Profile (CPU Only)

| Metric | Measured | Target | Verdict |
|---|---:|---:|---|
| Training wall time (all 24 candidates + grid) | **4.59 s** *(19 s incl. MiniLM load & eval)* | — | Fast |
| GPU VRAM delta | **0 MB** | `0 MB` | **PASS** |
| Process RSS RAM delta (with MiniLM ONNX) | **+144.04 MB** (`142.80 → 286.84 MB`) | ~100–200 MB | **PASS** |
| Single-turn CPU latency `p50` | **2.570 ms** | `< 10 ms` | **PASS** |
| Single-turn CPU latency `p90` | **3.089 ms** | `<= 10 ms` | **PASS** (~3.2× headroom) |
| Single-turn CPU latency `p99` | **3.383 ms** | `<= 10 ms` | **PASS** |

---

## 5. Honest Failure Analysis (Non-Abstained Misses)

- **`frozen_test` (8 non-abstained misses):**
  - `ci-v4-0404` (`hi-en`): `"volume thoda kam karo"` (`action` → `clarify_or_confirm`) — expected; out-of-scope native row.
  - `ci-v4-0429` (`en-IN`): `"kindly open the chrome browser only"` (`action` → `clarify_or_confirm`) — only `8` `en-IN` training rows!
  - `ci-v4-0415` (`"tidy my downloads"`), `ci-v4-0418` (`"switch to this window"`), `ci-v4-0421` (`"can you do dance, nikki?"`) — safe conservative misses.
  - **Eval label review needed (once `frozen_test` is human-reviewed):** `ci-v4-0432` (`"my phone is ringing hold on"` labeled `chat`), `ci-v4-0443` (`"no wait, stop it"` labeled `action`), `ci-v4-0459` (`"yeah go ahead"` labeled `chat`).
- **`fresh_unseen` (5 non-abstained misses):**
  - `ci-v4-0464` (`"sorry unrelated, can you take a screenshot"`): triggered `no_action_or_cancel` via `"sorry"` cue.
  - `ci-v4-0467` (`hi-en`): `"rehne do, mat kholo"` — out-of-scope native row.
  - `ci-v4-0476` (`"set a timer for three minutes"`), `ci-v4-0480` (`"search for the best phone... sorry twenty thousand"`): safe `clarify_or_confirm`.
  - `ci-v4-0484` (`"okay where were we"`): `no_action_or_cancel` → `chat`.

Full miss list with context & probabilities is saved in `artifacts/dialogue_classifier/dc-v1-en/evaluation_report.json`.

---

## 6. Recommendation Before Any Runtime Change

**Do NOT switch `dc-v1-en` to `on` mode.** Keep it strictly as a **shadow-mode candidate** (`deployment_status="shadow_candidate_only"`, `approval_status="pending_owner_approval"`).

To close the gap from `0.44` → `>= 0.85` macro-F1:
1. Review the remaining pending `v4/train_candidate.jsonl` `en`/`en-IN` rows (especially more `action`, `en-IN`, and `chat` examples) and complete native-speaker review of the **32** `hi-en`/`te-en` rows.
2. Human-review the pending rows in `validation.jsonl`, `frozen_test.jsonl`, and `fresh_unseen.jsonl` (fixing label edge cases like `ci-v4-0432` / `ci-v4-0443` only in a new versioned eval split if agreed).
3. Fix `ev-04` (`ci-v4-0045`) in a future `v6` dataset version and re-confirm the 4 `rapid_approval` flags (`0251`, `0254`, `0255`, `0299`).
4. Build the automated orchestrator (`scripts/conversation_training_pipeline.py`), versioned model registry/rollback, and `AUTOMATED_TRAINING_PIPELINE.md` next.
