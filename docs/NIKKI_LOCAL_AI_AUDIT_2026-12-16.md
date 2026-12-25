# Nikki: Local AI Architecture Audit and Evolution Plan

- **Date:** 2026-12-16
- **Scope:** read-only audit of the Nikki repository and this machine. No production code was changed.
- **Input:** the "Nikki AI Companion: Customized Local AI Architecture" proposal (Gemma 3 4B, Project Brain, memory, LoRA training).
- **Evidence:** source files (cited as `path:line`), `data/nikki.db` (read-only), `nvidia-smi`, `ollama list/ps/show`, the venv package list, and a 726-test subsystem run.

**Legend.** *Existing* means it is in the code today. *Proposed* means it is a recommendation. Every status in the inventory carries its evidence.

---

## 0. Executive summary

1. **Most of the proposal already exists.** Nikki already has the following:
   - a model abstraction with roles (`nikki/ai/router.py:15`);
   - on-device Gemma (`gemma4-e2b` on LiteRT, GPU, "ready in 8.8s" in `data/local_brain.log`);
   - an AI-first request router on `qwen2.5:7b-instruct`, which scores 97% with 0 false actions in `docs/ROUTING_MEASUREMENTS.md`;
   - SQLite memory with source, confidence, importance, expiry, status and vectors (`nikki/core/db.py:19-84`);
   - local embeddings (MiniLM on onnxruntime);
   - a loopback FastAPI with bearer auth (`nikki/api/app.py`);
   - an HMAC-chained audit log, a policy and approval engine, and Interview Buddy.

   The work is **extension, not a rebuild**.
2. **What is really missing:**
   - the **Project Brain**: Nikki cannot answer questions about her own code today;
   - a **training pipeline**: nothing exists, and torch was removed from the app venv on purpose;
   - a **memory inspector UI**;
   - **local screen vision**: misconfigured, see F-3.
3. **The hardware differs from the proposal's assumptions.**
   - RAM is **31.7 GB**, not 16 GB.
   - The GPU is an **RTX 4060 Laptop with 8 GB of VRAM** (compute 8.9, 60 W cap).
   - VRAM, not RAM, is the binding constraint. With the current chat model, router and GPU Whisper loaded, about 450 MB was left (measured 2026-12-14).
4. **"Start with Gemma 3 4B" needs a measurement first.**
   - `gemma3:4b` is installed in Ollama and **can see images**, but Ollama reports **no tool-calling capability** for it.
   - Swapping it in as the single brain would break routing, or would need a second model that does not fit in VRAM.
   - Benchmark it against the current `gemma4-e2b` and the on-disk `gemma4-e4b` before switching.
5. **Decline three parts of the proposed stack:**
   - **Qdrant:** about 12.7k code symbols × 384-dim vectors is about 20 MB, so SQLite + FTS5 + numpy is enough.
   - **tree-sitter:** the repo is 100% Python, and the stdlib `ast` parses all 744 files in 2.8 s.
   - **The folder reorganisation:** 3,262 internal imports, 385 test files and a second tool editing the tree make a move all risk and no gain.
6. **Training is not ready yet.** The labelled data is 290 routing cases, which are the eval set and must not be trained on, plus 14 days of journal. The first sensible LoRA target is **routing on a smaller model**, to free VRAM: it has a metric, a baseline and a hardware payoff. Personality LoRA has none of the three yet.
7. **There is one hygiene issue to fix first.** `.env.frtlkaqt.tmp` (a copy of the user's settings) and `debug.log` are **tracked and pushed to `origin/main`** in HEAD `965fd8cf`. They contain no secrets: every key, token and password field is empty. See R-1.

---

## 1. Existing architecture report

### 1.1 Entry points and processes

| Process | Entry | Notes |
| --- | --- | --- |
| Launcher | `main.py` (re-execs into `.venv`, starts the crash supervisor) → `nikki/main.py:main` | `--local-brain-server`, `--mcp-server`, `--bootstrap` flags skip supervision (`main.py:33`) |
| Crash supervisor | `nikki/core/supervisor.py` | wraps the app process |
| On-device brain | `python -m nikki.ai.local_llm_server` (child, started by `nikki/ai/local_brain.py:169-206`) | LiteRT-LM, OpenAI-style `/v1/chat/completions` on port 9379 |
| Ollama | external service, `127.0.0.1:11434` | SmolLM2 fallback, `qwen2.5:7b` router, `gemma3:4b`, embeddings |
| Loopback API | `nikki/api/app.py` (`LocalAPIServer`, uvicorn thread) | binds `127.0.0.1` only (`app.py:869`), bearer auth with `hmac.compare_digest` (`auth.py:30`) |
| MCP servers | `nikki/core/mcp/servers/*.py` (6 servers) | agent browser, browser inspection, comms (off by default), dev tools, office, Windows automation |

### 1.2 Code size

| Package | Files | Lines | Role |
| --- | --- | --- | --- |
| `ui` | 49 | 21,973 | PySide6 Hub, bubble, menus, onboarding, dashboards |
| `agent` | 36 | 16,412 | computer-use agent: task runner, browser, files, shell, policy, approvals |
| `ai` | 43 | 15,094 | LLM access, routing, persona, emotion, conversation, memory stores |
| `core` | 52 | 10,480 | config, settings registry, db, audit, keystore, orchestrator, MCP, intents |
| `automation` | 21 | 9,968 | intent handlers (`command_intents.py` 2,928 lines), command dispatch |
| `perception` | 50 | 9,268 | camera, face, gestures, eyes, OCR, UIA, window tracking |
| `companion` | 19 | 6,577 | Interview Buddy, reminders, notes, games, meetings, daily help |
| `interaction` | 17 | 5,929 | STT, TTS, Kokoro, interruptions, hotkeys |
| `mind` | 19 | 4,287 | recall, beliefs, tasks, plans, projects, suggestions, embeddings |
| `avatar` | 16 | 4,202 | 2D sprites, 3D QML avatars, performance and lip sync |
| `api` | 3 | 1,041 | loopback FastAPI |
| `tests` | 385 | 70,022 | pytest |

### 1.3 How a spoken turn flows today

```mermaid
flowchart LR
  MIC[Mic] --> STT["interaction/stt.py<br/>faster-whisper (CUDA, en/te/hi)"]
  STT --> CMD["automation/commands.py"]
  CMD -->|"regex REGISTRY.match"| INT["core/intents.py + automation/command_intents.py<br/>(risk LOW/MEDIUM/HIGH)"]
  CMD -->|"request_router.enabled() (commands.py:2259)"| RR["ai/request_router.py<br/>qwen2.5:7b tool-calling"]
  RR --> INT
  RR -->|run_task| AG["agent/task_runner.py<br/>policy + approvals + audit"]
  CMD -->|"chat"| LLM["ai/llm.py<br/>persona + context + recall"]
  LLM --> ROUTER["ai/router.py roles<br/>chat/tools/work/research/cloud"]
  ROUTER --> LB["LiteRT gemma4-e2b (GPU)"]
  ROUTER --> SMOL["SmolLM2 via Ollama"]
  ROUTER --> CLOUD["cloud (only if configured)"]
  LLM --> TTS["interaction/tts.py<br/>Kokoro ONNX (CPU)"]
  TTS --> AV["avatar/ lip sync + emotion"]
  CMD -.trace.-> ORCH["core/orchestrator.py<br/>(strangler-fig, partial)"]
```

The orchestrator is being adopted strangler-fig style (`nikki/core/orchestrator.py:1-10`). `BrowserWorker` in `nikki/ui/bubble.py:100` still owns the turn's thread and queue.

### 1.4 Model integration as configured on this machine

| Role | Code default | This machine (`.env`) | Evidence |
| --- | --- | --- | --- |
| Backend mode | `cloud` | `local` | `nikki/ai/local_brain.py:48-53`, `nikki/core/settings.py:34` |
| Chat (local lead) | `gemma4-e2b` on LiteRT, GPU | same | `local_brain.py:29`; `~/.litert-lm/models/gemma4-e2b/model.litertlm` exists |
| Chat fallback | SmolLM2 360M via Ollama | installed | `nikki/ai/smol_brain.py` |
| "Cloud" slot | `api.openai.com`, `gpt-4o-mini` | `http://127.0.0.1:11434/v1`, `gemma3:4b` (Ollama, so it is local) | `nikki/ai/llm.py:178-179, 303-310` |
| Request router | `qwen2.5:7b` if ≥ 5.5 GB VRAM free | forced `qwen2.5:7b-instruct` | `nikki/ai/request_router.py:20-22, 137-149` |
| Vision | chat models | `meta-llama/llama-3.2-11b-vision-instruct:free` **sent to the Ollama URL** | `llm.py:1180-1234` (see F-3) |
| Embeddings | MiniLM-L6 ONNX (CPU), loaded lazily | cached in the HF hub | `nikki/mind/embed_model.py:24-30, 125-146` |
| Context window | 2,048 tokens (low profile) or 4,096 (balanced/high) | 4,096 | `nikki/ai/local_llm_server.py:49`, `nikki/core/resources.py:88-95` |

### 1.5 Architectural findings

| # | Finding | Evidence | Severity |
| --- | --- | --- | --- |
| F-1 | Three Gemma builds are installed, and the proposal's model is not the one in use. | `ollama list` (`gemma3:4b`); `~/.litert-lm/models/{gemma4-e2b,gemma4-e4b}` | Info |
| F-2 | `gemma3:4b` reports `completion, vision` capabilities and **no `tools`**; `qwen2.5:7b-instruct` reports `completion, tools`. | `ollama show` | High for the "one Gemma brain" plan |
| F-3 | Screen vision posts a cloud model id to the Ollama base URL, so it cannot resolve locally. `_cloud_available()` already accepts loopback, and `gemma3:4b` can see, so this is a **configuration fix**. Not verified live. The "Cloud only" docstring was corrected in B0.3. | `llm.py:303-310, 1197-1234`; `.env` `NIKKI_VISION_MODEL` | Medium |
| F-4 | Two inference runtimes are in use (LiteRT-LM and Ollama). Adapter deployment is simplest on Ollama (GGUF). | `local_llm_server.py:185-191`; `request_router.py:17` | Medium (complexity) |
| F-5 | `core` is not a pure base layer: `core/state.py:21-54` composes every store (ai, mind, companion, avatar). Most other `core → *` imports are lazy, inside functions. | AST import scan (§3) | Low; do not refactor now |
| F-6 | Stored memory vectors are all `hashed` (512-dim) because MiniLM loads lazily on first recall. Recall re-scores rows whose vectors don't match the current model on the fly (`recall.py:174-179`), so results stay correct, but nothing backfills the stored vectors. | `nikki.db`: `memory_vectors` 20 × (`hashed`, 512); `semantic_memory.py:175-189` | Low |
| F-7 | `docs/PHASE_3_COMPLETION_2026-12-15.md` is stale. Its Gap 1 says memory consolidation into SQLite was deferred, but `memories`, `episodic_memories`, `habits` and `workflows` tables exist and the JSON files are renamed `*.migrated`. Its Gap 3 is fixed: `proactive_vision.py:112,220` call `vision_available()`. Corrected in B0.3. | `data/nikki.db`; `data/*.migrated` | Low (docs) |
| F-8 | Nikki has no way to answer questions about her own source code. `ABOUT_NIKKI` is a persona answer (`command_intents.py:2642-2656`). `dev_tools_server.py` covers git status/diff, test runs, terminal-error diagnosis and opening a file, but no code search. | grep for code-search terms: none | Gap |

---

## 2. Existing feature inventory

The status values are *Implemented*, *Partial*, *Planned*, *Broken*, *Not implemented* and *Unverified*. "Used live" means the app ran today: `data/journal/2026-12-16.jsonl` has 25 user lines and 137 Nikki lines, and `local_brain.log` shows Gemma ready.

| Capability | Status | Evidence |
| --- | --- | --- |
| Desktop UI (Hub, bubble, menus, onboarding) | Implemented, used live | `nikki/ui/` (49 modules); Hub pages `ui_hub_*.py` |
| Character and personality | Implemented | `ai/character.py`, `personality.py`, `emotion_engine.py`, `moods.py`, `needs.py`; `docs/CHARACTER.md` |
| Conversation management | Implemented, used live | `ai/conversation.py`, `threads.py`, `interaction/follow_up.py`, `ai/reply_guard.py`, persona `llm.py:187-260` |
| Local LLM integration | Implemented (needs config; the code default is cloud) | `local_brain.py`, `local_llm_server.py`, `smol_brain.py`, `router.py`, `request_router.py` |
| AI-first routing | Implemented, measured | `docs/ROUTING_MEASUREMENTS.md`: qwen2.5:7b 183/189, 0 false actions, median 0.67 s |
| Memory (facts, episodes, habits, recall) | Implemented. Partial: no visual inspector | `nikki.db`: 20 facts, 43 episodes, 95 habits, 2,609 habit events; `mind/recall.py`; voice intents `REMEMBER_FACT`, `RECALL_ABOUT`, `CORRECT_LAST_FACT`, `FORGET_*` (`command_intents.py:2252, 2337-2345`); API `/v1/memory/search`, `DELETE /v1/memory/{id}` (`api/app.py:799, 819`) |
| Voice input | Implemented, used live | `interaction/stt.py` (faster-whisper 1.2.1, CUDA, `en,te,hi`), `streaming_stt.py`, `voice_interrupt.py`, `stt_filter.py`; Google STT is an opt-in backend (`stt.py:327`) |
| Voice output | Implemented, used live | `interaction/tts.py` + `kokoro_voice.py` (Kokoro-82M ONNX on the CPU, `data/models/kokoro/`); SAPI fallback (`light_voice.py`); OmniVoice is an opt-in extra and unavailable here (no torch) |
| Avatar and animation | Implemented | `nikki/avatar/` (16 modules); QML avatars `nikki/assets/3d/{michelle,robot,xbot}` |
| Camera and visual perception | Implemented (opt-in) | `perception/camera.py`, `face_auth.py` (LBPH), `gestures.py` (mediapipe 0.10.18 installed), `face_expression.py`, `eyes/`, `head_gestures/` |
| Screen vision ("look at my screen") | **Broken with the current config** (inferred from code + `.env`; not run live) | F-3 |
| Desktop awareness | Implemented | `automation/active_context.py`, `perception/win32_windows.py`, `companion/session_watch.py`, `perception/desktop_scene.py`, `ocr.py`, `automation/ui_automation.py`, `mind/activity.py` |
| Tool execution / computer-use agent | Implemented | `nikki/agent/` (36 modules); `nikki.db`: 30 agent tasks, 119 action events, 6 approvals, 597 audit rows |
| Interview Buddy | Implemented; tests pass except one stale test | `companion/interview.py` (1,604 lines), `ui/ui_interview_dashboard.py` (817), `core/state.py:34`, `data/interviews.json`, `docs/INTERVIEW_BUDDY_REVIEW.md` |
| Loopback API (tasks, approvals, events, WS, chat, memory, audit) | Implemented | `api/app.py:519-853` |
| Project Brain (self-code understanding) | **Not implemented** | F-8 |
| Training / LoRA pipeline | **Not implemented** | no peft/LoRA code; torch deliberately absent from `.venv` |
| Workflows (save and replay verified sequences) | Planned (schema only) | `core/db.py:86-116`; `workflows` table has 0 rows |

### 2.1 Test evidence

A 726-test subsystem run covered interview, memory, recall, embeddings, llm, routers, local brain, STT/TTS, orchestrator, API, policy, approvals, injection guards, keystore, audit, permissions and planner. **722 passed and 4 failed. All four failures are test-isolation problems, not product bugs:**

- `tests/test_request_router.py:99` (×2) and `:104` fail because the user's `.env` sets `NIKKI_ROUTER_MODEL`, which `pick_model` honours first (`request_router.py:138-140`). The tests don't clear it.
- `tests/test_interview.py:436` asserts the import-time constant `interview.OWNER_NAME`. The code now reads `config.owner_name()` at run time (`interview.py:34-37`), which falls back to "Boss" once the test clears the env.

The full suite (over 10 minutes) and `tests/test_every_intent.py` were not run in this audit.

**Update (B0.2, same day):** `tests/conftest.py` now clears `NIKKI_ROUTER_MODEL` for every test, and the interview test patches `config.owner_name`. All 726 pass with the real `.env` present.

---

## 3. Module dependency diagram

These are the package-level import edges with count ≥ 5, computed with `ast` over `git ls-files nikki/*.py` (3,262 internal `from nikki…` imports).

```mermaid
flowchart TD
  ui --> core
  ui --> ai
  ui --> avatar
  ui --> interaction
  ui --> companion
  ui --> perception
  ui --> agent
  ai --> core
  agent --> core
  agent --> automation
  agent --> interaction
  agent --> perception
  perception --> core
  automation --> core
  automation --> interaction
  automation --> perception
  automation --> ai
  mind --> core
  mind --> ai
  companion --> core
  companion --> interaction
  interaction --> core
  avatar --> core
  core --> ai
  core --> interaction
```

These are the most-imported modules, and so the riskiest to change: `core.config` (140), `core.save` (92), `ui.ui_rows` (61), `core.intents` (59), `perception.gesture_event` (53), `core.settings` (51), `core.debug_log` (50), `interaction.tts` (48).

The Project Brain's impact analysis (§6) turns exactly this scan into an answer to "what breaks if I change X".

---

## 4. Proposed target architecture

The proposal's layers map onto **existing packages**. Only two things are new: `nikki/knowledge/` (the Project Brain) and a top-level `training/` that ships separately.

| Proposal layer | Lives in (existing unless marked NEW) |
| --- | --- |
| Desktop Experience | `nikki/ui`, `nikki/avatar`, `nikki/core/settings.py` |
| Companion Orchestrator | `nikki/core/orchestrator.py` (continue the strangler-fig migration), `automation/commands.py`, `ai/request_router.py` |
| Intelligence / Model runtime | `ai/llm.py`, `ai/router.py` (add roles `vision` and `code`), `local_brain.py`, `local_llm_server.py`, `smol_brain.py`, `ollama_manager.py` |
| Memory | `ai/conversation.py`, `ai/threads.py` (working); `ai/episodic_memory.py`, `ai/session_journal.py`, `mind/digests.py` (episodic); `ai/semantic_memory.py`, `mind/beliefs.py`, `core/profile.py` (semantic); `mind/projects.py` (project) |
| **Project Brain** | **NEW `nikki/knowledge/`**, with its own rebuildable `data/project_brain.db` |
| Skills and Actions | `core/intents.py`, `automation/command_intents.py`, `nikki/agent/`, `core/mcp/servers/` |
| Permissions | `core/permissions.py`, `agent/policy.py`, `agent/approvals.py`, `core/mcp/security/` |
| Voice | `nikki/interaction/` |
| Vision | `nikki/perception/` |
| Local infrastructure | `core/db.py` (SQLite), `memory_vectors` (vectors), `core/app_log.py`, `debug_log.py`, `audit.py` |
| AI backend (FastAPI) | `nikki/api/` (exists; add `/v1/brain/*`) |
| **Training** | **NEW top-level `training/`**: own venv or WSL2, never imported by the app, never bundled by `packaging/` |

```mermaid
flowchart TB
  subgraph Desktop["Desktop experience (existing)"]
    UI[ui/ Hub + bubble] --- AV[avatar/]
  end
  subgraph Orchestration["Orchestration (existing, strangler-fig)"]
    ORCH[core/orchestrator.py] --- CMDS[automation/commands.py] --- RR[ai/request_router.py]
  end
  subgraph Intel["Intelligence"]
    LLM[ai/llm.py + ai/router.py roles]
    KB["NEW knowledge/ Project Brain"]
    MEM[SQLite memory + mind/recall.py]
  end
  subgraph Runtime["Local runtime"]
    LITERT[LiteRT gemma4-e2b]
    OLL[Ollama: router, gemma3:4b vision, SmolLM, adapters]
    ONNX[onnxruntime: MiniLM, Kokoro]
    FW[faster-whisper]
  end
  TRAIN["NEW training/ (separate env)"] -. "registered GGUF + adapter" .-> OLL
  UI --> ORCH
  ORCH --> LLM
  ORCH --> KB
  ORCH --> MEM
  LLM --> LITERT
  LLM --> OLL
  KB --> ONNX
  MEM --> ONNX
```

### 4.1 Technology decisions

| Layer | Proposal | Decision | Why |
| --- | --- | --- | --- |
| Desktop | keep | Keep PySide6 6.8.1 | works; 22k lines of UI |
| AI backend | Python + FastAPI | **Extend `nikki/api`** | it already exists, loopback-only with auth |
| Initial LLM | Gemma 3 4B | **Benchmark first** (B1.2) | F-1, F-2, VRAM (§10) |
| Inference | Ollama | Keep Ollama **and** LiteRT until the benchmark; then consolidate if Gemma 4 on LiteRT doesn't win clearly | F-4 |
| Training | PyTorch + HF + PEFT + QLoRA (+ Unsloth) | Yes, in a **separate env**; WSL2 is the lower-risk path for bitsandbytes and Unsloth | keeps the app light (the 2026-12-01 decision to remove torch) |
| Vector store | Qdrant | **SQLite + FTS5 + numpy** | 12.7k symbols × 384 floats ≈ 20 MB; FTS5 confirmed (SQLite 3.53.1) |
| Structured memory | SQLite | Existing `data/nikki.db` | already migrated |
| Embeddings | local model | MiniLM ONNX (exists); optionally `mxbai-embed-large` (already in Ollama) for code text | MiniLM truncates at 128 tokens (`embed_model.py:29`) |
| STT | Whisper / faster-whisper | Existing faster-whisper | works, multilingual |
| TTS | Piper | **Keep Kokoro** | already local, ONNX, CPU |
| Code intelligence | tree-sitter | **stdlib `ast`** (+ plain text for QML/MD) | 744 py, 10 qml, 0 js/ts; full parse 2.8 s |
| Background jobs | local task queue | Existing worker + `agent_tasks` | no new queue |

---

## 5. Migration strategy

1. **No big-bang moves.** Do not reorganise folders. Every new capability is an additive package behind a `NIKKI_*` setting registered in `core/settings.py`, with a `privacy` flag where it watches or sends.
2. **Strangler-fig everywhere.** This is the pattern the codebase already uses (`orchestrator.py:6-9`). The Project Brain plugs in as one more tool for `request_router`, one MCP server and one API route, without touching the regex fast path.
3. **Measure, then switch.** Model swaps follow the `docs/ROUTING_MEASUREMENTS.md` pattern: a harness, a fixed case file and a committed results table. A model only becomes the default when it beats the incumbent with no new false actions.
4. **Default off until measured.** New features ship disabled, get turned on for the owner's `.env`, and become defaults after live use.
5. **Preservation gates.** These must stay green for every step: Interview Buddy tests, `tests/test_every_intent.py` (run on its own), the routing eval (0 false actions), the voice and STT/TTS tests, and the memory tests.
6. **Commit discipline.** Another tool edits this tree. Commit only your own hunks and verify in an isolated checkout.

---

## 6. Project Brain implementation plan

**Package:** `nikki/knowledge/`. In this codebase "brain" already means the LLM (`local_brain`, `smol_brain`), so the user-facing name stays "Project Brain" but the package name avoids the clash.

### 6.1 Pipeline

| Stage | Module (proposed) | What it does |
| --- | --- | --- |
| Scan | `knowledge/scanner.py` | Lists files with `git ls-files -s`, which gives blob SHAs for free incremental updates. Hashes dirty files with `git hash-object`. Allowlist: `*.py, *.md, *.qml, *.toml, *.yml, .env.example`. Hard denylist: `data/`, `.env`, `.env.*` (except `.env.example`), `.browser_profile*`, `*.qad`, binaries, images. |
| Parse | `knowledge/py_symbols.py` | `ast`: modules, classes, functions, methods, signatures, docstrings, line spans, imports, and name-based call references. |
| Chunk | `knowledge/chunks.py` | One chunk per symbol (functions over 80 lines are split), one module-header chunk (docstring + imports), one chunk per Markdown heading section, and whole QML files. |
| Graph | `knowledge/graph.py` | Tables: `imports(src, dst)`, `defines(module, symbol)`, `calls(caller, name)`, `tests(test_file, module)`, `settings(name, module, line)` (from `os.getenv`/`settings.get_*` reads), `intents(name, handler, file, line)` (from `REGISTRY.register`). |
| Index | `knowledge/index.py` | `data/project_brain.db`: FTS5 over code + docstrings, plus 384-dim MiniLM vectors over "qualified name + signature + docstring". Those fit the 128-token limit; bodies go to FTS only. Stamped with HEAD SHA + per-file blob SHA. |
| Retrieve | `knowledge/retrieve.py` | Hybrid: exact-symbol boost + BM25 + vector, fused with reciprocal-rank fusion, expanded one hop through the graph, then trimmed to a token budget (about 2,500 tokens for a 4,096-token context). |
| Answer | `knowledge/answer.py` | Evidence-only prompt with numbered excerpts. A validator drops any claim citing a path or line not in the retrieved set (same spirit as `ai/reply_guard.py`). Spoken reply: 1–2 sentences with no paths (persona rule, `llm.py:226`). Text reply (Hub, chat): full answer with `file:line` citations. |
| Surfaces | `request_router` tool `ask_codebase`; `core/mcp/servers/project_brain_server.py`; `GET /v1/brain/search`, `GET /v1/brain/impact`; Hub "Project Brain" page | Every new feature gets a Hub surface. |

### 6.2 Questions answered without the LLM

These are deterministic, fast and cannot hallucinate:

- "Where is X defined?" uses the `defines` table plus line spans.
- "If I change X, what could break?" uses the reverse import closure, the tests that import X, and the callers of X's public names.
- "What does setting NIKKI_X do?" uses `core/settings.py` (summary and privacy flag) plus the modules that read it.
- "Which intents exist / who handles 'remind me'?" uses the intents table.

### 6.3 Questions that need runtime evidence, not code

"Why is the app using too much RAM?" needs a **runtime diagnostics tool** (B2.7): psutil per process (Nikki, the `local_llm_server` child, Ollama, `llama-server`), `nvidia-smi --query-gpu`, `ollama ps`, `resources.describe()`, and the `core/latency.py` stages. The Project Brain then maps each heavy process to the code that loads it.

"Which features are incomplete?" draws on this inventory (indexed as a doc), `docs/*` status sections, and the last stored test-run summary.

### 6.4 Acceptance criteria (MVP)

- A cold build indexes this repo in **≤ 60 s**. An incremental update of 10 changed files takes **≤ 5 s**.
- A unit test proves nothing under `data/`, `.env*` (except `.env.example`) or `.browser_profile*` is ever indexed.
- On a golden set of 30 questions with expected files, stored in `tests/fixtures/brain_cases.jsonl`, **recall@5 ≥ 80%** and the answer cites at least one expected file.
- Retrieval p50 is **≤ 300 ms**.
- Every cited `path:line` exists and lies inside a retrieved excerpt. This is a validator test.
- Impact analysis for `nikki/ai/semantic_memory.py` matches a grep ground truth of importers and tests.

---

## 7. Memory architecture

### 7.1 The four memory types mapped onto existing stores

| Memory | Existing store | Persistence | Metadata already present |
| --- | --- | --- | --- |
| Working | `ai/conversation.py` (`ConversationContext`), `ai/threads.py`, orchestrator `Trace` | in-process; history in `data/history/` | turn trace with reasons |
| Episodic | `ai/episodic_memory.py` → `episodic_memories`; `ai/session_journal.py` → `data/journal/*.jsonl` (14 days); `mind/digests.py`; `ai/relationship_memory.py` | SQLite + JSONL | source, confidence, importance, created and last-used |
| Semantic | `ai/semantic_memory.py` → `memories` (kinds fact/decision/lesson) + `memory_vectors`; `mind/beliefs.py`; `core/profile.py`; habits in `ai/memory.py` | SQLite + JSON | **source, evidence, confidence, importance, status, created/updated/last_used, expires_at** (`core/db.py:21-38`) |
| Project | `mind/projects.py` (user projects + git signals); **NEW** `knowledge/` (code) | JSON + new `project_brain.db` | the code index is rebuildable and is **not** user memory |

The proposal's metadata list is already covered by the schema: source, timestamp, confidence, expiry, and approval via `status`. User memory stays separate from model weights, which matches the proposal.

### 7.2 Gaps and steps

| Gap | Step |
| --- | --- |
| No visual way to inspect or correct memory: the Hub "Memory" section is only a toggle and a model download (`ui_hub_brain.py:237-248`) | B3.1: a "What Nikki remembers" Hub page over the existing `/v1/memory` routes and stores: list, search, edit, confirm, delete |
| Approval semantics for passively extracted facts (`NIKKI_PASSIVE_MEMORY`) are **unverified**: is the status `proposed` or `confirmed`? | B3.3: verify first; if passive facts land as `confirmed`, store them as `proposed` and confirm them in the inspector |
| Stored vectors stay `hashed` after MiniLM loads (F-6) | B3.2: re-embed rows whose `model` differs, in the background, when the embedder changes |
| Retention: `expires_at` exists, but a pruning job was not confirmed in this audit | part of B3.3 |

---

## 8. Local model integration plan

1. **Keep the role abstraction** (`router.py:15`) and add a `vision` role and a `code` role. The `code` role may want a longer context.
2. **Fix local vision first** (B1.1, config only). Set `NIKKI_VISION_MODEL=gemma3:4b`. Then measure the latency and whether loading it evicts the router: Ollama keeps the router for 30 minutes (`request_router.py:19`).
3. **Brain benchmark** (B1.2): a `scripts/brain_bench.py` with a fixed case file, written up in `docs/BRAIN_MEASUREMENTS.md`.
   - Candidates: `gemma4-e2b` (LiteRT, current), `gemma4-e4b` (LiteRT, on disk) and `gemma3:4b` (Ollama).
   - Metrics: time to first token, tokens/s, VRAM delta, JSON-envelope validity (`llm.py:234-247`), Telugu/Hindi reply sanity, and a persona checklist.
4. **VRAM budget table** per configuration, measured with `nvidia-smi` and `ollama ps`. The router at 4.7 GB is the largest single item.
5. **Decision rule:** switch the chat default only on a clear benchmark win that still fits the router and GPU Whisper. Otherwise keep `gemma4-e2b`.

---

## 9. Training dataset strategy

### 9.1 What exists today

| Source | Size | Usable for training? |
| --- | --- | --- |
| `tests/fixtures/ai_routing_cases.jsonl` | 217 lines | **No.** It is the routing eval and the prompt was tuned on it. It must stay held out. |
| `tests/fixtures/routing_cases.jsonl` | 73 lines | **No** (eval) |
| `data/routing_review.tsv` | 167 rows | Raw utterances with the *current* route, not ground truth. Candidates only, after review. |
| `data/journal/*.jsonl` | 14 days | Conversation candidates only after a privacy scrub and review |
| `data/conversation.jsonl` | 41 lines | Too small |

### 9.2 Pipeline

1. **Capture (opt-in):** turns are copied to `data/training/candidates.jsonl` with their route, outcome and any correction ("that's wrong", a cancelled action, a re-ask).
2. **Review:** a Hub queue to accept, edit or reject. Only accepted examples move to `training/datasets/<category>/`.
3. **Validate:** dedupe (normalised text plus a near-duplicate pass with MiniLM), a **leakage check against every eval fixture**, a PII scrub (names, emails, phone numbers, paths under `C:\Users`), and schema checks.
4. **Split:** a fresh held-out test set per category, frozen before any training.

### 9.3 Order of categories

1. **Tool routing.** It has a metric, a baseline (qwen2.5:7b at 97% with 0 false actions) and a hardware payoff: a smaller router frees VRAM.
2. **Error handling** (agent recoveries from `agent_action_events`).
3. **Conversation and personality.** Last, because the data is thin and the quality bar is subjective.

### 9.4 Gate

**No LoRA run until (a) ≥ 500 reviewed examples in the target category and (b) a prompt/few-shot baseline exists that the adapter must beat.**

---

## 10. Hardware feasibility report

### 10.1 Measured on 2026-12-16

| Item | Value | Source |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 4060 Laptop GPU, **8,188 MiB**, compute 8.9 (Ada, bf16), 60 W cap, driver 581.86, CUDA 13.0 | `nvidia-smi` |
| VRAM at audit time | 4,806 MiB used / 3,152 MiB free; `qwen2.5:7b-instruct` loaded (4.7 GB, 100% GPU, 4,096 ctx) | `nvidia-smi`, `ollama ps` |
| RAM | **31.7 GB** total, 7.6 GB free at audit time | WMI |
| CPU | Intel i7-13650HX, 14 cores / 20 threads | WMI |
| Disk | C: 56.8 GB free | `Get-PSDrive` |
| Python | 3.11.15 venv; **no torch**; onnxruntime 1.31.1, faster-whisper 1.2.1, litert-lm-api 0.19.0, mediapipe 0.10.18 | `pip list` |
| Ollama | 0.32.5, 19 models (incl. `gemma3:4b`, `qwen2.5:7b-instruct`, `qwen2.5:3b`, `mxbai-embed-large`) | `ollama list` |

### 10.2 What fits

The VRAM figures below are planning estimates. Spike B4.3 must measure them before anything is committed to.

| Workload | Feasible here? | Notes |
| --- | --- | --- |
| Inference: `gemma4-e2b` chat + `qwen2.5:7b` router + Whisper small on GPU | Yes, tight | about 450 MB spare (measured 2026-12-14) |
| Inference: add `gemma3:4b` for vision on demand | Probably, with eviction | Ollama may evict or offload; measure in B1.1 |
| QLoRA, 1–3B model, seq ≤ 1,024 | Yes | only with Nikki's GPU models unloaded |
| QLoRA, ~4B model (Gemma 3 4B), seq ≤ 1,024, batch 1, gradient checkpointing | Marginal to feasible | needs about 7 GB free: stop Ollama models, the LiteRT brain and GPU Whisper; WDDM keeps some VRAM for the desktop |
| QLoRA 7B | Not recommended | too close to 8 GB at useful sequence lengths |
| Full fine-tune any size | No | — |
| Concurrent training + Nikki on the GPU | No | Training needs a "training mode" that frees the GPU |

### 10.3 Deployment path for adapters

1. Train an HF PEFT adapter.
2. Merge it into the base, or convert it to a GGUF LoRA.
3. `ollama create nikki-<name>:<version>` from a Modelfile.
4. Activate it with `NIKKI_ROUTER_MODEL` / `NIKKI_LLM_MODEL`.
5. Roll back by switching the setting back to the previous tag.

Fine-tuned weights for **LiteRT** (`.litertlm`) need a separate conversion path that was **not verified**, so target Ollama-served models for adapters.

---

## 11. Risk register

| ID | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R-1 | `.env.frtlkaqt.tmp` (owner name, projects path, 47 settings; all key, token and password fields empty) and `debug.log` are tracked and pushed (HEAD `965fd8cf` on `origin/main`). Earlier notes describe the repo as public; this could not be verified because `gh` is not installed. | Happened | Medium (privacy) | Untrack both, add `.env.*.tmp` and `/debug.log` to `.gitignore`. A history rewrite is not needed while no secret is present. **Done in B0.1**; `env_file.update_env` also no longer leaves the temp copy behind when a save fails. |
| R-2 | Switching to Gemma 3 4B as the single brain breaks tool routing (no Ollama tool capability) or overflows VRAM | High if done blindly | High | B1.2 benchmark; keep the router until a measured replacement exists |
| R-3 | VRAM contention between chat, router, vision and Whisper causes evictions and cold-load latency | Medium | Medium | VRAM budget table; vision on demand; consider a smaller router via B4.4 |
| R-4 | Project Brain indexes secrets or personal data | Low with the denylist | High | git-tracked files only + hard denylist + unit test; index stays local |
| R-5 | Hallucinated code answers | Medium | Medium | evidence-only prompt, citation validator, deterministic answers for structural questions |
| R-6 | Stale index gives wrong answers after edits | Medium | Low | per-file blob SHA; freshness check on every query |
| R-7 | Training data leaks the eval set, inflating results | Medium | High | leakage check against fixtures; frozen held-out split |
| R-8 | Training environment bloats or breaks the app venv | Medium | Medium | separate venv/WSL2; the app never imports `training/` |
| R-9 | A concurrent tool edits the tree during changes | Happened before | Medium | commit only your own hunks; verify in an isolated checkout |
| R-10 | Test isolation leaks the user's `.env` into tests (4 failures today) | Happened | Low | autouse fixture clearing `NIKKI_*` overrides. **Done in B0.2** |
| R-11 | Two inference runtimes double maintenance | Ongoing | Low–Medium | consolidate after the benchmark |
| R-12 | Laptop thermals and the 60 W cap make training slow and noisy | High | Low | short spikes; train overnight on mains power |

---

## 12. Testing and regression strategy

1. **Must-pass preservation set before every merge:**
   - `tests/test_interview.py`, `test_commands_interview.py`, `test_interview_dashboard.py`;
   - the memory, recall and embed tests;
   - the STT, TTS and Kokoro tests;
   - `tests/test_every_intent.py` (on its own);
   - the routing eval with **0 false actions**.
2. **Isolation:** an autouse conftest fixture that removes owner-specific `NIKKI_*` overrides (`NIKKI_ROUTER_MODEL`, `NIKKI_OWNER_NAME`, …) loaded from the real `.env` (B0.2).
3. **Project Brain:**
   - unit tests per stage;
   - the denylist test;
   - a golden-question eval (`tests/fixtures/brain_cases.jsonl`) with recall@5 and citation validity;
   - impact-analysis tests against grep ground truth.
4. **Models:**
   - `scripts/brain_bench.py` with committed results (`docs/BRAIN_MEASUREMENTS.md`);
   - any default change needs a results table in the commit.
5. **Training:**
   - every adapter is evaluated against the frozen held-out split and must beat the base on the target metric;
   - no regression in false actions;
   - VRAM and latency recorded in the model registry entry.
6. **Live:** `docs/LIVE_SMOKE_CHECKLIST.md`, plus new items for "ask about the code" and "look at my screen".

---

## 13. Prioritised implementation backlog

Complexity: **S** is up to half a day, **M** is 1–3 days, **L** is more than 3 days.

| ID | Item | Depends on | Size | Acceptance criteria |
| --- | --- | --- | --- | --- |
| **B0.1** | Untrack `.env.frtlkaqt.tmp` and `debug.log`; ignore `.env.*.tmp` and `/debug.log` | — (needs the owner's OK: pushed repo) | S | `git ls-files` lists neither; the patterns are in `.gitignore` |
| **B0.2** | Test isolation for `.env` overrides; fix the stale interview test to assert `_owner_name()` | — | S | 726-test subsystem set fully green with the real `.env` present |
| **B0.3** | Correct stale docs: Phase 3 gaps 1 and 3, `query_vision` docstring "Cloud only" | — | S | docs match the code |
| **B1.1** | Local screen vision via `gemma3:4b` (config) + measurement | — | S | "look at my screen" answers locally; latency and router-eviction effect recorded |
| **B1.2** | `scripts/brain_bench.py` + `docs/BRAIN_MEASUREMENTS.md` (e2b vs e4b vs gemma3:4b) | — | M | committed table: TTFT, tok/s, VRAM, JSON validity, te/hi sanity |
| **B2.1** | `knowledge/scanner.py` + `py_symbols.py` + `chunks.py` | B0.2 | M | 744 py / 260 md / 10 qml chunked; denylist test passes |
| **B2.2** | `knowledge/index.py`: FTS5 + vectors + blob-SHA incremental | B2.1 | M | cold build ≤ 60 s; 10-file update ≤ 5 s |
| **B2.3** | `knowledge/graph.py`: imports, tests, settings, intents | B2.1 | M | impact for `semantic_memory.py` matches grep ground truth |
| **B2.4** | `knowledge/retrieve.py` + 30-question golden set | B2.2, B2.3 | M | recall@5 ≥ 80%; p50 ≤ 300 ms |
| **B2.5** | `knowledge/answer.py` + citation validator | B2.4, B1.2 | M | 0 citations outside the retrieved set on the golden set; spoken summary has no paths |
| **B2.6** | Surfaces: `ask_codebase` router tool, MCP server, `/v1/brain/*`, Hub page | B2.5 | M | the voice question "where is the AI model initialized?" gives a spoken summary plus Hub citations; routing eval keeps 0 false actions |
| **B2.7** | Runtime diagnostics tool (RAM/VRAM per process) | — | S–M | "why are you using so much memory?" names the top processes and loaded models with numbers |
| **B3.1** | Memory inspector Hub page | — | M | list, search, edit, confirm, delete through the existing stores and API; tests |
| **B3.2** | Vector backfill on embedder change | — | S | after MiniLM loads, `memory_vectors.model` is `all-MiniLM-L6-v2` for all rows |
| **B3.3** | Verify passive-memory approval status and retention pruning; fix if needed | — | S→M | passive facts are `proposed` until confirmed; expired rows pruned (tested) |
| **B3.4** | Continue the orchestrator strangler migration (turn ownership) | — | L | `BrowserWorker` delegates the turn; behaviour unchanged (existing tests) |
| **B4.1** | Opt-in candidate capture + Hub review queue | B3.1 (UI patterns) | M | only reviewed examples reach `training/datasets/` |
| **B4.2** | Dataset validator (dedupe, eval leakage, PII, schema) | B4.1 | S–M | the leakage test fails on any fixture overlap |
| **B4.3** | Training-env spike (separate venv/WSL2): QLoRA on ~100 examples | B4.2 | M | peak VRAM measured; one epoch completes with Nikki's GPU models unloaded |
| **B4.4** | Router LoRA on a ≤ 4B model vs `qwen2.5:7b` | B4.3, ≥ 500 reviewed examples | L | ≥ 95% on the held-out split, 0 false actions, VRAM ≤ 3.5 GB |
| **B4.5** | Model registry: Ollama tags + activation/rollback setting + results per version | B4.4 | S–M | switching back restores the previous model in one settings change |

**Recommended order:**

1. B0.1–B0.3, the hygiene items (hours).
2. B1.1 and B1.2, which settle the model questions with data.
3. B2.1–B2.6, the Project Brain, which is the proposal's top priority and needs no training.
4. B3.1–B3.3.
5. B4.x, only once the data gate in §9.4 is met.

**Progress:** B0.1, B0.2 and B0.3 were done on 2026-12-16, one commit each.
