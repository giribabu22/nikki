# Technology Feasibility

**Date:** 2026-12-16
**Target:** Windows, 8 GB RAM, CPU only.

The five classes come from the brief: FEASIBLE, FEASIBLE WITH CONDITIONS, EXPERIMENTAL, NOT RECOMMENDED, and NOT FEASIBLE UNDER CURRENT CONSTRAINTS.

**Effort sizes:**
- S ≤ 2 days
- M ≤ 1 week
- L ≤ 3 weeks
- XL > 3 weeks

"New dependencies" counts packages not already in `requirements.txt`. All capabilities below are judged against Nikki's *current* code, not a rewrite.

## 1. Capabilities

### Deterministic language and time understanding

**C1. Absolute-time reminders** ("tomorrow", "at 5 pm", weekdays)
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S–M
- **Hardware, new dependencies:** None; none. Use stdlib `datetime` with the local offset from `datetime.now().astimezone()`. Named zones via `zoneinfo` would need `tzdata` on Windows, which is only present in the venv because pandas requires it, and pandas is excluded from the build (`packaging/nikki.spec:121`)
- **Performance:** Microseconds
- **Security:** None
- **Testing:** Pure-function tests with a frozen clock

**C2. Durable reminder lifecycle** (SQLite outbox, delivered/acked, reconcile on start)
- **Class:** FEASIBLE
- **Complexity, effort:** Medium; M
- **Hardware, new dependencies:** None; none (SQLite 3.53.1 in the venv [PROBE])
- **Performance:** One indexed query per tick
- **Security:** Low
- **Testing:** Restart tests with a temporary DB

**C3. Reminder delivery while Nikki is closed** (Windows Task Scheduler / toast)
- **Class:** EXPERIMENTAL
- **Complexity, effort:** Medium; M (spike first)
- **Hardware, new dependencies:** None; possibly `winotify` or WinRT bindings
- **Performance:** None at rest
- **Security:** Medium (OS task creation from user text)
- **Testing:** Manual on Windows; packaging test

**C4. Wider keyword grammar** for top assistant intents (Hinglish/paraphrase coverage, "what about X")
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S per intent family
- **Hardware, new dependencies:** None; none
- **Performance:** Microseconds
- **Security:** False-trigger risk
- **Testing:** `test_every_intent.py` + route eval with 0 false actions

**C5. AI router on CPU** (qwen2.5:1.5b/3b, one call per turn)
- **Class:** EXPERIMENTAL
- **Complexity, effort:** Low code / high measurement; M
- **Hardware, new dependencies:** 1.5–5.4 GB RAM [DOC]; none (Ollama is already used)
- **Performance:** **UNKNOWN latency**; ~4,100-token prompt [PROBE]
- **Security:** False-action risk (3B had 3 on GPU)
- **Testing:** `scripts/ai_route_eval.py` on a CPU-only machine

**C6. Fine-tuned small router** (earlier audit B4.4)
- **Class:** FEASIBLE WITH CONDITIONS (≥ 500 reviewed examples first)
- **Complexity, effort:** High; L
- **Hardware, new dependencies:** Training on the dev GPU; runs on CPU; training tooling, dev-only
- **Performance:** Likely < 1 s on CPU at ≤ 1.5B (unmeasured)
- **Security:** Same as C5
- **Testing:** Held-out eval

**C14. Deterministic answers to "which X do I prefer"**
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S
- **Hardware, new dependencies:** None; none
- **Performance:** Microseconds
- **Security:** Low
- **Testing:** Scenario C tests

### Memory and recall

**C7. Fact reconciliation** (supersede, conflicts, "proposed" status)
- **Class:** FEASIBLE
- **Complexity, effort:** Medium; M
- **Hardware, new dependencies:** None; none
- **Performance:** One extra lookup per write
- **Security:** Reduces memory poisoning (S3)
- **Testing:** Scenario C tests + migration test

**C8. Lexical recall with SQLite FTS5** over facts, turns, journal and reminders
- **Class:** FEASIBLE
- **Complexity, effort:** Low–Medium; M
- **Hardware, new dependencies:** Small disk index; none (FTS5 verified in-memory [PROBE])
- **Performance:** Milliseconds
- **Security:** Plaintext index next to the plaintext DB (S6)
- **Testing:** Recall tests for Scenarios A and B; rebuild test

**C9. Semantic recall with MiniLM ONNX** on low-RAM machines
- **Class:** FEASIBLE WITH CONDITIONS (only after FTS5; RAM budget measured)
- **Complexity, effort:** Low (code exists); S
- **Hardware, new dependencies:** ~100–200 MB (estimate, UNKNOWN on target); none
- **Performance:** Lazy load + per-query embed
- **Security:** Low
- **Testing:** Recall quality set; RSS sampling

**C10. Work-state continuity** ("continue where we stopped")
- **Class:** FEASIBLE
- **Complexity, effort:** Medium; M
- **Hardware, new dependencies:** None; none
- **Performance:** Negligible
- **Security:** Low
- **Testing:** Scenario B tests across a restart

**C11. Named-entity follow-ups** ("what about Rahul?")
- **Class:** FEASIBLE
- **Complexity, effort:** Medium; M
- **Hardware, new dependencies:** None; none (capitalised tokens + known entities from facts and reminders)
- **Performance:** Microseconds
- **Security:** Low
- **Testing:** Scenario A tests

**C12. LLM memory extraction on CPU** (reflection every 3 turns)
- **Class:** NOT RECOMMENDED on 8 GB CPU as always-on; keep opt-in
- **Complexity, effort:** Exists; —
- **Hardware, new dependencies:** A model call every 3 turns; none
- **Performance:** Competes with chat for the single model slot
- **Security:** Poisoning risk unless facts land as `proposed`
- **Testing:** Extraction precision set

**C13. Curated core profile block** (Letta-style)
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S–M
- **Hardware, new dependencies:** None; none
- **Performance:** Shrinks the prompt vs. 20 facts
- **Security:** Low
- **Testing:** Context-builder tests

### Actions and execution

**C15. Honest action results** (`ok=False` on parse failure, "unchecked" verdict)
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S
- **Hardware, new dependencies:** None; none
- **Performance:** None
- **Security:** Improves auditability
- **Testing:** Outcome tests per intent

**C16. Typed tool → handler binding** (retire the string round trip)
- **Class:** FEASIBLE WITH CONDITIONS (strangler, intent by intent; route eval must not regress)
- **Complexity, effort:** High; L
- **Hardware, new dependencies:** None; none
- **Performance:** None
- **Security:** Enables one policy point
- **Testing:** Route + outcome eval

**C17. Single policy entry point** for every front end
- **Class:** FEASIBLE WITH CONDITIONS (after C16 for the touched intents)
- **Complexity, effort:** High; L
- **Hardware, new dependencies:** None; none
- **Performance:** None
- **Security:** Large improvement (S7)
- **Testing:** Policy regression suite

**C18. Agent step checkpoints + startup reconcile**
- **Class:** FEASIBLE
- **Complexity, effort:** Medium; M
- **Hardware, new dependencies:** None; none
- **Performance:** One write per step
- **Security:** Low
- **Testing:** Kill-and-restart test with a fake model

**C19. Idempotency keys** for create-type actions
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S
- **Hardware, new dependencies:** None; none
- **Performance:** None
- **Security:** Low
- **Testing:** Duplicate-final test

**C20. Multi-step computer-use agent on CPU** (≤ 4B local model)
- **Class:** NOT FEASIBLE UNDER CURRENT CONSTRAINTS as a reliable feature
- **Complexity, effort:** —
- **Hardware, new dependencies:** 1.4–5.4 GB; 7.6–18.9 s/step [DOC]
- **Performance:** 0 completions on the fixture [DOC]
- **Security:** High
- **Testing:** —

**C21. Agent with a cloud model** on the 8 GB machine
- **Class:** FEASIBLE WITH CONDITIONS (user opts in; data leaves the device)
- **Complexity, effort:** Exists; —
- **Hardware, new dependencies:** Network; none
- **Performance:** Network-bound
- **Security:** Privacy disclosure needed
- **Testing:** Existing agent tests + live checks

**C22. Research-task pre-flight** (search provider configured and reachable)
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S
- **Hardware, new dependencies:** None; none
- **Performance:** One HTTP check
- **Security:** Low
- **Testing:** Unit tests with a fake provider

**C23. Saved workflows** (wire `WorkflowStore`)
- **Class:** FEASIBLE WITH CONDITIONS (only after action results are honest and verified)
- **Complexity, effort:** Medium; M
- **Hardware, new dependencies:** None; none
- **Performance:** None
- **Security:** Medium (replays actions)
- **Testing:** Replay tests with verification

### Security and platform

**C24. Secret-free child environments** (S1, S2)
- **Class:** FEASIBLE
- **Complexity, effort:** Low; S
- **Hardware, new dependencies:** None; none
- **Performance:** None
- **Security:** Closes S1 and S2
- **Testing:** Tests that `env:` is classed as system and secrets are absent

**C25. Signed or checksummed updates** (S4)
- **Class:** FEASIBLE WITH CONDITIONS (needs a signing certificate, or a mandatory hash in the manifest)
- **Complexity, effort:** Low code; S
- **Hardware, new dependencies:** None; none
- **Performance:** None
- **Security:** Closes S4
- **Testing:** Updater tests

### Multi-agent and workflow frameworks

**C26. Multi-agent framework / separate planner agents**
- **Class:** NOT RECOMMENDED
- **Complexity, effort:** High; XL
- **Hardware, new dependencies:** More model calls per turn; a framework
- **Performance:** Multiplies CPU latency
- **Security:** Larger attack surface
- **Testing:** —

**C27. Durable workflow engine** (Temporal) for reminders/tasks
- **Class:** NOT RECOMMENDED
- **Complexity, effort:** High; L
- **Hardware, new dependencies:** An always-on server; Temporal server + SDK
- **Performance:** Extra resident process
- **Security:** New service surface
- **Testing:** —

**C28. LangGraph runtime** for the agent loop
- **Class:** NOT RECOMMENDED
- **Complexity, effort:** High; XL (rewrite `task_runner.py`, 2,621 lines)
- **Hardware, new dependencies:** None; `langgraph` + LangChain packages
- **Performance:** Neutral
- **Security:** Neutral
- **Testing:** Full agent re-test

## 2. Adopt / avoid summary

**Adopt (already present or standard library):**
- **SQLite** (WAL, already used): reminders table, fact status, work state, FTS5 indexes. Evidence: `core/db.py`, [PROBE] FTS5.
- **Stdlib `datetime` with UTC epochs + the local offset:** time-zone-aware due times. No new dependency. Add `tzdata` (a small pure-data package) only if named zones are ever needed, because the frozen Windows build does not ship it today.
- **Ollama, one resident model on low profiles:** chat and an optional router. Already integrated (`ai/ollama_manager.py`).
- **Playwright 1.65.2:** keep for browser work, and add failure traces. Already integrated.
- **MCP SDK 2.3.0:** keep as the out-of-process tool boundary. Already integrated.
- **faster-whisper / Kokoro / LiteRT:** keep, but measure on CPU before changing defaults. Already integrated.

**Evaluate later, with a stated condition:**
- **dateparser:** only if the stdlib time grammar misses real phrasings found in live logs. Large and permissive.
- **MiniLM ONNX embeddings on low:** only after FTS5, with a measured RAM cost.
- **Windows Task Scheduler / native toasts:** only after a packaging spike.
- **Fine-tuned 0.5–1.5B router:** only with ≥ 500 reviewed examples and a held-out eval.

**Avoid:**

| Technology | Why |
|---|---|
| Temporal | An always-on service for single-user timers; the hard parts (parsing, delivery acknowledgement) remain app work |
| LangGraph runtime | Rewrites a working runner; the checkpoint pattern alone is enough |
| Letta server | The V1 server is retired; it needs Postgres/Redis for production and capable models |
| Mem0 runtime | An LLM + embedder per write is expensive on CPU; LLM-led deletes are a documented risk |
| MindRoom | Needs a Matrix homeserver |
| OpenClaw / Hermes as a base | A different product shape and runtime (Node gateway / separate agent) |
| Chroma / Qdrant / other vector DBs | SQLite + FTS5 (+ existing vectors) covers single-user scale |
| Multi-agent orchestration | Multiplies model calls on a CPU that already struggles with one |
| Celery / Redis / APScheduler | The existing tick plus a due-time index is enough for one process |

## 3. Open feasibility questions (to measure, not assume)

1. Router accuracy and latency on CPU with `qwen2.5:1.5b`, and with tool groups trimmed to the utterance (C5).
2. SmolLM2-360M answer quality on fact-grounded questions (Scenario C), compared with "deterministic answer + model phrasing" (C14).
3. Whole-app RSS on an 8 GB machine with STT, TTS and one chat model loaded ([PERFORMANCE_AUDIT.md §5](PERFORMANCE_AUDIT.md#5-proposed-performance-targets-for-an-8-gb-cpu-only-reference-pc)).
4. Whisper `small` (multilingual) latency on CPU, for Telugu/Hindi users on 8 GB.
5. Whether Windows toasts can be raised from the frozen build without an AppUserModelID shortcut (C3).
