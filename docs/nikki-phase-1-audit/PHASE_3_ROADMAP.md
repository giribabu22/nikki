# Phase 3 — Intelligent Memory & Continuity

## R14 — FTS5 memory recall

**2026-12-17 · Implemented, awaiting approval.** See the [file-level changes](FILE_LEVEL_ROADMAP.md#r14-fts5-lexical-index) and [architecture, migration and rollback](CURRENT_ARCHITECTURE.md#r14-memory-retrieval).

### Audit and scope

At the original HEAD (`237984fd`), recall loaded active facts, rendered history and 90 days of episodes, then scored keyword overlap and optional embeddings in Python. Ordinary SQLite indexes supported identity, slots, recency and reconciliation. They could not efficiently match words inside a value. The staged R14 draft added FTS scores but retained the scan and let loose keyword matches override quoted phrases.

The implementation uses the same database. It selects lexical candidates for the default SQLite path, checks source visibility, renders uncertainty and history, then merges other stores. R4 owns reconciliation, R5 owns preferences, R6 owns follow-up references and R7 owns task state. Journal lines, reminders and raw conversation files keep their existing read paths. No model download or configuration change is required.

### Verification

The targeted run passed **422 tests**, including 67 dedicated FTS cases and the R4, R5, R6 and R7 suites. Coverage includes upgrades, lazy imports, rollback, two SQLite connections, damaged and unavailable indexes, physical and logical deletes, user boundaries, phrases, duplicates, Unicode, 10,000 rows and all six example questions through the command handler.

Ruff passed on the R14 files. The repository check reported the same two F811 findings as the original HEAD in `tests/test_e2e_live_skydive.py` at lines 300 and 495. Staged and unstaged whitespace checks passed.

A separate run of the store, memory command, FTS and intent tests passed 746 tests. The runs overlap. A temporary database also passed an upgrade from the draft version marker, disable and reopen cycle with identical source rows.

The original HEAD comparison used a clean Git archive of `237984fd` and the same project Python environment. It had 6,470 passes, 16 failures and 25 skips. Six baseline failures involving file confinement, shell confinement and Clonex assets did not occur in the working tree. The archive location and available assets differed, so these differences cannot be credited to R14.

One order-dependent failure was reproduced on the separate R7 commit `ac10bd54` without R14. Running `tests/test_every_intent.py::test_handler_runs_and_answers[WORK_START]` before `tests/test_recall_commands.py::test_continue_with_no_history` leaves a task in the shared R7 store. The empty-history test passes in the targeted suite. The appropriate follow-up is to isolate the intent test's work store.

The final working tree had **6,691 passes, 11 failures and 23 skips**. Ten failing test IDs also failed on the original HEAD. They cover agent research (2), dashboard (1), Git project signals (3), timer routing (2) and suggestions (2). The eleventh was the R7 case above. The test counts include other staged work and the separate R7 commit. No failing test was unique to R14.

### Measurements

Run `python -m scripts.benchmark_memory_fts` from the repository root. These results used Windows build 26300, Python 3.11.15 and SQLite 3.53.1. Each size used a temporary database of synthetic facts, embeddings disabled and a six-result limit. The comparison uses the same public recall function with the index disabled, then enabled. One warm-up preceded six timed calls per query. Background tests were running, so these figures are samples rather than capacity guarantees.

The selective query `zanzibar deployment` matched one in every thousand rows starting at row zero. The broad query `project` matched every row. Each pair lists scan / FTS in milliseconds.

| Facts | Selective mean | Selective median | Broad mean | Broad median |
|---:|---:|---:|---:|---:|
| 100 | 1.64 / 0.23 | 1.61 / 0.23 | 1.70 / 2.46 | 1.70 / 2.29 |
| 1,000 | 15.99 / 0.22 | 14.97 / 0.22 | 16.38 / 4.45 | 16.20 / 4.34 |
| 10,000 | 174.75 / 0.44 | 175.45 / 0.43 | 184.53 / 11.44 | 184.56 / 11.02 |
| 50,000 | 986.80 / 1.41 | 976.06 / 1.36 | 1,081.54 / 48.53 | 1,094.94 / 46.98 |

Build time measures one rebuild from populated sources. Update times average six 99-row batches including sync. Growth measures the checkpointed database file. Memory is peak Python allocation for a separate selective lookup using `tracemalloc`, excluding native SQLite allocations, process baseline and filesystem cache.

| Facts | Build ms | Update ms scan / FTS | Added KiB | Peak Python KiB scan / FTS |
|---:|---:|---:|---:|---:|
| 100 | 1.38 | 0.86 / 2.04 | 56 | 295 / 6.5 |
| 1,000 | 2.57 | 3.88 / 2.40 | 108 | 2,944 / 6.5 |
| 10,000 | 15.61 | 0.78 / 3.67 | 644 | 30,539 / 19.6 |
| 50,000 | 89.06 | 1.23 / 4.65 | 3,800 | 153,932 / 84.8 |

The broad 100-row search was slower with FTS. Index maintenance usually added write time. The 1,000-row update result varied between runs, so it is weak evidence for comparing writes. The measurements exclude cold startup, legacy migration, the older SQLite external-content fallback and the explicit history and fuzzy scans. Broad queries use a bounded candidate set and may change the top results compared with exhaustive scoring.
