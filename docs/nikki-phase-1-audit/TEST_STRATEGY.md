# Test Strategy

**Date:** 2026-12-16
**Scope:** how Phase 2 changes will be proven, plus what was executed in Phase 1.

## 1. What exists today

| Asset | Coverage | Evidence |
|---|---|---|
| Unit and integration tests | 385 test files. The 49 files audited here hold 1,015 tests; 1,013 pass and 2 fail. The failures depend on the real Downloads folder ([README.md](README.md#tests-executed-in-this-audit)) | [TEST] |
| `tests/conftest.py` isolation | `NIKKI_DATA_DIR` → temp, `NIKKI_EMBED_MODEL=off`, `ENV_PATH` redirected | Code |
| `tests/test_every_intent.py` | Every registered intent's phrases. Run on its own: slow and order-sensitive (project memory) | Code |
| Routing eval | `scripts/ai_route_eval.py` + `tests/fixtures/ai_routing_cases.jsonl` (189 cases) → `docs/ROUTING_MEASUREMENTS.md` | [DOC] |
| Agent measurement | `scripts/measure_agent.py`: 4-action fixture, `--cpu-only` (`num_gpu: 0`), process-group RSS sampling | `scripts/measure_agent.py:8, 26, 349` |
| CI | `.github/workflows/ci.yml`: windows-latest, `ruff check .`, then `pytest` | Code |

### Gaps

1. No test parses an absolute time for reminders.
2. No test restarts a store between "due" and "delivered".
3. No test asserts that a failed action reports `ok=False`.
4. No end-to-end **outcome** test (utterance → stored state → spoken answer) for the three scenarios.
5. No CPU-only routing or chat benchmark.
6. Two tests read the real Downloads folder.

## 2. Test layers for Phase 2

| Layer | What it proves | Model needed? | Runs in CI? |
|---|---|---|---|
| **L1 Pure functions** | Time grammar, fact reconcile rules, entity extraction, shell tiering | No | Yes |
| **L2 Store tests** | SQLite reminder lifecycle, migrations, JSON import, FTS index rebuild, restart (open a new store on the same DB file) | No | Yes |
| **L3 Turn tests** | `REGISTRY.dispatch` + `commands.handle` with the AI router and planner off: what Nikki says, and what was stored. This is the probe in Appendix A turned into assertions | No | Yes |
| **L4 Scenario acceptance** | Scenarios A, B and C end to end, including the follow-up turn and a simulated restart, on deterministic paths | No | Yes |
| **L5 Routing eval** | Structured `set_reminder(when=…)` and new intents do not regress routing; **0 false actions** | Yes (GPU, dev machine) | No (manual gate) |
| **L6 Low-resource benchmark** | Latency, RSS and correctness on an 8 GB CPU-only reference ([PERFORMANCE_AUDIT.md §6](PERFORMANCE_AUDIT.md#6-benchmark-methodology)) | Yes (CPU) | No (release gate) |
| **L7 Live check** | One real reminder spoken in the running app, delivered after an app restart | Yes | No (manual, scratch data) |

## 3. Acceptance tests per scenario

### Scenario A: reminder with a named person

1. With a frozen clock at 2026-12-16 15:00, "Remind me to call Rahul tomorrow about AccessHub."
   - **Expected:** one pending row with `due_at` = 2026-12-17 09:00 local (the default morning hour, stated back), `what` = "call Rahul about AccessHub", and entities containing `rahul` and `accesshub`.
   - **Expected:** the spoken confirmation contains "tomorrow" and the time, and `ActionResult.ok` is True.
2. The same request with "at 5 pm" resolves to today at 17:00. At 18:00 it resolves to tomorrow at 17:00, and the confirmation says "tomorrow".
3. "Remind me to call Rahul" with no time → Nikki asks "When…?" and an open thread keeps `what`. Answering "at 4" creates the reminder.
4. A failed parse ("remind me sometime") → `ok=False`; no row; the audit row reads not-ok.
5. "What about Rahul?" (before the due time) → the answer mentions the pending reminder and its time, with **no model call**.
6. After delivery and "done", "What about Rahul?" mentions that the reminder was delivered and done.
7. **Restart:**
   - create → close the store → open a new store on the same DB → the reminder is still pending;
   - advance the clock past due with the app "closed" → on start, one "While I was off" proposal → marked delivered after the agenda's `delivered` callback.
8. **Delivery loss:** the reminder is proposed but the user is away for more than 12 h → it is still `due`, not lost, and is re-proposed when the user returns.
9. **Duplicate:** the same utterance twice within 60 s → one row.

### Scenario B: work continuity

1. "We stopped working on the Nikki memory implementation." → one `work_state` item (topic "Nikki memory implementation", status paused). The acknowledgement mentions it.
2. Same session: "Continue where we stopped." → the spoken answer names the topic and status, with no model call.
3. **Restart, then the next day:** "Where were we?" → the same answer. `continue_from` includes today's and yesterday's work state before digests.
4. "We finished the memory implementation." → status done; "continue" no longer offers it.

### Scenario C: preferences

1. "Remember that I prefer PostgreSQL." → `prefers` = PostgreSQL, confirmed.
2. "Which database do I prefer?" → "PostgreSQL", answered from the store (no model).
3. "Remember that I prefer MySQL now." → PostgreSQL superseded (`superseded_by` set); value "MySQL" (no "now"). Question → "MySQL".
4. "Remember that I prefer Python." → a different category, so both are kept. "Which language do I prefer?" → Python.
5. A reflection- or passive-extracted fact → `status='proposed'`; not in chat context; listed in the memory inspector.
6. "Forget that I prefer MySQL" → removed or superseded; the question then answers honestly ("you haven't told me").

## 4. Determinism

- **Clock injection:** pass `now` into parsers, stores and `continue_from` (most already accept it, e.g. `recall.continue_from(state, now)`, `reminders.due(now)`). For the tick, call the store's methods directly, not the Qt timer.
- **No network, no model** in L1–L4. Set `NIKKI_AI_FIRST=false` and `NIKKI_ACTION_CHECKS` as the test needs. Capture speech through `tts._said_listeners`, as the probe does.
- **Isolation:** the existing `conftest.py` data-dir redirect. Fix R15 by injecting the Downloads path into `tidy_offer` and `test_suggestion_flow.py`.

## 5. Outcome evaluation (beyond routing)

`docs/ROUTING_MEASUREMENTS.md` counts a request as correct when it reaches the right intent. Example: "tell me at 4 to join the client call" is counted as routed to `REMIND_ONESHOT` even though no reminder is created. Add **outcome cases**:

- **File:** `tests/fixtures/outcome_cases.jsonl`. Each line holds the utterance(s), the expected stored state (a table or store plus fields) and the expected speech pattern.
- **Runner:** an L3 runner for the deterministic path. The same file feeds `scripts/ai_route_eval.py --outcome` for the model path on the dev GPU.
- **Columns:** routed correctly, **state correct**, spoken result truthful (no "done" without state), false actions.

## 6. Regression gates for each Phase 2 commit

1. `ruff check .` (CI).
2. The touched test files, plus `tests/test_every_intent.py` run on its own.
3. The L4 scenario suite.
4. For router or tool-schema changes: `scripts/ai_route_eval.py` on the GPU dev machine. No drop in accuracy; **0 false actions**.
5. For memory and DB changes: a migration test from a copy of a schema-v1 DB fixture (synthetic, never the owner's data).
6. Before a release: the L6 low-resource benchmark against the targets in [PERFORMANCE_AUDIT.md §5](PERFORMANCE_AUDIT.md#5-proposed-performance-targets-for-an-8-gb-cpu-only-reference-pc).

## 7. Security regression tests (from [SECURITY_AUDIT.md](SECURITY_AUDIT.md))

- `Get-ChildItem env:`, `gci env:`, `dir env:`, `ls env:`, `set`, `printenv` → shell tier `system` (ask).
- `shell_exec` child environment contains no `NIKKI_LLM_API_KEY` or `NIKKI_FALLBACK_PASSPHRASE` (fake values in the test).
- The sanitiser redacts known secret values in both `KEY=value` and `Name  Value` table forms.
- Inferred facts land as `proposed`.
- The updater refuses a manifest without `sha256` (once R13b is in).

## Appendix A: scenario probe

This probe produced the [PROBE] results in [MEMORY_AUDIT.md](MEMORY_AUDIT.md#4-scenarios-run-against-the-code). It is kept here as text, not as a `.py` file in the repository, so CI's `ruff check .` does not lint a scratch script.

- **What it does:** sets an isolated temp data directory before importing Nikki; turns off voices, embeddings, the AI router and action checks; drives the real intent registry, parsers, stores and context builder.
- **Run it:** `.venv/Scripts/python.exe scenarios.py <repo path>`
- **Executed:** 2026-12-16, commit `d3893cc8`.
- **Note:** the clock times in the output depend on when it ran.

### A.1 Source

