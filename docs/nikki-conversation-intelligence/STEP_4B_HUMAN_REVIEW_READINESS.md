# Phase 4B — Human & Native-Speaker Review Readiness (`v3`)

Date: 2026-12-21.
Status: **READY FOR HUMAN REVIEWERS (0 human decisions recorded; training gate remains `LOCKED`).**
No synthetic examples were approved, no training has started, no `nikki/` code or frozen datasets were modified, and nothing is committed or pushed.

---

## 1. CLI Hardened & Repointed to `v3`

[scripts/conversation_dataset_review.py](file:///c:/Users/durga/Desktop/my-world/nikki/scripts/conversation_dataset_review.py) now:
- Defaults to **`--dataset v3`** (backward-compatible with `--dataset v2`).
- Blocks automated reviewer names (`assistant`, `ai`, `bot`, `auto`, `script`, `system`) in **`review`**, **`apply`**, and **`validate`** (aligned with Phase 4A **H-4**).
- Enforces `reviewer_role == "native"` for all `hi-en` (17) and `te-en` (15) rows.
- Adds **`export-batch`** to export prioritized offline JSONL batches by role and split.
- Preserves full provenance (`reviewer`, `reviewer_role`, `reviewed_at`, `decision`, `notes`) in `review_history.jsonl` and copies them onto `train_approved.jsonl` via `export-approved`.

Workflow instructions: [v3/REVIEW_WORKFLOW.md](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v3/REVIEW_WORKFLOW.md).

---

## 2. Critical Finding — `no_action_or_cancel` Gate Math (`v3/train_candidate.jsonl`)

Even after **100% genuine human + native approval** of every pending row in `v3/train_candidate.jsonl`, the 4 coarse classes reach:

| Coarse class | Already `verified_existing` | Pending human (`en`/`en-IN`) | Pending native (`hi-en`/`te-en`) | Max possible in `v3` | Phase 4C gate (`≥ 20`) |
|---|---:|---:|---:|---:|---|
| `action` | 100 | 33 | 6 | 139 | Already met |
| `chat` | 4 | 77 | 4 | 85 | Met after ≥ 16 approvals |
| `clarify_or_confirm` | 1 | 48 | 5 | 54 | Met after ≥ 19 approvals |
| **`no_action_or_cancel`** | **0** | **14** | **3** | **17** *(14 EN-only)* | **SHORT BY 3 (6 EN-only)** |

**Action required before Phase 4C can unlock:**
In addition to reviewing the 336 pending rows in `v3/review_queue.jsonl`, author and human-review **at least 6–10 more realistic `no_action` / `safe_cancel` / `repeat_request` training turns** in a new **`v4` training split** (keeping `frozen_test.jsonl` and `fresh_unseen.jsonl` untouched!).

---

## 3. Exact Status Right Now

- `v3/review_queue.jsonl`: **336 pending** (304 human + 32 native-speaker)
- `v3/review_history.jsonl`: **0 decisions recorded**
- `v3/train_approved.jsonl`: **105 rows** (`verified_existing` only)
- `dialogue_classifier.py gate-check --dataset v3`: **`TRAINING GATE: LOCKED`**

Stopping here. Human & native-speaker reviewers must execute [v3/REVIEW_WORKFLOW.md](file:///c:/Users/durga/Desktop/my-world/nikki/datasets/conversation_intelligence/v3/REVIEW_WORKFLOW.md) (and supply the missing `no_action_or_cancel` training rows in `v4`) before Phase 4C training can begin.
