# Phase 4B.2 — Step 3.9: Training Export Dry-Run (dataset v4)

**Date:** 2026-12-21
**Input:** `review_history.jsonl` at 206 lines, SHA-256 `b78eff15d501de92648efb877e17666bf016dd9bc38227ee54c585f7075dcf30`
**Result:** the export is ready to run. Nothing in the real dataset was exported, edited or trained; its file hashes are unchanged.

## Owner sign-off (recorded decision)

After Step 3.8, the owner (Prem) was told that this go-ahead also meant signing off on the review state, and replied "go ahead plz start". The sign-off covers two points:

- The 7 audit-flagged high-risk approvals (0244, 0251, 0258, 0259, 0260, 0261, 0299) are re-confirmed by the owner. They remain flagged as `rapid_approval` in `audit`.
- Fast approvals are accepted for v4.

Two related facts remain on record:
- **Native review:** the 12 code-mixed rows were reviewed by `prem` with role `native`. Nothing records that this reviewer is qualified for both hi-en and te-en.
- **Held rows:** 0045 and 0079 are held from this dry-run for their missing Nikki context turn (Step 3.7, Section 2). They are still `approve` in the history; holding them for real needs the owner's decision (see Step 1 below).

## Dry-run results

Both variants were built with the real `export-approved` logic, then placed in throwaway copies of v4.

| | Export all approved | Hold 0045 + 0079 (recommended) |
|---|---:|---:|
| Rows | 274 | **272** |
| verified_existing / human_approved | 105 / 169 | 105 / 167 |
| chat | 84 | 82 |
| action | 107 | 107 |
| clarify_or_confirm | 54 | 54 |
| no_action_or_cancel | 29 | 29 |
| Languages (en / en-IN / hi-en / te-en) | 254 / 8 / 7 / 5 | 253 / 8 / 6 / 5 |
| Risk (low / medium / high) | 214 / 44 / 16 | 212 / 44 / 16 |
| Contextual rows | 67 | 65 |
| Gate, manifest not updated | LOCKED (SHA mismatch) | LOCKED (SHA mismatch) |
| Gate, manifest `train_approved.jsonl` hash updated | **READY, 0 errors** | **READY, 0 errors** |

- **Skipped by the export:** 33 rows that are still pending.
- **No rejects:** every reject decision has since been superseded by an approval.
- **Gate checks after the manifest update:** these cover review status, provenance, the native-speaker lock, group, exact and near-duplicate leakage against the validation, frozen_test and fresh_unseen splits, legacy frozen text, and class minimums. All passed.
- **Data checks:** no duplicate IDs, and every human_approved row carries its reviewer, role and timestamp.
- **Command test:** the exact manifest command below was run on a scratch copy, and `gate-check` returned `TRAINING GATE: READY` (272 rows).

## Hazard: never use `conversation_dataset_v4.py build` to update the manifest

`build` regenerates every v4 split from v3 and rewrites `train_approved.jsonl` with only the 105 `verified_existing` rows. That would silently erase the export.

Update only the `train_approved.jsonl` hash, using the command in Step 3 below.

After an export, `conversation_dataset_v4.py check` fails on the hash mismatch until that update is done. Once it is, `check` passes.

## Real export: commands for the owner to run

Run these from the repo root, in order.

**1. Hold 0045 and 0079.** This step is optional but recommended. `export-approved` has no exclude option, so a row is held by recording a human `revise` decision on it.

Use the Step 3.8 files. Press `s` to skip every other row, and `v` on these two, with a note naming the missing Nikki turn:

```powershell
.\.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --dataset v4 --reviewer Prem --role human --allow-update --batch datasets/conversation_intelligence/v4/pilots/phase_4b2_step3_8_recheck.jsonl --limit 9
.\.venv\Scripts\python.exe scripts/conversation_dataset_review.py review --dataset v4 --reviewer prem --role native --allow-update --batch datasets/conversation_intelligence/v4/pilots/phase_4b2_step3_8_recheck_native.jsonl --limit 3
```

If you skip this step, the export will contain 274 rows instead of 272.

**2. Back up, then export:**

```powershell
Copy-Item datasets\conversation_intelligence\v4\train_approved.jsonl datasets\conversation_intelligence\v4\train_approved.pre_export.bak
Copy-Item datasets\conversation_intelligence\v4\MANIFEST.json datasets\conversation_intelligence\v4\MANIFEST.pre_export.bak
.\.venv\Scripts\python.exe scripts/conversation_dataset_review.py export-approved --dataset v4
```

**3. Update only the `train_approved.jsonl` entry in the manifest:**

```powershell
.\.venv\Scripts\python.exe -c "import json,hashlib,pathlib as p; d=p.Path('datasets/conversation_intelligence/v4'); m=json.loads((d/'MANIFEST.json').read_text(encoding='utf-8')); t=d/'train_approved.jsonl'; m['sha256']['train_approved.jsonl']=hashlib.sha256(t.read_bytes()).hexdigest(); m['extra_counts']['train_approved']=sum(1 for l in t.read_text(encoding='utf-8').splitlines() if l.strip()); (d/'MANIFEST.json').write_text(json.dumps(m,indent=1,ensure_ascii=False,sort_keys=True)+'\n',encoding='utf-8')"
```

**4. Verify:**

```powershell
.\.venv\Scripts\python.exe scripts/conversation_dataset_review.py validate --dataset v4
.\.venv\Scripts\python.exe scripts/conversation_dataset_v4.py check
.\.venv\Scripts\python.exe scripts/dialogue_classifier.py gate-check --dataset v4
```

**Expected result:** `TRAINING GATE: READY`, with 272 rows (or 274 if Step 1 was skipped), counts 82 / 107 / 54 / 29.

**To undo:** copy both `.bak` files back over the originals.

## What stays separate

- **Training** is a separate, explicit go-ahead after the gate reads READY.
- **Safety:** action safety and permission controls stay independent of classifier predictions.

## Dry-run files (scratch, not durable)

`C:\Users\durga\AppData\Local\Temp\claude\s\876276891193\scratchpad\step3_9_dryrun\` contains:
- `train_approved.export_all.jsonl` (SHA `21f5e7b1…c224`)
- `train_approved.dryrun_hold_0045_0079.jsonl` (SHA `2d24143f…eae3`)
- `dryrun_summary.json`
