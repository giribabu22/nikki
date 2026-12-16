# Freefall → Nikki: Engineering Audit and Implementation Map

- **Date:** 2026-12-16
- **Source studied:** `github.com/walidboulanouar/freefall` at commit `4fbea320` (2026-12-16 15:55 UTC), MIT, "Copyright (c) 2026 Freefall contributors".
- **Nikki baseline:** `main` at `ac4d9398` (R1 + R2 reminders committed and pushed; `test_reminders_r2.py` + `test_reminder_time_parsing.py`: 146 passed).
- **Method:** shallow clone into a scratch folder; source read, never executed. Nikki claims checked against code, not docs.
- **Scope:** a reference document and an implementation map. No Nikki code was changed.

---

## 0. Corrections to the proposal

The proposal that started this audit had some claims that the code does not support:

| Proposal said | What the code shows |
|---|---|
| The linked image ("FALAI — Fale. O texto aparece.") | That is a different product, a Portuguese dictation app. The repository itself is real and matches the description. |
| "Primarily designed around macOS" | Mostly true. macOS is the shipping app (Swift). Windows and Linux clients exist in **Rust**, in preview. Their own README says the Windows backends **have never run on a real Windows desktop**: they are only type-checked (`clients/windows/README.md`, "What has never run on real Windows"). |
| "Reuse the model-provider adapters" | Low value. Nikki's `nikki/ai/llm.py` already speaks OpenAI-compatible chat to Ollama and the cloud endpoint. Freefall's adapters are thin httpx clients for the same job. |
| "Browser automation and target identification" | Freefall has **no** browser automation. It treats a browser as pixels plus the accessibility tree, and `open "https://..."`. Nikki's Playwright agent browser (DOM refs, SSRF guard, Set-of-Mark) is well ahead. |
| "Memory/context" | Freefall has a SQLite task list, task notes, routines and per-app notes. It has no long-term memory. Nikki's memory is richer. |
| "Finish R2 first" | R2 is already done: `ac4d9398` holds `reminders.py`, `agenda.py`, `threads.py` and `tests/test_reminders_r2.py`; it is pushed and green. Option A's precondition is met. |

**Bottom line:** Freefall's value to Nikki is its **brain-side discipline**: the safety gate, the fast decision layer, verification after each action, takeover hooks and timing measurement. Its Windows execution layer is not worth porting: it is unproven Rust, and Nikki already runs on real Windows. The live D0 baseline passes 13 of 20 scenarios (`docs/DIRECT_DESKTOP_BASELINE_2026-12-16.md`).

---

## 1. Repository structure

| Area | Path | Size | Language |
|---|---|---|---|
| Brain (planner, gate, decider, voice, MCP, server) | `src/freefall/` | 103 files | Python 3.11+ |
| Brain tests | `tests/` | 180 files | pytest |
| macOS app (menu bar, overlay, capture, AX, input) | `app/Sources`, `app/Tests` | 92 + 70 files | Swift |
| Wire protocol | `protocol/freefall-protocol.v1.json`, `clients/protocol` | JSON Schema + Rust | — |
| Windows client | `clients/windows/` | 26 files | Rust (UIA, WGC capture, SendInput, LL hooks) |
| Linux client | `clients/linux/` | 25 files | Rust (AT-SPI, X11, portal) |
| Rust port of the brain (gate + grammar), in progress | `clients/brain/` | 29 files | Rust |
| Benchmarks | `BENCHMARKS.md`, `benchmarks/`, `scripts/bench_*.py` | — | offline, no model |

The brain is one process that talks to an OS client over a loopback WebSocket (`freefall serve`). The client captures the screen, reads accessibility and acts. The brain plans and gates.

### Brain modules that matter (by function)

| Module | Lines | Role |
|---|---:|---|
| `brain/loop.py` | 2,364 | Planner loop: stream, parse lines, dispatch, settle, verify done |
| `safety/gate.py` | 1,210 | Allow / confirm / deny for every command |
| `commands.py` | 715 | Line grammar, incremental parser, validation |
| `instant.py` | 438 | Phrase → command with no model |
| `decide/base.py`, `decide/local.py`, `decide/structured.py` | 140 + 259 + 140 | Typed fast judgments + offline heuristic |
| `brain/stream_guard.py` | 127 | Run each streamed line exactly once |
| `capture/ring.py`, `capture/gate.py` | 163 + 67 | Timestamped frame ring, change gating |
| `act/windows.py`, `act/interrupt_win.py` | 276 + 183 | SendInput with tag; WH_KEYBOARD_LL + WH_MOUSE_LL listen-only |
| `safety/killswitch.py`, `safety/acting.py` | 31 + 101 | Esc ×2; one acting agent per machine (file lock) |
| `elements.py` | 253 | Numbered accessibility table, stale-target refusal |
| `app_notes.py` | 264 | Per-app user instructions, injection-safe |
| `redact.py` | 345 | Scrub keys and tokens from errors and logs |
| `clock.py`, `telemetry.py` | 106 + 87 | Six per-action clocks to local JSONL |
| `audio/early.py`, `audio/vad.py` | 193 + 140 | Early transcription; VAD with noise escape |
| `mcp/__init__.py`, `safety/egress.py` | 213 + 94 | MCP tools; callers cannot redirect frames to other providers |
| `live/*` | ~1,500 | Always-on realtime voice + screen (cloud models only) |

---

## 2. Architecture

### 2.1 Freefall as built

```mermaid
flowchart LR
    subgraph Client["OS client (Swift on macOS, Rust on Win/Linux)"]
      CAP[Capture<br/>change-gated frames]
      AX[Accessibility table<br/>#N elements, no password values]
      EXE[Executor<br/>background: UIA patterns / posted msgs<br/>drive: SendInput tagged]
      HOOK[LL hooks<br/>Esc×2, user takeover]
    end
    subgraph Brain["Python brain (freefall serve)"]
      INST[Instant grammar<br/>no model]
      DEC{Decider<br/>addressed? done? risk? stale? which?}
      PLAN[Planner model<br/>streams one command per line]
      SG[StreamGuard<br/>each line once]
      GATE[Safety gate<br/>rules → fast path → risk score → name floor]
      SETTLE[Settle + no-change feedback<br/>verify done via step_done]
      CLK[Six clocks → JSONL]
    end
    MIC[Voice: VAD + early STT] --> DEC
    MIC --> INST
    INST --> GATE
    CAP --> PLAN
    AX --> PLAN
    DEC --> PLAN
    PLAN --> SG --> GATE
    DEC --> GATE
    GATE -->|allow / confirmed| EXE
    EXE --> CAP
    CAP --> SETTLE --> PLAN
    HOOK -.stop / pause.-> EXE
    GATE --> CLK
```

### 2.2 Proposed Nikki architecture (Freefall patterns placed on the existing D-plan)

Nikki already has a target architecture in `docs/DIRECT_DESKTOP_CONTROL_AND_NAVIGATION_PLAN.md` (D0–D6). This graph keeps it and shows where each Freefall pattern plugs in. The F-numbers match §9.

```mermaid
flowchart TB
    IN[Voice / text<br/>stt.py, streaming_stt.py] --> ROUTE[request_router.py<br/>+ instant intents command_intents.py]
    ROUTE -->|desktop goal| CTRL[DesktopTaskController D5<br/>F6 line lane for text-only models]
    ROUTE -->|browser goal| TR[TaskRunner<br/>Playwright agent browser]
    CTRL --> SCENE[DesktopScene D1<br/>frame_id, UIA, OCR, DPI]
    SCENE --> RES[TargetResolver D3<br/>UIA → OCR → SoM → vision]
    RES --> GUARD
    subgraph GUARD["ActionGuard D2 (policy.py + approvals.py)"]
      R1[Hard deny rules<br/>F3 typed-text shell deny]
      R2[Confirm rules<br/>F3 line break, close/send combos]
      R3[F2 Decider risk score<br/>local JSON + offline floor]
      R4[F3 Name floor<br/>UIA element under the pixel]
      R5[F5 Element re-check<br/>stale target refused]
    end
    GUARD --> ACT[DesktopActuator<br/>apps.py, F4 tagged SendInput]
    ACT --> VER[DesktopVerifier D4<br/>F1 settle + no-change + step_done]
    VER -->|next step / replan| CTRL
    HOOKS[F4 kill_hotkey.py LL hooks<br/>Esc×2 + physical-input takeover] -.pause/stop.-> ACT
    VER --> CLK[F7 six clocks → JSONL<br/>desktop_control_eval.py]
    NOTES[F8 per-app notes] -.prompt only, never policy.-> CTRL
```

---

## 3. Core algorithms

### 3.1 Streamed line dispatch (`brain/loop.py`, `commands.py`)

1. Each turn takes the newest frame from the ring, plus the element table for that frame.
2. The planner streams plain text. `LineParser` emits a `Command` as soon as a line ends.
3. Every line starts its risk assessment **right away** (`asyncio.ensure_future(gate.assess(...))`). Safety latency overlaps with the model still writing.
4. One dispatcher task runs lines in order: refuse checks → repeat guard (same mutating line in the last two turns is skipped) → finalize the verdict (ask the user if needed) → refocus the target app → execute.
5. After the stream ends: **settle**. Wait (bounded) for a frame that changed after the last mutating line was posted. If a click or Return changed nothing, the next turn gets "No visible screen change after X". A `done` written after that is not accepted.
6. `done "summary"` is checked by the decider: `step_done` on the settled frame. A low probability sends the model back to work.

Why it matters for Nikki: plain text lines work with **any** text model. `gemma3:4b` has no tools capability (local AI audit), so it cannot drive Nikki's tool-calling TaskRunner today. A line grammar would let it.

### 3.2 Safety gate order (`safety/gate.py`)

1. **Hard deny**: shell text that fetches and runs scripts (`curl … | sh`, `iex`, encoded PowerShell); a Windows deny list (`del`, `rd`, `format`, `reg delete`, `vssadmin delete`, `Set-MpPreference` Defender-off…) applied to text typed into a terminal; typing a command that starts another agent with its checks off.
2. **Always confirm**: key combos that delete, quit, close or send; typed text containing a line break (it presses Return mid-text).
3. **Fast path**: `press #N` / one plain line `type #N` into a named ordinary text field skips the decider. Never for passwords, dialogs, text areas, or names with risk words.
4. **Risk score** from the decider, with a timeout. Only irreversible actions score high: send, delete, pay, credentials. A slow or failed decider falls back to the offline keyword heuristic. A decider that answers *garbage* fails **closed** (asks). A text-only decider's score never goes below the heuristic's (`max`).
5. **Name floor**: if the element under the action is named "Send", "Delete selected", "Pay"... it asks, **whatever the score**. They measured the same press scoring 0.93, 0.70 and 0.36, and at 0.36 a report was deleted without asking.

### 3.3 Decider contract (`decide/base.py`)

Five bounded questions, worded once, sent to any backend:

| Question | Kind | Used for |
|---|---|---|
| `addressed_to_agent` | predicate | Is this speech for me or background talk |
| `target(options)` | choice | "this / that" → which candidate element |
| `step_done` | predicate | Did the expected effect happen on the latest frame |
| `risk(levels)` | score 0..levels-1 | Gate step 4 |
| `needs_replan` | predicate | Dialog, error or login wall made the plan stale |

Backends: a cloud decisions API, `structured:<any provider>` (JSON output), a local model server, or `local` (offline regex heuristics, instant, conservative). `MalformedDecision` makes the gate ask instead of silently falling back.

### 3.4 Takeover and kill switch (`act/interrupt_win.py`, `act/windows.py`, `safety/killswitch.py`)

- Every SendInput record carries `OUR_TAG` in `dwExtraInfo`. The listen-only LL hooks ignore tagged events, so **any physical** key, click, scroll or real mouse move pauses the agent. Esc twice within 1 s stops everything and releases held keys.
- One acting agent per machine: an OS file lock (`msvcrt.locking` on Windows) that dies with the process.

### 3.5 Element binding (`elements.py`)

The client sends a numbered table (id, role, name, value, enabled, rect) with the frame it belongs to. The model may write `press #12`. **Before acting, the client re-reads element 12 and refuses with `stale_target` if its role, name or rect changed.** Elements outside the frame are dropped, so the model never learns about things the screenshot does not show.

---

## 4. Planner and decision engine: what Nikki has today

| Concern | Freefall | Nikki today (verified) |
|---|---|---|
| Model call | Streamed text, one command per line, dispatched mid-stream | `llm.chat_with_tools` (non-streamed), one tool call per turn (`task_runner.py:403`) |
| Text-only models | Work (grammar is text) | Blocked: tool calling required (`llm.tools_available()`) |
| Repeat guard | Same mutating line in last two turns is skipped | `_SAME_ACTION_LIMIT` deque + escalation (`task_runner.py:1891`) — equivalent |
| Done check | `step_done` decider on the settled frame | TaskRunner trusts the model's finish; D4 plans this |
| No-change feedback | Click/Return with no frame change → feedback + done refused | `mouse_click`/`mouse_drag`/`mouse_scroll` return a hard-coded `"verified": True` (`apps.py:580, 626, 668`); D0 measured false positives |
| Fast typed judgments | 5-question decider, offline floor | None. Router is one LLM call; risk is rule-based only |
| Instant commands | `instant.py` | Already present: `command_intents.py` handles scroll, next tab, again; `commands.py` handles zoom. Missing: "page down", "a little more" as a scroll fraction |

---

## 5. Voice and screen pipeline

| Concern | Freefall | Nikki today |
|---|---|---|
| Partial transcripts | Partial STT checked while speaking | `ClauseStreamListener` already emits pause-delimited clauses + fast interrupts |
| Early transcription | `audio/early.py`: transcribe during the end-of-speech pause; reuse it if only quiet follows | Not present. Worth a measurement first: it saves one STT pass (~hundreds of ms on Whisper small) |
| VAD under steady noise | "Noise escape": ends the utterance when sound after speech is steady and well below speech level | Energy VAD with thresholds; fan-noise behaviour not measured |
| Local STT | Parakeet / Canary / Whisper ONNX, pinned + SHA-256 | Whisper small via Ollama cuBLAS + Telugu/Hindi (`NIKKI_STT_LANGUAGE`) — Nikki's is more fitting |
| Capture | Change-gated, timestamped ring; frames carry `seq` | `capture.py` (WGC/DXcam → MSS → PIL); `DesktopScene.frame_id` now exists (D1). No ring with change counting yet |
| Private mode | Capture one app; everything else black | Not present. Relevant only when cloud vision is on |

---

## 6. Desktop and browser automation

| Concern | Freefall (Windows) | Nikki |
|---|---|---|
| Real-desktop status | **Never run on real Windows** (type-checked only) | D0 live baseline: 13/20 pass, 0 policy violations |
| Background acting (pointer stays put) | UIA Invoke/Toggle/Value patterns; posted window messages | UIA patterns in `ui_automation.py` / `apps.py` |
| Drive typing | One character per SendInput, 15 ms pacing; stops on user input, held modifier or focus change | `app_send_keys` via pywinauto/pyautogui |
| Password fields | Never read, never acted on by element | `is_password` checked in `ui_automation.py` (lines 276, 413, 568, 720) and `apps.py:1008` — present |
| Browser | Pixels + AX only | Playwright agent browser + user-browser adapter — far ahead |

Freefall's typing lessons are still worth keeping as test cases. One burst lost characters and repeated others in Windows 11 Notepad. Even at 6 ms pacing, 2,000-character runs were corrupted (their public issue #939). Nikki's D6 Notepad scenario should include a long Unicode string.

---

## 7. Safety and permission: gap list

| # | Freefall behaviour | Nikki today | Gap |
|---|---|---|---|
| S-a | Ask only before irreversible actions (send, delete, pay, credentials) | `desktop_needs_approval=True` by default: every desktop click, type and mouse action asks. `app_send_keys` and `app_hotkey` **always** ask (`policy.py` `_windows`) | Approval fatigue on multi-step desktop tasks. A risk-scored middle tier is missing |
| S-b | Name floor: the element under a **pixel** click is looked up; a risky name asks | `app_click` checks `ui_policy.is_destructive(ctrl)` on the **name the model passed**. A coordinate `mouse_click` in non-strict mode is allowed with no look-up of what is under it | Missing for coordinate actions |
| S-c | Typed text with a line break asks | Not checked | Missing |
| S-d | Shell deny list on text typed into a terminal (Windows list included) | `danger.py` + `_classify_shell_tier` cover `shell_exec`; text **typed** into a terminal window via `app_send_keys` is not scanned | Missing for typed text |
| S-e | Typed-line tracking: a command typed in pieces is checked again on Return | Not present | Missing |
| S-f | Decider failure fails closed; offline heuristic is a floor | No decider | Comes with F2 |
| S-g | Physical-input takeover via tagged SendInput + LL hooks | Double-Esc via `WH_KEYBOARD_LL` exists (`kill_hotkey.py`). Mouse override only detects cursor drift **during Nikki's own smooth moves** (`mouse_motion.py`) | Keys, clicks and scrolls by the user do not pause a running desktop step |
| S-h | One acting agent per machine (file lock) | Supervisor single-instance only | Low priority |
| S-i | MCP callers cannot pick where frames go (`egress.py`) | N/A until Nikki exposes an MCP server | Later |
| S-j | Multilingual risk words (es, fr, de, pt, ru, ar, **hi**, zh, ja, ko) | English risk words | Nikki speaks Telugu and Hindi: needs **te** and **hi** words; Freefall has no Telugu |

---

## 8. MCP implementation

Freefall's `freefall mcp` (stdio, or HTTP on 127.0.0.1 with a bearer token) exposes: `freefall_observe`, `freefall_run_task`, `freefall_task_status`, `freefall_tasks`, `freefall_act`, `freefall_decide`, `freefall_point`, `freefall_stop` and `freefall_set_mode`. Every call goes through the same gate and modes.

Nikki is the opposite: an MCP **client** with six internal servers (`nikki/core/mcp/servers/`), including `windows_automation_server.py` and `agent_browser_server.py`. A "Nikki as an MCP server" surface (Claude Code or Codex drives Nikki's desktop through Nikki's policy and approvals) is a clean later addition. Reuse the **tool shape**, not the code: Freefall's MCP module is tied to its session and brain classes.

---

## 9. Reuse classification and licence

### 9.1 Licence

MIT. Copying a file requires keeping the copyright and permission notice. Nikki's rule is **no code comments**, so do not add per-file headers. Put the notice in one `THIRD_PARTY_NOTICES.md` at the repo root (Freefall's LICENSE text, plus the list of adapted files), and ship that file in the installer. Freefall's runtime dependencies are permissive (httpx BSD, Pillow MIT-CMU, mss MIT, mcp MIT, pywin32 PSF). The files proposed below need only the standard library.

### 9.2 Copy-and-adapt candidates (pure Python, stdlib only)

| Freefall file | Lines | Into Nikki | Adaptation |
|---|---:|---|---|
| `decide/base.py` | 140 | `nikki/agent/decide.py` | Keep the 5 questions verbatim; drop the vendor registry |
| `decide/local.py` | 259 | `nikki/agent/decide.py` (offline backend) | Add Telugu and Hindi risk words |
| `safety/gate.py`: `WINDOWS_DENY_TEXT`, `LINE_BREAKS`, `TypedLine`, `normalized_score`, floor logic | ~300 of 1,210 | `nikki/agent/danger.py`, `policy.py` | Rules only; Nikki keeps its own `PolicyDecision` and broker |
| `safety/killswitch.py` | 31 | — | Nikki already has the same thing |
| `brain/stream_guard.py` | 127 | `nikki/agent/desktop_lines.py` | Only with F6 |
| `commands.py` (subset: move, click, double, drag, scroll, type, press, wait, done, say, `#N` verbs) | ~400 of 715 | `nikki/agent/desktop_lines.py` | Drop draw/ink/point/task verbs |
| `redact.py` | 345 | `nikki/core/redact.py` | Fold into R13a (secret-free child environments) |
| `app_notes.py` + `prompt.plain_note` | 264 + ~30 | `nikki/mind/app_notes.py` | Store in `data/nikki.db`, not JSON |
| `clock.py` | 106 | `nikki/agent/clocks.py` | Write into the existing audit/store tables |

### 9.3 Re-implement from the pattern (Windows API calls differ or Nikki's stack differs)

- Tagged SendInput + LL mouse hook takeover (`act/windows.py`, `act/interrupt_win.py`): pattern only. Nikki injects through pyautogui and pywinauto, which cannot set `dwExtraInfo`. Two options: (a) check `LLMHF_INJECTED` / `LLKHF_INJECTED` on the hook side, which treats *any* synthetic input as not-the-user; or (b) move Nikki's mouse and keyboard calls to a small ctypes SendInput module with a tag. Option (a) is ~60 lines in `kill_hotkey.py` and needs no actuator change.
- Settle / no-change / done verification (`loop._settle`, `_verify_done`): pattern; Nikki's verifier owns it.
- Element re-check before act (`stale_target`): pattern; it belongs in D2 action binding.

### 9.4 Do not reuse

Swift app; Rust Windows/Linux clients (unproven, and they add a Rust toolchain to the build); provider adapters (redundant); `providers/chatgpt.py` (drives the Codex CLI); `live/*` (cloud realtime models only, conflicts with local-first); Dexter pointer lane (external GPU server); `update.py` (Nikki has its own updater).

---

## 10. Nikki feature comparison (summary)

| Capability | Freefall | Nikki | Winner |
|---|---|---|---|
| Runs on real Windows today | Preview, untested | Yes | **Nikki** |
| Browser automation | None | Playwright, DOM refs, SSRF guard | **Nikki** |
| Memory, reminders, agenda, companion | Task list only | Full | **Nikki** |
| Local STT (incl. Telugu/Hindi) | Parakeet/Whisper (no Telugu) | Whisper small on GPU | **Nikki** |
| Approval UI (voice + Qt, hash-bound, expiring) | Terminal / app prompt | `ApprovalBroker` | **Nikki** |
| HMAC-chained audit log | JSONL timings | `core/audit.py` | **Nikki** |
| Streamed line dispatch | Yes | No | Freefall |
| Works with text-only local models | Yes | No (needs tools) | Freefall |
| Fast typed decider + offline floor | Yes | No | Freefall |
| Risk-scored approvals (ask only when irreversible) | Yes | Ask-all by default | Freefall |
| Name floor under pixel clicks | Yes | No | Freefall |
| Post-action settle + no-change feedback | Yes | Hard-coded `verified: True` | Freefall |
| Physical-input takeover (all input types) | Yes | Esc×2 + drift during own moves | Freefall |
| Per-action latency clocks + offline speed bench | Yes | Live eval harness only | Freefall |
| Per-app notes | Yes | No | Freefall |
| Nikki/Freefall as MCP server for other agents | Yes | No | Freefall |

---

## 11. Gaps, ordered by evidence

1. **False `verified: True`** on coordinate actions. Measured in D0. Fix: F1.
2. **No target look-up under coordinate clicks** (S-b). A model can click "Send" by pixel with no name check in non-strict mode. Fix: F3.
3. **Approval fatigue** (S-a). Strict mode asks every step; non-strict has no risk middle tier. Fix: F2 + F3.
4. **Text-only local models cannot drive the desktop.** Fix: F6.
5. **User input during a step does not pause it** except mouse drift during Nikki's own moves (S-g). Fix: F4.
6. **No latency breakdown per action.** D6 sets ≤1.5 s observe-to-action, but nothing measures where the time goes. Fix: F7.

---

## 12. Implementation map: exact Nikki files

Each item is one green commit, inside the D-phase it already belongs to. Nothing here starts before the user approves it.

| ID | D-phase | Change | Files (create / modify) | Tests |
|---|---|---|---|---|
| **F1** | D4 | Settle after each mutating desktop action; return `verified: None` + `changed` instead of a hard-coded `True`; "no visible change" feedback to the model; refuse a finish right after a no-change click | modify `nikki/agent/apps.py` (580, 626, 668), `nikki/agent/verifier.py`, `nikki/agent/task_runner.py`; create `nikki/agent/desktop_verifier.py` (already named in D4) | `test_agent_verifier.py`, `test_agent_apps.py`; D0 scenarios `coordinate_left_click`, `window_moves_before_click` must report the truth |
| **F2** | D4 | Decider: 5-question contract, offline heuristic (with te/hi words), local JSON backend on the **already-loaded** router model (no extra VRAM: ~450 MB is spare) | create `nikki/agent/decide.py`; modify `nikki/ai/llm.py` (JSON mode helper) | new `test_decide.py`: port Freefall's `test_safety_decider_fallback.py` cases (malformed → ask, timeout → offline floor) |
| **F3** | D2 | Gate rules: name floor via the UIA element under `(x, y)`; line-break rule; Windows typed-text deny list; typed-line tracking; risk tier so non-strict mode asks only for irreversible actions | modify `nikki/agent/policy.py` (`_windows`, `_mouse_decision`), `nikki/agent/danger.py`, `nikki/automation/ui_policy.py`; read `nikki/perception/desktop_scene.py` | extend `test_agent_policy.py`; port cases from Freefall's `test_windows_policy.py` |
| **F4** | D5 | Physical-input takeover: add `WH_MOUSE_LL` and skip events flagged `LLMHF_INJECTED`/`LLKHF_INJECTED`; raise the existing `MouseOverrideError` path for any user key, click or scroll during a step | modify `nikki/interaction/kill_hotkey.py`, `nikki/agent/mouse_motion.py`, `nikki/agent/control.py` | unit tests with synthetic hook structs; D6 "100 stop/pause trials" |
| **F5** | D2 | Bind actions to `frame_id` + element; re-read the UIA element before acting; refuse `stale_target` | modify `nikki/perception/desktop_scene.py`, `nikki/agent/apps.py`, `nikki/agent/schemas.py` | D0 `target_disappears_before_click` must pass |
| **F6** | D5 | Desktop line lane for text-only models: grammar subset + StreamGuard + mid-stream dispatch through F3 | create `nikki/agent/desktop_lines.py`, `nikki/agent/desktop_controller.py` (already named in D5); use `llm.chat_stream` | parser unit tests; live D6 suite with `gemma3:4b` |
| **F7** | D6 | Six clocks per action (observation, transport, inference, dispatch, app response, feedback) into the store; report in the eval | create `nikki/agent/clocks.py`; modify `scripts/desktop_control_eval.py`, `nikki/agent/store.py` | eval report shows p50/p95 per clock |
| **F8** | after D4 | Per-app notes, prompt-only, never read by policy; Hub page | create `nikki/mind/app_notes.py`; Hub surface in `nikki/ui/` (rule: every new feature gets a Hub surface) | injection-marker tests (port `plain_note` cases) |
| **F9** | with R13a | Key/token redaction for logs and crash reports | create `nikki/core/redact.py`; modify `nikki/core/crash_reporter.py`, `nikki/core/audit.py` | secret-shape table tests |
| **F10** | later | Nikki MCP server for external agents (observe, run_task, status, act, stop) through policy + approvals, loopback + token | create `nikki/core/mcp/servers/nikki_agent_server.py` | contract tests |

### Suggested order

**F1 → F3 + F5 → F2 → F4 → F7 → F6**, then F8–F10. §15 breaks this into phases and tasks.

The existing plan says not to start other phases until D4 passes the Notepad, Explorer, Settings and VS Code recovery scenarios. F1, F2, F3 and F5 are all D2/D4 work, so they fit that rule. F6 is the biggest change, so it waits until verification (F1) can show whether the line lane actually works.

---

## 13. Testing strategy

- **Live is the authority** (unchanged from the D-plan): `scripts/desktop_control_eval.py` with the disposable WinForms fixture. Every F-item names the D0 scenario it must turn green, or must keep green.
- **Port Freefall's test cases, not its tests.** Their test names map directly to Nikki risks: `test_windows_policy.py`, `test_safety_decider_fallback.py`, `test_transient_targets.py`, `test_stream_repeats.py`, `test_stop_before_send.py`, `test_settle_race.py`. Rewrite the inputs and expectations against Nikki's API.
- **Offline speed bench** (Freefall's `make bench-speed` idea): a fake model and a simulated app measure end-of-speech → first action with no network. That separates Nikki's own overhead from model latency.
- **Isolation rules stay** (project memory): build commits in a private index; run the full suite in an isolated `checkout-index` copy; run `test_every_intent.py` on its own after any intent change.

---

## 14. Open decisions for the user

1. **Approval policy (S-a):** keep ask-every-step as the default, or move to Freefall's "ask only before send, delete, pay, credentials" with the name floor? This changes how Nikki feels to use.
2. **Takeover method (F4):** the injected-flag check (small, but treats any synthetic input as not-the-user) or a tagged SendInput actuator (bigger, exact)?
3. **F6 line lane:** worth building for `gemma3:4b`, or wait for a tools-capable local model? (Gemma 4 e2b/e4b are on disk as LiteRT models; their tool support has not been checked.)
4. **Licence notice location:** `THIRD_PARTY_NOTICES.md` at the repo root (recommended, because of the no-comments rule).

### Defaults taken on 2026-12-16 (the user said "go ahead"; each can still be changed)

| # | Default | Effect on the task list |
|---|---|---|
| 1 | Keep the current behaviour: desktop steps ask by default (`desktop_needs_approval=True`) | Task 3.5 is skipped until the user picks the risk-tier policy |
| 2 | Injected-flag check (`LLMHF_INJECTED` / `LLKHF_INJECTED`) | Task 6.1 uses it; Nikki's actuator is unchanged |
| 3 | Wait: decide on the line lane after Phase 7 has measured where the time goes | Phase 8 waits |
| 4 | `THIRD_PARTY_NOTICES.md` at the repo root, created with the first adapted file | No file headers |

---

## 15. Phase-wise task list

This is one workstream: the existing D-plan with the Freefall items folded in. Each task is one green commit and waits for the user's approval. Sizes: **S** = under ~150 changed lines, **M** = ~150–500, **L** = more. The "Proves it" column names the test or live D0 scenario that must pass.

### Phase 0 — Close out and decide (no behaviour change)

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 0.1 | The user answers the four decisions in §14 | — | — | Answers recorded in this doc |
| 0.2 | Commit this audit and index it | `docs/NIKKI_FREEFALL_AUDIT_2026-12-16.md`, `docs/INDEX.md` | S | — |
| 0.3 | Recover or rewrite the Phase 1 roadmap. `docs/nikki-phase-1-audit/` (incl. `FILE_LEVEL_ROADMAP.md`) is no longer in the tree and was never committed | `docs/nikki-phase-1-audit/` | S–M | R3a and R13a are defined again |
| 0.4 | Check whether `ac4d9398` already covers R3a; finish it if not | `nikki/companion/reminders.py` | S–M | Scenario A tests |
| 0.5 | R13a secret-free child environments + F9 key redaction (security finding S1) | create `nikki/core/redact.py`; modify `nikki/agent/shell.py`, `nikki/core/crash_reporter.py`, `nikki/core/audit.py` | M | `Get-ChildItem env:` from `shell_exec` shows no key or passphrase |

### Phase 1 — Finish the desktop scene [D1]

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 1.1 | `WindowsAdapter.snapshot()` / `screenshot()` return `DesktopScene.for_model()` | `nikki/agent/adapters.py`, `nikki/perception/desktop_scene.py` | S | `observe_uia_controls`, `observe_structured_bounds` stay green |
| 1.2 | Frame ring: numbered, timestamped frames, change counter, `wait_change_after(t, timeout)`; sampling only while a desktop task runs | create `nikki/perception/frame_ring.py`; modify `nikki/perception/capture.py` | M | unit tests with synthetic frames |
| 1.3 | OCR boxes in the scene, in virtual-screen coordinates (negative on left/top monitors) | `ocr.py`, `screen_inspector.py`, `desktop_scene.py` | M | UIA and OCR rects within 5 px at 100/125/150/200 % DPI |
| 1.4 | Numbered element table per frame (`#N`, role, name, rect); off-frame elements dropped; password values never included | `desktop_scene.py` | S | unit tests |

### Phase 2 — Truthful results [D4 part 1, F1]

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 2.1 | `mouse_click` / `mouse_drag` / `mouse_scroll` return `delivered`, `changed`, `verified: None` (no hard-coded `True`), using frames from 1.2 | `nikki/agent/apps.py` (580, 626, 668) | S | `coordinate_left_click`, `window_moves_before_click` report `changed` truthfully |
| 2.2 | Settle after each mutating desktop action (bounded wait for a changed frame); feed "No visible screen change after X" to the model | `nikki/agent/task_runner.py` | M | `test_agent_task_runner.py` |
| 2.3 | Finish guard: a finish right after a click or Enter that changed nothing is refused once | `task_runner.py` | S | unit test |
| 2.4 | `desktop_verifier.py`: per-action signals (focus moved, dialog opened, value changed, title changed, pixel delta) | create `nikki/agent/desktop_verifier.py`; modify `nikki/agent/verifier.py` | M | `test_agent_verifier.py`; `uia_button_invoke` no longer reports `verified=false` |

### Phase 3 — Safety gate and action binding [D2, F3, F5]

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 3.1 | Look up the UIA element under `(x, y)` before every coordinate click; a risky name ("Send", "Delete", "Pay", "Sign in"...) always asks | `nikki/agent/policy.py` (`_mouse_decision`), `nikki/automation/ui_policy.py` | M | `test_agent_policy.py` |
| 3.2 | Typed-text rules: text with a line break asks; Windows deny list on text typed into terminal windows; the typed line is tracked and checked again on Enter | `nikki/agent/danger.py`, `policy.py` (`_windows`) | M | cases ported from Freefall `test_windows_policy.py` |
| 3.3 | Risk words in Telugu and Hindi, plus Freefall's other languages | `danger.py`, `ui_policy.py` | S | word-list tests |
| 3.4 | Bind each action to `frame_id` + HWND + element; re-read the element just before acting; refuse `stale_target` | `apps.py`, `desktop_scene.py`, `nikki/agent/schemas.py` | M | `target_disappears_before_click` passes |
| 3.5 | Only if decision 1 says so: in non-strict mode, reversible steps run and irreversible ones ask (offline heuristic score for now) | `policy.py`, `nikki/agent/policy_file.py` | M | policy tests; Hub Safety page shows the mode |

### Phase 4 — Fast decision model [F2]

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 4.1 | `decide.py`: the 5-question contract + offline heuristic backend; a garbage answer makes the gate ask | create `nikki/agent/decide.py` | M | ported `test_safety_decider_fallback.py` cases |
| 4.2 | Local JSON backend on the already-loaded router model; 2.5 s timeout, then the offline floor | `decide.py`, `nikki/ai/llm.py` | M | p50/p95 decider latency recorded on the RTX 4060 |
| 4.3 | Wire it in: `step_done` checks a finish, `risk` feeds policy (score = max of model and floor), `needs_replan` after dialogs | `desktop_verifier.py`, `policy.py`, `task_runner.py` | M | runner tests; D0 rerun |

### Phase 5 — Target resolver and recovery [D3, D4 part 2]

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 5.1 | Resolver: exact UIA → partial UIA with type and position → OCR box → Set-of-Mark candidate → takeover; the model picks a candidate id, not raw pixels | create `nikki/agent/desktop_targeting.py`; modify `screen_inspector.py`, `schemas.py` | L | `coordinate_double_click`, `coordinate_right_click`, `wheel_scroll`, `canvas_drag` pass |
| 5.2 | Decider `target(options)` breaks ties; ambiguous or low-confidence matches never auto-click | `desktop_targeting.py`, `decide.py` | S | `ambiguous_duplicate_labels` stays green |
| 5.3 | Recovery ladder: refresh and retry once → switch UIA ↔ keys → OCR/SoM → replan → pause for takeover | `task_runner.py`, `desktop_verifier.py` | M | `test_agent_recovery.py` |

### Phase 6 — Takeover and supervision [D5 part 1, F4]

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 6.1 | Add `WH_MOUSE_LL` beside the keyboard hook; tell Nikki's input from the user's (method from decision 2) | `nikki/interaction/kill_hotkey.py` | M | hook tests with synthetic structs |
| 6.2 | Any physical key, click or scroll during a desktop step pauses it and releases held keys (reuse the `MouseOverrideError` path) | `nikki/agent/mouse_motion.py`, `nikki/agent/control.py`, `task_runner.py` | M | 100 stop/pause trials, no action after the acknowledgement |
| 6.3 | One acting desktop task at a time (OS file lock) | `nikki/agent/control.py` | S | unit test |
| 6.4 | Task UI shows target, method, verification state and fallback used | `nikki/ui/ui_agent_tasks.py`, `ui_task_chip.py` | M | live check in the Hub |

### Phase 7 — Measure speed [F7]

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 7.1 | Six clocks per action (observation, transport, inference, dispatch, app response, feedback) into the store | create `nikki/agent/clocks.py`; modify `nikki/agent/store.py` | M | unit tests |
| 7.2 | The eval reports p50/p95 per clock | `scripts/desktop_control_eval.py` | S | report against the ≤1.5 s UIA / ≤3.0 s visual targets |
| 7.3 | Offline speed bench: fake model + fixture, no network | create `scripts/desktop_speed_bench.py` | M | repeatable numbers on any machine |

### Phase 8 — Desktop lane for text-only models [D5 part 2, F6] (only if decision 3 says build it)

| Task | Work | Files | Size | Proves it |
|---|---|---|---|---|
| 8.1 | Line grammar subset + StreamGuard (adapted from Freefall, MIT notice in `THIRD_PARTY_NOTICES.md`) | create `nikki/agent/desktop_lines.py`, `THIRD_PARTY_NOTICES.md` | M | parser tests |
| 8.2 | Controller streams `llm.chat_stream` and sends each line through the Phase 3 gate as it arrives | create `nikki/agent/desktop_controller.py` | L | runner-style tests with a fake stream |
| 8.3 | Same D6 suite on `gemma3:4b` (lines) vs a tool-calling model (TaskRunner) | `desktop_control_eval.py` | S | success rate and latency side by side |

### Phase 9 — Release gate [D6]

| Task | Work | Proves it |
|---|---|---|
| 9.1 | Notepad (incl. a 2,000-character Unicode line), Calculator, Explorer, Settings, VS Code, dialogs, recovery scenarios | ≥ 90 % end-to-end success |
| 9.2 | Grounding and safety audit of the run | ≥ 95 % correct targets; 0 clicks on Nikki, UAC, lock or credential windows |
| 9.3 | Latency report from Phase 7 | median ≤ 1.5 s (UIA), ≤ 3.0 s (OCR/visual) |

### Phase 10 — Later

| Task | Work | Files |
|---|---|---|
| 10.1 | Per-app notes (F8), prompt-only, with a Hub page | create `nikki/mind/app_notes.py`; Hub page in `nikki/ui/` |
| 10.2 | Nikki as an MCP server for other agents (F10): observe, run_task, status, act, stop; loopback + token; same policy and approvals | create `nikki/core/mcp/servers/nikki_agent_server.py` |
| 10.3 | Early transcription in the end-of-speech pause, after measuring the saving | `nikki/interaction/streaming_stt.py` |
