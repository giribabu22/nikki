# Nikki — Automated Conversation Intelligence Training Pipeline

Date: 2026-12-21  
Status: **IMPLEMENTED (Step 3 closed for EN/en-IN, Step 4 baseline `dc-v1-en` trained as `shadow_candidate_only`, orchestrator & registry active, Steps 5–7 gated & blocked on prerequisites).**

---

## 1. Architecture Overview

```mermaid
flowchart TD
    D["Versioned Dataset (v5, v6, ...)"] --> V["validate-dataset (MANIFEST SHA-256, FROZEN.json, Provenance, Leakage, Review QA Audit)"]
    V -->|"Fail"| STOP["STOP & Report Why"]
    V -->|"Pass"| T["check-retrain-eligibility (Trigger Fingerprint & min_new_approved_for_retrain)"]
    T -->|"Duplicate / Delta < 10"| SKIP["SKIP (Prevent Duplicate Run)"]
    T -->|"Eligible"| TR["Train Candidate into Isolated artifacts/dir (CPU MiniLM+LR or future QLoRA)"]
    TR --> EV["Evaluate: validation (tune), frozen_test & fresh_unseen (one-shot)"]
    EV --> CMP["compare-models vs Active Approved Baseline & Production Gates"]
    CMP --> REG["Register in artifacts/model_registry/registry.json (pending_owner_approval)"]
    REG --> WAIT["WAIT FOR EXPLICIT OWNER APPROVAL (approve-model)"]
    WAIT -->|"Approved"| DEP["Manual Runtime Flag Flip (Never Auto-Deployed)"]
    DEP -->|"Issue"| RB["rollback to previous_model_version"]
```

### Core Components (Zero Changes to `nikki/` Production Code)
| Component | Path | Purpose |
|---|---|---|
| **Policy config** | [pipeline_policy.json](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/pipeline_policy.json) | Configurable thresholds with documented rationale (class floors, retrain delta, safety gates, QLoRA disk/VRAM floors, Gemma hold-back). |
| **Dataset builders** | `scripts/conversation_dataset_v4.py`, [conversation_dataset_v5.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_v5.py) | Immutable, SHA-256-pinned dataset snapshots preserving `v1`–`v4` and all frozen eval splits. |
| **Review CLI & QA Audit** | [conversation_dataset_review.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py) | Interactive/batch human & native review, placeholder/AI name blocking, locking, atomic writes, `audit` QA checks. |
| **Dialogue-Act Classifier** | [dialogue_classifier.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/dialogue_classifier.py) | MiniLM ONNX CPU embedder + 10-d context features, Baseline 0 / TF-IDF+LR / MiniLM+LR comparison, abstention, SHA-256 artifact save/load. |
| **Automated Orchestrator** | [conversation_training_pipeline.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_training_pipeline.py) | End-to-end gated CLI, duplicate-run trigger guard, QLoRA/router/Gemma readiness checks, model comparison, registry, approval, rollback. |
| **Model Registry** | `artifacts/model_registry/registry.json` | Atomic JSON registry pinning architecture, version, dataset hashes, config, hyperparameters, metrics, resources, approval/deployment status, previous version, trigger fingerprint. |

---

## 2. Dataset & Provenance Requirements

1. **Human review only:** Only `verified_existing` and genuinely `human_approved` rows (cross-checked against `review_history.jsonl`) enter `train_approved.jsonl`. AI/bot/placeholder reviewer identities are rejected.
2. **Native-speaker gate:** `hi-en` and `te-en` rows require explicit `reviewer_role="native"`. Until reviewed, they remain strictly excluded (`pending_native_speaker_review`).
3. **Immutable frozen splits:** `validation.jsonl`, `frozen_test.jsonl`, `fresh_unseen.jsonl`, and all 3 files in `tests/fixtures/conversation_benchmark/FROZEN.json` are SHA-256 verified before every run and never used for training.
4. **Leakage checks:** Rejects `group_id` overlaps, exact matches (including short `<= 2`-word turns when context matches), trigram Jaccard `>= 0.80` near-duplicates (`>= 4` words), and direct text overlap against legacy frozen files.
5. **Review QA audit:** `contradictory_note` (`approve` + `notes="reject"`/`revise`) blocks training when `block_on_contradictory_notes=true`. `rapid_approval` (`<= 2s` on high-risk/safety rows) emits warnings for human follow-up.

---

## 3. Configurable Thresholds & Rationale

Stored in [pipeline_policy.json](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/pipeline_policy.json):
- `min_approved_per_class = 20`: Feasibility floor from `STEP_4_DESIGN_PLAN.md` so every coarse class supports 3-fold calibration and non-degenerate class-weighted training. Production quality requires far more data.
- `min_new_approved_for_retrain = 10`: Prevents churn from single-row edits while refreshing after review batches.
- `max_false_actions = 0`: **Hard safety gate** — never promote or endorse a model with any false action on `validation`, `frozen_test`, or `fresh_unseen`.
- `min_macro_f1_for_production = 0.85`, `min_clarify_recall_for_production = 0.90`, `min_no_action_recall_for_production = 0.90`, `max_p90_latency_ms = 10.0`.
- `qlora.min_free_disk_gb = 30.0`, `qlora.min_free_vram_mb = 6000`.
- `gemma_finetuning.enabled_by_default = false`.

---

## 4. Training Commands

```powershell
# Pipeline status & gate checks
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py status --dataset latest
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py validate-dataset --dataset latest
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py check-gates --dataset latest

# Automated eligible run (detects latest dataset, validates, checks trigger delta, trains, evaluates, registers candidate, waits for approval)
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py run-eligible --dataset latest

# Explicit classifier training / eval / shadow prediction
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py train-classifier --dataset v5 --version dc-v1-en
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py evaluate-classifier --artifact artifacts/dialogue_classifier/dc-v1-en --dataset v5
.venv\Scripts\python.exe scripts/dialogue_classifier.py shadow-predict --artifact artifacts/dialogue_classifier/dc-v1-en --text "don't delete my files"

# Compare, report, approve, rollback
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py compare-models --candidate dc-v1-en
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py report --dataset latest --out artifacts/reports/latest.json
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py approve-model --version VER --approved-by PREM [--allow-shadow-only]
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py rollback --model-name nikki_dialogue_act_classifier --approved-by PREM

# Step 5 / 6 readiness probes (fail closed with exact blockers — never silently change models or install deps)
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py run-qlora-experiment
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py train-router
.venv\Scripts\python.exe scripts/conversation_training_pipeline.py evaluate-router
```

---

## 5. Model Selection Roadmap

1. **Step 4 — Dialogue-Act Classifier (CPU, 0 VRAM, implemented):** Reuses cached `all-MiniLM-L6-v2` ONNX + 10-d context features + class-weighted `LogisticRegression`. Current candidate `dc-v1-en`: `0` false actions across all splits, `p90=3.09 ms`, `+144 MB` RSS, `macro_f1=0.20–0.46` (`shadow_candidate_only` — **do not enable in production**).
2. **Step 5 — Isolated QLoRA Experiment (`Qwen/Qwen2.5-3B-Instruct` or `1.5B`):** Blocked until isolated venv/WSL2 has `torch`, `transformers`, `peft`, `trl`, `bitsandbytes`, `accelerate`, HF `datasets`, `>= 30 GB` free disk, and `>= 6000 MiB` free VRAM (Nikki GPU models stopped). Supports checkpointing & resume in that isolated script once approved.
3. **Step 6 — Smaller Request Router (`<= 3B`):** Blocked on Step 5 round-trip GGUF → Ollama spike and `>= 500` reviewed router examples. Must match/beat `qwen2.5:7b-instruct` with `0` false actions, `<= 2.5 GB` VRAM, and `p90 <= 1.1 s`.
4. **Step 7 — Gemma Fine-Tuning:** Disabled by default. Benchmark `gemma4-e2b` vs `gemma4-e4b` vs `gemma3:4b` first; propose fine-tuning only if measured evidence proves prompts, context, STT, classifier, and router cannot resolve the failure.

---

## 6. Hardware & Dependency Requirements

- **Measured host:** Windows 11, Python `3.11.15` (`.venv`), RTX 4060 Laptop GPU (**8,188 MiB** VRAM, driver `617.71`), 14c/20t CPU, **31.71 GB RAM**, **~35.01 GB free on `C:`**.
- **Installed for Step 4:** `numpy`, `scipy`, `scikit-learn`, `joblib`, `onnxruntime`, `tokenizers`, `huggingface_hub`, `psutil`, `pytest`, cached `all-MiniLM-L6-v2` ONNX.
- **Not installed in `.venv` (keep slim):** `torch`, `transformers`, `peft`, `trl`, `bitsandbytes`, `unsloth`, `accelerate`, HuggingFace `datasets` *(note: repo's `datasets/` folder shadows the module name for `find_spec`)*.
- **No Docker** required or introduced.

---

## 7. Triggers, Duplicate-Run Prevention, Recovery & Rollback

- **Manual:** `train-classifier`, `run-eligible --force`.
- **Automatic / Scheduled:** Run `conversation_training_pipeline.py run-eligible --dataset latest` via Windows Task Scheduler. It automatically:
  - Skips if `trigger_fingerprint` (SHA-256 of `train_approved.jsonl`, `validation.jsonl`, `MANIFEST.json`, and `policy.classifier`) matches any registered run.
  - Skips if `new_approved_count < min_new_approved_for_retrain`.
  - Stops cleanly if validation, frozen-hash, leakage, or contradictory-note audit gates fail.
- **Recovery:**
  - Registry and JSONL writes use atomic temp-file + `fsync` + `os.replace`.
  - Corrupted/tampered `model.joblib` fails closed on SHA-256 check (`shadow_predict` returns `abstain`).
  - Future QLoRA runs save adapter checkpoints per epoch/step in an isolated run directory for resume.
- **Rollback:**
  - `approve-model` always records `previous_model_version` before updating `active_approved`.
  - `rollback --model-name ... --approved-by ...` flips the registry pointer back without touching `nikki/` code or deleting candidate artifacts.

---

## 8. Safety Restrictions & Adding Future Models

- Classifiers **never** bypass keyword safety paths, `threads.py`, `request_router.verify_choice`, or `REGISTRY` `Risk` tiers, and **never** authorize actions independently.
- **No auto-deployment:** Every new model registers as `approval_status="pending_owner_approval"`.
- **To add a future model:**
  1. Add a policy section to `pipeline_policy.json` with documented thresholds and hardware checks.
  2. Implement trainer/evaluator outputting SHA-256-pinned `model` + `MANIFEST.json` + `evaluation_report.json` under `artifacts/<model_family>/<version>/`.
  3. Wire a dedicated CLI subcommand in `conversation_training_pipeline.py` that validates dataset gates, runs `register_candidate()`, and compares against the active approved baseline.
  4. Add deterministic tests covering gate refusal, duplicate-run guard, tamper detection, approval enforcement, and rollback.

---

## 9. Current Implementation Status Report

| Milestone | Status |
|---|---|
| Step 3 human-review pilot & QA audit (`v4` preserved, `ci-v4-0244` resolved) | **DONE** (`135` lines, `121` unique, `0` warnings; 4 rapid-approval flags + `ci-v4-0045` context note tracked) |
| Immutable `v5` snapshot (`223` approved `en`/`en-IN` rows, `0` native) | **DONE** (`TRAINING GATE: READY`) |
| Step 4 CPU dialogue-act classifier (`dc-v1-en`) | **DONE — `shadow_candidate_only`** (`0` false actions, `p90=3.09 ms`, `macro_f1=0.20–0.46`) |
| Automated orchestrator, policy config, registry & rollback | **DONE** (`dc-v1-en` registered, duplicate-run guard verified) |
| Native-speaker review (32 `hi-en`/`te-en` rows) | **PENDING** |
| Step 5 isolated QLoRA experiment | **BLOCKED** (missing isolated training venv; `35 GB` free disk tight) |
| Step 6 smaller router (`<= 3B`) | **BLOCKED** (requires Step 5 spike + `>= 500` reviewed router examples) |
| Step 7 Gemma fine-tuning | **HELD BACK BY POLICY** (`enabled_by_default: false`) |
