# Phase 5 implementation roadmap

P5-R1 is complete and is not being repeated. This plan follows the findings and
order in [the audit](P5-R1_PERFORMANCE_AUDIT.md) and uses
[its baseline](P5-R1_PERFORMANCE_BASELINE.md). Only P5-R2 is authorized for this
implementation. Stop after its report; each subsequent task needs the owner's
explicit approval. Phase 6 is outside scope.

| Task | Findings and exact problem | Implementation boundary | Validation and measurements |
|---|---|---|---|
| P5-R1 — complete | Performance audit and baseline | Preserve the original reports | Historical full startup 37.1 s; lightweight 5.9 s; GPU speeds provisional |
| P5-R2 — complete | F05 eager MCP SDK; F08 main-thread health probe; no permanent startup harness | Lazy public MCP exports and status inspection, background brain startup with cancellation, standalone JSON harness | Fresh-process imports, missing SDK, first use, Qt responsiveness, concurrent starts/stops, failure retry, isolated measurement and cleanup |
| P5-R3 — complete | F04 full-screen OCR command-line overflow; F03 4,096-token context overflow; F14 unbounded serial fallback | Separate small changes: OCR transport through stdin; explicit context budget; shared turn deadline and connect/read timeouts | Synthetic full-screen OCR and failure cases; token budget boundaries with history/tools; stalled endpoint and fallback tests. Record OCR latency, prompt tokens and worst-case fallback time |
| P5-R4 — complete | F06 eager Hub; F07 simultaneous warm-ups; remaining F05 eager audio imports | Lazy Hub pages and controlled warm-up scheduling; defer sounddevice where safe | First window, ready, first tab interaction, first voice latency; shutdown during warm-up and duplicate-worker tests. Compare full and lightweight startup with R2 harness |
| P5-R5 — complete | F13 conflicting hardware thresholds; F01 concurrent LLM residency | One profile policy and model residency budget; safe eviction/reload and fallback | Performance/Balanced/Lightweight policy tests, CPU/GPU and missing-GPU paths, model load/unload times, peak RSS/private memory/VRAM; hardware limits documented |
| P5-R6 — complete | F02 oversized tool prompts | Task-specific tool shortlist and smaller prompts, preserving tool schemas and permissions | Frozen router/planner evaluation, tool recall and conversation regressions, prompt sizes, cold/warm CPU latency. No gain accepted by weakening tool accuracy |
| P5-R7 — complete (SAPI default reserved) | F10 Kokoro memory/download/prewarm; F11 multilingual Whisper CPU latency | Voice arena/threads and lifecycle; first audio; measured decoding and language-detection changes | STT/TTS load, inference, first-audio and idle-unload metrics; Telugu/Hindi/English accuracy; cancellation, stop and barge-in tests. SAPI default remains a separate decision |
| P5-R8 — deferred (owner decision) | F09 full STT for ambient wake-word detection | Approved local wake gate with persistent capture and reliable stop/interrupt handling | Wake recall/false accepts, ambient CPU, network activity and multilingual voice-safety tests. Select package before adding dependency/models |
| P5-R9 — complete (F16; F12 follow-up) | F12 polling/repainting/thread count; F16 camera reprobes and continuous capture | One watcher at a time: event notifications, frame-change repaint, camera cache and lifecycle | Idle CPU/threads, hook/COM thread affinity, missed-event recovery, camera release, avatar behavior and soak tests |
| P5-R10 — complete (F15/F18 primitives; F17 follow-up) | F17 heavy core dependencies; F18 unused models/disk visibility; F15 connection setup per request | Optional extras and compatibility notices, read-only resource inventory, bounded HTTP session reuse | Clean installs and upgrades for each profile, absent-extra fallbacks, concurrent HTTP calls/cleanup; dependency size and repeated request timings. No automatic model or environment deletion |
| P5-R11 — documented (closure gates listed) | All F01–F18 and remaining validation gaps | Complete cross-profile validation and justified deferrals; publish P5_FINAL_COMPLETION_REPORT.md | Full regression suite plus test_every_intent separately, Ruff, true cold/warm startup, long-run growth, voice/perception/computer-control checks and reproducible comparisons |
| P5-R12 — complete (**NOT FULLY CLOSED** — gated) | Final Phase 5 validation & production readiness audit | Non-destructive validation of full suite, `test_every_intent.py`, Ruff, diff check, subsystems, offline Kokoro lifecycle, live lightweight runs, and RAM compatibility; publish [P5-R12_FINAL_VALIDATION_REPORT.md](P5-R12_FINAL_VALIDATION_REPORT.md) | Full suite: `8,276` (`8,221` passed, `23` failed, `5` errors, `27` skipped; 3 P5 test fixes re-verified, 2 sandbox junction tests passed outside sandbox). `test_every_intent.py`: `548/548`. Found 23.7–33.5 s live `Bubble(worker)` stall, `.env.example` missing 11 P5-R10 keys, and 4 open owner decisions; Phase 5 remains open |
| P5-R13 — complete (post-ready QML spike documented) | Live 23.7–33.5 s startup stall inside `Bubble(worker)` | Async 3D QML loader (`AsyncAvatarLoader.qml`), bounded background asset prefetch (`prefetch_model_assets`), timeout/fallback/cleanup in `Avatar3DView`, 2D fallback until `scene_ready`, and lazy `InterviewPage`; publish [P5-R13_STARTUP_OPTIMIZATION_REPORT.md](P5-R13_STARTUP_OPTIMIZATION_REPORT.md) | `Bubble(worker)` dropped **23.5–33.2 s → 0.42 s (−98.2%)** live (**3.81 → 0.20 s** warm), `window_shown` **28.99–39.16 s → 6.04 s (−79.2%)**, `ready_s` **29.05–39.21 s → 6.07 s (−79.1%)**, `first_speech_s` **31.23–42.30 s → 9.64 s (−69.1%)**, peak RSS **893.1 MB (+0.4%)**, MCP `0/0`. Combined 10-file tests: **187/187 passed**, Ruff clean. Residual single post-ready QML spike (15.63 s vs. 27.17 s w/o prefetch) noted for asset-splitting follow-up |
| R5/R6 corrections — validated, awaiting approval | P5-R5 router warm-up was a no-op (all profiles deferred; Hub Load now unforced; keep-alive 0 on low; failures logged as warmed). P5-R6 shortlists dropped required tools on paraphrases and multi-part requests (open_app, set_reminder, run_task) and decide() silently dropped shortlisted-out steps | Forced, non-blocking, honest WarmJob warm-up; startup warm-up restored in all profiles, loading only a GPU-picked router that unloads nothing; Hub Load now forces and reports; per-clause evidence gate, pinned catch-alls, planner fill-to-limit, decide() validates against permitted tools; publish [P5_R5_R6_CORRECTIONS_REPORT.md](P5_R5_R6_CORRECTIONS_REPORT.md) | 15/15 targeted tests (0/15 pre-fix); the audit's 16 regression tests 16/16; shortlist-caused drops 17 → 0 on 139 fixture + 47 held-out phrases; full suite on equivalent snapshots: 0 new failures; prompt reduction router 42.9% → 39.1%, planner 32.3% → 18.9% |

Every task starts by inspecting the current code and recording a narrowly scoped
baseline, then makes the smallest safe change, adds behavioral regressions,
runs the relevant complete test files and quality checks, measures again, and
publishes a report including failures, risks and measurement limits. Historical
R1 numbers are context, not a substitute for a comparable before/after experiment.

All 18 findings have an owner in the table. F05 is deliberately split: MCP in
R2, remaining audio imports in R4, matching the owner's narrower R2 request.

## Hardware and measurement deliverables

Performance maps to the existing `high` setting; Balanced to `balanced`;
Lightweight to `low`. R2 does not change those defaults. R5 must document
resource budgets, optional-component loading, fallback and unloading for each.
Profile overrides on this development machine do not prove operation on a real
2 GB, 8 GB or 16 GB machine. The 2 GB target needs real constrained hardware or
a suitable VM before acceptance.

The R2 harness covers imports, startup milestones, sampled CPU/RAM/private
memory/threads, event-loop lag, GPU state and idle cost. Extend measurements
alongside their implementation: OCR in R3, model lifecycle in R5, LLM inference
in R6, STT/TTS in R7 and long-run background behavior in R9/R11. Keep absent
measurements explicitly absent rather than zero. Instrumentation belongs in
the developer harness, not normal startup.

## Decisions reserved for the owner

These options come from R1; package selection and current compatibility research
belong to the relevant future task, not approval to install or change anything.

| Decision | Choices and expected effect | Risk / approval boundary |
|---|---|---|
| GPU power state | Keep existing settings and label GPU timings provisional; or investigate adapter/power state and remeasure under verified load | Power settings are system changes. No automatic correction; no unthrottled speed claim until measured |
| Wake gate | Evaluate openWakeWord, sherpa-onnx keyword spotting, or an interim existing Whisper gate | Dedicated detection may avoid ambient full STT; accuracy, languages, licenses, package/model sizes and interrupt behavior need evaluation before approval |
| Development cleanup | Keep environment/models; inventory unused items; optionally remove an explicitly approved list later | May recover disk but can remove other workflows' dependencies/models. Inventory is read-only; no cleanup is authorized |
| Lightweight TTS | Preserve current voice selection or make installed Windows SAPI the default | R1 measured SAPI at about 37 MB versus Kokoro's up-to-829 MB addition; voice quality and installed-language coverage differ. Default change needs explicit approval |

Do not modify real `.env`, `data/secrets.json`, memories, saved settings or GPU
power settings. Do not download large models or remove models/dependencies.
Keep test and benchmark configurations isolated. Preserve unrelated uncommitted
Phase 3/4 and conversation work. Phase 5 remains open until remaining P5-R12/R13 follow-ups (residual post-ready 3D QML spike, real constrained-hardware validation, `.env.example` sync) and owner decisions are resolved.
