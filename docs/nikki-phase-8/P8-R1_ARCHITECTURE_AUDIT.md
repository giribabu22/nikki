# NIKKI — Phase 8: Advanced AI Intelligence & Personalization
## P8-R1: Architecture Audit and Research

- **Audit Date:** 2026-12-28
- **Application Version:** `4.2.2` (`pyproject.toml:7`, `nikki/core/version.py`)
- **Branch / Working Tree:** `ci/p6-install-test` (HEAD `04b76825`); existing uncommitted Phase 7 R2/R3 edits and untracked modules (`diagnostics.py`, `health_notifications.py`, `resource_monitor.py`) were left completely untouched.
- **Mode:** **STRICT READ-ONLY AUDIT & RESEARCH** — zero application source files modified, zero dependencies installed, zero commits or pushes, no P8-R2+ implementation begun.
- **Codebase Footprint Verified:** **`364` Python source files (`113,402` lines)** under `nikki/` and **`459` test files** (`test_*.py`) under `tests/`.
- **Evidence Convention:** Every "Existing" claim cites verified `path:line` evidence from the current workspace source tree. External research options are labeled *Proposed* and evaluated against Nikki's performance, licensing, privacy, and Windows-first constraints.

> **Stop Condition:** This document completes **P8-R1 only**. No P8-R2 or later task may start without explicit owner approval.

---

## 1. Executive Summary

Nikki is **not** starting from a blank slate. Across Phases 1–7 and earlier conversation/CUA/intelligence initiatives, she already possesses an unusually rich, local-first desktop companion foundation:

- **Hybrid Model Runtime & Routing:** LiteRT-LM on-device Gemma (`gemma4-e2b` default, isolated subprocess), Ollama (`smollm2:360m-instruct-q8_0` + `qwen2.5:7b-instruct`/`3b` request router + `tools` slot), OpenAI-compatible HTTP/cloud slot, CPU ONNX embeddings (`all-MiniLM-L6-v2`), byte-stable tool shortlisting, `ExecutionProfile` RAM/VRAM tiering, and a single `SpeechArbiter` / `CompanionOrchestrator` trace layer.
- **Multi-Store Memory & Continuity:** SQLite WAL (`data/nikki.db`) with FTS5 derived indexes (`memories_fts`, `episodic_fts`), deterministic conflict reconciliation (`memory_reconcile.py`), episodic/habit/relationship/journal/digest/belief/project/work-state stores, and unified cross-store retrieval (`mind/recall.py`).
- **Personality, Emotion, Voice & Embodied Interaction:** Immutable 10-trait birth chart (`personality.py`), `EmotionEngine` + 45 `EMOTION_RULES`, 10-mode `BehaviorDirector`, tap-to-talk + `ClauseStreamListener` + Google/faster-whisper STT, Kokoro-82M ONNX CPU TTS (plus SAPI fallback & opt-in OmniVoice), echo-aware RMS barge-in, WinRT OCR, UIA inspection, MediaPipe hand/head/gaze perception (optional pack), and `fusion.py` (gaze + pinch/deictic).
- **Guarded Computer-Use & MCP Ecosystem:** Single `gateway.py` policy/permission/preflight/approval/audit pipeline (`TaskRunner`), Playwright isolated + extension browsers, Windows UIA/Win32 drivers, `EgressProxy`, HMAC-chained audit log, DPAPI secret storage, and 6 MCP server modules.

**Core Finding:** Nikki's next leap in intelligence and personalization does **not** require a rewrite, a vector database server, Docker, LangChain/LangGraph, or PyTorch in the core app venv. In fact, **a surprisingly large fraction of Nikki's current "intelligence gaps" stem from verified defects, unwired modules, fragmented stores, and unused signals inside code that already exists**, rather than missing frameworks.

Top five verified high-ROI realities:

1. **Broken/Silent Paths Limiting Intelligence Today:**
   - Inverted local timeout floor (`read = max(base, 22.0)` in `nikki/ai/llm.py:1427`) causes short proactive/local calls (`8s`) to block up to `22s`/`25s`.
   - `verify_choice()` returns `False` on timeout/exception (`nikki/ai/request_router.py:822-824`), which maps to `CHAT` and suppresses keyword fallback — silently swallowing real commands.
   - `llm.py:745` reads `getattr(state, "current_goal", None)` instead of `state.daily_life.current_goal`, so Nikki's active goal never reaches her chat prompt.
   - `POST /v1/chat` (`nikki/api/app.py:852-863`, `nikki/ui/bubble.py:2068`) passes no `chat_handler`, bypassing `commands.handle`, `ConversationContext`, memory, references, threads, and persona.
   - `OutputSanitizer.neutralize_tool_markup()` (`nikki/core/mcp/security/sanitizer.py:12-27`) misses tool-call formats that `planner._extract_embedded_tool_calls()` (`nikki/ai/planner.py:1316-1358`) actively executes.
2. **Existing Modules Built but Unwired or Stale:**
   - `nikki/agent/workflow_store.py` (full SQLite schema + replay CRUD) has **zero production callers**.
   - `nikki/agent/nuace_vision.py` (`LocalVision`) has **zero callers**.
   - `nikki/ai/memory_record.py:33` (`touch()`) has **zero callers** — `last_used_at` never updates on recall.
   - `nikki/mind/recall.py:222,241` (`upsert_vector`, `search_vectors`), `ollama_manager.unload_model()`, and `request_router.evict()` have **zero callers**.
   - `nikki/agent/computer_use_agent.py` is an unreferenced standalone script that **bypasses `gateway.run_action`, `ApprovalBroker`, and `window_guard`**.
3. **Memory & Personalization Gaps Are Structural, Not Storage-Capacity:**
   - No vector backfill exists when lazy `all-MiniLM-L6-v2` finishes loading (hashed 512-d vectors stay stuck and skipped).
   - `reflection.py` stores extracted facts with `source="conversation"` (`status="proposed"`), excluding them from `preferences.resolve()` and FTS5.
   - Only `3` preference categories affect runtime behavior (`answer_length`, `browser`, `approval`); all others are prompt text only.
   - `FORGET_ALL_MEMORY`, `FORGET_TODAY`, and `recall.forget_everywhere()` miss multiple stores, and **zero** memory stores are encrypted at rest.
   - Zero lightweight entity/project graph links exist across `projects`, `memories`, `beliefs`, `tasks`, `user_goals`, and `learning`.
4. **Proactive & Conversational Intelligence Is Rule-Rigid:**
   - Proactive restraint (`mind/suggestions.py`) uses only a binary 24h/72h trailing-negative streak (and counts `not_shown` proposals toward cooldowns!).
   - `personality.py` is permanently immutable, and its numeric traits are never injected into `llm.py` prompts.
   - `conversation.py` rolling summary is a 400-char `;`-joined string of raw truncated user turns (no semantic compression), and `14` of `16` thread kinds vanish on restart.
   - `dialogue_classifier_shadow` artifacts (`dc-v1-en`, `dc-v4-en-r1`, `dc-v7-en-r1`) fail macro-F1/recall gates (`0.20–0.32` on `frozen_test`) and stay `off`.
5. **Multimodal & Hardware Realism:**
   - `fusion.py` only fuses gaze + pinch/deictic. Voice tone comes from regex text cues, never audio acoustics. There is no bundled local VLM, no true local wake-word engine (`WakeWordMonitor` loops full STT/Google cloud!), and no spectral AEC.
   - RAM (not GPU compute) is the binding constraint on consumer Windows PCs: P6-R4 measured `907 MB` peak RSS / `1.43 GB` private bytes for Kokoro + 3D alone, and `resources.py` hardcodes `max_loaded_models: 1` even on 32 GB hosts.

**Recommended Strategy:** Execute Phase 8 as an **incremental, bug-first, zero-bloat evolution** layered directly onto Nikki's existing SQLite + ONNX + NumPy + `ExecutionProfile` + `gateway.py` architecture — fixing critical correctness/privacy/wiring defects first, then adding hybrid BM25+vector+RRF+temporal memory, structured context budgeting, pure-NumPy contextual-bandit proactive timing, cross-modal context injection, deterministic self-evaluation/loop guards, and verified local-only benchmark gates.

---

## 2. Existing Architecture Analysis

### 2.1 High-Level Runtime Flow (Verified)

```mermaid
flowchart LR
    subgraph Input["Input & Perception"]
        MIC["stt.py / streaming_stt.py<br/>(Google default | faster-whisper)"]
        CAM["gestures.py / presence.py<br/>(MediaPipe opt-in | Haar)"]
        SCR["screen_inspector.py / ocr.py<br/>(UIA | WinRT PS | YOLO opt-in)"]
        WIN["window_watch.py / session_watch.py<br/>dev_watch.py / notifications.py"]
    end

    subgraph Core["Turn & Orchestration"]
        BUB["ui/bubble.py<br/>BrowserWorker + 60s tick"]
        CMD["automation/commands.py<br/>handle()"]
        REF["ai/references.py + threads.py"]
        RR["ai/request_router.py<br/>Ollama qwen2.5 decide + verify"]
        PL["ai/planner.py<br/>5-step tool loop"]
        ORCH["core/orchestrator.py<br/>Trace + SpeechArbiter"]
    end

    subgraph Intel["Intelligence, Memory & Persona"]
        LLM["ai/llm.py + intelligence.py<br/>+ reply_guard.py + dialogue_quality.py"]
        RT["ai/router.py + resources.py<br/>ExecutionProfile"]
        MEM["core/db.py (SQLite WAL + FTS5)<br/>mind/recall.py + JSON/JSONL stores"]
        PERS["personality.py + emotion_engine.py<br/>affection.py + needs.py + director.py"]
        MIND["mind/{situation,triggers,suggestions,<br/>day_plan,decide,projects,learning}.py"]
    end

    subgraph Exec["Execution & Output"]
        GW["agent/gateway.py + policy.py<br/>approvals.py + verifier.py"]
        TR["agent/task_runner.py<br/>+ skills + nuace + Playwright"]
        MCP["core/mcp/* (6 server modules)"]
        TTS["interaction/tts.py<br/>Kokoro ONNX | SAPI | OmniVoice"]
    end

    MIC --> CMD
    BUB --> CMD
    CMD --> REF --> RR
    RR --> PL --> GW --> TR --> MCP
    RR --> LLM
    MEM --> LLM
    PERS --> LLM
    MIND --> ORCH
    SCR --> TR
    CAM --> PERS
    WIN --> MIND
    LLM --> ORCH --> TTS
```

### 2.2 Subsystem-by-Subsystem Audit (All 13 Required Domains)

#### 1. AI Reasoning and Planning
- **`nikki/ai/llm.py` (1,960 lines):** OpenAI-compatible HTTP client (`requests.post`), persona prompts (`IDENTITY`, `CAPABILITIES`, structured JSON envelope `{"emotion", "speech", "body_action"}`), regex distress detector (`detect_distress`, L86), interactive-turn mutex (`interactive_turn`, L50), context builder (`build_context`, L547; `_format_context`, L1101), SSE streaming (`chat_stream`, L1629) with `_SpeechStream` incremental sentence splitter (L1751), `stream_complete_with_history()` (L1913). Defaults: `https://api.openai.com/v1` / `gpt-4o-mini` (L204–205); `conversation_max_tokens()` returns `130` (short) or `450` (detailed) (L169).
- **`nikki/ai/request_router.py` (1,417 lines):** AI-first intent/tool router calling Ollama native `/api/chat` (`127.0.0.1:11434`, L21). Prefers `qwen2.5:7b-instruct`/`qwen2.5:7b` when loaded or `nvidia-smi` reports `>= 5500 MB` free VRAM (L24–26); falls back to `qwen2.5:3b` only if `NIKKI_AI_FIRST_SMALL=true`. Deterministic tool shortlisting (`shortlist_tools`, L293, default limit `12`, min `4`, pins `use_skill`/`run_task`/`run_web_task`). Every tool choice passes a **second serial LLM YES/NO call** (`verify_choice`, L797).
- **`nikki/ai/planner.py` (1,969 lines):** `AIPlanner` runs up to `_MAX_PLANNER_STEPS = 5` (L25) over 44 static tools + 4 UI tools + 1 gated gold tool + dynamic `agent_control` & MCP tools, filtered by `_permitted()` (L1115) and deterministic shortlisting (`limit=16`, min `6`, L1046). Includes text-embedded tool-call parser (`_extract_embedded_tool_calls`, L1316, handling `<tool_call>`, JSON objects/lists, `{"type":"function",...}`, `name({...})`, and `ast.parse` kwarg calls). **No ReAct scratchpad, reflection/critic, DAG decomposition, or automated retry/replan loop.**
- **`nikki/ai/intelligence.py` (694 lines):** Wraps conversational and proactive generation (`generate_conversational_response`, L353; `evaluate_proactive_opportunity`, L546), body-action mapping, and `clean_for_conversation_ux()`.
- **`nikki/ai/dialogue_quality.py` (569 lines):** Runs live on conversational/proactive turns; pure lexical/ASCII anti-repetition heuristics (20-turn / 1,800 s window, `0.35` threshold).
- **`nikki/ai/dialogue_classifier_shadow.py` (274 lines):** Wired at one site (`commands.py:2677`), **off by default** (`NIKKI_DIALOGUE_CLASSIFIER=off`), read-only shadow logging (`data/dialogue_classifier_shadow.jsonl`, SHA-256 text hash only). All 3 on-disk artifacts (`dc-v1-en`, `dc-v4-en-r1`, `dc-v7-en-r1`) are `shadow_candidate_only` and fail `macro_f1_ge_085`, `clarify_recall_ge_090`, and `no_action_recall_ge_090` (`0.2012` / `0.2736` / `0.3204` on `frozen_test`).
- **`nikki/ai/capabilities.py` (294 lines):** Indexes `core/intents.py` `REGISTRY` + `intent_examples.py` with optional CPU MiniLM semantic scoring (`SEMANTIC_OFFER=0.30`, `SEMANTIC_SURE=0.45`) and lexical fallback.
- **`nikki/ai/reply_guard.py` (196 lines):** Regex post-filter blocking false action claims, narration, filler (`<=35` words), and out-of-character identity leaks.

#### 2. Short-Term and Long-Term Memory
Shared SQLite database `data/nikki.db` (`nikki/core/db.py:276-296`, WAL mode, `foreign_keys=ON`, `busy_timeout=10000`, `NIKKI_MEMORY_SQLITE=true` default), plus numerous sidecar JSON/JSONL/txt stores:

- **Short-term working memory:** `ai/conversation.py` (388 lines) — `data/conversation.jsonl`, rolling cap `40` turns / `8,000` chars, `3h` session gap marker, `400`-char `;`-concatenated user-only rolling summary. Dropped user turns enter `episodic_memories` (`core/state.py:129`).
- **Semantic facts:** `ai/semantic_memory.py` (841 lines) + `ai/memory_reconcile.py` (941 lines) — SQLite `memories` (schema v2: `slot`, `scope`, `superseded_by`, `superseded_at`, `change_reason`, `conflicts_with`, `confidence`, `importance`, `status`, `expires_at`) + `memory_vectors` (`BLOB`). Deterministic `plan_learn()` handles dedup, single/choice/multi slots, opposites, retractions, expiry, and `MEMORY_CONFLICT` threads. Blocks sensitive secrets via `redact.sensitive_kind()`. `prune_stale()` deletes unused `>=180d` rows with `importance < 0.8` (skips rows with live `superseded_by` target).
- **Episodic memory:** `ai/episodic_memory.py` (348 lines) — SQLite `episodic_memories` (`game_win/loss`, `interview`, `milestone`, `meeting`, `conversation`). `90d` age pruning (`importance >= 0.8` kept forever). No dedup, no redaction.
- **Habits:** `ai/memory.py` (405 lines) — SQLite `habits` + `habit_events` (14d window via `NIKKI_HABIT_WINDOW_DAYS`; promoted at `>=3` occurrences across `>=2` distinct days).
- **Relationship milestones:** `ai/relationship_memory.py` (143 lines) — `data/relationship_milestones.json` (7 fixed one-time milestones; `_conversation_count` resets on restart).
- **Session journal:** `ai/session_journal.py` (368 lines) — `data/journal/YYYY-MM-DD.jsonl`, 21 bus event kinds, 14d retention, `2,000`-entry in-memory ring buffer. Redacts `summary` only, not `data` dict.
- **Transcript & word frequency:** `ai/history.py` (170 lines) — `history.txt` (1 MB cap), `history_dated.jsonl`, `word_frequency.json` (unbounded, raw whitespace split).
- **Daily digests:** `mind/digests.py` (187 lines) — permanent `data/digests/YYYY-MM-DD.json` outliving 14d journal.
- **Beliefs:** `mind/beliefs.py` (196 lines) — `data/beliefs.jsonl` (`inferred` vs `confirmed`, `SPEAK_FLOOR=0.5`, `ASK_FLOOR=0.6`, 24h cooldown, retired guesses never re-asked).
- **Profile, work prefs, work state, goals, learning, projects, insights:** `core/profile.py` (`data/profile.json`), `mind/work_prefs.py` (`data/work_prefs.json`), `mind/work_state.py` (SQLite `agent_tasks` with `task_type='work'`), `mind/user_goals.py` (`data/user_goals.json`), `mind/learning.py` (`data/learning.json` + `data/roadmaps.json`), `mind/projects.py` (`data/projects.json` + 60s-cached read-only `git` signals), `mind/insights.py` (`data/weekly_review.json`).

#### 3. Memory Retrieval and Continuity
- **FTS5 (`core/memory_fts.py`, 501 lines):** Queue-synced derived indexes for **`memories`** (`predicate` 1.0, `value` 2.0, `content` 0.5) and **`episodic_memories`** (`kind` 0.5, `content` 1.0) only. Prefers `content='', contentless_delete=1` (SQLite 3.43+) with external-content fallback. `unicode61 remove_diacritics 2`; drops ASCII terms `<3` chars (losing `ai`, `go`, `js`, `ts`, `py`, `db`, `ui`, `c`).
- **Embeddings (`mind/embed.py`, 76 lines; `mind/embed_model.py`, 146 lines):** Opt-in (`NIKKI_EMBED_RECALL=false` default). Pinned `sentence-transformers/all-MiniLM-L6-v2` ONNX (`~87 MB`, `local_files_only=True`, CPU `onnxruntime`, `<=2` intra-op threads, LRU `1024`/`4096`, `MODEL_FLOOR=0.25`, `auto` off on `low` profile). Falls back to 512-d CRC32 hashed word+trigram vectors (`HASHED_FLOOR=0.3`).
- **Unified Recall (`mind/recall.py`, 714 lines):** Queries `memories`, `episodic_memories`, `journal`, `digests`, `beliefs`, `projects`, `reminders`, `notes` (plus `said` when requested). Exact score formula (`recall.py:508-512`):
  - `age_days = max(0.0, (now - rec.ts) / 86400.0) if rec.ts else 365.0`
  - `weight = (0.3 + 0.7 * 0.5 ** (age_days / 30.0)) * (0.5 + importance)`
  - `score = max(kw_score, 0.6 * sim * weight, 0.9 * lex * weight)`
  - Uses `max()` fusion (not RRF / linear combination); dedups on `(store, text)`; default limit `6`.
- **Cross-session continuity:** `data/conversation.jsonl` survives restarts; `recall.continue_from()` (`recall.py:553-584`) builds "where was I?" from last 7d digests + open to-dos + confirmed beliefs + `work_state`; `work_state.py` reconciles interrupted tasks on startup (`bubble.py:1101-1122`). Only `2` of `16` thread kinds (`REMINDER_TIME`, `REMINDER_ACK`) persist in SQLite (`threads.py:72`).

#### 4. User Preference Recognition
- Explicit `remember that ...` (`semantic_memory.py:141-185`) -> `source="voice"`, `confirmed`.
- Preference statement parser (`preferences.py:994-1038`) -> deterministic regex supporting `default < global < project < task < current_turn` precedence, temporary expiry, retraction, and one-way approval tightening (`task_runner.py:877-885`).
- Passive regex extraction (`semantic_memory.py:196-257`) + LLM `ConversationReflector` (`reflection.py`, every 3 user turns, 12-turn window, `max_tokens=250`, `temp=0.2`) gated by `NIKKI_PASSIVE_MEMORY=false`.
- Manual `data/profile.json` and regex `work_prefs.py` ("nothing is inferred").
- **Runtime enforcement gap:** Only `answer_length`, `browser`, and `approval` alter runtime behavior; all other 13+ preference slots are prompt text only.

#### 5. Personality and Behaviour Systems
- **`ai/personality.py` (172 lines):** Immutable 10-trait birth chart (`shy, funny, lazy, explorer, curious, talkative, smart, mischievous, helpful, competitive`), 9 presets, persisted to `data/personality.json`. All 10 factor methods are wired into UI/motion/timing — **none are injected into `llm.py` reply prompts**.
- **`ai/character.py` (159 lines):** Frozen `NIKKI` identity (values, likes, dislikes, quirks, signature phrases, boundaries).
- **`ai/affection.py` (186 lines):** Persistent `0–100` score (`data/affection.json`), 5 tiers (`stranger` → `best friend`), event deltas, decay after 3-day grace, `RELATIONSHIP_STYLE` injected into LLM context.
- **`ai/needs.py` (191 lines):** 7 needs (`energy, curiosity, confidence, stress, playfulness, sleepiness, excitement`, `data/needs.json`) drifting toward resting on 60s tick; only 6 events in `_EVENT_DELTAS` (`playfulness` and `curiosity` never touched!).
- **`ai/emotion_engine.py` (344 lines) + `emotion_rules.py` (445 lines) + `emotional_events.py` (74 lines):** In-memory-only two-layer engine (baseline + decaying reaction, `SETTLE` transitions, 45 rules, 300s additive bias window).
- **`ai/moods.py` (257 lines) + `mood_weighting.py` (218 lines) + `mood_bias.py` (25 lines):** 12 moods mapped to clips, glow, mouth, walk speed, and hour/needs/sensor weights.
- **`ai/social_cues.py` (154 lines) + `social_awareness.py` (136 lines):** 19 ordered English/Hinglish text regex cues (`commands.py:2362`, 15 min TTL) and 4 awareness tiers (`QUIET/SUPPRESSED/SUBTLE/ENGAGED`).
- **`avatar/director.py` (323 lines):** 10-mode priority `BehaviorDirector` governing eye contact, fidget cadence, beat spacing (`5s` gap, `60s` repeat), and reactive bypass.

#### 6. Conversation Management
- Desktop voice + chat bar (`bubble.py:313-335, 922-940`) share `commands.handle()`, `ConversationContext`, `ThreadStore`, `social_cues`, `references`, and `affection`.
- **`ai/references.py` (1,079 lines):** Rule/regex resolver over 16 turns / 3h handling ordinals, typed nouns, pronouns, `"change it to X"`, `"do the same for X"`, `"do that again"`, unfinished-task continuation, and `"what about X"`. Opens `REFERENCE_CHOICE` when ambiguous/expired. Action/rewrite logs are in-memory only.
- **`ai/topic.py` (61 lines):** Pure `Counter` + cue regex over last 4 user turns (STT hint + `request_router` only).
- **`ai/threads.py` (445 lines):** 16 LIFO thread kinds; only 2 persisted to SQLite.
- **`ai/agenda.py` (314 lines) + `core/speech_arbiter.py` (305 lines):** Single in-memory priority queue + single speak-or-not gate (`busy`, `away`, `idle`, `meeting`, `muted`, `fullscreen`, `focus`, `mid_typing`, `in_conversation`, `spacing`, `chatter_gap`) with truthful one-sentence trace explanations.
- **Exception:** `POST /v1/chat` (`api/app.py:852-863`) bypasses the entire conversation stack when `bubble.py:2068` starts the API server without `chat_handler`.

#### 7. Voice and Speech Processing
- **STT (`interaction/stt.py`, 1,312 lines; `streaming_stt.py`, 422 lines; `stt_filter.py`, 123 lines):** Default is **Google Web Speech** (`NIKKI_STT_BACKEND=google`, sends audio off-device, single locale per request, `en` -> `en-IN` when Indic configured). Opt-in local **faster-whisper** (CPU `int8` default, bounded threads `<=2`/`<=4`, idle unload `5m`/`15m`/`never`, optional CUDA `float16`, Indic Unicode transliteration fallback, auto-upgrades to `small` for non-English). `ClauseStreamListener` is NOT a streaming acoustic model — it segments on fixed RMS `300.0` and calls blocking `stt._transcribe()`.
- **Wake word:** Default tap-to-talk (`NIKKI_WAKE_WORD=false`). Opt-in `WakeWordMonitor` (`stt.py:1149-1219`) has **no local KWS engine** — loops full STT (Google cloud by default!) every `0.8s/4.0s`.
- **Barge-in & audio:** `voice_interrupt.py` (439 lines) uses envelope RMS echo-aware spike detection (no real spectral AEC; `0.6s` calibration; `0.25s` preroll handoff only when `NIKKI_MIC` is empty). `audio_duck.py` (Windows `pycaw` 0.2x ducking). `audio_lock.py` shared `RLock`.
- **Follow-up:** `follow_up.py` (298 lines) — `6.0s` follow-up / `7.5s` question window, max `10` turns.
- **TTS (`interaction/tts.py`, 1,505 lines; `kokoro_voice.py`, 446 lines; `light_voice.py`, 123 lines; `voice_delivery.py`, 94 lines):** Kokoro-82M ONNX CPU default (`fp32` 311 MB / `int8` 88 MB + `voices-v1.0.bin`, SHA-256 verified, bounded threads, idle unload; **note GPL-3.0 `phonemizer` + `espeakng-loader` excluded from public MIT Windows installers**, forcing SAPI fallback), SAPI (`light_voice.py`), and opt-in GPU `OmniVoice`. `voice_delivery.py` tunes 3 coarse knobs (speed, gain, pitch instruct); Kokoro pitch uses naive `np.interp` resampling.

#### 8. Vision and Gesture Recognition
- **Screen vision (`perception/proactive_vision.py`, 274 lines; `llm.py:1349-1386`):** No bundled local VLM. Sends JPEG (max 1,280 px) to `NIKKI_VISION_MODEL` / OpenAI-compat cloud or loopback Ollama; falls back to offline WinRT OCR + text LLM. Unprompted `ProactiveVisionMonitor` (opt-in, 15s poll, `dhash >= 6`, 300s cooldown).
- **OCR (`perception/ocr.py`, 414 lines):** Windows WinRT `OcrEngine` (max 1,600 px); `winrt`/`winsdk` are unlisted in `requirements.txt`/`pyproject.toml`, so stock installs spawn a `powershell` subprocess per call. No built-in non-Windows OCR.
- **UI inspection (`screen_inspector.py`, 344 lines; `desktop_scene.py`, 194 lines; `yolo_controls.py`, 169 lines):** UIA tree + background terminal lines + browser tabs + regex error scan; optional `ultralytics` YOLO only when `len(elements) <= 1` (never downloads weights).
- **Webcam perception (`gestures.py`, 1,886 lines; `camera.py`, 235 lines; `presence.py`, 143 lines; `face_auth.py`, 399 lines; `face_expression.py`, 225 lines; `head_pose.py`, 173 lines; `eyes/*`; `head_gestures/coordinator.py`):** Voice-toggled MediaPipe `Hands(1)` + `FaceMesh(2)` (optional pack `gestures`), 1€ head-joystick cursor, pinches, multi-person pause, 45-frame neutral-baseline expression heuristics (`user_smiled`/`user_sad`/`user_tired`), `solvePnP` + rigid head steering, nod/shake coordinator (wired at `gestures.py:854,1697`), iris gaze (no head-pose compensation, independent 1D X/Y linear calibration despite affine docstring). LBPH `face_auth.py` explicitly notes printed-photo vulnerability. Haar `presence.py` (opt-in 60s poll).
- **Multimodal fusion (`perception/fusion.py`, 85 lines):** **Only** fuses gaze + pinch redirect (`pinch_target`) and gaze + 4 deictic voice commands (`deictic_point`). Does not fuse expression, tone, head gestures, or screen context.

#### 9. Desktop Automation and Computer-Use Capabilities
- **Execution stack (`agent/task_runner.py`, 2,858 lines; `agent/gateway.py`, 330 lines; `agent/control.py`, 925 lines):** Unified `gateway.run_action` enforcing permission -> element inspect -> `policy.classify` -> `_raise_only` -> `window_guard` preflight -> single-use 120s `ApprovalBroker` (bound to `action_hash` + fresh element re-inspect) -> `reserve_event` -> execute -> `verifier.step` -> HMAC audit.
- **Drivers & UIA:** `automation/ui_automation.py` (1,085 lines, dedicated COM thread, `ValuePattern.SetValue` only, destructive click checks, `1.5s` verify window), `automation/ui_policy.py` (262 lines, `NIKKI_UI_APPS` allowlist, `ApplicationFrameHost` UWP resolution), `agent/drivers/windows.py` (`LinuxDriver`/`MacOSDriver` are `NotSupported` stubs).
- **Browsers:** `browser_session.py` (1,506 lines, Playwright isolated/Edge profile, `GUARD_JS`, `SOM_BOXES_JS`, `EgressProxy`, DPAPI storage-state encryption on Windows save with legacy plaintext load tolerance); `user_browser.py` (410 lines, opt-in `@playwright/mcp` extension bridge).
- **MCP (`core/mcp/*`):** 6 server modules (`agent_browser_server`, `windows_automation_server`, `dev_tools_server`, `browser_mcp_server`, `office_server`, `comms_server`). `office_server` and `comms_server` are not registered in `get_default_server_configs()`. **Three fragmented registries** exist: `core/intents.py`, `agent/tool_registry.py`, and `core/mcp/tool_registry.py`.
- **Overlapping stacks:** `TaskRunner` (production), `nuace.AdaptiveTask` (15-state FSM embedded inside `TaskRunner`, hardcoded solely to `Paint`), and dead standalone `computer_use_agent.py` (bypasses `gateway`).

#### 10. Proactive Assistance
- **`mind/triggers.py` (651 lines):** 8 triggers evaluated on 60s tick (`debug_offer`, `meeting_prep`, `reschedule_offer`, `focus_offer`, `milestone_nudge`, `learning_next`, `research_offer`, `tidy_offer`). Note: `situation.refresh()` (driving `debug_offer`, `focus_offer`, `deep_focus`, `milestone_nudge`) is inert unless **both** `NIKKI_APP_AWARENESS=true` and `NIKKI_ACTIVITY_INSIGHTS=true`.
- **`mind/suggestions.py` (263 lines):** `data/suggestions.jsonl` (max 500) + `suggestions_state.json`. Global gap `20m`, per-kind `MIN_GAP_S` (`0`–`24h`), 7d mute, trailing-negative streak (`2` -> `24h`, `3+` -> `72h`, `1 accepted` resets).
- **`mind/day_plan.py` (292 lines) + `tasks.py` (200 lines) + `day_recap.py` (200 lines) + `decide.py` (235 lines):** Greedy day packer with breaks & `STRIKES=3` rollover; heuristic scorer with `<0.75` close-call uncertainty; `ProposedTasks` review queue.
- **Watchers & reminders:** `companion/reminders.py` (2,136 lines, SQLite durable leases, playback commit fence, DST/clock-jump handling, idempotent `request_id`), `dev_watch.py`, `session_watch.py`, `meetings.py`, `notifications.py` (optional `winrt`).
- **`ai/character_brain.py` (582 lines):** App-focus proactive reaction (`decide_app_focus`), agenda selector (`decide_next`), emotional gesture mapper, idle check-in backoff.

#### 11. Learning and Personalization
- **`companion/interview.py` (1,604 lines):** Best existing adaptive personalization pattern in the repo — exponential recency-weighted topic ranking (`0.5**i`), windowed trend detection (`±5` over 3 sessions), recall callbacks, cross-session anti-repetition, and fenced-JSON extraction (`_extract_json_dict`). Tightly coupled to interview schemas and global `tts.set_voice("michelle")`.
- **`mind/learning.py` (326 lines):** Static 9-topic roadmap + user `roadmaps.json` + covered-subtopic tracker (NOT ML/adaptive; links interview `weak_areas` to next exercise).
- **Overall personalization state:** Zero feedback loops into `personality.py`, `preferences.py`, `work_prefs.py`, `day_plan.py`, `memory.py`, or `reflection.py`. Only `suggestions.py` adapts cadence (binary streak).

#### 12. Model Management and Inference
- **`core/resources.py` (263 lines):** `ExecutionProfile` (`low` `<8.5 GB`, `balanced` `8.5–16.5 GB`, `high` `>=16.5 GB`, pressure downgrade `<2.0 GB free`, `tiny_machine` `<6.0 GB`). **All three profiles hardcode `max_loaded_models: 1`** (L31, 41, 51).
- **`ai/router.py` (121 lines):** Endpoint ordering for `chat`, `tools`, `work`, `research`, `cloud` (note `research` == `work`).
- **`ai/local_brain.py` (348 lines) + `local_llm_server.py` (436 lines):** Isolated LiteRT-LM OpenAI-compat subprocess (`127.0.0.1:9379`), CSRF origin/host check, parent-PID watchdog, single-generation lock, context `2048` (`low`) / `8192` (`balanced+`). No images, audio, or `response_format`; constrained decoding deliberately disabled for latency.
- **`ai/smol_brain.py` (229 lines) + `ollama_manager.py` (690 lines):** Auto-install/pull/alias SmolLM2 (`num_ctx=4096`), `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, tools-model ceiling `5.5 GB` (or `30%` RAM when `low_memory`).
- **`core/warmup_scheduler.py` (200 lines) + `core/model_downloader.py` (331 lines) + `core/latency.py` (70 lines):** Sequential daemon warmup; 4 `ModelSpec` entries (`stt`, `tts`, `memory`, `brain` — omits `gemma4-e2b` and `qwen2.5` router); rolling 10-sample latency tracker for `stt`/`llm`/`tts`/`turn` only (`llm` recorded only on streaming first token).
- **Phase 7 additions (uncommitted on branch):** `core/resource_monitor.py`, `core/diagnostics.py`, `core/health_notifications.py`.

#### 13. Task Execution and Recovery
- Upfront planning only for `apps|files|mixed|hybrid|dev` (JSON via `text_model` else clause split); replanning at `attempts >= 2` up to `_MAX_REPLANS = 2` (`task_runner.py:190,1884-1934`) then optional cloud escalation (`NIKKI_AGENT_CLOUD_ESCALATE=false`).
- Caps: `STEPS_ON_DEVICE=8`, `STEPS_CLOUD=30`, `TIME_CAP_S=600`, `_SAME_ACTION_LIMIT=3`, steering deque `maxlen=3`.
- Checkpointing: `agent_tasks` (`store.py`, v3, `KEEP_TASKS=200`, `KEEP_DAYS=30`) + `reserve_event` preventing blind replay of unresolved `DESKTOP_EFFECTS`.
- Undo: `undo_stack` (`maxlen=50`) covers `file`, `browser_back`, and `app_type`/`app_send_keys` (without Enter); **no rollback** for `shell_exec`, `package_install`, `app_click`, `mouse_*`, `app_close`, `app_hotkey`.
- Verification: `verifier.py` (462 lines) checks post-state evidence per action class, plus `_missing_desktop_effect`.

---

## 3. Implemented Versus Missing Capabilities

| Domain | Implemented (Verified) | Partial / Fragile | Missing |
|---|---|---|---|
| **AI Reasoning & Planning** | Multi-runtime routing, tool shortlisting, 5-step tool loop, text-embedded tool parsing, pre-exec `verify_choice` | `verify_choice` doubles latency & swallows errors; planner lossy `_map_tool_to_command`; no JSON schema / `response_format` | ReAct/structured critique, DAG decomposition, `<think>` stripping, automated tool-step retry/repair, unified error-code feedback |
| **Short- & Long-Term Memory** | SQLite WAL `memories` v2 + conflict/slot reconciliation, `episodic_memories`, `habits`, `digests`, `beliefs`, `journal`, `conversation.jsonl` | Unencrypted at rest; incomplete forget commands; `last_used_at` never updated; redaction gaps outside `semantic_memory`; `word_frequency.json` unbounded | Unified privacy-complete `forget` registry, memory decay/consolidation jobs, encrypted-at-rest option, episodic deduplication, project-scoped vector backfill |
| **Memory Retrieval & Continuity** | FTS5 queue-synced BM25 (`memories`, `episodic`), optional MiniLM ONNX embeddings, `recall.py` cross-store query, `continue_from()`, `work_state` resume | `max()` score fusion (no RRF); FTS bypassed on fuzzy/historical queries; `<3`-char tech terms dropped; `ts=0` project recency bug; 14/16 threads volatile | Hybrid BM25 + vector + RRF + adaptive half-life decay, FTS5 for digests/beliefs/notes/journal, semantic vector backfill, persistent open threads, cross-day entity continuity |
| **Preference & Personalization** | Explicit & regex prefs, slot precedence, one-way approval tightening, `profile.json`, `work_prefs.py`, `interview.py` recency/trend scoring | Only 3 prefs affect runtime behavior; `reflection.py` stores facts as `proposed`; `profile.load()` cached forever | Outcome-based preference learning, runtime enforcement of style/verbosity/language/editor prefs, learned work hours/duration calibration, project-focus auto-scope |
| **Personality & Behaviour** | 10-trait immutable birth chart, `EmotionEngine`, 45 rules, `affection` tiers, `needs`, 10-mode `BehaviorDirector`, 19 social cues | Traits absent from LLM prompts; `EmotionEngine` & bias volatile; `playfulness`/`curiosity` unreachable; `user_expressed_*` missing animations | Bounded user-adapted communication style (verbosity/humor/warmth/initiative), persistent emotional continuity, LLM trait conditioning |
| **Conversation Management** | Unified voice+chat bar, 40-turn history, `references.py` (1,079 L), 16 thread kinds, `topic.py`, `SpeechArbiter`, `dialogue_quality.py` | 400-char user-only rolling summary; mid-prompt `system` role; `/v1/chat` bypasses pipeline; ASCII-only repetition check; `"yes"` stripped as opener | Semantic/LLM rolling context compression, multi-turn semantic coreference beyond 16 turns, multilingual repetition/topic tracking, cross-restart thread & reference memory |
| **Voice & Speech** | Google + faster-whisper STT, Indic transliteration, Kokoro ONNX CPU + SAPI + OmniVoice, RMS barge-in, audio ducking, `ClauseStreamListener` | Default STT is cloud Google; `WakeWordMonitor` loops full STT/cloud; no real neural VAD on Google/clause stream; naive `np.interp` pitch; GPL-3.0 espeak excluded from public build | Lightweight local wake-word engine (opt-in), Silero VAD gating, acoustic prosody/emotion extraction, true OS/spectral AEC, multilingual neural TTS |
| **Vision & Gestures** | Screen inspector (UIA), WinRT OCR, optional YOLO, MediaPipe hands/face/head/gaze, expression baseline, `fusion.py` (gaze+pinch/deictic) | OCR spawns PowerShell per call; no bundled local VLM; `desktop_scene.for_model()` skips `ui_policy` scrubbing; 1D gaze calibration w/o head-pose comp; expression only during active gesture mode | True cross-modal context fusion (tone + expression + gaze + active screen -> `SituationModel`), lightweight local VLM/UI grounding (opt-in), in-process OCR, visual/screen episodic memory |
| **Desktop Automation & CUA** | `gateway.py` + `policy.py` + `approvals.py`, UIA + Win32, Playwright isolated & extension browsers, `EgressProxy`, 6 MCP modules | 3 fragmented registries; `office`/`comms` unregistered; `workflow_store` dead; `computer_use_agent` bypasses `gateway`; `shell=True` local; Linux/macOS stubs | Unified tool/permission registry, verified workflow recording/replay, generalized adaptive skills beyond `Paint`, safer `shell=False` execution, non-Windows drivers (deferred CUA) |
| **Proactive Assistance** | 8 `mind/triggers.py` rules, `situation.py`, `day_plan.py`, `suggestions.py` streak restraint, `reminders.py` durable SQLite | `situation.refresh()` inert by default; `not_shown` triggers cooldown; `propose_logged` bypasses quiet hours when `now=None`; fixed gaps/windows | Contextual-bandit timing/acceptance learning, duration-calibrated day planning, smarter quiet-hour/interruptibility modeling, LLM reminder time parsing fallback |
| **Model Management & Inference** | `ExecutionProfile`, LiteRT-LM subprocess, Ollama manager, warmup scheduler, model downloader, lazy startup (0/13 heavy imports) | `max_loaded_models=1` on all profiles; `unload_model`/`evict` never called; inverted 22s timeout floor; no VRAM check for GPU `local_brain`; unverified Ollama installer | Active VRAM/RAM residency manager with LRU eviction, per-role local runtime benchmarking (`brain_bench`), GGUF/llama.cpp evaluation, structured latency percentiles & `/v1/brain/*` API |
| **Self-Evaluation & Recovery** | `verifier.py`, `ReplyGuard`, `reserve_event`, `_MAX_REPLANS=2`, `_SAME_ACTION_LIMIT=3`, `MouseOverrideError`, `db_recovery.py`, supervisor | Verifier blind spots (`mybrowser_type`/`select`, regex click checks, `same_site`-only nav); `AdaptiveTask.compare` forces `verified=True`; `OutputSanitizer` misses planner call formats | Deterministic outcome-rubric self-eval, semantic loop detection, reflection-on-failure episodic buffer, grounding/citation checker, unified offline benchmark suite + human-reviewed eval gate |
| **Knowledge Organization** | `memories` categories, `projects.py` git signals, `decision`/`lesson` predicates, `roadmaps.json` | 4 disconnected project stores; substring-only project links; no entity/relation table or tags | Lightweight bi-temporal SQLite entity-relation graph (zero external graph DB), unified `project_id`/tag foreign keys, rebuildable local code/docs Project Brain (FTS5 + AST) |

---

## 4. Technical Limitations & Verified Code Defects

### 4.1 Critical & High-Priority Verified Defects (Fix Before New Intelligence Features)

| ID | Area | Location | Verified Defect | Impact |
|---|---|---|---|---|
| **DEF-01** | Timeouts | `nikki/ai/llm.py:1243,1427` | `_LOCAL_READ_TIMEOUT_CAP_S = 22.0` is applied via `max(base, 22.0)` (a **floor**, not a cap). | Callers requesting `timeout=8.0` (e.g. proactive checks) stall up to 22–25 s. |
| **DEF-02** | Routing | `nikki/ai/request_router.py:822-824` + `commands.py:2700-2703` | `verify_choice()` returns `False` on exception/timeout -> mapped to `CHAT` -> skips keyword fallback. | Real user commands are silently swallowed during router timeouts or errors. |
| **DEF-03** | Security | `nikki/core/mcp/security/sanitizer.py:12-27` vs `nikki/ai/planner.py:1316-1358` | `OutputSanitizer.neutralize_tool_markup()` misses `"name": ..., "parameters"`, `{"type": "function", "function": {...}}`, and `name({...})` syntaxes parsed by `planner.py`. | Indirect prompt-injection vector from untrusted web/file outputs echoed by local models. |
| **DEF-04** | Security | `nikki/agent/computer_use_agent.py:461` | Standalone CLI calls `adapter.call(action)` directly with `:memory:` store, bypassing `gateway.run_action`, `ApprovalBroker`, `window_guard`, and `reserve_event` (also has 2 ruff `F811` errors per P7-R1). | Unsafe duplicate execution stack (currently zero callers in `nikki/`/`tests/`). |
| **DEF-05** | Privacy | `nikki/perception/desktop_scene.py:45-61` | `for_model()` serializes raw `asdict(el)`, `ocr_boxes`, and `ocr_text` without `ui_policy.visible_name()` scrubbing (unlike `screen_inspector.py:107-126`). | Sensitive control text/window contents can leak into model prompts. |
| **DEF-06** | Privacy | `command_intents.py:2372-2458`, `recall.py:662-714`, `session_journal.py:160` | `FORGET_ALL_MEMORY`/`FORGET_TODAY`/`forget_everywhere()` miss stores (`habits`, `work_state`, `learning`, `roadmaps`, `user_goals`, `work_prefs`, `profile`, `projects` strings, `suggestions`, non-`user` subjects); `FORGET_ALL` skips FTS purge/`secure_delete`/`VACUUM`; `journal.record()` doesn't redact `data` dict. | Incomplete privacy deletion and sensitive residue across restarts. |
| **DEF-07** | API | `nikki/api/app.py:852-863`, `nikki/ui/bubble.py:2068` | `start_local_api()` passes no `chat_handler`, so `POST /v1/chat` invokes raw `llm.chat([user])` (`max_tokens=60`). | Loopback API chats bypass memory, persona, routing, threads, references, and guards. |
| **DEF-08** | Wake/STT | `nikki/interaction/stt.py:1149-1219,1305-1308`, `bubble.py:1807` | `WakeWordMonitor` loops full STT (Google cloud by default) concurrently with `ClauseStreamListener`; `check_stop_interrupt(..., cancel_chains=True)` runs before `require_wake_word` check. | High CPU/network/cloud cost and ambient "stop" cancelling chains without wake word. |
| **DEF-09** | Context | `nikki/ai/llm.py:745` | Reads `getattr(state, "current_goal", None)` instead of `state.daily_life.current_goal`. | `current goal:` is always missing from LLM prompts. |
| **DEF-10** | Proactive | `nikki/mind/triggers.py:633-646`, `suggestions.py:182-193` | `propose_logged()` sets `ignore_quiet_hours=now is None` (true in prod) and ignores `"global_gap"`; `SuggestionLog.blocked()` counts `not_shown` proposals toward cooldowns. | Break/long-session nudges can interrupt quiet hours, while expired unseen proposals suppress useful suggestions. |
| **DEF-11** | Verifier | `nikki/agent/nuace.py:245-247`, `verifier.py:214-223`, `user_browser.py:310-313` | `AdaptiveTask.compare` sets `verified=True` even on `PARTIAL_SUCCESS`; `mybrowser_type` passes when `verified` key absent; `mybrowser_select` hardcodes `verified: True`. | False-positive verification verdicts violate "never claim done without evidence." |
| **DEF-12** | Runtime | `nikki/core/resources.py:31,41,51`, `ollama_manager.py:379-445` | `max_loaded_models: 1` hardcoded even on 16–32 GB hosts; `unload_model()`/`evict()` never called; `install_ollama()` lacks SHA-256 verification. | Unnecessary model-swap thrash on higher-RAM PCs and unverified external binary install. |

### 4.2 Notable Medium/Low Defects (Consolidated)
- **Memory & Recall:** `MemoryRecord.touch()` dead (`last_used_at` never refreshed on recall); `prune_stale()` retains superseded chains forever; no vector backfill on model switch; `recall.py:486-491` bypasses FTS5 on fuzzy/historical queries; `recall.py:406` assigns `ts=0.0` (365-day age penalty) to tracked projects; `reflection.py:118,149` advances `_last_at` before LLM call (drops turns on error) and saves facts as `proposed` (excluded from FTS5/`preferences.resolve()`); `digests.py` lacks lock & `forget_matching()` mutates dict keys; `learning.py:178` / `user_goals.py:55` crash on unknown JSON keys; `history.py:162-167` does O(n) reads per utterance; `conversation.py:225-239` holds lock during SQLite `on_turn_dropped`, leaves unredacted assistant text in RAM, and `forget_matching()` wipes the whole `_rolling_summary`.
- **LLM & Planner:** `planner._map_tool_to_command()` drops `focus_mode.enable`, `gold_dashboard.weight_grams`, `analyze_screen.query`, maps `"unmute"` -> `"mute"`; `_execute_handoff_tool` omits `permission_refusal()`; `orchestrator.run_everyday_steps` omits `"run_web_task"`; `dialogue_quality.py` strips `"yes"`/`"yeah"`/`"right"` openers, is ASCII-only (drops Hindi/Telugu), never prunes `_said_at`; `intelligence.py:416` falls back to raw text if `reply_guard.clean()` returns `""`; `intelligence.py:659` uses bare `json.loads`; `local_llm_server.py:310` unbounded `Content-Length`; `model_downloader.py` unlocked race & `importlib.reload()` on live `stt`/`tts`; `dialogue_classifier_shadow.py` uses unlisted `joblib` dependency, hardcodes last 2 features `0.0`, no log rotation; `capabilities.py` caches by `len(intents)` only; no `<think>` stripping despite recommending `deepseek-r1:1.5b`.
- **Persona & Proactive:** `goals.PLAY` unreachable (`playfulness` resting `50.0`, no event modifies it); `character_brain.decide_app_focus()` double-calls proactive LLM on transient failure; `emotion_engine.py:209` feeds raw event name to `bias.apply_event()` instead of mapped meaning; `ui_emotion.py` misses `user_expressed_*` cues and ignores `acknowledged`; `Availability` lacks thread lock; `core/orchestrator.py:22` eagerly imports `PySide6.QtCore.QTimer`.
- **Voice & Perception:** `bubble.py`/`ui_app_window.py:1970-1971` never start/stop `ProactiveVisionMonitor` on live settings toggle; `stt.py:1270` resets dynamic energy threshold every `listen()`; `stt.py:381-383` drops `initial_prompt` for non-English Whisper; `tts.py:1160` `sd.default.reset()` clears input device; `voice_interrupt.py:85` bypasses `config.mic_device()`; `presence.py` reloads Haar XML every 60s; `window_watch.py` keys by `title` not `hwnd`; `gestures.py` freezes screen dimensions at import and skips `_expressions.update(None, now)` when `len(faces)==0`; `eyes/calibration.py` is 1D per-axis (not affine) and checks X-span only; `_virtual_gaze_cursor.register_target()` never called.
- **Registry, Policy & Security:** Permission mismatch between `core/mcp/security/permission_manager.py` and `agent/tool_registry.py` (`search_files`, `read_file`, `create_folder_backup`, `organize_downloads`, `toggle_microphone_mute`); `office_server`/`comms_server` unregistered; `policy_file.py` allows broadening `allowed_folders`/`launch_apps` despite docstring; `egress_proxy.py:184-194` allows arbitrary CONNECT ports & `local_peers_only` allows LAN IPs; `browser_session.py:1179` checks only `p.parts[-3:]` for secrets and silently falls back from Docker to local; `net_guard.py:64-65` & `permissions.py:59-62` fail open on DNS error; `audit.py` / `store.py` silently use ephemeral HMAC keys on keystore failure; `audit.py` & `sanitizer.py` duplicate `redact.py` patterns; `windows_automation_server.py:162-164` allows `cwd` in `read_file`. *(Note: `permissions.py:74-85` currently defaults **6** flags `True` and **5** `False` — `screen_inspection` is already `False`, correcting P7-R1's stale note.)*

---

## 5. Research Findings (Lightweight, Open-Source, Local-First)

Evaluated strictly against Nikki's constraints: Windows-first, no Docker, no mandatory GPU, no heavy frameworks, optional dependencies, MIT-compatible licensing where bundled.

| # | Capability Area | Researched Local-First Options | Assessment for Nikki |
|---|---|---|---|
| **1** | **Long-term intelligent memory** | **Mem0**, **Zep/Graphiti** (Neo4j/bi-temporal KG), **Letta** (OS-style context paging), **SQLite + FTS5 + `sqlite-vec` + RRF + temporal decay** | **Choose SQLite + FTS5 + `numpy` (or optional `sqlite-vec`) + RRF + bi-temporal columns.** Mem0 adds lossy write-time LLM tax; Graphiti/Neo4j and Letta add server/prompt overhead. Nikki *already* has SQLite WAL, FTS5 queue triggers, `superseded_by`, and `memory_vectors`. Borrow Graphiti's *concept* (`valid_from`/`valid_to` + `observed_at`) and Letta's *concept* (core pinned block vs recall block) with **zero new servers**. |
| **2** | **Context-aware reasoning** | Small local SLMs: **Gemma 4 E2B/E4B** (LiteRT-LM, installed), **Qwen3 4B/8B** & **Qwen2.5 3B/7B** (Ollama, tool-calling), **Phi-4-mini** (3.8B, MIT, 128k ctx, strong logic), **llama.cpp / GGUF** native runtime | Keep **LiteRT-LM + Ollama** now; **do not add a 3rd runtime** until `brain_bench.py` measures TTFT, tok/s, JSON validity, and tool accuracy across installed `gemma4-e2b`, `gemma4-e4b`, `gemma3:4b`, `qwen2.5:3b/7b-instruct`, and `phi4-mini`. Use deterministic **prompt token budgeting** + structured JSON grammar (`format` schema in Ollama) to lift reliability on 3B–4B models. |
| **3** | **Adaptive user personalization** | Explicit + implicit preference schema, **exponential recency scoring** (`interview.py` pattern), **bounded preference-vector drift** (pure stdlib/NumPy), **QLoRA** (deferred) | **Do not fine-tune Gemma chat yet** (confirmed by 2026-12-21 feasibility audit: `<1k` real utterances, unproven `.litertlm` re-export, high forgetting risk). Implement structured **user-model sliders** (verbosity, formality, humor, initiative, explanation depth) derived from explicit prefs + implicit signals (edit/cancel/follow-up/accept), with undo/reset in Hub. |
| **4** | **Preference & behaviour learning** | **LinUCB / Discounted Linear Thompson Sampling** (pure NumPy, <80 lines), `contextualbandits` (scikit-learn), **Vowpal Wabbit** | **Choose pure-NumPy Discounted LinUCB / Linear Thompson Sampling** (zero new dependencies — `numpy` is already required!). Context vector `d ≈ 12–16` (hour bucket, weekday, focus state, switches/hr, recent suggestion streak, silence gap, active project, session length). `d×d` covariance updates take microseconds and <10 KB RAM per action arm. Non-stationarity handled with exponential forgetting factor (`γ ≈ 0.98–0.995`). Avoid VW/heavy libs. |
| **5** | **Proactive assistance** | Interruptibility gating + contextual bandit timing + delayed-reward logging + cooldown backoff | Pair Nikki's existing `SpeechArbiter` (hard safety/quiet rules) with a **bandit ranker** choosing `{notify_now, defer_30m, defer_evening, suppress}` and scoring suggestion kinds from actual `accepted / dismissed / snoozed / ignored` rewards — excluding `not_shown`. |
| **6** | **Multimodal intelligence** | **OCR/UI Grounding:** `winrt`/`winsdk` in-process bindings, **Florence-2** (0.23B/0.77B, MIT), **SmolVLM2** (2B, Apache-2.0), **Qwen2.5-VL 3B/7B** (OCR/tables), **OmniParser v2** (⚠️ **AGPL-3.0 — DO NOT BUNDLE**). **Audio:** **Silero VAD** (~2 MB ONNX), **openWakeWord** (ONNX + Silero gating), **Moonshine Tiny** (ONNX variable-length CPU ASR), **NVIDIA Parakeet TDT 0.6B** (`onnx-asr` INT8 CPU) | Reject **OmniParser v2** due to **AGPL-3.0** license conflict with MIT Nikki. **Top practical wins:** (a) optional in-process WinRT OCR (`winrt` wheels, eliminating PowerShell spawn overhead); (b) **Silero VAD ONNX** (~2 MB, reuses existing `onnxruntime`!) to replace hardcoded RMS `300.0` in `ClauseStreamListener` and gate STT; (c) **openWakeWord** (opt-in extra) to replace cloud-looping `WakeWordMonitor`; (d) optional local **SmolVLM2-2B** / **Qwen2.5-VL** / **gemma3:4b** via Ollama for users with 8–16 GB RAM (already supported via `NIKKI_VISION_MODEL` once loopback timeout/JSON bugs are fixed). Revisit **Moonshine**/**Parakeet** only as an optional English-only fast CPU STT tier (faster-whisper remains superior for Telugu/Hindi!). |
| **7** | **Continuous conversation understanding** | **Tiered context** (verbatim last `N` turns + structured rolling state JSON `{active_topic, entities, open_questions, commitments, unresolved_refs}` + recalled long-term items), **MiniLM/Model2Vec classifier** (replaces failing shadow LR once eval data reviewed) | Replace 400-char user-only string concatenation with a **structured session-state card** updated deterministically (+ optional local SLM summarization when idle or at session gap). Persist active threads & entity stack in SQLite. Hold off enabling `dialogue_classifier` for execution until the 146 unreviewed eval rows are reviewed and gates pass (`macro-F1 >= 0.85`, `0` false actions). |
| **8** | **Intelligent task planning & execution** | **Typed skill/workflow replay** (`workflow_store.py` already exists!), **deterministic clause decomposition**, **producer-executor-verifier separation** (per `TaskRunner` + `gateway`), **strict tool-argument schemas** | **Activate `workflow_store.py`** to save/match verified repeatable task sequences (zero LLM tokens on replay, still routed through `gateway.py` + approvals!). Unify the 3 fragmented tool/permission registries into one canonical descriptor source. Add structured `<tool_result>` JSON schemas and pre-execution parameter validation before calling `request_router` / `planner`. |
| **9** | **Self-evaluation & error correction** | **Deterministic verifiers first** (exit codes, file hashes, UIA control readback, schema validation), **Reflexion-style verbatim failure buffer** (short rolling list of failed attempts + stderr/reason), **semantic/state-hash loop breaker**, **hard cap 2–3 retries**, **asymmetric structured rubric critic** | Small local models fail at naive *"Are you sure?"* reflection (flip-flop & self-complacency). Pair Nikki's existing `verifier.py` (fixed for false positives!) with: (a) a compact **failure-episodic memory** per task/session (*what was tried, exact error, why it failed*) injected on retry; (b) **embedding cosine + canonical action-hash loop detection** (catches oscillating A→B→A→B loops that `_SAME_ACTION_LIMIT=3` misses); (c) **deterministic grounding check** inside `ReplyGuard` against actual tool/recall records. |
| **10** | **Knowledge retrieval & information organization** | **SQLite FTS5 + `Model2Vec`** (`potion-base-8M`, static NumPy lookup, ~500× faster than transformers) OR **FastEmbed / existing `all-MiniLM-L6-v2` ONNX int8** + **lightweight SQLite entity/edge tables** + **stdlib `ast` Project Brain** (for Nikki's own Python codebase) | Keep **`all-MiniLM-L6-v2` ONNX** (already integrated, zero new deps!) and optionally benchmark `int8` quantization (`~23 MB` vs `87 MB`) or **Model2Vec** as ultra-low-RAM tier on `low` profile (<8 GB). Store **cross-store links** in SQLite (`entities`, `entity_links`) with bi-temporal validity — no Neo4j/Qdrant! Keep Nikki's **Project Brain** as a separate rebuildable `data/project_brain.db` using Python stdlib `ast` + FTS5 (no `tree-sitter`, no Qdrant). |

---

## 6. Recommended Architecture & Proposed Improvements

### 6.1 Target Architecture Principles (Zero-Bloat Evolution)

1. **Extend, do not replace:** Keep `nikki/core/db.py`, `nikki/mind/`, `nikki/ai/router.py`, `nikki/core/orchestrator.py`, `nikki/core/speech_arbiter.py`, `nikki/agent/gateway.py`, and `nikki/core/resources.py` as single sources of truth.
2. **Zero new mandatory background daemons or servers:** No Qdrant, Neo4j, Redis, Docker, or separate always-on ML server. Reuse the existing 60s tick, `WarmupScheduler`, lazy imports, and idle-unload timers.
3. **Hard-rule safety stays deterministic:** Permissions, `gateway.py`, `OutputSanitizer`, `SpeechArbiter` quiet/meeting/away guards, and `ApprovalBroker` can **never** be overridden by bandits, LLMs, classifiers, or personalized traits.
4. **Tiered graceful degradation via `ExecutionProfile`:**
   - **4 GB (`low`, `tiny_machine`):** 2D avatar, SAPI `light_voice`, FTS5 + lexical/Model2Vec recall, deterministic rules, cloud-optional LLM, zero resident heavy models.
   - **8 GB (`low`):** Kokoro CPU (idle unload), FTS5 + optional int8/MiniLM recall, Silero VAD, bandit timing, optional `qwen2.5:3b` only when user opts in.
   - **16 GB (`balanced`):** Local Whisper `base.en`, Kokoro CPU, MiniLM ONNX, optional `qwen2.5:3b` / `gemma4-e2b` / `phi4-mini` (dynamic `max_loaded_models` cap based on free RAM/VRAM).
   - **32 GB + ≥6–8 GB VRAM (`high`):** Concurrent small chat + router models when free VRAM allows (`>= 6.5 GB` checked live via `resources.execution_profile()`), CUDA Whisper, optional local VLM (`gemma3:4b` / `Qwen2.5-VL 3B`).

### 6.2 Architecture Diagram (Target Phase 8 Delta — Minimal Additions)

```mermaid
flowchart TB
    subgraph Existing["Existing Foundation (Preserved)"]
        DB["data/nikki.db<br/>SQLite WAL + FTS5"]
        GW["agent/gateway.py<br/>policy + approvals + audit"]
        SA["core/speech_arbiter.py<br/>hard quiet/safety gates"]
        EP["core/resources.py<br/>ExecutionProfile"]
        ONNX["onnxruntime CPU<br/>(Kokoro + MiniLM)"]
    end

    subgraph P8["Phase 8 Targeted Enhancements (No New Servers)"]
        MEM2["P8-R2: Hybrid Recall (BM25 + Vec + RRF)<br/>+ Vector Backfill + Entity Graph Tables<br/>+ Unified Forget Registry + Optional Crypto"]
        CTX2["P8-R3: Token-Budgeted Context Assembler<br/>+ Structured Session State + Persistent Threads<br/>+ Local Timeout Fix + brain_bench Matrix"]
        PER2["P8-R4: User Style Model + Runtime Prefs<br/>+ Recency/Trend Helper (from interview.py)"]
        PRO2["P8-R5: Pure-NumPy Discounted LinUCB<br/>Timing/Acceptance Ranker (under SpeechArbiter)"]
        MM2["P8-R6: Unified Multimodal Context<br/>+ Silero VAD ONNX + In-Process WinRT OCR<br/>+ Optional openWakeWord / Local VLM"]
        SE2["P8-R7: Hardened OutputSanitizer + Verifier<br/>+ Reflexion Failure Buffer + Loop Breaker<br/>+ Activated workflow_store.py Replay"]
    end

    DB <--> MEM2
    MEM2 --> CTX2
    PER2 --> CTX2
    MM2 --> CTX2
    CTX2 --> PRO2 --> SA
    SE2 --> GW
    EP --> CTX2
    EP --> MM2
    ONNX -.-> MEM2
    ONNX -.-> MM2
```

### 6.3 Detailed Improvement Proposals (All 9 Required Dimensions)

#### IMP-01 — Baseline Correctness, Privacy & Safety Hardening (Prerequisite to P8-R2+)
- **Current implementation:** Live bugs DEF-01 through DEF-12 across `llm.py`, `request_router.py`, `sanitizer.py`, `computer_use_agent.py`, `desktop_scene.py`, `stt.py`, `api/app.py`, `triggers.py`, `suggestions.py`, `nuace.py`, `verifier.py`, `ollama_manager.py`.
- **Current limitations:** Timeouts stall 22–25s; router errors swallow commands; prompt-injection gap in `OutputSanitizer`; raw `desktop_scene.for_model()`; dead bypassing `computer_use_agent.py`; `/v1/chat` bypasses conversation stack; false-positive verifications.
- **Proposed solution:** Surgical fixes inside existing modules only: fix `min/max` timeout bug (`llm.py:1427`); distinguish `VERIFY_ERROR` (`FAILED`) from `CHAT`; align `OutputSanitizer` regexes with `planner._extract_embedded_tool_calls()`; scrub `desktop_scene.for_model()` via `ui_policy`; wire `bubble.py` `chat_handler` into `/v1/chat`; fix `state.daily_life.current_goal`; fix `triggers.propose_logged()` quiet hours & `suggestions.py` `not_shown` cooldown; fix `stt.py` stop-interrupt wake-word ordering; fix `nuace.py:245` / `verifier.py:214-223` / `user_browser.py:310`; deprecate/quarantine or re-route `computer_use_agent.py` through `gateway.run_action`.
- **Expected benefits:** Eliminates silent command loss, 22s stalls, prompt-injection bypass, privacy leaks, and false `"verified"` claims with zero architectural growth.
- **Required dependencies:** None (stdlib only).
- **CPU / RAM / GPU requirements:** 0 MB extra RAM, lower tail latency and lower idle/cloud STT overhead.
- **Compatibility:** 100% drop-in compatible with existing APIs and tests.
- **Security & privacy implications:** Directly closes verified prompt-injection (`DEF-03`), unguarded execution (`DEF-04`), raw-screen leakage (`DEF-05`), and unauthenticated-style raw-LLM bypass semantics (`DEF-07`).
- **Testing requirements:** Unit tests per defect (timeout clamping, router error fallback, sanitizer fuzzing against all `planner.py` call formats, `desktop_scene` redaction, `/v1/chat` parity, `nuace` partial-success verdict, wake-word stop-gate ordering, `not_shown` cooldown exclusion).

#### IMP-02 — Hybrid Intelligent Memory, RRF Retrieval, Bi-Temporal Graph & Unified Forget (`P8-R2`)
- **Current implementation:** SQLite `memories` v2 + `episodic_memories` + `memory_fts` (2 tables only) + `memory_vectors` (insert-only, no backfill) + `recall.py` (`max()` fusion) + 10 sidecar JSON/JSONL/txt stores; fragmented `FORGET_*` handlers.
- **Current limitations:** No vector backfill after lazy MiniLM load; `reflection.py` stores `proposed` facts excluded from FTS5/`preferences.resolve()`; `last_used_at` dead; superseded chains never pruned; `<3`-char tech terms dropped; `ts=0` penalizes projects; incomplete privacy deletion; zero encryption at rest; no cross-store entity links.
- **Proposed solution:**
  1. **Hybrid RRF + Temporal Decay in `recall.py`:** Replace `max()` fusion with Reciprocal Rank Fusion (`k=60`) over BM25 (FTS5) + vector cosine (ONNX MiniLM / int8 / optional Model2Vec) + explicit importance/status boost + exponential recency decay (configurable half-life by kind: ephemeral `7d`, episodic `30d`, fact/preference `180d`, core identity/confirmed decision `∞`). Fix `ts=0` project bug and FTS5 skip on fuzzy/historical queries. Allow 2-char allowlisted tech tokens (`ai`, `go`, `js`, `ts`, `py`, `db`, `ui`, `os`, `c#`).
  2. **Lazy Idle Vector Backfill:** On idle tick (bounded batch e.g. `10` rows/tick when `embed_model` is ready and interactive turn is idle), backfill missing/mismatched `(model, dim)` rows in `memory_vectors` (plus optional `episodic_vectors`).
  3. **Lightweight Bi-Temporal Entity Graph in `nikki.db`:** Add `entities(id, kind, canonical_name, aliases_json, created_at, updated_at)` and `entity_edges(id, src_id, rel, dst_id, source_store, source_id, confidence, valid_from, valid_to, observed_at)` to unify `projects`, `decisions`, `lessons`, `beliefs`, `goals`, `tasks`, and `learning` without Neo4j/Qdrant.
  4. **FTS5 Extension + Memory Lifecycle:** Extend FTS5 derived index (or unified lightweight `recall_fts` projection) to `digests`, `beliefs`, `notes`; wire `touch()` (batched/debounced on read, not per-item synchronous write); add bounded pruning for old superseded chains (`>365d` unless pinned) and `word_frequency.json` cap; fix `reflection.py` `_last_at` advancement on success only + promote confirmed-pattern routing (`proposed` visible in Hub inspector for 1-click confirm/reject).
  5. **Unified Forget Registry & Encryption Evaluation:** Central `privacy_registry` protocol implemented by *every* store so `FORGET_ALL`, `FORGET_TODAY`, and `forget_everywhere()` purge 100% of registered stores + FTS + `secure_delete` + `VACUUM` + WAL checkpoint. Evaluate optional field-level DPAPI/AES-GCM encryption (deferring full SQLCipher to avoid C-build/PyInstaller friction on Windows).
  6. **Optional Rebuildable Project Brain (`nikki/knowledge/`):** Defer as a sub-task of `P8-R2` or `P8-R3` using stdlib `ast` + separate `data/project_brain.db` (FTS5 + symbol vectors) so Nikki can answer questions about her own Python code without polluting personal memory.
- **Expected benefits:** Dramatically higher recall precision for exact identifiers *and* paraphrases, working tech-acronym lookup, unified project/decision continuity, verified 100% privacy deletion.
- **Required dependencies:** None mandatory (`sqlite3`, `numpy`, existing `onnxruntime` + `tokenizers`). Optional low-RAM experiment: `model2vec` (~15 MB wheel, Rust/NumPy, Apache-2.0) or quantized `all-MiniLM-L6-v2` int8 (~23 MB ONNX).
- **CPU / RAM / GPU requirements:** `<2 ms` RRF over typical desktop DB (<10k rows); `0` GPU; MiniLM ONNX uses `~90–150 MB` RAM when loaded (off by default on `low` profile; `model2vec` would be `~30 MB` RAM). Idle backfill runs in `<20 ms`/tick bursts only.
- **Compatibility:** Strictly additive SQLite migrations (versioned via `db.py` + auto pre-migrate backup + `repair_missing_columns()`). Keeps `nikki/mind/recall.py` public API backward-compatible.
- **Security & privacy implications:** Closes `DEF-06` (incomplete deletion + journal `data` dict redaction); keeps all embeddings local; optional Hub Memory Inspector lets users audit/confirm/edit/delete inferred `reflection.py` facts.
- **Testing requirements:** Recall MRR/NDCG fixture suite (exact IDs, 2-char tech terms, paraphrase, temporal "before X"), vector backfill & model-switch test, bi-temporal `as_of` query test, raw-DB-bytes forget verification across *all* stores, concurrent lock stress test on `DigestStore`.

#### IMP-03 — Context-Aware Reasoning, Token Budgeting & Model Runtime Optimization (`P8-R3`)
- **Current implementation:** Synchronous unbounded `llm.build_context()` hitting all stores every turn; `conversation.py` 400-char user-only rolling summary; 14/16 volatile threads; `max_loaded_models=1` across all profiles; unmeasured `gemma4-e2b` vs `gemma4-e4b` vs `gemma3:4b` vs `phi4-mini`; dead `evict()`/`unload_model()`.
- **Current limitations:** Context bloat degrades 3B–4B models; mid-prompt `system` role confuses some chat templates; restarts wipe open threads/references; model-swap thrash on 16–32 GB hosts; no JSON schema enforcement; no `<think>` stripping; no HTTP session pooling in `llm.py`/`request_router.py`.
- **Proposed solution:**
  1. **Token-Budgeted Context Composer (`llm.build_context`):** Enforce explicit profile-aware budgets (`low`: `1,500`, `balanced`: `3,000`, `high`: `5,000` context tokens) allocating slots by priority: `[System/Persona + Safety] > [Active Thread & Structured Session State] > [Situation + Active Project] > [Top-K RRF Recalled Memories] > [Relevant Prefs & Style] > [Recent History]`.
  2. **Structured Session State Card (`conversation.py`):** Replace `;`-concatenated raw user turns with a compact JSON state card (`active_topic`, `active_project`, `entities`, `open_questions`, `commitments`, `last_outcome`, `mood_tone`), updated deterministically each turn (plus optional idle local-SLM refresh at session boundaries). Move summary into the leading system message (remove mid-prompt `system` role).
  3. **Persistent Threads & Reference Window:** Persist safe resumable thread kinds (`PLAN_TODAY`, `MEMORY_CONFLICT`, `CONFIRM_SITUATION`, `TASK_STRIKE`, `SUGGESTION`, `REFERENCE_CHOICE`) + bounded `references` action/option ring in SQLite with TTL expiry.
  4. **Local Model Benchmark (`scripts/brain_bench.py`) & Residency Manager:** Measure TTFT, tok/s, VRAM/RSS, JSON-envelope validity, and tool-calling accuracy across installed models (`gemma4-e2b`, `gemma4-e4b`, `gemma3:4b`, `qwen2.5:3b/7b-instruct`, `phi4-mini`) before changing defaults. Unlock `max_loaded_models=2` on `high` profile **only when measured free VRAM/RAM comfortably covers both**. Wire `unload_model()` / `request_router.evict()` + idle eviction + `resources._cached_gpu_memory_mb()` reuse + `http_pool.get_session()` reuse + `<think>...</think>` stripping + Ollama `format` JSON schema mode (where supported) + `local_brain` live VRAM check.
- **Expected benefits:** Faster, higher-coherence replies on 2B–4B local models; zero lost context across restarts; eliminates unnecessary model swaps on 16–32 GB machines; empirical basis for default model selection.
- **Required dependencies:** None (reuses `requests`, `sqlite3`, existing runtimes).
- **CPU / RAM / GPU requirements:** Lower peak prompt tokens (`−30%` to `−50%` on `low`/`balanced`); `max_loaded_models=2` strictly gated behind live free VRAM (`>= 6.5 GB` for two small models) / RAM headroom.
- **Compatibility:** Reuses `ExecutionProfile`, `router.py`, `llm.py`, `conversation.py`, `threads.py`; preserves legacy `.env` overrides.
- **Security & privacy implications:** Strictly local; add `Content-Length` cap on `local_llm_server.py:310` and SHA-256 verification before executing `install_ollama()` downloads. Ensure persisted threads/reference logs obey `redact_sensitive()` and `FORGET_*`.
- **Testing requirements:** Budget-truncation invariants (persona/safety never dropped), restart-survival tests for threads/references, Ollama schema-mode & `<think>` stripping tests, residency eviction tests under simulated RAM/VRAM pressure, unthrottled `brain_bench.py` run.

#### IMP-04 — Adaptive User Personalization & Preference Learning (`P8-R4`)
- **Current implementation:** Immutable `personality.py` (never injected into LLM prompt); only 3 prefs enforced at runtime; `interview.py` has isolated recency/trend helpers; `reflection.py` drops errors & saves `proposed`; `profile.py` cached indefinitely.
- **Current limitations:** Nikki doesn't adapt communication style, explanation depth, language, or work-rhythm estimates over time; no confirmation/review workflow for inferred preferences; preferences don't auto-scope to `state.situation.project`.
- **Proposed solution:**
  1. **Extract Pure Personalization Math (`nikki/mind/adaptation.py`):** Reuse `interview.py`'s clean patterns (exponential recency weighting `0.5**i`, windowed trend `±5`, cross-session anti-repetition) as shared pure helpers.
  2. **Bounded User-Model Profile (`user_model.json` or SQLite table):** Separate **Nikki's identity** (immutable core values/boundaries in `character.py`) from **learned communication style** (`verbosity`, `formality`, `technical_depth`, `warmth`, `humor`, `initiative`, each bounded `[0.0, 1.0]`, default neutral `0.5`, capped delta per observation, explicit decay toward user-chosen baseline, 1-click reset & Hub visibility). Inject concise 1-line style directive + relevant `personality.py` traits into `llm.py`.
  3. **Runtime Enforcement of Existing Preferences:** Wire `reply_language` (hint to STT/TTS where compatible), `explanation_level`, `editor`, `shell`, `os`, `package_manager` into `llm.py`, `planner.py`, and `preferences.for_state(state, project=state.situation.project)`.
  4. **Implicit Feedback Signals (Zero Extra LLM Cost):** Track observable, privacy-respecting signals: user repeatedly asking `"shorter"`/`"more detail"`, dismissing/editing proposed tasks, overriding `day_plan` durations (rolling median calibration for `tasks.py` default estimates!), and `work_prefs` suggested drift (always *proposed* via confirm thread, never silently changed).
  5. **Fix `profile.py` Hot-Reload:** Watch file `mtime` so edits to `data/profile.json` take effect immediately without restart. Fix `goals.PLAY` reachability (`needs.py` deltas) and persist `EmotionEngine` baseline/needs gracefully across restarts.
- **Expected benefits:** Noticeably more natural, personally tailored responses and realistic daily plans without risky fine-tuning or catastrophic forgetting.
- **Required dependencies:** None (stdlib only).
- **CPU / RAM / GPU requirements:** Negligible (`<1 ms`, `<100 KB`).
- **Compatibility:** Extends `preferences.py`, `personality.py`, `profile.py`, `day_plan.py`; reuses Hub Brain/Memory UI patterns.
- **Security & privacy implications:** Strictly local, transparent, user-inspectable, and resettable. **Never** learns/relaxes security permissions or `approval` tiers (one-way safety preserved). Excludes `FORGET_*` gaps via IMP-02 registry.
- **Testing requirements:** Bounded-drift invariants (no runaway trait oscillation), explicit-overrides-implicit precedence, project-focus scoping, `mtime` reload test, privacy reset/forget verification, `day_plan` duration calibration simulation.

#### IMP-05 — Proactive Intelligence via Lightweight Contextual Bandit (`P8-R5`)
- **Current implementation:** 8 rules in `mind/triggers.py`; `suggestions.py` binary streak restraint (`2 -> 24h`, `3+ -> 72h`); `situation.refresh()` inert unless both sensing flags are on; fixed `GLOBAL_GAP_S` (20m) and `MIN_GAP_S`.
- **Current limitations:** Same rigid cooldowns regardless of time-of-day, focus depth, or user receptivity; `not_shown` proposals burn cooldowns; quiet-hour bypass bug (`DEF-10`); double proactive LLM call on transient failure (`character_brain.py:299-323`); duplicate availability gating.
- **Proposed solution:**
  1. **Hard Gate vs. Learned Ranker Split:** Keep `SpeechArbiter` + `orchestrator.proactive_guards_ok` as **immutable hard gates** (quiet hours, meetings, fullscreen, deep focus, muted, away). Remove duplicate check in `character_brain.py` and fix `propose_logged()` quiet-hours bypass + `not_shown` cooldown bug + double LLM call.
  2. **Pure-NumPy Discounted LinUCB Timing & Kind Selector (`nikki/mind/proactive_bandit.py`):** 12–16 normalized local context features (hour sin/cos, weekday/weekend, focus state, switches/hr, minutes since last interaction, open task count, suggestion streak, kind prior) × discrete timing/action arms (`send_now`, `defer_30m`, `suppress`). Reward logged asynchronously from `thread_closed` (`accepted=+1.0`, `snoozed=+0.1`, `ignored=-0.4`, `dismissed=-0.8`, `not_shown=excluded`). Discount factor `γ ≈ 0.99` adapts to routine drift; cold-start falls back cleanly to existing `suggestions.py` heuristics until `>= 20` real outcomes exist. Persisted as tiny JSON arrays (`<15 KB`) in `data/nikki.db` or `data/proactive_bandit.json`.
  3. **Smart Proactive Value Triggers:** Add `reminder_time` LLM fallback (for natural expressions regex misses, gated by confirmation), `weekly_review` / `GoalStore.due_for_review()` wiring, and graceful degradation when `NIKKI_ACTIVITY_INSIGHTS=false` (still surface reminders/calendar/goals).
- **Expected benefits:** Fewer annoying interruptions, higher acceptance rate, learns personal work rhythms locally within ~2 weeks of use.
- **Required dependencies:** None (`numpy` is already a required dependency).
- **CPU / RAM / GPU requirements:** `<0.1 ms` per 60s tick, `<1 MB` RAM, `0` GPU, zero new threads.
- **Compatibility:** Plugs directly into `mind/suggestions.py` + `mind/triggers.py`; disabled cleanly when `NIKKI_SUGGESTIONS=false`.
- **Security & privacy implications:** Strictly local numeric feature vectors (no raw screen text, window titles, or transcripts stored in bandit state); registered with `FORGET_ALL`.
- **Testing requirements:** Synthetic user-routine bandit simulation (verifying convergence + non-stationary drift adaptation + cold-start fallback + `not_shown` exclusion), quiet-hours enforcement test, double-LLM-call regression test.

#### IMP-06 — Multimodal Intelligence & Voice/Vision Efficiency (`P8-R6`)
- **Current implementation:** Text-only tone detection; `fusion.py` handles gaze+pinch/deictic only; cloud-looping `WakeWordMonitor`; RMS `300.0` `ClauseStreamListener`; PowerShell-per-call WinRT OCR; no bundled local VLM; GPL-3.0 `espeak` excluded from MIT builds; runtime bugs in `ProactiveVisionMonitor` toggle, `gestures.py`, `calibration.py`.
- **Current limitations:** Signals are siloed (expression/gaze/screen never enrich `SituationModel`); high overhead for opt-in wake word & OCR; poor noise robustness; non-English Whisper drops `initial_prompt`; no acoustic prosody; gaze drifts with head turn.
- **Proposed solution:**
  1. **Unified Multimodal Context Envelope (`SituationModel` enrichment):** When opt-in sensors are active, merge normalized, privacy-scrubbed signals (`expression_state`, `gaze_region`, `screen_activity_class`, `last_user_cue`, `acoustic_energy/speech_rate_hint`) into `Situation` with confidence + TTL expiry — so `llm.py` and proactive triggers understand *user state* instead of isolated callbacks. Never persist raw frames/audio.
  2. **Lightweight On-Device Speech Upgrades (Optional, ONNX-First):**
     - **Silero VAD ONNX (~2 MB):** Reuse existing `onnxruntime` to replace hardcoded RMS `300.0` in `ClauseStreamListener` and filter silence/noise before calling Whisper or Google STT.
     - **Opt-in `openWakeWord` extra (`[wake-word]`):** Replace full-STT/cloud-looping `WakeWordMonitor` with local ONNX keyword spotting (with Silero VAD gating). **Explicitly fixes the dual-mic conflict with `ClauseStreamListener`.** *(Requires owner choice vs `sherpa-onnx` per P5-R8.)*
     - **Optional English Fast-CPU STT Spike:** Benchmark `Moonshine Tiny` ONNX vs `faster-whisper tiny.en/base.en` for short commands (keep `faster-whisper` for Telugu/Hindi/multilingual).
  3. **Vision & OCR Efficiency:**
     - Add optional **`winrt-Windows.Media.Ocr` / `winsdk`** fast path (falling back to existing PowerShell stdin OCR) to cut 1080p OCR overhead from subprocess spawn (~1.1s) to in-process (<200 ms).
     - Fix `ProactiveVisionMonitor` live Settings start/stop toggle, `desktop_scene.for_model()` `ui_policy` scrubbing, `calibration.py` affine/homography 2D regression (+ Y-span check + head-pose offset compensation), and `gestures.py` `_expressions.update(None, now)` + dynamic screen bounds.
     - **Local VLM Path (Zero New Bundle):** Document and verify `NIKKI_VISION_MODEL=gemma3:4b` (or optional `SmolVLM2-2B` / `Qwen2.5-VL 3B` via Ollama on `balanced+`/`high` hosts) once `DEF-01` timeout bug and `intelligence.py` JSON parsing are fixed. **Do NOT bundle OmniParser v2 (AGPL-3.0).**
- **Expected benefits:** Dramatically lower wake-word CPU/network/privacy cost, faster offline OCR, true cross-modal awareness in conversations, better gaze accuracy, local-only screen vision on capable PCs.
- **Required dependencies:** **Mandatory:** none. **Optional:** `silero-vad` ONNX asset (~2 MB, MIT, via `model_downloader.py` + SHA-256); `openwakeword` (Apache-2.0, `[wake-word]` extra); `winrt-Windows.Media.Ocr` (MIT, Windows optional); `gemma3:4b`/`qwen2.5-vl:3b` via user-installed Ollama. **Rejected:** `OmniParser v2` (AGPL-3.0).
- **CPU / RAM / GPU requirements:** Silero VAD: `<1%` CPU, `~10 MB` RAM; `openWakeWord`: `~1–3%` CPU, `~30–60 MB` RAM (only when wake word enabled); in-process OCR: lower CPU than PowerShell spawn; optional local VLM: `~3–5 GB` VRAM/RAM (idle-unloaded, `balanced+`/`high` only).
- **Compatibility:** Honors tap-to-talk default, `NIKKI_CAMERA_*`, `NIKKI_PROACTIVE_VISION`, `core/packs.py` on-demand wheel architecture, and MIT installer licensing.
- **Security & privacy implications:** Local wake word stops continuous audio streaming to Google Web Speech; `desktop_scene` scrubbing blocks secret text leakage; frames/audio remain ephemeral in RAM.
- **Testing requirements:** Silero VAD noise/speech fixture tests, wake-word dual-mic exclusivity test, live toggle test for `ProactiveVisionMonitor`, synthetic 5-point affine gaze error test, OCR latency & fallback tests, `desktop_scene` scrubbing test.

#### IMP-07 — Self-Evaluation, Error Correction, Loop Prevention & Workflow Replay (`P8-R7`)
- **Current implementation:** `verifier.py` (with blind spots); `nuace.py` (`verified=True` bug); `OutputSanitizer` gap; `workflow_store.py` dead; `dialogue_quality.py` (ASCII-only, strips `"yes"`); `dialogue_classifier_shadow` unapproved; no failure-reflexion memory or semantic loop breaker.
- **Current limitations:** Repeats oscillating failed tool trajectories (`A→B→A→B`); no persistent failure lessons; repeats slow LLM planning for identical everyday tasks; English-only regex click checks; ungrounded claims possible when local model hallucinates.
- **Proposed solution:**
  1. **Deterministic Verifier Hardening:** Fix `mybrowser_type` (require `verified is True`), `mybrowser_select` (read back control state instead of hardcoding `True`), `nuace.py:245` (`verified=finished`), add HTTP status & path checks alongside `same_site`, and add locale-neutral DOM/UIA delta checks.
  2. **Reflexion-Lite Failure Buffer + Semantic Loop Breaker (`task_runner.py` / `planner.py`):** Maintain a compact rolling per-task/per-session buffer (max 3 entries: `tool, args_digest, error_code, concise_reason`) injected on retry/replan so small local models stop regenerating identical failing calls. Add **state-hash / cycle detection** (`A→B→A→B`) plus **embedding similarity check** (`>=0.92` repeated text/action when embedder ready) with hard 2–3 retry circuit breaker and safe escalation to the user.
  3. **Activate `workflow_store.py` for Verified Replay:** When a multi-step task completes `VERIFIED` (`>=2` steps, non-sensitive), offer (never silently save) `"Save as workflow?"`. On matching request (`find_matching_workflow`), replay deterministically through `gateway.run_action` + existing approvals (`0` planning LLM calls, automatic fallback to planner on step drift/failure, updates `success_count`/`failure_count`).
  4. **Deterministic Grounding & `ReplyGuard` Enhancements:** Check factual action/memory claims against current turn's `ActionResult` / `Recollection` IDs (reject invented reminders/files/scores). Fix `dialogue_quality.py` affirmative opener stripping, Unicode tokenization (Devanagari/Telugu), and `_said_at` pruning.
  5. **Tool/Permission Registry Consolidation:** Derive `agent/tool_registry.py` and `core/mcp/tool_registry.py` permission/risk metadata from one canonical definition table (eliminating drift for `search_files`, `read_file`, `toggle_microphone_mute`, etc.); wire `office_server`/`comms_server` only when explicitly opted in.
  6. **Dialogue Classifier Evaluation Gate (Offline Only):** Keep `NIKKI_DIALOGUE_CLASSIFIER=off`. Replace `joblib` pickle with **ONNX Runtime** (eliminating unlisted `joblib`/`sklearn` dependency AND pickle deserialization risk!) *only if* the 146 eval rows are human-reviewed and a retrained model passes `macro-F1 >= 0.85`, `clarify_recall >= 0.90`, `no_action_recall >= 0.90`, `0` false actions.
- **Expected benefits:** Fewer infinite/oscillating loops, zero-LLM fast replay for repeated tasks, higher trust in "done" claims, safer local-model deployment, zero pickle risk.
- **Required dependencies:** None mandatory (reuses `sqlite3`, `workflow_store.py`, `onnxruntime`).
- **CPU / RAM / GPU requirements:** `<1 ms` per step, `<1 MB` RAM; workflow replay actually **reduces** CPU/GPU/LLM usage sharply.
- **Compatibility:** Reuses `gateway.py`, `verifier.py`, `workflow_store.py`, `ReplyGuard`, `dialogue_quality.py`.
- **Security & privacy implications:** Workflow replay never skips `policy.classify`, `ApprovalBroker`, or `window_guard`; ONNX replaces unsafe `joblib.load()` pickle; closes `DEF-03` and `DEF-11`.
- **Testing requirements:** Cycle-loop (`A→B→A→B`) termination tests, Reflexion retry-injection tests, workflow save/replay/drift-fallback tests with approvals asserted, verifier negative-case tests (`404`, missing `verified`, `PARTIAL_SUCCESS`), Devanagari/Telugu `dialogue_quality` tests, single-registry parity test.

#### IMP-08 — Integration, Reliability, Observability & Performance Validation (`P8-R8`)
- **Current implementation:** `core/latency.py` tracks 10 samples of 4 stages only; `p6r4_benchmarks.py` covers startup/Kokoro/Hub; `scripts/ai_route_eval.py` & `tests/fixtures/conversation_benchmark/` exist; Phase 7 added `resource_monitor.py`, `diagnostics.py`, `health_notifications.py` (uncommitted).
- **Current limitations:** No end-to-end intelligence benchmark combining memory recall, multi-turn continuity, routing, proactive timing, multimodal context, and error recovery; no latency p50/p95/p99 for `request_router`/`planner`/`build_context`; P7 baseline still has `25` failing tests (`1` from unregistered `NIKKI_RESOURCE_MONITOR_INTERVAL_S`) and unverified 4/8/16 GB physical hardware.
- **Proposed solution:** Expand `latency.py` (opt-in rolling p50/p95/p99 across `build_context`, `recall`, `router_decide`, `router_verify`, `planner`, `llm_ttft`, `stt`, `tts`, `vad`); add `/v1/brain/status` + read-only `/v1/metrics` to `api/app.py`; build a reproducible offline `scripts/p8_eval.py` harness (recall MRR/NDCG, routing accuracy + false-action rate, multi-turn coreference, loop-breaker rate, bandit regret simulation, privacy deletion raw-bytes check, RSS/CPU/latency budgets); execute 4–8h soak & 4/8/16/32 GB profile checks (simulated + physical where available).
- **Expected benefits:** Quantitative Go/No-Go proof that Phase 8 improved intelligence *without* regressing startup time, idle CPU, RAM, or safety.
- **Required dependencies:** None (`pytest`, `ruff`, stdlib, existing `resource_monitor.py`).
- **CPU / RAM / GPU requirements:** `<0.1%` overhead (`latency.py` ring buffers); benchmark runs offline on demand.
- **Compatibility:** Integrates cleanly with existing Phase 7 `diagnostics.py`, `lifecycle.py`, `ui_hub_runtime.py`.
- **Security & privacy implications:** Metrics store timings/counts only — zero user text, transcripts, or secrets.
- **Testing requirements:** Full regression suite + `test_every_intent.py` separately + `ruff check` + `p8_eval.py` thresholds + soak RSS-drift check (`<5%` drift after warmup) + Windows clean-install compatibility check.

### 6.4 Explicitly Declined Approaches (Anti-Bloat Guardrails)

| Rejected / Deferred Option | Reason |
|---|---|
| **Qdrant / Chroma / Milvus / Neo4j / Redis / Docker** | Violates Windows-first, no-Docker, low-RAM goals; desktop scale (<10k–100k rows) fits effortlessly inside `data/nikki.db` (`<20–50 MB`) with FTS5 + NumPy. |
| **LangChain / LangGraph / AutoGen / CrewAI** | Duplicates `TaskRunner`, `AIPlanner`, `gateway.py`, `tool_registry.py`, and `orchestrator.py` with large dependency trees and abstraction friction. |
| **PyTorch in Core App Venv** | Adds ~2–7 GB install & high RSS; ONNX Runtime + LiteRT-LM + optional Ollama already cover embeddings, TTS, VAD, wake word, and local LLMs. |
| **Fine-Tuning Gemma Chat (SFT/LoRA) Now** | `<1,000` real unique utterances, unproven `.litertlm` export path, high forgetting risk (Telugu/Hindi), confirmed by 2026-12-21 feasibility audit. |
| **OmniParser v2 Perception Extension** | **AGPL-3.0-only** license conflicts with MIT Nikki distribution. |
| **Third-Party `cua-driver` on Windows** | Native Windows UIA/Win32 driver already covers all 18 ops with Nikki-specific guards (confirmed by 2026-12-19 evaluation); revisit only for Linux/macOS. |
| **`tree-sitter` for Self-Code Project Brain** | Repo is 100% Python; stdlib `ast` parses all files in ~2.8s with zero dependencies. |
| **Package/Folder Reorganization** | 3,262+ internal imports & 459 test files — high regression risk, zero intelligence payoff. |

---

## 7. Phase 8 Task Breakdown (Adjusted Based on Audit Findings)

```mermaid
flowchart LR
    R1["P8-R1<br/>Audit & Research<br/>(COMPLETE)"] --> R2A["P8-R2a<br/>Bug/Safety Baseline<br/>(IMP-01)"]
    R2A --> R2["P8-R2<br/>Intelligent Memory<br/>(IMP-02)"]
    R2A --> R3["P8-R3<br/>Context-Aware Reasoning<br/>(IMP-03)"]
    R2 --> R4["P8-R4<br/>Adaptive Personalization<br/>(IMP-04)"]
    R3 --> R4
    R3 --> R5["P8-R5<br/>Proactive Intelligence<br/>(IMP-05)"]
    R4 --> R5
    R2A --> R6["P8-R6<br/>Multimodal Intelligence<br/>(IMP-06)"]
    R3 --> R7["P8-R7<br/>Self-Eval, Loop Guards<br/>& Workflow Replay (IMP-07)"]
    R4 --> R8["P8-R8<br/>Integration, Reliability &<br/>Perf Validation (IMP-08)"]
    R5 --> R8
    R6 --> R8
    R7 --> R8
```

> **Adjustment from Initial Proposal:** Audit findings justify inserting a small prerequisite gate (`P8-R2.0` / `IMP-01`) inside the Phase 8 sequence to fix the 12 verified high-impact defects (`DEF-01`–`DEF-12`) *before* layering new memory/bandit/multimodal logic on top of broken timeouts, swallowed commands, and privacy gaps. All work items remain **unapproved proposals** until authorized individually.

| ID | Task Area | Adjusted Scope & Key Deliverables | Est. Size | Depends On | Owner Decision Needed? |
|---|---|---|---|---|---|
| **P8-R1** | Architecture Audit and Research | Audit all 13 subsystems, research 10 capability areas, produce `P8-R1_ARCHITECTURE_AUDIT.md`. | Done | — | Approve to proceed to P8-R2 |
| **P8-R2** | Intelligent Memory Improvements *(incl. prerequisite `DEF-01/02/03/04/05/06/07` fixes or run as P8-R2.0)* | `IMP-01` critical bug/security/privacy fixes + `IMP-02`: RRF + adaptive temporal decay in `recall.py`, 2-char tech tokens, lazy idle vector backfill, bi-temporal `entities`/`entity_edges` tables, FTS5 expansion (`digests`, `beliefs`, `notes`), `touch()` wiring, `reflection.py` fix, unified `privacy_registry` forget + raw-DB verification, optional Hub Memory Inspector hooks, optional `model2vec` / int8 MiniLM spike. | L | P8-R1 approval | Choose whether to include `nikki/knowledge/` Project Brain in P8-R2 or defer; decide on `model2vec` optional extra & memory encryption policy |
| **P8-R3** | Context-Aware Reasoning | `IMP-03`: token-budgeted context composer, structured session state card (no mid-prompt `system`), persistent threads & reference ring, `brain_bench.py` across installed local models, dynamic `max_loaded_models` & wired `evict()`/`unload_model()`, HTTP pooling, `<think>` stripping, Ollama JSON schema mode, `local_llm_server` Content-Length cap, `install_ollama` SHA-256 verification. | M–L | P8-R2 (or P8-R2.0) | Confirm default local model change *only after* `brain_bench.py` numbers |
| **P8-R4** | Adaptive Personalization | `IMP-04`: extract pure recency/trend helpers from `interview.py` -> `mind/adaptation.py`, bounded local user-style model + Hub view/reset, runtime enforcement of existing preferences (`reply_language`, `explanation_level`, etc.) + `state.situation.project` scoping, `day_plan` duration calibration, `profile.py` `mtime` reload, `goals.PLAY` fix, persistent `EmotionEngine` baseline/needs. | M | P8-R2, P8-R3 | Confirm which implicit signals may update style defaults |
| **P8-R5** | Proactive Intelligence | `IMP-05`: fix `propose_logged()` quiet hours + `not_shown` cooldown + double proactive LLM call, pure-NumPy Discounted LinUCB ranker (`send_now`/`defer`/`suppress`), wire `GoalStore.due_for_review()`, confirm-gated LLM fallback for complex reminder expressions, deduplicate `character_brain` vs `SpeechArbiter`. | M | P8-R3, P8-R4 | Confirm exploration rate & default silence floor |
| **P8-R6** | Multimodal Intelligence | `IMP-06`: unify `Situation` multimodal envelope, **Silero VAD ONNX** gating in `ClauseStreamListener`/STT, opt-in **`openWakeWord`** pack replacing cloud-looping `WakeWordMonitor` (fixing dual-mic bug), optional in-process **WinRT OCR** bindings, fix `ProactiveVisionMonitor` live toggle + `gestures.py` bugs + affine/head-pose gaze calibration, document/verify local Ollama VLM (`gemma3:4b`/`qwen2.5-vl:3b`). | L | P8-R2.0 | **Owner choice (from P5-R8):** `openWakeWord` vs `sherpa-onnx` for wake word; approve optional `winrt` / `silero-vad` assets; confirm `Moonshine` spike priority |
| **P8-R7** | Self-Evaluation and Continuous Improvement | `IMP-07`: fix `verifier.py`/`nuace.py`/`user_browser.py` false positives, Reflexion-lite failure buffer, cycle & semantic loop breaker, **activate `workflow_store.py`** verified replay (always approval-gated), deterministic grounding checks in `ReplyGuard`, Unicode/`"yes"` fixes in `dialogue_quality.py`, unify fragmented tool/permission registries, ONNX migration plan for `dialogue_classifier` (stays `off` until human-reviewed eval gates pass). | M–L | P8-R3 | Approve human review of 146 eval rows before any classifier activation; decide on `office`/`comms` default registration |
| **P8-R8** | Integration, Reliability and Performance Validation | `IMP-08`: expanded stage latency metrics (p50/p95/p99), `/v1/brain/status` + `/v1/metrics`, reproducible offline `scripts/p8_eval.py` benchmark suite, resolve Phase 7 leftover (`NIKKI_RESOURCE_MONITOR_INTERVAL_S` + baseline triage of failing tests), 4–8h soak test, 4/8/16/32 GB profile & clean-install Windows validation, final Phase 8 Go/No-Go report. | M | P8-R2..R7 | Final Phase 8 acceptance & release sign-off |

*(Deferred post-Phase-8 / separate tracks: QLoRA fine-tuning of a <=3B router after 500+ reviewed real examples, Linux/macOS CUA driver spike, Authenticode signing / public-history `H-1b` remediation already tracked in Phase 7.)*

---

## 8. Dependencies and Hardware Requirements

### 8.1 Dependency Strategy (No Heavy Core Additions)

| Dependency | Status | License | Size / Impact | Purpose |
|---|---|---|---|---|
| `sqlite3` (FTS5), `ast`, `json`, `re`, `threading`, `ctypes` | Stdlib (existing) | PSF | 0 MB | DB, bi-temporal graph, Project Brain AST, diagnostics |
| `numpy==1.26.4` | **Required (existing)** | BSD-3 | 0 MB extra | RRF/vector cosine, LinUCB bandit, gaze affine fit |
| `onnxruntime==1.31.1` + `tokenizers==0.22.2` | **Required (existing)** | MIT / Apache-2.0 | 0 MB extra | Kokoro, MiniLM, Silero VAD, future ONNX classifier |
| `all-MiniLM-L6-v2` ONNX (`fp32` cached / `int8` opt.) | Optional asset (existing) | Apache-2.0 | ~87 MB (fp32) / ~23 MB (int8) | Neural memory recall & loop-similarity checks |
| `silero-vad` ONNX asset | **Proposed optional asset** | MIT | ~2 MB | Neural VAD gating for STT / `ClauseStreamListener` |
| `openwakeword` (`[wake-word]` extra) | **Proposed optional extra** | Apache-2.0 | ~20–60 MB | Local wake-word detection replacing cloud STT loop |
| `model2vec` (`potion-base-8M` opt.) | **Proposed optional spike** | MIT / Apache-2.0 | ~15 MB wheel + ~8–32 MB model | Ultra-low-RAM static embeddings (`low` profile) |
| `winrt-Windows.Media.Ocr` | **Proposed optional wheel (Win)** | MIT | ~2 MB | In-process OCR avoiding PowerShell subprocess spawn |
| `joblib` / `scikit-learn` | **Remove from shadow path** | BSD-3 | Currently unlisted! | Replace with ONNX Runtime if classifier revived |
| `litert-lm-api` / Ollama | Optional (existing) | Apache-2.0 / MIT | External / optional extra | Local LLM (`gemma4-e2b`, `qwen2.5:3b/7b`, `phi4-mini`, `gemma3:4b`) |
| `mediapipe`, `ultralytics`, `omnivoice`, `torch` | Optional extras (existing) | Various | Heavy (never bundled) | Gestures, YOLO UI fallback, GPU TTS |
| **Qdrant / Neo4j / Docker / LangChain / OmniParser v2** | **REJECTED** | — | — | Bloat, Docker, or AGPL-3.0 conflict |

> **Existing Licensing Caveat:** Public MIT Windows installers must continue excluding GPL-3.0 `phonemizer` + `espeakng-loader` (`THIRD_PARTY_NOTICES.md:45-52`). Evaluating a permissive G2P alternative (e.g., Apache/MIT phoneme dict fallback) for Kokoro is a worthwhile optional future spike, though out of scope for core P8.

### 8.2 Hardware Compatibility Matrix (Preserving Nikki's Performance Goals)

| Tier | Profile (`resources.py`) | Expected Phase 8 Footprint | Enabled Intelligence Stack | Unsupported / Deferred |
|---|---|---|---|---|
| **2 GB RAM** | `low` (`tiny_machine`) | Exceeds budget with Kokoro + 3D (`907 MB` peak RSS measured in P6-R4) | **Still unsupported** per P6/P7 unless stripped to 2D + SAPI + no local ML | Kokoro, local LLM, Whisper, browser agent |
| **4 GB RAM (Min)** | `low` (`tiny_machine`) | Target `<350–500 MB` RSS (2D + SAPI + SQLite) | FTS5 + RRF + temporal decay, bi-temporal graph, rule/style personalization, LinUCB bandit, workflow replay, cloud-optional LLM, Google/tiny Whisper | Resident MiniLM (`fp32`), local LLM, VLM, gestures |
| **8 GB RAM (Entry)** | `low` | Target `<600–850 MB` RSS (idle-unloaded Kokoro) | All 4 GB features + Kokoro CPU (idle unload), Silero VAD, `openWakeWord` (opt-in), Model2Vec or int8 MiniLM (opt-in), in-process WinRT OCR | Concurrent local LLMs, local VLM, 7B router |
| **16 GB RAM (Rec.)** | `balanced` | Core `<1 GB` RSS + optional local SLM `2.5–4.5 GB` | Full memory/recall/MiniLM + local Whisper `base.en` + single small Ollama/LiteRT model (`gemma4-e2b` / `qwen2.5:3b` / `phi4-mini`) + gestures on demand | Two simultaneous 7B+ models |
| **32 GB + ≥6–8 GB VRAM** | `high` | Core `<1 GB` RSS + up to 2 small models within live VRAM | All balanced features + CUDA Whisper + live-gated `max_loaded_models=2` (e.g. chat + router) + optional local VLM (`gemma3:4b` / `qwen2.5-vl:3b`) | Full SFT / concurrent 14B + VLM + OmniVoice |

*(Windows 10/11 64-bit remains primary target; zero mandatory Docker, zero mandatory GPU, zero new persistent background processes.)*

---

## 9. Security and Privacy Considerations

1. **Close Active Vulnerabilities First (`IMP-01`):**
   - Align `OutputSanitizer.neutralize_tool_markup()` with every call format parsed by `planner._extract_embedded_tool_calls()` (`DEF-03`).
   - Quarantine/rewire `computer_use_agent.py` so no script executes actions outside `gateway.run_action` + `ApprovalBroker` (`DEF-04`).
   - Apply `ui_policy.visible_name()` scrubbing inside `desktop_scene.for_model()` (`DEF-05`).
   - Fix `install_ollama()` SHA-256 verification and `local_llm_server.py` `Content-Length` cap (`DEF-12`).
   - Replace `joblib.load()` pickle in `dialogue_classifier_shadow.py` with ONNX Runtime before any wider use.
   - Fix `egress_proxy.py` (port allowlist `80/443`, strict loopback peer check), `browser_session.py` (`_SECRET_FILE_RE` full-path check + no silent Docker->local fallback), and `net_guard.py` / `permissions.py` DNS fail-closed option.
2. **True Privacy Controls for Intelligent Memory:**
   - Central `privacy_registry` guaranteeing `FORGET_ALL`, `FORGET_TODAY`, and `forget_everywhere()` erase *every* store (incl. `habits`, `beliefs`, `digests`, `work_state`, `learning`, `roadmaps`, `user_goals`, `proactive_bandit`, `entity_edges`, `user_model`, `threads`, `references`, FTS5, WAL checkpoint, `VACUUM`, `secure_delete`).
   - Extend `redact.sensitive_kind()` / `redact_sensitive()` to `episodic_memory`, `session_journal.data`, `beliefs`, `digests`, `user_goals`, `work_state`, and in-RAM `conversation.py` turns.
   - Explicitly document that `data/nikki.db` and JSON stores are **unencrypted at rest** under per-user Windows ACLs (`%LOCALAPPDATA%\Nikki\data`); secrets/API keys/HMAC keys/Windows browser storage state remain DPAPI-encrypted (`nikki/core/keystore.py`). Full at-rest DB encryption remains an opt-in future evaluation item (DPAPI field-level encryption recommended over SQLCipher for Windows wheel/packaging stability).
3. **Personalization & Learning Boundaries:**
   - Bandits, style models, and workflow replay **cannot** lower risk tiers, modify `permissions.json`, disable `ApprovalBroker`, or broaden `NIKKI_UI_APPS`/`allowed_folders`.
   - Default STT privacy note: default `google` backend sends spoken audio off-device; local `openWakeWord` + `Silero VAD` + `faster-whisper` must be clearly exposed as the 100%-offline privacy preset in Hub/Onboarding.
   - Inferred facts (`reflection.py`, `beliefs.py`, `user_model`) remain **clearly labeled as inferred** and user-editable/deletable — never silently promoted to hard truths.
4. **Prompt-Injection & Data-Exfiltration Hygiene:**
   - All web/file/OCR/UIA outputs stay wrapped in `<tool_output untrusted="true">`, truncated, redacted, and stripped of all tool-call syntax variants.
   - `NIKKI_AGENT_CLOUD_ESCALATE` stays `false` by default; external cloud LLM use remains explicitly opt-in.
5. **Licensing Compliance:**
   - MIT core compatibility maintained; **AGPL-3.0 (`OmniParser v2`) rejected**; GPL-3.0 (`phonemizer`/`espeakng-loader`) remains excluded from public MIT Windows installers.

---

## 10. Testing and Acceptance Criteria

### 10.1 Required Test Layers Across Phase 8

| Layer | Coverage Target |
|---|---|
| **Unit & Contract Tests** | Every DEF fix; RRF/decay math & 2-char tokenization; bi-temporal entity queries; token-budget priority invariants; style-drift bounds; LinUCB math & `not_shown` exclusion; Silero VAD & dual-mic exclusivity; affine gaze fit; cycle-loop (`A→B→A→B`) termination; workflow replay permission gates; single-registry parity. |
| **Privacy & Security Tests** | Raw-byte SQLite/WAL/JSON deletion tests across *every* registered store; sanitizer fuzz suite matching *all* `planner.py` embedded call formats; `desktop_scene.for_model()` secret scrubbing; credential blocking across episodic/journal/belief stores; zero `gateway` bypass assertions. |
| **Offline Intelligence Eval (`scripts/p8_eval.py`)** | Fixed, uncontaminated fixtures: recall Precision@K/MRR/NDCG (exact ID + acronym + paraphrase + historical), routing accuracy & **0 false actions**, multi-turn coreference & restart continuity, grounded-reply hallucination rate, bandit simulated acceptance uplift vs static cooldown, dialogue-quality Unicode checks. |
| **Performance & Reliability** | Startup imports (`0/13` heavy modules preserved), startup shown `<10s`, post-ready UI lag p95 `<100ms`, idle RSS within tier budgets (Section 8.2), `<5%` RSS drift across 4–8h soak test, Kokoro unload release `>=80%`, `ruff check` clean, `test_every_intent.py` 100% pass, full `pytest` suite regression-free (plus triage of Phase 7's 25 pre-existing failures). |

### 10.2 Phase 8 Exit Acceptance Criteria (Proposed)
- **Zero open CRITICAL/HIGH security or privacy regressions** (DEF-01 through DEF-12 resolved and covered by regression tests).
- **100% privacy-deletion completeness:** `"forget about X"` and `"forget everything"` leave zero raw-byte occurrences across all registered stores.
- **Measurable intelligence gains vs. P8-R1 baseline** on `p8_eval.py` (higher recall MRR/NDCG, fewer dropped commands on router timeout, lower proactive dismissal rate or higher acceptance rate in simulation, `0` false-positive `VERIFIED` verdicts).
- **Zero mandatory new heavy dependencies, zero Docker requirement, zero new always-on background daemons.**
- **Local-first & offline resilience verified:** Core memory, recall, bandit timing, workflow replay, Silero VAD, and WinRT OCR operate offline with `HF_HUB_OFFLINE=1`.
- **No performance regression** vs. P6-R4/P7 baselines on `low`, `balanced`, and `high` profiles.

---

## 11. Risks and Mitigation

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| **Low-RAM regressions (4–8 GB PCs)** from MiniLM, local VLM, or concurrent LLMs | Medium | High | Strict `ExecutionProfile` gating, lazy loading, idle unload, opt-in extras/assets, measure RSS delta per PR in `p8_eval.py`. |
| **Small local models ignoring JSON/tool formats or oscillating** | High | Medium | Deterministic tool shortlisting, Ollama schema `format` mode where supported, Reflexion-lite failure buffer, cycle loop breaker, hard retry caps (2–3), fallback to deterministic rules. |
| **Unintended creepy/over-eager personalization or proactive spam** | Medium | Medium | Hard `SpeechArbiter` gates cannot be learned away; style drift bounded & resettable; bandit cold-start falls back to conservative heuristics; Hub shows & lets users reset learned preferences/memories. |
| **Schema migration risk on live user `nikki.db`** | Low | High | Strictly additive migrations via `db.py` (`_snapshot_before_migrations` + `repair_missing_columns` + `db_recovery.py` startup probe). Test upgrade against copied v4.2.2 snapshot. |
| **Dual-model VRAM exhaustion / thermal throttling on 8 GB laptops** | High | Medium | `max_loaded_models=2` gated on *live* `nvidia-smi` free VRAM (never static RAM tier alone); keep `OLLAMA_NUM_PARALLEL=1`; gracefully evict/serialize on OOM or timeout. |
| **Scope creep into fine-tuning, new frameworks, or Phase 7 overlap** | Medium | Medium | Explicit declined-options list (§6.4); strict stop-gates after each `P8-R*` milestone; keep Phase 7 signing/CI/uncommitted files isolated. |
| **Public/MIT license contamination** | Low | High | Reject AGPL-3.0 (`OmniParser v2`); keep GPL-3.0 `espeakng-loader`/`phonemizer` out of public Windows installers; license-check every optional asset before download. |
| **Dirty working tree / Phase 7 baseline drift** | High | Medium | Coordinate commit/branch boundary for existing Phase 7 uncommitted changes *before* starting P8-R2 implementation; fix `NIKKI_RESOURCE_MONITOR_INTERVAL_S` registration in `settings.py` (noted in P7-R3-05). |

---

## 12. Final Recommendations

1. **Commit to evolutionary, local-first hardening — NOT a rewrite.** Nikki's architecture (`db.py`, `recall.py`, `gateway.py`, `orchestrator.py`, `speech_arbiter.py`, `resources.py`, `workflow_store.py`) is fundamentally well-designed and already ahead of most desktop companion projects.
2. **Start Phase 8 with `P8-R2.0` (`IMP-01`: DEF-01 through DEF-12) before building new AI layers.** Fixing the inverted 22s timeout floor, swallowed commands on `verify_choice` error, `OutputSanitizer` bypass, raw `desktop_scene`, `/v1/chat` bypass, privacy deletion gaps, wake-word cloud loop, and false-positive verifications delivers immediate, massive gains in perceived intelligence, speed, and trust at near-zero risk and zero RAM cost.
3. **Prioritize high-ROI, zero-dependency wins next:**
   - RRF + adaptive decay + vector backfill + bi-temporal entity tables in `data/nikki.db` (`P8-R2`).
   - Token-budgeted context + structured session state + `brain_bench.py` empirical model selection + wired eviction (`P8-R3`).
   - Pure-NumPy Discounted LinUCB proactive timing under `SpeechArbiter` (`P8-R5`).
   - Activating `workflow_store.py` + Reflexion-lite failure buffer + cycle loop breaker (`P8-R7`).
4. **Keep heavy/experimental items strictly optional and gated by measurement:**
   - `openWakeWord` vs `sherpa-onnx` (awaiting owner choice from P5-R8).
   - `model2vec` static embeddings for `low` profile (<8 GB).
   - In-process `winrt` OCR & `Silero VAD` ONNX (~2 MB).
   - Local VLM (`gemma3:4b`/`qwen2.5-vl:3b` via Ollama) on `balanced+`/`high` hosts.
   - `dialogue_classifier` (ONNX migration + human review of 146 eval rows) and QLoRA router fine-tuning (500+ reviewed real utterances).
5. **Do not start P8-R2 until:**
   - The owner explicitly approves this `P8-R1` audit and roadmap (including open decisions in §7), and
   - Existing uncommitted Phase 7 changes on `ci/p6-install-test` are resolved/checkpointed separately so Phase 8 diffs stay cleanly auditable.

---

*End of P8-R1 Architecture Audit and Research. No application source code was modified, no dependencies were installed, and no P8-R2+ work has been started. Awaiting explicit user approval to proceed.*
