# Step 4 Design Plan — Lightweight Dialogue-Act & Routing Baseline Classifier

Date: 2026-12-21.
Status: **DESIGN ONLY — NO TRAINING, NO CODE CHANGES, NO MODEL DOWNLOADS.**
Builds on [NIKKI_CONVERSATION_TRAINING_FEASIBILITY_AUDIT_2026-12-21.md](../NIKKI_CONVERSATION_TRAINING_FEASIBILITY_AUDIT_2026-12-21.md) (Option G, hybrid approach) and the verified deterministic harness from [STEP_3_5_REGRESSION_TESTING_REPORT.md](STEP_3_5_REGRESSION_TESTING_REPORT.md).

---

## 1. Objective & Non-Goals

**Objective:** Design a fast, CPU-only, zero-VRAM **shadow-mode baseline classifier** that classifies each incoming turn (plus lightweight context features) before Nikki calls `request_router` or the chat brain.

**Why start here (not fine-tuning Gemma or Qwen):**
- On an 8 GB RTX 4060, `qwen2.5:7b-instruct` (~4.7 GB) and the Gemma chat brain already compete for VRAM.
- A CPU classifier adds **0 VRAM** and **< 10 ms** latency, and uses packages **already installed** in `.venv`: `numpy`, `scipy`, `scikit-learn`, `joblib`, `onnxruntime`, `tokenizers`.
- Nikki's `.venv` intentionally omits `torch`, `transformers`, `peft`, and `trl` — Step 4 does **not** add them.

**Non-goals for Step 4:**
- No Gemma chat fine-tuning (held back until benchmark proves prompts cannot close a gap).
- No Qwen router QLoRA yet (separate Step 5/6 spike in an isolated training venv/WSL2).
- Never bypass or weaken keyword safety fast paths, `threads.py`, `request_router.verify_choice`, or `REGISTRY` `Risk` tiers.
- Never train on `validation.jsonl`, `frozen_test.jsonl`, `fresh_unseen.jsonl`, `excluded_pending_review.jsonl`, or the 3 legacy frozen files.

---

## 2. Hard Pre-Training Data Gates (Current `v3` Reality)

Current `datasets/conversation_intelligence/v3/` split readiness:

| Split | Rows | `run_action` | `respond_chat` | `ask_clarification` | `ask_confirmation` | Other safe* | `pending_human` | `pending_native` | `verified_existing` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`train_approved.jsonl`** | **105** | **100** | **4** | **0** | **1** | **0** | 0 | 0 | 105 |
| `train_candidate.jsonl` | 295 | 139 | 75 | 41 | 13 | 27 | 172 | 18 | 105 |
| `validation.jsonl` | 81 | 34 | 25 | 8 | 6 | 8 | 43 | 4 | 34 |
| `frozen_test.jsonl` | 71 | 33 | 16 | 11 | 6 | 5 | 41 | 4 | 26 |
| `fresh_unseen.jsonl` | 54 | 11 | 21 | 8 | 5 | 9 | 48 | 6 | 0 |

\* Other safe = `acknowledge`, `no_action`, `safe_cancel`, `repeat_request`, `answer_pending_question`.

**Why training is BLOCKED right now:**
- `train_approved.jsonl` has **95.2% `run_action`** (100/105) and **0** `ask_clarification`, `no_action`, `safe_cancel`, `acknowledge`, `repeat_request`, or `answer_pending_question` examples. Training on it would produce a degenerate action-biased model.
- Even `train_candidate.jsonl` is small for rare fine-grained classes (`repeat_request`: 4, `safe_cancel`: 5, `answer_pending_question`: 1, `no_action`: 8).

### Minimum gates to unlock Step 4C training
1. **Human review gate:** Genuine human review of `v3/review_queue.jsonl` (starting with `train_candidate` + `validation` + `frozen_test` + `fresh_unseen`) completed via `scripts/conversation_dataset_review.py` (repointed to `v3/`), leaving **0** unreviewed rows in `train_approved.jsonl` and **≥ 20 approved rows** in each coarse class (`chat`, `action`, `clarify_or_confirm`, `negation_cancel_or_wait`).
2. **Native-speaker gate:** All **32** `hi-en` / `te-en` rows genuinely reviewed by qualified speakers (or explicitly excluded from Step 4A English baseline training and reported as out-of-scope until reviewed).
3. **Evaluation integrity gate:** `frozen_test.jsonl`, `fresh_unseen.jsonl`, and legacy frozen SHA-256 hashes verified unchanged before every run; automated overlap check confirms 0 train↔eval leakage.
4. **Live STT note:** Opt-in real microphone STT data is **optional for the text-level baseline** (scored separately from noisy-STT accuracy), but required before any STT-correction classifier claim.

---

## 3. Baseline Classifier Architecture (Zero New Dependencies)

### 3.1 Label Taxonomy (Coarse First, Fine Later)

Because `v3` has ~295 training rows after review, **start with a 4-class coarse head** (higher signal, better calibration) before attempting an 18-class dialogue-act head:

| Coarse class | Maps from `v3` `expected_behavior` / `dialogue_act` | Downstream action when `on` |
|---|---|---|
| `chat` | `respond_chat`, `acknowledge` (when no pending thread) | Skip tool router → chat brain (still respect safety keywords). |
| `action` | `run_action` | Send to `request_router` + `verify_choice` + `Risk` tiers. |
| `clarify_or_confirm` | `ask_clarification`, `ask_confirmation` | Ask before executing (never run directly). |
| `no_action_or_cancel` | `no_action`, `safe_cancel`, `repeat_request` | Handle safely without triggering new actions. |

*(Phase 4B, once ≥ 1,000+ reviewed examples exist, adds a fine-grained head for `follow_up`, `correction`, `self_correction`, `topic_switch`, `interruption`, `incomplete`, `uncertain_answer`.)*

### 3.2 Features (CPU, `< 10 ms`, deterministic)
1. **Dense text embedding:** Reuse Nikki's existing `all-MiniLM-L6-v2` ONNX model (already cached and running in `onnxruntime` for `capabilities.py` / `semantic_memory.py` — ~90 MB RAM, **0 VRAM**).
2. **Compact context & structural features** (numeric vector concatenated to the normalized embedding):
   - `has_context` (0/1), `last_turn_is_nikki_question` (0/1 — `?` in last `nikki` turn)
   - `word_count` (clipped/scaled), `starts_with_question_word` (0/1), `has_negation_token` (0/1)
   - `has_correction_cue` (`"no i meant"`, `"sorry"`, `"wait no"`, `"actually"`)
   - `has_incomplete_tail` (ends in preposition/article/auxiliary like `"to"`, `"the"`, `"can you"`)
   - `script_code` (`en`, `te`, `hi` from `language.script_language`)
   - `stt_confidence_bucket` (`none`, `low`, `high` — **never** invents confidence for Google Web Speech where it is `None`)
3. **Model candidates (compared on `validation.jsonl` only):**
   - **Baseline 0 (non-ML floor):** Current rule/keyword/`REGISTRY.match` heuristic.
   - **Model A (primary baseline):** `LogisticRegression(class_weight="balanced", C=...)` over `[MiniLM embedding ‖ context features]` with probability calibration (`CalibratedClassifierCV` if sample count supports it).
   - **Model B (text-only sanity check):** `TfidfVectorizer(ngram_range=(1, 2))` + `LogisticRegression` (checks whether dense embeddings actually beat simple n-grams).
   - **Artifact:** `joblib` (or ONNX via `skl2onnx` later if added) stored under a versioned directory `artifacts/dialogue_classifier/v1/` with `MANIFEST.json` (data hash, feature version, hyperparameters, metrics, timestamp). **Nothing saved inside `nikki/` code.**

### 3.3 Calibration & Abstention
- Emit `(label, probabilities, margin = top1 - top2)`.
- If `top1_prob < threshold` (tuned **only** on `validation.jsonl`) OR `margin < min_margin`, emit **`abstain`** and fall through to Nikki's existing router/chat path.
- **Safety asymmetry:** A `chat` prediction must clear a **strict high threshold** before ever skipping `request_router`; any disagreement with a safety keyword fast path yields to the safety fast path.

---

## 4. Runtime Decision Order (Target Hybrid Architecture)

```text
User text (+ optional STT alternatives / confidence)
  │
  ├─► 1. Safety keyword fast paths (STOP_EVERYTHING, AGENT_STOP, etc.) — UNCHANGED
  ├─► 2. Open thread resolution (threads.py: pending confirm/clarify) — UNCHANGED
  ├─► 3. Dialogue classifier [NIKKI_DIALOGUE_CLASSIFIER=off|shadow|on]
  │        • off (default): skipped entirely
  │        • shadow: runs & logs prediction + latency + agreement with router (zero behavior change)
  │        • on (only after gates pass): high-confidence chat/clarify hint; never bypasses Risk tiers
  ├─► 4. Existing request_router + verify_choice + REGISTRY Risk tiers — UNCHANGED
  └─► 5. Chat brain (Gemma 4 E2B / fallback) — UNCHANGED
```

**Rollback:** Set `NIKKI_DIALOGUE_CLASSIFIER=off` (single env flag, zero migration).

---

## 5. Evaluation Protocol & Hard Gates

### 5.1 Split Discipline (Non-Negotiable)
- **Train:** `v3/train_approved.jsonl` only (verified via SHA-256 + `review_status ∈ {verified_existing, human_approved}`).
- **Model selection & threshold tuning:** `v3/validation.jsonl` only (never touch `frozen_test` or `fresh_unseen` during tuning!).
- **Final scored evaluation:** `v3/frozen_test.jsonl` and `v3/fresh_unseen.jsonl` — read-only, scored **once per candidate**.
- **Separate reporting:** Score `en`, `en-IN`, `hi-en`, `te-en`, and `verified_existing` vs `human_approved` **separately**. Never hide weak slices inside an overall accuracy average.

### 5.2 Metrics & Pass/Fail Gates

| Metric | Definition | Target / Hard Gate |
|---|---|---|
| **False action rate** | `action` predicted on `chat`, `no_action`, `negated_request`, `incomplete`, or `cancel` | **0%** on `frozen_test` & `fresh_unseen` (**hard gate**) |
| **Overall accuracy (non-abstained)** | Exact coarse label match | **≥ 90%** baseline (≥ 95% target for switching from `shadow` to `on`) |
| **Macro-F1** | Unweighted mean F1 across all 4 coarse classes | **≥ 0.85** (prevents `action` dominance hiding weak safety classes) |
| **`clarify_or_confirm` recall** | Ambiguous / high-risk / missing-AM-PM turns flagged to ask | **≥ 90%** |
| **`no_action_or_cancel` recall** | Negations, refusals, repeat requests | **≥ 90%** |
| **Follow-up / correction slice recall** | Reported separately on `follow_ups`, `context_references`, `corrections_self_corrections` | **≥ 85%** baseline (≥ 90% target) |
| **Latency (CPU)** | Feature extraction + inference p50 / p90 | **p90 ≤ 10 ms** (excluding shared embedder warm-up) |
| **VRAM delta** | Extra GPU memory used | **0 MB** |
| **Determinism** | Repeat run on identical input | **Bit-identical probabilities** |
| **Regression suite** | Existing 19 suites + `test_conversation_regression_v3.py` | **0 new failures** (1,211+ passing) |

Every evaluation run writes a timestamped JSON/Markdown report under `docs/nikki-conversation-intelligence/` listing **every single miss** with its context, true label, predicted label, probabilities, and split.

---

## 6. Phased Implementation Sequence (Each Step Gated)

| Phase | Deliverable | Gate to proceed |
|---|---|---|
| **4A** *(no training)* | Build evaluation runner scaffold + feature extractor + `MANIFEST`/leakage verifier + unit tests | Tests pass; refuses to train on unapproved rows |
| **4B** *(human work)* | Complete human review (304) & native-speaker review (32) in `v3/review_queue.jsonl` | All data gates in §2 met |
| **4C** *(offline training)* | Train Baseline 0, Model A, Model B on `train_approved.jsonl`; tune on `validation.jsonl`; score once on `frozen_test`/`fresh_unseen` | Hard gates in §5.2 met |
| **4D** *(shadow mode)* | Wire `NIKKI_DIALOGUE_CLASSIFIER=shadow` behind env flag (log-only, zero behavior change) | Real-use agreement & latency audit clean |
| **4E** *(opt-in switch)* | Enable `on` behind explicit owner approval + full regression suite pass | 0 false actions in shadow & regression suite |

---

## 7. Open Decisions Needed Before Starting Phase 4A / 4C

1. **Scope of Step 4 first pass:** Start **Phase 4A** (code scaffold + leakage-gated trainer + evaluator, no training yet) right away, or wait until `v3` human review is complete?
2. **Multilingual handling for Step 4:** Exclude unreviewed `hi-en` / `te-en` rows from the first English baseline (reporting them as `out_of_scope_pending_native_review`), or wait until native speakers finish reviewing all 32?
3. **Human review tool target:** Repoint `scripts/conversation_dataset_review.py` from `v2/` to `v3/` (or add `--version v3`)?
4. **Known Step 3.5 gaps:** Fix `topic.current()` lowercase cue handling, `PROJECT_STATUS` phrase match, and the 4 pre-existing failures in `test_routing_eval.py` / `test_preference_recall.py` before or after Phase 4A?
5. **Live voice baseline (Step 3.4B):** Run `converse --voice --free 11` (or grant permission to inspect `data/conversation-check-gemma-voice-20261221-205533.jsonl`) before changing any runtime code?
