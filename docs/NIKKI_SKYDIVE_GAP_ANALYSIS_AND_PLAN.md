# Nikki → Skydive Gap Analysis & Phased Implementation Plan

- **Date:** 2026-12-15
- **Target Specification:** Skydive-like AI Computer Control Assistant (12 capabilities, 8-step `Listen → Observe → Reason → Plan → Execute → Verify → Recover → Report` loop, 4 real-world workflows, 10-item safety/permission matrix + audit logs, Section 5 runtime stack)
- **Evidence Base:** Read-only code audits across Control & Execution (`nikki/agent/`, `nikki/automation/`, `nikki/ai/`), Browser/Safety/Infra/Stack (`nikki/agent/`, `nikki/api/`, `nikki/core/`, `infrastructure/`), Perception/Voice/Memory/UI (`nikki/perception/`, `nikki/interaction/`, `nikki/mind/`, `nikki/ui/`), plus `docs/` (29 files) and `tests/` (359 Python test files).

---

## 1. Executive Summary & Architectural Decision

### 1.1 Executive Summary

Nikki is **not starting from zero**. Roughly 65–70% of the Skydive computer-control surface already exists inside a tested Python 3.11 + PySide6 + SQLite + stdio MCP codebase, including:
- An action-scoped, hash-bound, single-use, expiring `ApprovalBroker` (`nikki/agent/approvals.py`) with voice + Qt presenters.
- A deterministic `policy.classify` matrix (`nikki/agent/policy.py`, `nikki/agent/policy_file.py`) and HMAC-chained `AuditLog` (`nikki/core/audit.py`) backed by SQLite WAL (`data/nikki.db`).
- A visible Playwright agent browser (`nikki/agent/browser_session.py` `AgentBrowser`) with DOM ref snapshots, `EgressProxy` + `net_guard` SSRF protection, injection sanitization, and an opt-in Docker Playwright/SearXNG stack (`infrastructure/docker/docker-compose.yml`).
- An AI-first local router (`nikki/ai/request_router.py`), multi-step `everyday.run_steps` (<=3 steps), and `TaskRunner` (`nikki/agent/task_runner.py`) with pause/resume/cancel/steer/emergency stop (`control.stop_everything`, `Ctrl+Alt+Shift+X`).

However, **critical Priority 1 gaps prevent Nikki from operating as a general, reliable Skydive-class computer-use assistant**:
1. **Desktop & Hybrid Control Loop Blindness:** `TaskRunner` auto-observes browser DOM snapshots, but `WindowsAdapter` (`nikki/agent/adapters.py`) has no `snapshot()` or `screenshot()` method. The runner never auto-observes desktop state, creates no upfront multi-step plan (`_save_plan` only records retrospective history), lacks coordinate/visual mouse fallback when Windows UI Automation (UIA) fails (e.g., Electron/VS Code buffers, custom controls), and hardcodes `verified: True` on `app_hotkey` / `app_send_keys` (`nikki/agent/apps.py`).
2. **Developer & File Creation Blind Spots:** Nikki has no `write_file`/`edit_file` tool and no general `shell_exec` tool capturing stdout/stderr/exit codes (`dev_tools_server.py` only runs `pytest`; `window_controller.execute_in_terminal` types blindly). `everyday.py` checks `intent == "FILE_TIDY"`, which is never registered in `REGISTRY`.
3. **Browser Edge Cases & Adapter Asymmetry:** `TaskRunner._vision_hint_for` only feeds a 180-token text hint from cloud `llm.query_vision` (no multimodal image turns or coordinate fallback for canvas/cross-origin iframes). `UserBrowserAdapter` (`nikki/agent/user_browser.py`) exposes only 7 `mybrowser_*` tools (missing scroll, select, hover, wait, screenshot, tab new/close, downloads/uploads). Docker browser mode (`NIKKI_AGENT_BROWSER=docker`) bypasses `EgressProxy` and has no user-takeover viewport.
4. **Unwired Control-Plane API & Split Persistence:** `nikki/api/app.py` (`create_app`, `LocalAPIServer`) implements FastAPI + SSE, but is **never instantiated or started** in `main.py`, `nikki/main.py`, or `nikki/ui/*` (and `/v1/memory/search` imports non-existent `SemanticMemory` instead of `SemanticMemoryStore`). Meanwhile, perception relies on `PIL.ImageGrab` and per-call `powershell.exe` WinRT OCR spawns, and AI/mind memory remains fragmented across JSON/JSONL files outside `data/nikki.db`.

---

### 1.2 Current Stack vs Skydive Section 5 Target Stack

| Layer | Nikki Current State (Verified) | Skydive Section 5 Target | Concrete Delta & Tradeoff |
|---|---|---|---|
| **Desktop Shell & UI** | Python 3.11 + `PySide6==6.8.1` (Qt Widgets + QML/QtQuick3D bubble & Hub), PyInstaller (`packaging/nikki.spec`, `nikki_slim.spec`) + Inno/MSIX | Electron + React + TypeScript | Rewriting 16k+ lines of PySide6 UI + QML 3D avatar into Electron+React duplicates runtimes, adds ~200–350 MB Chromium/Node overhead on 8 GB target machines, and requires bridging every Python-native hook. |
| **Backend & IPC** | Single Python process + loopback `FastAPI==0.141.1` / `Uvicorn==0.52.3` (`nikki/api/app.py`, **unwired**, SSE `/v1/events` only, bearer auth) | FastAPI + WebSocket | FastAPI is already in `requirements.txt` and `nikki/api/app.py`. Missing: wiring startup into `nikki/main.py`, fixing `/v1/events` + `/v1/memory/*`, and adding bidirectional WebSocket `/v1/ws` for live frames, streaming steps, and mid-task control. |
| **Screen Capture & Perception** | `PIL.ImageGrab.grab` (`proactive_vision.py`), `mss` (video recording only in `system_control.py`), `powershell.exe` WinRT OCR (`perception/ocr.py`), `uiautomation` COM helper (`automation/ui_automation.py`), cloud-only `llm.query_vision` | Windows Graphics Capture (WGC) + fast OCR + UI tree + vision | `ImageGrab` fails on hardware-accelerated/protected surfaces and adds latency; spawning `powershell.exe` per OCR call takes up to 10 s and drops bounding boxes; UIA returns flat text rather than a coordinate-mapped tree. |
| **Browser Automation** | Python `playwright==1.65.2` (`AgentBrowser` stdio MCP + `EgressProxy` + `net_guard`), optional `UserBrowserAdapter` (`@playwright/mcp@0.0.86` extension, 7 tools), optional Docker Playwright `v1.65.2-noble` | Playwright + DOM + visual fallback + authenticated/isolated modes | Core isolated Playwright is strong. Missing: coordinate/Set-of-Mark visual click fallback, full `UserBrowserAdapter` tool parity, and `EgressProxy`/takeover parity in Docker mode. |
| **Persistence & Memory** | SQLite WAL `data/nikki.db` (`agent_tasks`, `agent_action_events`, `action_approvals`, `audit_log`) + ~30 JSON/JSONL files (`nikki/ai/*`, `nikki/mind/*`), optional in-memory MiniLM ONNX/CRC32 hash recall (`NIKKI_EMBED_RECALL=false`) | Postgres + pgvector + Redis | Running PostgreSQL + Redis daemons on a single-user 8 GB CPU laptop adds unnecessary ops/RAM cost (`NIKKI_COMPUTER_CONTROL_V1_REVIEW.md` E1). Consolidating AI/mind stores into SQLite (`data/nikki.db`) + `sqlite-vec`/vector index achieves the same semantics in-process. |
| **Execution & Sandbox** | Native Windows host execution; `mcp==2.3.0` stdio subprocesses (`windows_automation`, `dev_tools`, `browser_automation`, `agent_browser`, `user_browser`); Docker Compose only for `nikki-browser` & `nikki-search` | Linux Docker sandbox + MCP/API integrations | No general sandboxed container for untrusted code/dev execution; MCP client lacks HTTP/SSE remote transport; no email/SaaS/package-install tools. |
| **Local / Cloud AI** | Ollama (`smollm2:360m-instruct-q8_0`, `qwen2.5:7b/3b/1.5b`) + LiteRT-LM (`gemma4-e2b`/`e4b`) + OpenAI-compat cloud `llm.py` | Hybrid Cloud + Local LLM | Good foundation, though `docs/AGENT_MEASUREMENTS.md` proves 1.5B–3B local models fail the 4-action checkout fixture on CPU; cloud escalation (`NIKKI_AGENT_CLOUD_ESCALATE`) or 7B+/cloud models are needed for complex multi-step UI plans. |

### 1.3 Architectural Decision: Phased Evolution over Full Rewrite

**Recommendation: Evolve the Python core + PySide6 UI + SQLite WAL spine, while elevating `nikki/api/app.py` (FastAPI + WebSocket) into a live local control-plane seam.**

1. **Why NOT rewrite into Electron + React + Postgres + Redis now:**
   - **Sunk verified investment:** Nikki already has 359 test files, DPAPI secret storage, HMAC-chained audit logs, hash-bound single-use approvals, `EgressProxy` DNS-rebinding guards, faster-whisper STT, Kokoro ONNX TTS, QML 3D avatar lip-sync, and Win32/UIA automation. Rebuilding this in TypeScript/Node + separate Python workers splits policy enforcement across runtimes and re-introduces the exact vulnerabilities noted in `NIKKI_COMPUTER_CONTROL_V1_REVIEW.md`.
   - **8 GB CPU-only budget:** Keeping one core Python/PySide6 process + SQLite WAL leaves headroom for Ollama (`1.4–2.5 GB`) and Chromium (`300–600 MB`). Adding Electron + PostgreSQL + Redis breaks the <=3.5 GB peak budget (`NIKKI_COMPUTER_AGENT_PLAN.md` D1/D2).
2. **How we close the Section 5 gap via phased evolution:**
   - **Wire and extend `LocalAPIServer` (`nikki/api/app.py`):** Start it automatically inside `nikki/main.py` (behind loopback + bearer token) and add `/v1/ws` WebSocket streaming. This gives any future web/React/Electron/Tauri frontend a clean contract without blocking Priority 1 control-loop work.
   - **Consolidate SQLite (`data/nikki.db`) instead of Postgres:** Migrate `nikki/ai/*` and `nikki/mind/*` JSON stores behind their store interfaces (B2) with vector embeddings in SQLite.
   - **Keep explicit re-evaluation triggers:** Only adopt **Electron/Tauri + React** (over `/v1/ws`) if multi-pane workspace UI/cross-platform desktop parity outgrows Qt; only adopt **Postgres/pgvector** if multi-device sync or >50k semantic memories require server indexing; only adopt **Redis** if parallel background task queues replace sequential `TaskRunner`.

---

## 2. Complete Gap Matrix

### 2.1 The 12 Core Capabilities

| # | Capability | Status | Exact Files & Symbols | Observed Behavior, Limits & Gaps |
|---|---|---|---|---|
| **1** | **Mouse control** *(move, click, double-click, drag, scroll)* | **Partial / Fragile** *(Missing for autonomous agent)* | `nikki/agent/adapters.py` (`LOCAL_SCHEMAS`), `nikki/automation/ui_automation.py` (`click_control`), `nikki/perception/gestures.py` (`_OsMouse`), `nikki/perception/hand_play.py`, `nikki/automation/web_actions.py:380`, `nikki/agent/browser_session.py` (`click`, `hover`, `scroll`) | `LOCAL_SCHEMAS` and `planner.TOOL_DEFINITIONS` expose **zero** coordinate `move`/`click(x,y)`/`double_click`/`right_click`/`drag` tools. Desktop clicking is UIA-only (`ui_automation.py:6`: *"never by moving the mouse"*). `pyautogui` primitives exist only in camera/hand gesture control (`_OsMouse`) and `web_actions` scroll. Browser supports ref-based `click`/`hover`/`scroll`, but no `double_click`, `right_click`, or `drag`. |
| **2** | **Keyboard control** *(type, shortcuts, combos)* | **Implemented** *(with fragility)* | `nikki/automation/ui_automation.py:632` (`type_into_control`), `nikki/interaction/system_control.py` (`send_hotkey`, `send_keys_to_target`), `nikki/agent/apps.py:332,342` (`app_hotkey`, `app_send_keys`), `nikki/agent/adapters.py:38,134` | UIA uses `ValuePattern.SetValue` (refuses password/read-only/non-empty without `replace=True`, fails on Electron editors lacking `ValuePattern`). Raw keystrokes/combos work via `app_hotkey` & `app_send_keys`. **Limits:** `LOCAL_SCHEMAS["app_send_keys"]` omits `press_enter` parameter (`adapters.py:134` vs `apps.py:342`); `pyautogui.write` is ASCII-only; `app_hotkey`/`app_send_keys` hardcode `verified: True` without post-input check; `browser_press` allows only 10 single keys (no combos). |
| **3** | **Application control** *(open, operate, switch, UIA vs PyAutoGUI)* | **Partial / Fragile** | `nikki/automation/app_launcher.py`, `nikki/perception/win32_windows.py` (`list_windows`, `find_windows`, `focus_window`, `snap_window`), `nikki/automation/window_controller.py`, `nikki/automation/ui_automation.py`, `nikki/agent/apps.py` (`app_open`, `app_focus`, `app_close`, `app_controls`, `app_click`, `app_type`, `app_inspect`, `window_manage`) | Open/focus/close/minimize/maximize/snap work reliably on Windows (`cross-platform` open in `65ea240`, window ops Windows-only). Operating inside apps relies exclusively on UIA (`ui_automation.py` COM-thread `_Helper` with 6s/8s timeouts and Electron warmup). Voice/planner `ui_intents` default off (`NIKKI_UI_AUTOMATION=false`), while `TaskRunner` bypasses that env flag and uses `AgentPolicy.desktop_needs_approval=True`. **Critical gap:** No PyAutoGUI/coordinate/vision fallback when UIA fails or controls lack names/patterns. |
| **4** | **Browser control** *(Playwright + DOM vs visual fallback, search, browse, forms, tabs, user vs isolated)* | **Implemented** *(isolated DOM)* / **Partial / Fragile** *(visual fallback, user browser, Docker)* | `nikki/agent/browser_session.py` (`AgentBrowser`), `nikki/agent/page_scripts.py` (`SNAPSHOT_JS`, `FINGERPRINT_JS`, `READ_JS`, `GUARD_JS`, `LINKS_JS`, `MEDIA_JS`), `nikki/core/mcp/servers/agent_browser_server.py`, `nikki/agent/search.py`, `nikki/agent/user_browser.py` (`UserBrowserAdapter`), `nikki/agent/egress_proxy.py`, `nikki/agent/net_guard.py`, `nikki/agent/task_runner.py:748` | Isolated `.browser_profile-agent` (Edge/Chromium) handles open, search (DDG/Brave/SearXNG), snapshot (open shadow roots + same-origin iframes, `MAX_ITEMS=120`, `SNAPSHOT_CHAR_CAP=4800`), read, fill, select, press, scroll, hover, wait, download (`NikkiDownloads`), upload (50 MB cap, no secrets), tabs (cap 5), `EgressProxy` + `net_guard` SSRF block. **Gaps:** (a) `_vision_hint_for` triggers only on `ref_count<=1` or `action_misses>=2` using cloud `query_vision` text hints—no multimodal screenshot turns and no coordinate click/type fallback for canvas/cross-origin iframes; (b) `UserBrowserAdapter` (`NIKKI_USER_BROWSER=extension`) only exposes 7 tools (missing scroll, select, hover, wait, screenshot, tab new/close, downloads/uploads); (c) Docker browser (`NIKKI_AGENT_BROWSER=docker`) is headless-only and bypasses `EgressProxy` (host DNS check risk). |
| **5** | **File management** *(create, edit, move, organize)* | **Partial / Fragile** | `nikki/agent/files.py` (`move_file`, `find_files`, `copy_file`, `move_any`, `rename_file`, `recycle_file`, `undo_last`), `nikki/agent/skills/files_tidy.py`, `nikki/automation/file_goal.py`, `nikki/core/mcp/servers/windows_automation_server.py` (`organize_downloads`, `search_files`, `read_file`, `create_folder_backup`) | Find, copy, move, rename, organize, and Recycle-Bin delete (with `file_undo.json` undo) work inside `allowed_folders` (`Downloads`, `Documents`, `Desktop`), blocking `EXECUTABLE_EXTS`. **Missing:** No `write_file`, `create_file`, or `edit_file` tool anywhere (`_create_project` only `mkdir`s). **Wiring bug:** `everyday.py:296` checks `intent == "FILE_TIDY"`, which is never registered in `REGISTRY` (`files_tidy` runs only via `_rescue_file` or direct skill calls). |
| **6** | **Task execution** *(independent multi-step tasks)* | **Implemented** *(browser/research)* / **Partial / Fragile** *(desktop/hybrid)* | `nikki/agent/task_runner.py` (`TaskRunner`), `nikki/agent/skills/research.py`, `nikki/agent/everyday.py` (`run_steps`), `nikki/ai/planner.py` (`AIPlanner.plan_and_run`), `nikki/ai/request_router.py` | `TaskRunner` runs 1 active background task (+ queue up to 3 in `control.py`), enforces budgets (`8` local / `30` cloud steps, `600s` cap), pause/resume/cancel/steer, and SQLite state persistence (`_save_plan` for `resume_task`). `everyday.run_steps` runs <=3 chained steps; `AIPlanner` runs <=5 steps. **Limits:** Desktop multi-step tasks suffer from `8`-step local ceiling, strict per-action approvals, no upfront subgoal plan, and no auto-observation refresh; `1.5B–3B` CPU models fail multi-step forms (`AGENT_MEASUREMENTS.md`). |
| **7** | **Error recovery** *(detect failures, try alternatives)* | **Partial / Fragile** | `nikki/agent/task_runner.py` (`_escalate`, `_SAME_ACTION_LIMIT=3`, `model_misses`, `arg_retries`, `takeover_reason`), `nikki/agent/everyday.py` (`RETRY`, `dispatch_checked`, `_rescue`, `_escalate_workflow`), `nikki/agent/verifier.py`, `nikki/ai/planner.py:1604` | `TaskRunner` retries bad args/no-tool replies, prevents >3 identical repeats, escalates stuck local runs to cloud (`NIKKI_AGENT_CLOUD_ESCALATE`), and pauses for human takeover on CAPTCHA/login. `everyday` retries `RETRY` intents once and rescues failed book/file runs into `TaskRunner`. **Missing:** No UIA-to-coordinate/vision fallback, no shell exit-code error-recovery loop, no generalized rollback beyond `files.undo_last`, and `AIPlanner` lacks structured re-plan on step failure. |
| **8** | **Screen understanding** *(capture/WGC, OCR, vision, window detection, UI tree)* | **Partial / Fragile** | `nikki/perception/proactive_vision.py` (`_grab`, `capture_screen_jpeg`, `analyze_screen`, `ProactiveVisionMonitor`), `nikki/interaction/system_control.py` (`_grab_frame_mss`), `nikki/perception/ocr.py` (`ocr_image`, `ocr_jpeg`), `nikki/perception/win32_windows.py`, `nikki/perception/screen_inspector.py`, `nikki/ai/context.py` (`AppFocusSensor`), `nikki/ai/llm.py` (`query_vision`, `vision_available`) | Window/app detection is solid (`win32_windows.py`, `AppFocusSensor` 2s poll, DPI scaling in `dpi.py`). **Gaps:** (a) No Windows Graphics Capture (WGC) or DXcam—uses `PIL.ImageGrab` (`mss` only used for video recording); (b) OCR spawns `powershell.exe` per call (`_OCR_TIMEOUT_S=10.0`), returns flat text (`<=1200` chars) with **no bounding boxes/coordinates**; (c) Vision is cloud-only (`local_llm_server.py` rejects images) and `ProactiveVisionMonitor.check_once` checks `llm.available()` instead of `llm.vision_available()`; (d) `screen_inspector.py` outputs flat text summaries, not a structured UI tree with bounds/automation IDs. |
| **9** | **Voice interaction** *(STT + TTS, continuous conversation)* | **Implemented** *(turn-based)* / **Partial** *(always-on full-duplex)* | `nikki/interaction/stt.py`, `stt_filter.py`, `tts.py`, `kokoro_voice.py`, `light_voice.py`, `voice_delivery.py`, `follow_up.py`, `voice_interrupt.py` (`VoiceInterruptListener`), `talk_hotkey.py` (`ctrl+alt+n`), `nikki/ui/bubble.py` | Local `faster_whisper` STT + Google fallback, Kokoro-82M ONNX TTS + Windows SAPI + opt-in OmniVoice, emotion-synced `PerformancePlan` avatar lip-sync, 6s/7.5s follow-up windows (`MAX_FOLLOW_UPS=10`), and RMS echo-aware barge-in during TTS. **Limits:** No always-on wake-word/continuous ambient listening (requires tap, hotkey, or open Nikki question); batch utterance STT, not streaming full-duplex; spoken `"stop"` queues behind running `everyday` commands (`NIKKI_AI_FIRST_ROUTING_PLAN.md` H4). |
| **10** | **Live interaction & supervision** *(watch, guide, pause, interrupt, stop, history)* | **Implemented** *(web tasks)* / **Partial / Fragile** *(live stream, research/everyday supervision)* | `nikki/ui/ui_agent_tasks.py` (`AgentTasksPage`), `ui_task_chip.py` (`TaskChip`), `ui_agent_approval.py`, `ui_confirmation_dialog.py`, `ui_permissions_dialog.py`, `ui_debug_hud.py`, `nikki/agent/control.py` | `AgentTasksPage` + `TaskChip` show live steps, sources, queue, Pause/Resume/Stop/Take control, history (`store.list_tasks(30)`), file undo, and tamper-verified `AuditLog` (`verify_btn`). Global stop hotkey (`ctrl+alt+shift+x`), tray, Hub button, and `POST /v1/stop` work. **Gaps:** No live screen/browser frame stream in Hub; steering (`steer_edit`) is disabled during `research` (`can_steer`); `TaskChip` / `AgentTasksPage` don't stream unified live steps from `AIPlanner` or `everyday` except `TaskRunner` tasks; `LocalAPIServer` SSE/API is unwired at startup. |
| **11** | **Memory & Proactivity** *(preferences, workflows, proactive suggestions)* | **Partial / Fragile** *(JSON fragmentation, no workflow replay)* | `nikki/ai/memory.py` (`MemoryStore`), `semantic_memory.py` (`SemanticMemoryStore`), `episodic_memory.py`, `relationship_memory.py`, `session_journal.py`, `conversation.py`, `nikki/mind/recall.py`, `embed.py`, `embed_model.py`, `situation.py`, `triggers.py`, `suggestions.py`, `decide.py`, `nikki/companion/dev_watch.py` | Semantic, episodic, habit, relationship, and 14-day journal stores plus 8 proactive triggers (`triggers.py`) with 20m/per-kind restraint (`SuggestionLog`) work. **Gaps:** Zero Postgres/pgvector; all AI/mind stores remain in ~30 JSON/JSONL files outside `data/nikki.db` (`B2` unbuilt); `NIKKI_EMBED_RECALL` defaults off (`false`) and uses linear scans; habits only learn `(event, value, hour)` frequencies—no saved/re-runnable multi-step `workflows` (`B5` unbuilt); most proactive watchers default off. |
| **12** | **AI reasoning models & Tool/Sandbox integrations** *(Cloud+Local LLM, MCP/APIs, Docker)* | **Implemented** *(LLM + stdio MCP)* / **Partial / Fragile** *(Docker sandbox, SaaS/remote MCP)* | `nikki/ai/llm.py`, `router.py`, `ollama_manager.py`, `smol_brain.py`, `local_brain.py`, `local_llm_server.py`, `nikki/core/mcp/*`, `nikki/agent/docker_services.py`, `infrastructure/docker/docker-compose.yml` | Cloud OpenAI-compat failover (`_MODEL_COOLDOWN_S=60`), Ollama auto-setup + `OLLAMA_MAX_LOADED_MODELS=1` low-RAM guard, and LiteRT-LM (`gemma4`) local server all work. `mcp==2.3.0` manages 5 local stdio servers + `mcp_servers.json`. Docker Compose runs hardened non-root `nikki-browser` & `nikki-search` (SearXNG). **Gaps:** Local LLMs are text-only (no VLM); no native Anthropic/Gemini SDK adapters; MCP is stdio-only (no HTTP/SSE remote MCP); no general Linux execution sandbox for code/shell tasks; no SaaS/email/office APIs (`B3`/`B5`). |

---

### 2.2 The 8-Step Workflow Loop (`Listen → Observe → Reason → Plan → Execute → Verify → Recover → Report`)

| Loop Step | Status | Current Implementation (`file:symbol`) | Exact Gaps vs Skydive Continuous Cycle |
|---|---|---|---|
| **1. Listen** | **Implemented** | `nikki/automation/commands.py` (`handle`), `nikki/ai/request_router.py` (`route`), `nikki/agent/intents.py` (`AGENT_TASK`, `STOP_EVERYTHING`, `AGENT_*`), `nikki/interaction/stt.py`, `nikki/ui/ui_chat_bar.py`, `nikki/ui/ui_agent_tasks.py` | Triggered via tap/hotkey/UI chat/voice question follow-up; `POST /v1/tasks` & `/v1/chat` exist in `nikki/api/app.py` but `LocalAPIServer` is not started in `nikki/main.py`. |
| **2. Observe** | **Partial / Fragile** | `TaskRunner._run` (`browser.snapshot` auto-refresh + `_vision_hint_for`), `nikki/agent/apps.py` (`list_windows`, `app_controls`, `app_inspect` UIA+OCR), `nikki/perception/screen_inspector.py`, `nikki/ai/context.py` (`AppFocusSensor`) | Browser DOM auto-refreshes every step. **Desktop `WindowsAdapter` has NO `snapshot()` or `screenshot()`**, so `TaskRunner` runs blind unless the LLM explicitly calls `list_windows`/`app_controls`/`app_inspect`. `_vision_hint_for` is browser-only text hints; OCR lacks bounding boxes. |
| **3. Reason** | **Implemented** *(short)* / **Partial** *(long desktop)* | `nikki/ai/request_router.py` (`decide`, 3s budget), `nikki/ai/planner.py` (`AIPlanner.plan_and_run`, 5 steps), `nikki/agent/task_runner.py` (`PromptBudget`, 8 local / 30 cloud steps, 600s cap), `nikki/ai/router.py` (`endpoints_for`) | 1.5B–3B local models fail multi-step forms on CPU (`AGENT_MEASUREMENTS.md`); small context budgets (`400–520` tokens) truncate desktop/dev context; local models cannot inspect screenshots directly. |
| **4. Plan** | **Partial / Fragile** | `request_router.plan_all` + `_consolidate_runnable` (`everyday.MAX_STEPS=3`), `nikki/agent/skills/research.py` (`PLAN_PROMPT`), `TaskRunner._save_plan` (`task_runner.py:727`) | Only `research.py` plans upfront, and `request_router` batches <=3 steps. `TaskRunner` has **no upfront subgoal planner/re-planner** for `interactive`, `files`, or `apps` tasks (`_save_plan` only writes retrospective `completed_steps`/`last_url` for `resume_task`). |
| **5. Execute** | **Implemented** *(browser/files/UIA)* / **Partial** *(desktop/dev)* | `TaskRunner` -> `BrowserAdapter` / `UserBrowserAdapter` / `WindowsAdapter`, `everyday.run_steps` (`everyday.py:446`), `AIPlanner.execute_tool` (`planner.py:1157`) | `AIPlanner._map_tool_to_command` round-trips structured calls through regex text matching back into `REGISTRY`. `TaskRunner` cannot click by coordinates, edit files, or run captured shell commands. |
| **6. Verify** | **Implemented** *(browser/files/UIA)* / **Partial** *(hotkeys/everyday)* | `nikki/agent/verifier.py` (`Verifier.step`, `Verifier.task`, `same_site`, `page_signals`), `ui_automation._snapshot` + `_wait_for`, `everyday.verify` (`everyday.py:148`) | **False-verified gaps:** `apps.app_hotkey` & `apps.app_send_keys` (`apps.py:339,355`) hardcode `verified: True` without checking post-input state; `everyday.verify` only validates `OPEN_APP`, `PLAY_MUSIC`, `BOOK_SEARCH`, reminders/notes/todos, and volume (other intents pass if `res.ok is not False`). |
| **7. Recover** | **Partial / Fragile** | `TaskRunner` (`model_misses>=2`, `arg_retries>=2`, `_SAME_ACTION_LIMIT=3`, `_escalate` to cloud, CAPTCHA/login `takeover`), `everyday.dispatch_checked` (`RETRY`, `_escalate_workflow`) | **Missing:** No UIA-to-coordinate/vision fallback when controls aren't exposed; no shell/build stderr feedback loop; no rollback for non-file actions; `AIPlanner` caches `seen_calls` without structured re-plan. |
| **8. Report** | **Implemented** | `nikki/agent/milestones.py` (`MilestoneSpeaker`), `verifier.speech_for`, `state.bus` events (`control.py:221`, `everyday.py:50`), `AgentTasksPage`, `TaskChip`, `AuditLog` | Claims `"done"` strictly on `Verdict.VERIFIED`; honest uncertainty reporting (`UNCERTAIN`/`FAILED`). Needs unified reporting when `everyday`/`AIPlanner` steps run outside `TaskRunner`. |

---

### 2.3 The 4 Real-World Workflows

| Scenario | Status | What Works Today | Exact Gaps Blocking End-to-End Skydive Parity |
|---|---|---|---|
| **1. Web Research, Forms & Booking** | **Implemented** *(research/forms)* / **Partial** *(visual-only sites, auth)* | `skills/research.py` (DDG/Brave/SearXNG + citation list + human-check skip), `TaskRunner` + `AgentBrowser` (fill, select, consequential submit approval, `Verifier.step`, `nikki/agent/browser_session.py` download to `NikkiDownloads` + `files.move_file`). | Canvas/custom widgets or cross-origin iframes break DOM refs (no coordinate click fallback); local 1.5B–3B CPU models stall on multi-field forms; authenticated user-browser mode lacks scroll/select/hover/wait/download/upload parity. |
| **2. NestJS / VS Code Dev Automation** | **Partial / Fragile** *(mostly Missing E2E)* | `app_launcher` opens VS Code/Terminal; `dev_tools_server.py` offers `get_git_status`, `get_git_diff_summary`, `run_project_tests`, `diagnose_terminal_error`, `open_editor_file` (off by default `NIKKI_DEV_TOOLS=False`); `window_controller.execute_in_terminal` types into terminal. | **Blockers:** (a) No `write_file`/`edit_file` tool; (b) `run_project_tests` is hardcoded to `pytest` (no `npm`/`npx`/`nest`/`jest` runner); (c) `execute_in_terminal` types blindly without capturing stdout/exit codes; (d) VS Code editor lacks UIA `ValuePattern` (`app_type` fails on code buffers) and has no coordinate/LSP fallback. |
| **3. Downloads Organization** | **Implemented** *(redundant paths)* | `windows_automation_server.py` (`organize_downloads` with dry-run + confirm), `nikki/agent/files.py` (`find_files`, `move_any`, `rename_file`, `copy_file`, `undo_last`), `nikki/agent/skills/files_tidy.py`, `nikki/automation/file_goal.py`. | `everyday.py:296` checks `intent == "FILE_TIDY"` which is unregistered in `REGISTRY` (`files_tidy` only triggers via `_rescue_file`); `TaskRunner` routes generic file goals (`goals.py:87`) into an 8-step local LLM loop instead of deterministic skill execution when phrasing diverges from `file_goal`. |
| **4. Email & Productivity Workflows** | **Missing** *(API/Mail)* / **Partial** *(Web/ICS)* | Read-only ICS calendar (`nikki/companion/calendar_ics.py`), meetings scrape (`meetings.py`), `NotesStore` notes/todos, `ReminderStore`, browser `danger.py` + `GUARD_JS` protecting webmail submit/send actions. | Zero SMTP/IMAP/Gmail/Outlook/Slack API connectors (`B5` deferred); no Office document read/fill/convert (`B3` deferred); webmail automation is fragile in isolated Chromium (not signed in) and restricted in `UserBrowserAdapter` (missing scroll/select/upload). |

---

### 2.4 Safety, Permissions & Approval Matrix (+ Audit Logs)

| Spec Action / Control | Target Rule | Status | Actual Code Behavior (`file:symbol`) | Delta vs Spec |
|---|---|---|---|---|
| **1. Read screen** | Allowed | **Implemented** | `core/permissions.py` (`screen_inspection=True` default); `policy.py` classifies `list_windows`, `app_inspect`, `app_controls`, `browser_snapshot`, `browser_read` as `ActionClass.READ` (auto). | Aligned (OCR disabled under pytest; UIA privacy filter `ui_policy.for_model` redacts titles/Notepad tabs). |
| **2. Open apps** | Allowed | **Partial / Divergent** | `policy.py:308-317` checks `launch_apps` allowlist in `AgentPolicy` **and asks approval by default** when `desktop_needs_approval=True` (`policy_file.py`). Direct voice intents run without second prompt. | Spec expects Allowed; agent-initiated `app_open` asks unless user disables `desktop_needs_approval` in Hub › Tasks › Safety. |
| **3. Browser navigation** | Allowed | **Implemented** | `policy.py` classifies `browser_open/back/tabs/scroll/search` as `ActionClass.NAVIGATE` (auto), gated by `browser_agent` permission (`False` default), `blocked_domains`, and `net_guard` SSRF block. `mybrowser_navigate` asks if `desktop_needs_approval=True`. | Aligned for Nikki's browser (once user enables `browser_agent`); stricter on user's own browser. |
| **4. Type / edit docs** | Allowed | **Partial / Gated** | Web `browser_fill`/`select` are `INPUT` (auto, except secret/card/OTP fields which are forbidden). Desktop `app_type` asks when `desktop_needs_approval=True`, `app_send_keys` always asks (`policy.py:293`). No file `write_file`/`edit_file` tool exists. | Web matches; desktop typing is gated by default and doc/code editing tools are missing. |
| **5. Execute scripts** | Risk-based approval | **Partial / Fragile** | No general script/shell tool in `LOCAL_SCHEMAS`. `TERMINAL_EXECUTE` (`command_intents.py:1603`, `Risk.MEDIUM`, `confirm_voice=True`) types blindly into an active terminal; `dev_tools_server.py` (`NIKKI_DEV_TOOLS=False`) maps `run_project_tests` to `READ_ONLY` in `risk_engine.py:35`; `set_display_brightness` runs fixed PowerShell. | Missing a unified, risk-tiered, output-capturing command/script runner with dry-run/preview & approval. |
| **6. Delete important files** | Approval | **Partial / Fragile** | `recycle_file` (`policy.py:275`, `files.py:294`) always requires `ActionClass.DESTRUCTIVE` approval, scopes to `allowed_folders`, and sends to Recycle Bin only (no permanent delete). | Safe, but lacks importance/sensitive-path heuristics (e.g., `.git`, `.env`, config files) and undo for Recycle Bin beyond OS restore. |
| **7. Send emails / messages** | Approval | **Missing** *(API)* / **Partial** *(Web)* | No mail/messaging tool. Web protection only: `danger.py` flags `send`/`post`/`publish`, `GUARD_JS` blocks POST submit without `allow_submit`, `policy.py` requires `CONSEQUENTIAL` approval. | Needs first-class mail/message connectors behind mandatory approval. |
| **8. Payments / purchases** | Explicit approval | **Partial / Fragile** *(Web only)* | `danger.py` flags `pay/buy/purchase/order/checkout`; `policy.py:144` requires `CONSEQUENTIAL` approval; `browser_session.py:720` & `policy.py:213` hard-refuse password/CVV/OTP/Luhn card numbers (requiring user `"take control"`). | Strong web safeguards; no native payment APIs; visual-only checkout buttons not in DOM can bypass `danger.py`. |
| **9. Install software** | Approval | **Missing** | No package/installer tool (`winget`/`pip`/`npm`); `browser_session.py:900` hard-blocks `EXECUTABLE_EXTS` downloads instead of gating behind explicit approval. | Missing curated, risk-gated installer workflow. |
| **10. Emergency stop** | Always available | **Implemented** | `control.stop_everything(via=...)` (`nikki/agent/control.py:441`) stops `everyday`, active `TaskRunner`, queued tasks, pending approvals, closes agent browser, and writes audit entry. Triggered by voice `STOP_EVERYTHING` (priority 99), `Ctrl+Alt+Shift+X` (`NIKKI_STOP_HOTKEY`), tray, Hub, and `POST /v1/stop`. | Solid; minor gap: spoken `"stop"` queues behind a running `everyday` step (hotkey/tray/API cut in immediately). |
| **Audit logs** | Tamper-evident logs | **Implemented** | `nikki/core/audit.py` (`AuditLog` in `data/nikki.db`: HMAC-SHA256 hash chain `prev_mac`/`mac` with DPAPI key, secret redaction, `verify()`) + `nikki/agent/store.py` (`agent_tasks`, `agent_action_events` with `arguments_hash`, `action_approvals`) + Hub verify button + `GET /v1/audit` & `/v1/audit/verify`. | Strong on Windows; `keystore.py` DPAPI is a no-op fallback on Linux/macOS. |

---

### 2.5 Stack, Docs & Test Coverage Deltas

1. **Unwired & Buggy Local API (`nikki/api/app.py`):**
   - `create_app` and `LocalAPIServer` are never instantiated or started in `main.py`, `nikki/main.py`, or `nikki/ui/*`.
   - `GET /v1/memory/search` (`app.py:222`) and `DELETE /v1/memory/{item_id}` (`app.py:235`) import `SemanticMemory` from `nikki.ai.semantic_memory`, where the actual class is `SemanticMemoryStore` (`nikki/ai/semantic_memory.py:158`).
   - `GET /v1/events` (`app.py:176-178`) only attaches `_publish` to the currently active `runner_getter()` at connection time; future tasks started afterwards will not stream to existing SSE clients.
2. **Docs vs Code Drift:**
   - `NIKKI_COMPUTER_AGENT_PLAN.md` marks `A0–A6` and `B1` done, yet `docs/AGENT_SCENARIOS.md` (promised by A6) does not exist in `docs/`, `B2` (SQLite memory migration), `B3` (Office), and `B5` (workflows/triggers/mail) remain unbuilt, and `docs/AGENT_MEASUREMENTS.md` documents that 1.5B–3B local models fail the 4-action checkout fixture on CPU.
   - `NIKKI_COMPUTER_CONTROL_V1_REVIEW.md` marks `C1–C7` done, but notes user-browser extension pairing (`C6`) has not been live-tested end-to-end.
   - Newer features implemented in code (e.g., `TaskRunner._vision_hint_for`, `_save_plan` persistence, `browser_screenshot`/`scroll`/`hover`/`wait`, `app_inspect` OCR fallback, `window_manage`, `app_hotkey`, `app_send_keys`, macOS/Linux builds in `docs/MAC_AND_LINUX.md`) postdate the Dec 6–10 planning docs.
   - `nikki/agent/everyday.py:296` checks `intent == "FILE_TIDY"`, which has no registration in `nikki/agent/intents.py` or `nikki/automation/command_intents.py`.
3. **Test Coverage Deltas (`tests/` — 359 Python files):**
   - **Strong offline/mocked unit & scenario coverage:** 28 `test_agent_*.py` files (`task_runner`: 32 tests, `policy`: 25, `research`: 19, `entry` & `tasks_page`: 18 each, `verifier`: 17, `browser_server`: 16, `approvals` & `store`: 15 each, `actions` & `apps`: 13 each, `injection` & `snapshot`: 12 each, `follow_ups`: 11, `user_browser`: 10, `isolated_browser`/`escalation`/`files`/`milestones`: 8 each, `recovery`: 3), plus `tests/scenarios/catalog.py` (68 scenarios: 15 web, 15 files, 15 apps, 15 mixed, 8 safety), `test_everyday_steps.py` (21), `test_ui_automation.py` (45), `test_ui_intents.py` (28), `test_ui_policy.py` (15), `test_tool_registry.py` (11), `test_core_db_audit.py`, `test_api_v1.py`, `test_docker_services.py` (6), `test_mcp_*.py` (6 files), `test_screen_inspector.py` (7), and `test_request_router.py`/`test_ai_router.py`.
   - **Live & E2E blind spots:** `TaskRunner` and scenario tests rely on `FakeBrowser` and scripted `step_model` mocks; `ocr.py` disables itself under `PYTEST_CURRENT_TEST`; `test_ui_live.py` is skipped by default; `test_api_v1.py` exercises `FastAPI TestClient` in isolation without runtime `nikki/main.py` startup; and there are no live E2E tests for user-browser extension pairing, Docker `EgressProxy` isolation, or VS Code/NestJS dev workflows.

---

## 3. Phased Implementation Plan (6 Engineering Phases)

> **Sequencing Principle:** Phases **1** and **2** carry **Priority 1 depth** to make Nikki's core `Observe → Reason → Plan → Execute → Verify → Recover → Report` loop reliable across both desktop/dev workflows and browser edge cases before upgrading native capture (Phase 3), live API/WebSocket supervision (Phase 4), sandboxing/integrations (Phase 5), and cross-platform/live E2E release gates (Phase 6).

---

### Phase 1 (Priority 1A): Control & Execution Loop Hardening

**Goal:** Close every Priority 1 desktop/dev control gap in `TaskRunner`, `WindowsAdapter`, `apps.py`, `files.py`, `dev_tools_server.py`, and `everyday.py` so multi-step desktop, file, and VS Code/NestJS workflows observe state automatically, plan explicitly, execute with verified input/file/shell primitives, and recover from UIA failures.

#### 1.1 Concrete Files to Modify / Create

| File | Action | Specific Changes |
|---|---|---|
| `nikki/agent/schemas.py` | **Modify** | Add `PlanStep` (`id`, `brief`, `adapter`, `status`, `attempts`, `error`) and `DesktopObservation` (`foreground_app`, `window_title_redacted`, `uia_controls`, `ocr_boxes`, `screenshot_ref`) dataclasses. |
| `nikki/agent/adapters.py` | **Modify** | Add `WindowsAdapter.snapshot(window: str = "") -> ToolOutcome` and `WindowsAdapter.screenshot(window: str = "") -> ToolOutcome`. Add `press_enter` to `LOCAL_SCHEMAS["app_send_keys"]`. Register new schemas: `mouse_click`, `mouse_double_click`, `mouse_drag`, `mouse_scroll`, `write_file`, `edit_file`, `shell_exec`. |
| `nikki/agent/task_runner.py` | **Modify** | Implement upfront `PlanStep[]` planning & dynamic re-plan on step failure; invoke `WindowsAdapter.snapshot()` before desktop/hybrid steps (`domain in ("apps", "files", "mixed", "dev")`); invoke `_vision_hint_for` on desktop windows when UIA refs are sparse or `action_misses >= 2`; fall back from failed UIA clicks to coordinate `mouse_click` using OCR/vision boxes. |
| `nikki/agent/apps.py` | **Modify** | Add `mouse_click(x, y, button="left", clicks=1, window="")`, `mouse_drag(x1, y1, x2, y2, window="")`, `mouse_scroll(x, y, delta, window="")` with DPI logical-to-physical mapping (`nikki/perception/dpi.py`) and blocked-window/chrome guards (`ui_policy.check`). Fix `app_hotkey` & `app_send_keys` to perform real post-input verification (compare before/after UIA focus/title/text or OCR delta; return `verified=False` when unchanged). |
| `nikki/agent/verifier.py` | **Modify** | Add per-tool verification branches for `app_hotkey`, `app_send_keys`, `mouse_click`, `mouse_drag`, `write_file`, `edit_file`, and `shell_exec` (checking exit code `0`, file SHA-256/content match, or UI/window state change; returning `Verdict.UNCERTAIN` instead of false `VERIFIED` when no delta is observed). |
| `nikki/agent/files.py` | **Modify** | Add `write_file(path, content, overwrite=False)` and `edit_file(path, old_text, new_text)` scoped to `allowed_roots` + `PROJECTS_DIR`, blocking `EXECUTABLE_EXTS`/`.env`/`.git` overwrites without explicit policy allowance, and recording prior file snapshots in `file_undo.json` for `undo_last()`. |
| `nikki/agent/shell.py` | **Create** | Safe local command runner `shell_exec(command, cwd, timeout_s=30)` with working-directory allowlist (`PROJECTS_DIR`, `allowed_roots`), hard blocklist (registry/security/destructive shell patterns), capped `stdout`/`stderr` (`<=4000` chars), exact `exit_code`, and `duration_ms`. |
| `nikki/agent/policy.py` & `tool_registry.py` | **Modify** | Classify `mouse_click`/`mouse_drag`/`write_file`/`edit_file` (`INPUT` or `CONSEQUENTIAL` by target/overwrite), `shell_exec` (`SYSTEM` or risk-tiered by command allowlist: read-only `git`/`ls`/`pytest --collect-only` vs build/test `npm test`/`pytest` vs arbitrary shell), and block coordinates inside `BLOCKED_PROCESSES`/Nikki's own HWND. |
| `nikki/core/mcp/servers/dev_tools_server.py` | **Modify** | Extend `run_project_tests` beyond `pytest` to detect and run `package.json` scripts (`npm test`, `npx jest`, `npm run build`), returning structured `{ok, exit_code, stdout, stderr, failed_tests}`. |
| `nikki/agent/intents.py` & `nikki/agent/everyday.py` | **Modify** | Either register `FILE_TIDY` in `nikki/agent/intents.py` (with `Risk.LOW` / `Risk.MEDIUM` policy) or route `files_tidy` cleanly from `goals.py`; expand `everyday.verify` to check `APP_CLOSE`, `WINDOW_SNAP`, `CLIPBOARD_WRITE`, and `TERMINAL_EXECUTE` outcomes instead of silent pass-through. |

#### 1.2 Target Interfaces & Contracts

```python
# nikki/agent/schemas.py
@dataclass
class PlanStep:
    id: str
    brief: str
    adapter: Literal["browser", "user_browser", "windows", "files", "shell"]
    status: Literal["pending", "in_progress", "done", "failed", "skipped"] = "pending"
    attempts: int = 0
    error: str = ""

# nikki/agent/apps.py
def mouse_click(x: int, y: int, *, button: str = "left", clicks: int = 1, window: str = "") -> dict: ...
def mouse_drag(x1: int, y1: int, x2: int, y2: int, *, window: str = "") -> dict: ...
def mouse_scroll(x: int, y: int, delta: int, *, window: str = "") -> dict: ...

# nikki/agent/files.py
def write_file(path: str, content: str, *, overwrite: bool = False) -> dict: ...
def edit_file(path: str, old_text: str, new_text: str) -> dict: ...

# nikki/agent/shell.py
def shell_exec(command: str, *, cwd: str = "", timeout_s: int = 30) -> dict:
    """Returns {ok, exit_code, stdout, stderr, cwd, timed_out, verified}."""
```

#### 1.3 Acceptance Criteria & Test Plan

- **Acceptance Criteria:**
  1. `TaskRunner` produces an initial `PlanStep[]` list before step 1 for non-trivial `apps`/`files`/`mixed` goals, updates step statuses live, and re-plans when a step fails twice.
  2. Desktop steps automatically observe foreground window + UIA summary (+ OCR/screenshot hint when UIA refs `<= 1` or `action_misses >= 2`).
  3. `app_hotkey` and `app_send_keys` report `Verdict.UNCERTAIN` when no window/control/OCR state change occurs, and `app_send_keys` accepts `press_enter`.
  4. Coordinate `mouse_click`/`mouse_drag`/`mouse_scroll` refuse targets inside Nikki's HWND or `BLOCKED_PROCESSES` and require approval under `desktop_needs_approval=True`.
  5. `write_file`/`edit_file` + `shell_exec` + `run_project_tests` (`npm test` / `pytest`) execute an offline NestJS/VS Code fixture edit-build-test-fix loop with captured exit codes and working `undo_last()`.
  6. `FILE_TIDY` dispatch path resolves cleanly without dead intent checks.
- **Test Plan:**
  - Extend `tests/test_agent_apps.py` (coordinate guardrails, `app_hotkey`/`app_send_keys` uncertain verification, `WindowsAdapter.snapshot`/`screenshot`).
  - Extend `tests/test_agent_files_a5.py` (`write_file`, `edit_file`, undo restore, `.env`/`.git` write protection).
  - Add `tests/test_agent_shell.py` (command classification, cwd confinement, exit code + timeout handling, `dev_tools_server` Jest/NestJS output parsing).
  - Extend `tests/test_agent_task_runner.py` & `tests/test_agent_verifier.py` (upfront plan + re-plan on failure, UIA-to-coordinate fallback, new verifier branches).
  - Extend `tests/test_everyday_steps.py` (`FILE_TIDY` wiring + expanded `everyday.verify` checks).

---

### Phase 2 (Priority 1B): Browser Control Parity & Multimodal Fallback

**Goal:** Eliminate the three remaining Priority 1 browser bottlenecks—DOM-blind visual targets, `UserBrowserAdapter` tool asymmetry, and Docker browser `EgressProxy`/takeover gaps.

#### 2.1 Concrete Files to Modify / Create

| File | Action | Specific Changes |
|---|---|---|
| `nikki/agent/page_scripts.py` & `browser_session.py` | **Modify** | Add `browser_click_at(x, y, button="left", clicks=1)`, `browser_drag(x1, y1, x2, y2)`, and `browser_double_click(ref)` / `browser_right_click(ref)` in `AgentBrowser`. Allow modifier combos in `browser_press` (`Control+Enter`, `Shift+Tab`, etc. against an explicit key/modifier allowlist). Add optional **Set-of-Mark (SoM) bounding-box overlay** screenshot mode (`screenshot(annotate=True)`) returning numbered boxes for DOM + OCR regions. |
| `nikki/agent/task_runner.py` | **Modify** | Upgrade `_vision_hint_for` to support multimodal vision calls (attaching annotated JPEG when `llm.vision_available()` and model supports image inputs, or structured JSON coordinates `[{label, x, y}]` from `query_vision`) so the runner can fall back to `browser_click_at(x, y)` when DOM refs fail on `<canvas>` or cross-origin iframes. |
| `nikki/agent/adapters.py` | **Modify** | Register `browser_click_at`, `browser_double_click`, `browser_right_click`, `browser_drag` in `BROWSER_SCHEMAS`. Update `browser_press` schema to document allowed modifier combos. |
| `nikki/agent/user_browser.py` & `policy.py` | **Modify** | Expand `UserBrowserAdapter` (`mybrowser_*`) to parity with `AgentBrowser` where `@playwright/mcp` exposes them: `mybrowser_scroll` (or `press`/`evaluate`-free scroll helper), `mybrowser_select` (`browser_select_option`), `mybrowser_hover` (`browser_hover`), `mybrowser_wait` (`browser_wait_for`), `mybrowser_screenshot` (`browser_take_screenshot`), and `mybrowser_tabs` `new`/`close` actions—each routed through `policy._user_browser` & `ApprovalBroker`. |
| `nikki/agent/verifier.py` | **Modify** | Add verification rules for `browser_click_at`, `browser_double_click`, `browser_right_click`, `browser_drag`, and expanded `mybrowser_*` tools. |
| `nikki/agent/browser_session.py` & `infrastructure/docker/docker-compose.yml` | **Modify** | Close the Docker `EgressProxy` gap: either route container Playwright traffic through host-reachable `EgressProxy` (bound strictly to the Docker bridge / authenticated proxy port with `net_guard` DNS enforcement inside the proxy) OR attach an internal proxy sidecar inside the `nikki-browser` Compose network so container DNS cannot bypass `net_guard`. Add optional opt-in noVNC profile in `docker-compose.yml` for human login/CAPTCHA takeover in Docker mode. |

#### 2.2 Target Interfaces & Contracts

```python
# nikki/agent/browser_session.py
async def click_at(self, x: int, y: int, *, button: str = "left", clicks: int = 1) -> dict: ...
async def drag(self, x1: int, y1: int, x2: int, y2: int) -> dict: ...
async def screenshot(self, *, full_page: bool = False, annotate: bool = False) -> dict:
    """When annotate=True, overlays numbered bounding boxes and returns {image_b64, boxes: [{id, x, y, w, h, tag}]}."""
```

#### 2.3 Acceptance Criteria & Test Plan

- **Acceptance Criteria:**
  1. On a `<canvas>` or cross-origin iframe fixture with 0 DOM refs, `TaskRunner` captures an annotated screenshot, obtains target coordinates via `query_vision` / SoM, confirms if consequential, executes `browser_click_at(x, y)`, and verifies page state change.
  2. `UserBrowserAdapter` supports `select`, `hover`, `wait`, `screenshot`, and tab `new`/`close` with `ApprovalBroker` gating on mutating actions.
  3. Docker mode (`NIKKI_AGENT_BROWSER=docker`) routes requests through `EgressProxy` / `net_guard` so container-side DNS resolution to `127.0.0.1` / `169.254.169.254` / RFC1918 fails closed.
- **Test Plan:**
  - Extend `tests/test_agent_browser_server.py` (canvas coordinate click, double-click, right-click, drag, combo press, annotated screenshot).
  - Extend `tests/test_agent_user_browser.py` (new `mybrowser_*` tool mappings, policy gates, approval hash binding).
  - Extend `tests/test_agent_isolated_browser.py` (Docker-mode proxy/SSRF enforcement on private/rebinding hosts).
  - Extend `tests/test_agent_task_runner.py` & `tests/test_agent_verifier.py` (visual coordinate fallback end-to-end with mocked `query_vision`).

---

### Phase 3: Perception Upgrade (WGC Capture, In-Process OCR & Structured UI Tree)

**Goal:** Eliminate slow `PIL.ImageGrab` + `powershell.exe` OCR subprocess overhead and expose structured coordinate-backed UI/OCR trees for Phase 1's visual fallback and proactive context.

#### 3.1 Concrete Files to Modify / Create

| File | Action | Specific Changes |
|---|---|---|
| `nikki/perception/capture.py` | **Create** | Unified `capture_region(hwnd=None, max_dim=1280)` using Windows Graphics Capture (`windows-capture` / `dxcam` where available) with `mss` fast fallback (replacing `PIL.ImageGrab` in `proactive_vision.py` and sharing backend with `system_control.py`). |
| `nikki/perception/ocr.py` | **Modify** | Replace per-call `powershell.exe` spawn (`_OCR_TIMEOUT_S=10.0`) with an in-process WinRT `winrt.windows.media.ocr` / lightweight ONNX fallback engine returning `OcrResult(text, boxes=[OcrBox(text, x, y, w, h)])` and honoring a mockable test seam rather than hard-disabling all logic on `PYTEST_CURRENT_TEST`. |
| `nikki/perception/screen_inspector.py` & `nikki/automation/ui_automation.py` | **Modify** | Return structured `UIElementNode(name, control_type, automation_id, rect, enabled, patterns)` alongside scrubbed `for_model()` output (`ui_policy.py`), enabling Phase 1's coordinate fallback to target exact UIA/OCR rectangles. |
| `nikki/perception/proactive_vision.py` | **Modify** | Fix `ProactiveVisionMonitor.check_once` to check `llm.vision_available()` (falling back to local OCR + text `llm.available()` when cloud vision is off/unavailable, instead of failing when a loopback text-only Ollama model satisfies `llm.available()`). |
| `nikki/ai/router.py` & `nikki/ai/llm.py` | **Modify** | Add `"vision"` role in `router.endpoints_for` with optional local VLM support (e.g., Ollama vision models on GPU/12 GB+ hosts) while keeping cloud vision opt-in (`cloud_llm` permission) on 8 GB CPU hosts. |

#### 3.2 Acceptance Criteria & Test Plan

- Capture + OCR latency drops from `~1–10 s` (PowerShell spawn) to `<300 ms` in-process with bounding-box coordinates.
- `ProactiveVisionMonitor` never invokes `query_vision` against text-only local endpoints and degrades cleanly to OCR text.
- Tests: `tests/test_screen_inspector.py`, new `tests/test_perception_capture_ocr.py`, `tests/test_full_duplex_and_proactive_vision.py`.

---

### Phase 4: Live Supervision UI, Local API / WebSocket Seam & Voice/Memory Continuity

**Goal:** Make `nikki/api/app.py` live, add real-time WebSocket supervision, allow mid-task steering across all task types, and consolidate fragmented AI/mind JSON files into `data/nikki.db`.

#### 4.1 Concrete Files to Modify / Create

| File | Action | Specific Changes |
|---|---|---|
| `nikki/main.py` & `nikki/ui/bubble.py` | **Modify** | Instantiate and start `LocalAPIServer` (`127.0.0.1:8765`, gated by `NIKKI_LOCAL_API=true` default on or configurable port) cleanly on startup and stop on shutdown, passing `store`, `control`, `broker`, `audit`, and `chat_handler`. |
| `nikki/api/app.py` | **Modify** | (1) Fix `SemanticMemory` -> `SemanticMemoryStore` import bug in `/v1/memory/search` and `/v1/memory/{item_id}`; (2) Subscribe `_publish` to a persistent `control.subscribe_events` / `EventBus` bridge rather than only the active `runner_getter()` at SSE connect time; (3) Add WebSocket endpoint `/v1/ws` (bearer auth) streaming task steps, approvals, live thumbnails (rate-limited JPEG frames), and accepting `pause`, `resume`, `cancel`, `steer`, `approve` commands. |
| `nikki/ui/ui_agent_tasks.py` & `ui_task_chip.py` | **Modify** | Enable `steer_edit` during `research`, `files`, and `apps` tasks (feeding steering notes into `research.py` next-page selection and `TaskRunner`); add collapsible live thumbnail preview pane and unified step feed for `everyday.run_steps` + `AIPlanner` actions. |
| `nikki/interaction/follow_up.py` & `stt.py` | **Modify** | Add optional opt-in wake-word listener (`NIKKI_WAKE_WORD=false` default) and non-blocking `"stop"` interrupt detection during `everyday.run_steps` (closing the H4 gap in `NIKKI_AI_FIRST_ROUTING_PLAN.md`). |
| `nikki/core/db.py`, `nikki/ai/*.py`, `nikki/mind/recall.py` | **Modify** | Implement `NIKKI_COMPUTER_AGENT_PLAN.md` **B2**: migrate `SemanticMemoryStore`, `EpisodicMemoryStore`, `MemoryStore` habits, and `NotesStore` behind their existing classes into `data/nikki.db` (`memories` + `memory_vectors` tables) and add a `workflows` table + `workflow_runner` for saving and replaying verified multi-step sequences. |

#### 4.2 Acceptance Criteria & Test Plan

- `LocalAPIServer` boots with `nikki/main.py`, `/v1/health` returns 200 with bearer auth, `/v1/memory/search` succeeds against `SemanticMemoryStore`, and `/v1/ws` delivers live events across multiple sequential tasks.
- Steering works on `research` tasks; `workflows` table saves and replays a multi-step sequence through `TaskRunner` with policy & approval checks preserved.
- Tests: expand `tests/test_api_v1.py` (WebSocket + memory routes + cross-task event streaming), `tests/test_agent_tasks_page.py`, `tests/test_core_db_audit.py`, and new `tests/test_memory_sqlite_migration.py`.

---

### Phase 5: Linux Container Execution Sandbox & External Integrations

**Goal:** Deliver real Linux container execution for untrusted dev/code/file tasks alongside remote MCP, Email/Calendar write, Office documents (`B3`), and gated software installation.

#### 5.1 Concrete Files to Modify / Create

| File | Action | Specific Changes |
|---|---|---|
| `infrastructure/docker/sandbox.Dockerfile` & `docker-compose.yml` | **Create / Modify** | Add non-root `nikki-sandbox` container (Python/Node toolchain, `cap_drop: ALL`, `no-new-privileges`, memory/CPU/PID limits, workspace bind-mount, outbound HTTP routed exclusively through `EgressProxy`). |
| `nikki/agent/docker_services.py` & `nikki/agent/shell.py` | **Modify** | Add `sandbox` lifecycle management (`start`/`stop`/`status`) and `shell_exec(..., sandbox="docker")` option for untrusted repositories/scripts. |
| `nikki/core/mcp/client.py` & `server_config.py` | **Modify** | Add HTTP/SSE remote MCP transport alongside stdio (`transport: "stdio" | "sse" | "http"`), honoring `RiskEngine`, `OutputSanitizer`, and `ApprovalBroker`. |
| `nikki/core/mcp/servers/office_server.py` | **Create** | Implement `B3` Office tools (`read_docx`, `fill_docx`, `read_xlsx`, `write_xlsx`, `read_pdf`) behind `ToolSpec` + `files_read`/`files_write` permissions and read-back verification. |
| `nikki/core/mcp/servers/comms_server.py` | **Create** | Opt-in Email (IMAP/SMTP or OAuth via `keystore.py`) and Calendar write tools: `email_list`/`email_read` (`READ`), `email_draft` (`INPUT`), `email_send` (`CONSEQUENTIAL`—mandatory approval with recipient/subject/body preview). |
| `nikki/agent/apps.py` & `policy.py` | **Modify** | Add gated `package_install(manager, package)` (`winget`/`pip`/`npm` allowlisted managers, `SYSTEM` mandatory explicit approval + dry-run preview) while keeping arbitrary browser `.exe` downloads blocked by default. |

#### 5.2 Acceptance Criteria & Test Plan

- Untrusted test/build scripts execute inside `nikki-sandbox` without host filesystem escape and with network traffic constrained by `EgressProxy`.
- `email_send` and `package_install` always require hash-bound `ApprovalBroker` approval and write redacted `AuditLog` entries.
- Tests: `tests/test_docker_services.py`, new `tests/test_office_server.py`, `tests/test_comms_server.py`, `tests/test_mcp_remote_transport.py`.

---

### Phase 6: Cross-Platform Hardening, Live E2E Verification & Optional Shell Gate

**Goal:** Close documentation/verification debt (`AGENT_SCENARIOS.md`, live non-mocked E2E gates), fix cross-platform gaps (`keystore.py`), and establish explicit criteria for any future Electron/React shell adoption.

#### 6.1 Concrete Files to Modify / Create

| File | Action | Specific Changes |
|---|---|---|
| `nikki/core/keystore.py` | **Modify** | Replace Windows-only DPAPI no-op fallback on macOS/Linux with `keyring` / SecretService / Keychain storage (keeping encrypted fallback warning if unavailable) so audit HMAC keys and Brave/LLM/Email secrets stay protected cross-platform. |
| `scripts/scenario_eval.py` & `docs/AGENT_SCENARIOS.md` | **Create** | Implement the A6 scenario evaluation harness over `tests/scenarios/catalog.py` (expanded from 68 to 80+ goals covering new desktop mouse/file-edit/shell/visual-browser/email scenarios) and publish measured CPU/GPU/Cloud success rates, latencies, and RAM peaks in `docs/AGENT_SCENARIOS.md`. |
| `tests/test_e2e_live_skydive.py` | **Create** | Opt-in live integration suite (`NIKKI_LIVE_E2E=1`) verifying: (1) `LocalAPIServer` startup + `/v1/ws` + `/v1/stop`; (2) real Playwright canvas/form checkout; (3) real UIA + OCR + coordinate click on disposable test window; (4) Docker Playwright + `EgressProxy` SSRF denial; (5) user-browser extension pairing checklist (`C6`). |
| `docs/NIKKI_COMPUTER_CONTROL_V1_REVIEW.md` & `docs/LIVE_SMOKE_CHECKLIST.md` | **Modify** | Update release smoke steps with Priority 1 desktop/dev/browser visual fallback and `/v1/ws` checks. |

#### 6.2 Decision Gate: When to Adopt Electron + React (vs Keeping PySide6)

With Phase 4's FastAPI + `/v1/ws` control plane live, PySide6 remains the default shell for 8 GB CPU targets. Trigger a separate **B4 UI Migration** to Electron/Tauri + React **only if** at least two of the following become hard product requirements:
1. Rich multi-pane canvas/diff/code/browser embedded workspace views that Qt Widgets/QML cannot iterate on quickly.
2. Full cross-platform window/overlay parity on macOS and Wayland Linux where PySide6 framing/tray behavior imposes ongoing platform workarounds (`docs/MAC_AND_LINUX.md`).
3. Minimum target hardware shifts from `8 GB` CPU-only laptops to `16 GB+` machines capable of absorbing `+200–350 MB` Chromium/Electron UI overhead alongside Ollama and the agent browser.

---

## 4. Cross-Phase Risk Register & Hardware Guardrails

| Risk | Affected Phases | Severity | Concrete Mitigation |
|---|---|---|---|
| **Coordinate click / `send_keys` hits wrong window or elevated dialog** | Phase 1, 2 | **High** | Always check active HWND at execution time via `win32_windows.window_at_point(x, y)` + `ui_policy.check`; block Nikki's HWND and `BLOCKED_PROCESSES`; bind approval hash to `(window_hwnd, title, x, y)`. |
| **Shell / file-edit tools cause irreversible project damage** | Phase 1, 5 | **High** | Confine `write_file`/`edit_file` to `allowed_roots` + `PROJECTS_DIR`; snapshot pre-edit bytes into `file_undo.json`; classify `shell_exec` by command tier; offer `nikki-sandbox` Docker execution for untrusted repos. |
| **Small local models (`1.5B–3B`) hallucinate coordinates or loop on CPU** | Phase 1, 2, 6 | **High** | Enforce `PromptBudget` (`<=400–520` tokens), deterministic skills (`files_tidy`, `site_search`, `research`) before LLM loops, strict argument validation, `_SAME_ACTION_LIMIT=3`, and explicit `NIKKI_AGENT_CLOUD_ESCALATE` when local runs stall. |
| **Privacy leak from desktop screenshots / OCR / file edits to cloud LLMs** | Phase 1, 2, 3 | **High** | Gate all screenshot/file-content transmission behind `cloud_llm` permission (`False` default) + per-task consent notice; scrub titles/paths in `ui_policy.for_model` and `audit.redact`; default OCR to local WinRT/ONNX. |
| **RAM overflow on 8 GB target when running capture + browser + LLM + Docker** | Phase 2, 3, 4, 5 | **Medium** | Keep `OLLAMA_MAX_LOADED_MODELS=1`; keep `LocalAPIServer` in-process (`~30–40 MB`); keep Docker containers opt-in and enforce memory caps in `docker-compose.yml`; keep `idle_close_s` browser reclaim active. |
| **API / WebSocket `/v1/ws` widens local attack surface** | Phase 4 | **Medium** | Bind `LocalAPIServer` strictly to `127.0.0.1` (`NIKKI_LOCAL_API`), require per-install DPAPI/keyring bearer token (`nikki/api/auth.py`), and enforce `ApprovalBroker` single-use hash consumption regardless of client origin. |
