# P5-R1 Performance Audit and Optimization Roadmap

Phase 5, task R1. This is a read-only audit: no application code, tests, datasets, user configuration, memory or model installations were changed. One accidental `.env` write made during measurement was found and reverted; see [baseline §8.1](P5-R1_PERFORMANCE_BASELINE.md#81-incident-during-measurement-resolved).

Phase 4 is paused. Its uncommitted work in the tree was left untouched, and the findings that touch Phase 4 files say so.

All measured numbers come from [P5-R1_PERFORMANCE_BASELINE.md](P5-R1_PERFORMANCE_BASELINE.md), which also holds the reproduction steps. This document labels every number as **measured**, **historical** (from the user's own logs), or **estimate** (arithmetic on measured parts). Anything not measured says so.

---

## 1. Executive summary

Nikki is well built for a single high-end machine with everything switched on, but it pays for that at start-up and in memory. On a CPU-only or low-RAM machine the AI paths are unusable as they stand.

The five things that matter most:

1. **Three language-model runtimes stay resident at once on the primary machine.**
   - The runtimes are on-device Gemma E2B (LiteRT), the `qwen2.5:7b-instruct` router (Ollama, kept 30 minutes) and SmolLM 360M (Ollama).
   - At idle they hold **7,054 MiB of the 8,188 MiB of VRAM (86%)** and about **1.5 GB of host RAM** in their own processes (measured).
   - That leaves no room for the GPU speech model the user configured (`NIKKI_STT_DEVICE=cuda`).
   - Loading the router alone takes **21.8 s** and competes with start-up (measured, throttled GPU).
2. **Tool-calling prompts are about 3,600 tokens, but every model runs with a 4,096-token context.**
   - On a CPU the first, uncached call took **150 s** with `qwen2.5:1.5b`, and **120 s** with four threads (measured).
   - Ollama gives every model a 4,096-token context and Nikki never asks for more, so the router prompt plus four turns of history plus the reply sits at or past the limit.
3. **Start-up takes 37 s to "ready" with the user's settings, against 5.9 s with a lightweight set** (measured, warm disk cache).
   - Imports take 5.9–9.6 s; the MCP SDK alone is about 2.6 s, pulled in through the execution gateway's import chain.
   - Building the Hub window eagerly takes **16.4 s** before the hotkeys and worker start.
   - Several model warm-ups all run in the first 40 s.
4. **Local OCR never works on a real screenshot.**
   - There is no in-process OCR engine, and the PowerShell fallback passes the image on the command line.
   - That line exceeds Windows' 32K-character limit, so OCR fails instantly (`WinError 206`) and silently returns nothing. This is a functional defect the audit uncovered.
5. **The wake word sends every ambient phrase through the full speech recognizer.** With the user's Google backend that means network traffic for background speech. With local Whisper `small` it means about 4.4 s of CPU per 4 s phrase (measured).

**Idle cost.** The main process uses 3.3–5.5% of one core with the user's settings and 0.5% with the lightweight set (measured). Idle memory for the whole Nikki tree is about 2.9 GB RSS with the user's settings and about 0.41 GB RSS (0.72 GB private) with the lightweight set.

**Lightweight target.** The 2 GB budget for the Lightweight profile is reachable if:
- the voice is Windows SAPI (37 MB, 10–40 ms per sentence, measured) instead of Kokoro (up to +829 MB, measured);
- the speech model is `tiny.en` or `base.en`;
- local AI is limited to SmolLM-class models, or turned off.

A CPU-only `qwen2.5:1.5b` runner alone was seen at about 2.1 GB RSS while loading (measured), so it does not fit.

**Measurement caveat.** The GPU was stuck at P8 / 210 MHz under a software power cap the whole session ([baseline §1.1](P5-R1_PERFORMANCE_BASELINE.md#11-the-gpu-was-power-throttled)), so every GPU speed figure here is a throttled figure. RAM, VRAM, token counts and CPU-path figures are unaffected.

---

## 2. Architecture and performance overview

```
main.py ─► nikki/main.py:main()
   ├─ splash, toasts, app_log, crash reporter, keystore         (main thread)
   ├─ thread "nikki-brain-setup": ollama_manager.prepare_brain()
   │     ├─ smol_brain.ensure()            SmolLM 360M in Ollama
   │     └─ request_router.warm()          capabilities.warm() (MiniLM embeds every ability)
   │                                        + Ollama loads qwen2.5:7b, keep_alive 30m
   ├─ local_brain.start()                  child process local_llm_server (LiteRT Gemma, GPU)
   ├─ _start_local_api()                   FastAPI/uvicorn thread on 127.0.0.1:8765
   └─ bubble.run()
         ├─ import nikki.ui.bubble          (≈1,220 modules incl. commands → agent → gateway → mcp)
         ├─ Bubble() 2D avatar window, chat bar, interview dashboard, menus
         ├─ NikkiAppWindow (Hub) built eagerly when NIKKI_OPEN_APP=true
         ├─ worker.start() → 8 watchers, stt.calibrate(), orchestrator
         ├─ hotkeys, _warm_up_speech (Whisper preload, Kokoro worker)
         └─ Qt event loop: 33 ms avatar tick, 2 s top-check, wander/perch timers

Speech turn:  mic ─ SpeechRecognition energy VAD ─ STT (Google | faster-whisper)
              ─ AI-first router (Ollama, tools) or keyword intents ─ gateway/approvals
              ─ llm.chat_stream (Gemma LiteRT → SmolLM → cloud) sentence by sentence
              ─ Kokoro (ONNX Runtime CPU) or SAPI ─ PortAudio playback
```

`nikki/core/resources.py` already picks a `low`, `balanced` or `high` profile from installed RAM, and about 15 call sites read it. That gives the execution profiles in section 12 an existing anchor. A second, separate signal (`ollama_manager.low_memory()`, under 12 GB) and a third (`resources.tiny_machine()`, under 6 GB) also exist (finding P5-F13).

---

## 3. Start-up analysis

**Measured** ([baseline §3](P5-R1_PERFORMANCE_BASELINE.md#3-start-up)):

| | User settings (repeat run C) | Lightweight (run L) |
|---|---|---|
| companion window on screen | 20.7 s | 5.7 s |
| ready (hotkey line) | **37.1 s** | **5.9 s** |
| first spoken line | 47.4 s | 13.2 s |
| first launch (run A, before ready) | window at 41.6 s | — |

Where the time goes:

- **Imports (5.9–9.6 s on the main thread).** `nikki.ui.bubble` pulls in 1,223 modules. The biggest single item is the `mcp` SDK, at 2.57 s of a 7.09 s import profile. It comes in only because `agent/gateway.py` imports `bundled_provider` from `nikki.core.mcp.server_config`, and the package's `__init__.py` imports `MCPClient`, which imports `mcp`. Other notable costs: `sounddevice` 0.58 s, imported at module level by `perception.audio_level`; `requests` 0.72 s; `nikki.interaction.tts` 0.72 s. → **P5-F05**
- **Hub built before Nikki is usable (16.4 s).** With `NIKKI_OPEN_APP=true`, `NikkiAppWindow.get_instance()` runs before `worker.start()` and the hotkeys. Four of its five tabs (Chat, Devices, AI Brain, Settings) are built eagerly; only Help is a `LazyPage`. The window-to-ready gap is 16.4 s with the Hub against 0.14 s without it. → **P5-F06**
- **Everything warms up at once.** In the first 40 s the following all run together:
  - Ollama loads the 7B router (21.8 s on its own);
  - LiteRT loads Gemma (31–41 s live; historical median 6.7 s);
  - `capabilities.warm()` loads MiniLM and embeds every ability;
  - SmolLM is checked;
  - the Kokoro worker starts;
  - the microphone is calibrated (5.9 s after the pre-warm, against 1.3 s in the lightweight run).

  The local API, 3.3 s on its own, took about 30 s in run A while all of this competed. → **P5-F07**
- **A 1 s block on the main thread** in `local_brain._start_server()`: `_healthy()` probes port 9379 before the server exists. On Windows a refused loopback connect waits out the whole 1 s timeout (measured 1.01 s). → **P5-F08**

---

## 4. RAM analysis

**Measured**, idle with the user's settings (run C, 69–120 s):

| Process | RSS | Private |
|---|---|---|
| Nikki main | 509 MB (peak 1,044) | 884 MB |
| `local_llm_server` (Gemma E2B, weights in VRAM) | 393 MB | 532 MB |
| Ollama runner, router `qwen2.5:7b` (GPU) | 684 MB | 601 MB |
| Ollama runner, SmolLM (GPU) | 403 MB | 319 MB |
| **Total** | **≈ 2.9 GB** | **≈ 2.3 GB** |

Lightweight (run L): Nikki main 414 MB RSS and 722 MB private, with no child processes.

The largest piece inside the main process is the **Kokoro voice**: +382 MB after load and **+829 MB after three syntheses**, as ONNX Runtime's CPU memory arena grows (measured in isolation). It is pre-warmed even in the `low` profile when Kokoro is the backend: `bubble._warm_up_speech` skips only on `tiny_machine()`, or on `is_low()` with a non-Kokoro voice. → **P5-F10**

Other resident pieces, measured in isolation:

| Piece | RSS added |
|---|---|
| MiniLM embeddings | +143 MB |
| Whisper `small` on CPU | +349 MB |
| Whisper `small` on CUDA (host side) | +655 MB |
| Whisper `tiny.en` / `base.en` | +116 / +163 MB |
| Windows SAPI voice | +37 MB |

Retained state was reviewed but not measured. Conversation history is capped at 40 turns and 8,000 characters (`ai/conversation.py`), and the embedding cache is an `lru_cache` of 4,096 entries (1,024 on `low`). Neither looks like a leak source, but **no long-run growth test was done**: runs lasted 2 minutes. That is the first missing measurement in section 16.

Thread count went from 40 at start-up to **84–100 at idle** with the user's settings, and 59 with the lightweight set. Each thread costs stack memory and scheduling. → **P5-F12**

---

## 5. CPU and GPU analysis

**CPU, measured** (per process, 100% = one logical core):

| | Mean | p95 | Max |
|---|---|---|---|
| Start-up, main process (first 37 s) | 71% | 205% | 271% |
| Idle, user settings | 3.3–5.5% | 8–19% | 83–97% |
| Idle, lightweight | **0.5%** | 1.7% | 8.5% |

The difference between the two idle figures comes from sources found in code ([baseline §5.2](P5-R1_PERFORMANCE_BASELINE.md#52-background-activity-found-in-code)):

- The 2D avatar ticks at 30 fps (`_ANIM_TICK_MS = 33`). `_on_anim_tick` calls `self.update()` on every tick, so the widget repaints even when the frame has not changed.
- At least six independent 2-second poll loops, each on its own thread.
- App-awareness and activity-insight polling.
- The presence camera.
- The voice-interrupt and conversation listeners.

This run did not split the 3–5% between them; that needs the A/B runs in section 16. → **P5-F12**, **P5-F16**

**GPU, measured.**
- Idle VRAM is **86% full** with the user's settings: router 4,528 MiB + SmolLM 551 MiB + about 1.97 GB for Gemma E2B (LiteRT) and the desktop. → **P5-F01**
- GPU speed could not be benchmarked: the card stayed at P8 / 210 MHz under SW power cap and SW thermal slowdown even at 100% utilization. That is a power or thermal condition on the machine, not a code problem, but it changes every GPU latency.
- **Recommendation for the owner:** check the charger wattage (the battery reads 0%), the NVIDIA power mode and the Windows power plan, then re-run baseline §9.2–9.4. Nikki could detect this state cheaply; `nvidia-smi` is already called in `request_router.gpu_free_mb()`. It could tell the user that GPU speed is capped, instead of feeling slow without a reason.

---

## 6. LLM performance analysis

Inspected: `ai/llm.py`, `ai/local_brain.py`, `ai/local_llm_server.py`, `ai/ollama_manager.py`, `ai/smol_brain.py`, `ai/request_router.py`, `ai/router.py`, `ai/planner.py`.

**Model loading.**
- **Gemma E2B (LiteRT, GPU).** Historical start times have a median of 6.7 s and p90 of 10.6 s over 135 starts; today's live loads took 31–41 s on the throttled GPU.
- **Router `qwen2.5:7b-instruct`.** Loads in 21.8 s and uses 4.6 GB of VRAM. `request_router.warm()` calls it at every start with `keep_alive = "30m"`.
- **SmolLM.** Loads in 4.9 s on GPU and 2.3 s on CPU. It is resident even when Gemma is first in line.

→ **P5-F01**

**Prompt construction.**

| Prompt | Size |
|---|---|
| Router system prompt | 3,486 chars |
| Router tools (40) | 12,793 chars |
| → as tokenized by Qwen | **3,609 tokens** before history |
| Planner tools (44) | 14,615 chars |
| Conversation system prompt | 3,592 chars, plus the formatted context, plus up to 8,000 chars of history |

Ollama ran every model with **`context_length 4096`**. Nothing in Nikki sends `num_ctx` (`smol_brain` builds its tuned model with `CONTEXT_TOKENS = 4096`), and the router adds `_HISTORY_TURNS = 4` turns plus `num_predict: 120`. → **P5-F02**, **P5-F03**

**Inference speed.**
- **GPU (throttled), measured.** First calls took 25.4 s for `qwen2.5:1.5b` and 46.5 s for `qwen2.5:3b`. Later calls took 1.2–10.8 s, because Ollama's prefix cache reused the 3.6k-token system-and-tools prefix (prompt evaluation dropped to 0.14–0.44 s).
- **CPU, measured.** Prompt evaluation of the router prompt ran at only 25–34 tokens/s, so the **first route took 120–150 s**. Generation ran at 3.4–25.6 tokens/s.

**Fallback chain** (`llm._complete_message`). Endpoints are tried one after another: Gemma, then SmolLM, then the cloud. Each local endpoint gets at least 22 s (`_effective_timeout`) plus one transport retry, and there is no overall deadline per turn. The worst case is therefore well over 44 s before the canned offline line. Not measured; it needs a fault-injection run. → **P5-F14**

**Lightweight local model options**, evaluated from measurements on this machine; nothing was downloaded:
- **SmolLM 360M** is the only installed model whose CPU latency is conversational once warm (1.5–1.8 s). It cannot call tools (`smol_brain` routes tools elsewhere).
- **`qwen2.5:1.5b`** with four threads is usable warm (1.3–7.0 s) but not cold (120 s). It also once answered a reminder request in plain text instead of a tool call. That is a quality observation, not a performance one.
- **Below 4 GB of RAM,** no installed model with tool calling fits next to Nikki. The Lightweight profile should route with keyword intents plus the existing `capabilities` embedding scorer, with no LLM.

---

## 7. Voice pipeline analysis

Inspected: `interaction/stt.py`, `streaming_stt.py`, `voice_interrupt.py`, `follow_up.py`, `tts.py`, `kokoro_voice.py`, `light_voice.py`, `audio_duck.py`, `core/latency.py`.

**Speech to text.**
- Capture is SpeechRecognition's energy VAD, with a calibrated threshold and a 0.5 s pre-roll.
- With Google as the backend each phrase makes a network round trip. Not measured, because it would send microphone audio off the machine.
- With local Whisper the default is `small` whenever more than English is listened for (`config.default_stt_model`). The user's `en,te,hi` therefore means `small`. On CPU that took **4.43 s for a 3.95 s phrase**, slower than real time, with a 5.15 s load and +349 MB (measured).
- With a multilingual list `_whisper_pass` also runs `detect_language` first, so the real cost is higher than this single-pass benchmark.
- Decoding uses faster-whisper's default `beam_size=5`; `beam_size=1` was not tested.
- `tiny.en` took 0.85 s and `base.en` 1.22 s for the same phrase, and both transcribed it correctly.

→ **P5-F11**

**Wake word.** `WakeWordMonitor` calls `listen(phrase_time_limit=4.0, timeout=0.8, require_wake_word=True)` in a loop. That opens the microphone stream every pass, waits up to 0.8 s for speech, sends any phrase through the **full** transcriber, and only then checks the wake phrase. Not measured, because wake word was disabled to avoid sending ambient audio to Google. → **P5-F09**

**Text to speech.**
- **Kokoro fp32 on CPU:** RTF 0.77–1.28 today and 1.9–2.0 in the live run under contention; historical RTF 0.23. Its session sets `inter_op_num_threads = 1` but leaves `intra_op_num_threads` at the default.
- The Ollama CPU benchmark ran faster with 4 threads than with the default, which points to oversubscription on this hybrid P-core/E-core CPU. Not tested for Kokoro.
- Sentences are already streamed from the LLM one by one. Even so, the first audio waits for a whole first sentence to be synthesized: 1.3–3.8 s for a short line, up to 11.5 s live.
- **Windows SAPI** (`light_voice`) takes 10–40 ms per sentence and adds 37 MB.

→ **P5-F10**

**Blocking.** `stt.listen` holds `_mic_lock` while recording. `_transcribe` runs on the calling thread, which is the worker for commands and the wake-word thread for ambient listening. Model initialization is guarded (`_whisper_lock`, the `tts._ensure_worker` single worker) and does not repeat. Kokoro unloads after 5 minutes idle on `low`, 20 minutes on `balanced`, and never on `high`.

---

## 8. Computer-use performance analysis

Inspected: `perception/capture.py`, `ocr.py`, `proactive_vision.py`, `screen_inspector.py`, `win32_windows.py`, `window_watch.py`, `automation/ui_automation.py`, `agent/browser_session.py`, `agent/task_runner.py`, `agent/verifier.py`.

**Measured** on a 1920×1080 screen:

| Step | Time |
|---|---|
| Full-screen capture (WGC and DXcam missing → `mss`) | 35 ms (max 114 ms) |
| `ImageGrab` | 28 ms |
| Work-window grab | 13.5 ms |
| JPEG encode at quality 70 | 51 ms |
| Change hash | 4.4 ms |
| Window enumeration | 0.2 ms |

All of these are cheap. `capture_image` tries `importlib.import_module("windows_capture")` on every call before falling back. A failed import is cached by Python, so the cost is small, but it was not timed separately.

**OCR is broken for real screenshots** (measured): see P5-F04. `proactive_vision.check_once` and `analyze_screen` both fall back to OCR when no vision model is available. With the user's configuration they get empty text every time, so they reach the LLM with less context or produce nothing.

**Observation frequency.** Proactive vision polls every 15 s with a 300 s cooldown and a 6-bit dHash change gate, which is a reasonable design. Computer-use screenshots are taken per agent step, and `task_runner` and `verifier` use them to verify actions.

**These must not be reduced for speed:**
- execution verification and approval prompts;
- UIA verify polling (`_VERIFY_WINDOW_S = 1.5`, `_VERIFY_POLL_S = 0.15`);
- before-and-after screenshots.

UIA and Playwright latency were **not measured**, because that would act in the user's real apps and browser. Section 16 gives the procedure.

---

## 9. Background service analysis

Started by the worker (`ui/bubble.py` `_worker_loop`): music, notifications, context, window_watch, session_watch, dev_watch, weather_watch, proactive_vision. Each has its own thread and its own `Event.wait` loop.

| Service | Period | Gate | What it does each tick |
|---|---|---|---|
| `music_sense` | 2 s | always started | pycaw `GetAllSessions()` COM enumeration |
| `notifications` | 3 s | `NIKKI_NOTIFICATIONS` (off) | WinRT listener poll |
| `context` app poll | 2 s | `NIKKI_APP_AWARENESS` (on here) | `GetForegroundWindow`, process name |
| `window_watch` | 2 s | Windows | `EnumWindows` snapshot diff |
| `session_watch` | 2 s | always | foreground, lock and idle state |
| `dev_watch` | 2 s | build-status file or downloads watch | file stat |
| `weather_watch` | 30 min | home location | HTTP |
| `proactive_vision` | 15 s | `NIKKI_PROACTIVE_VISION` (on here) | window grab + dHash; on change: vision, OCR or LLM |
| `local_brain` health | 10 s ready / 1 s loading | local mode | HTTP GET |
| `smol_brain` recheck | 15 s | SmolLM on | HTTP |
| orchestrator tick | 60 s | always | reminders and housekeeping, on its own thread |
| avatar animation | 33 ms | always (hidden: lighter path) | step, repaint |
| top-check / perch / wander | 2 s / 1 s / 0.6–30 s | companion settings | window z-order, cursor |
| presence camera | continuous after probe | `NIKKI_PRESENCE_SCAN` (on here) | probes indices 0–4 (≈1.8 s), opens camera 0 |
| Hub camera list | once on Hub build | Hub open | probes cameras on a thread |

Event-driven alternatives exist for most of the 2-second polls:
- `SetWinEventHook` with `EVENT_SYSTEM_FOREGROUND`, `EVENT_OBJECT_LOCATIONCHANGE`, `EVENT_SYSTEM_MINIMIZESTART` and `MINIMIZEEND`, on a single thread with a message loop.
- `WTSRegisterSessionNotification` for lock and unlock.
- `IAudioSessionNotification` for new audio sessions.
- `ReadDirectoryChangesW` for the downloads folder.

These need care: COM and hook threading is where the user's logs show native crashes (`0x8001010d`). → **P5-F12**, **P5-F16**

---

## 10. Dependency and installation analysis

**Measured:** 167 installed distributions, about 1,992 MB ([baseline §8](P5-R1_PERFORMANCE_BASELINE.md#8-disk)).

- **Required but heavy, used only by optional features:**

  | Package | Size | Used in | Import style |
  |---|---|---|---|
  | `opencv-contrib-python` | 121 MB | 7 files: face auth, camera, gestures | 1 at module level |
  | `playwright` | 112 MB, plus 3.3 GB of browsers | 5 files | all lazy |
  | `mcp` + `fastapi` + `uvicorn` | — | 8 files for `mcp` | `mcp` at module level, the source of the 2.6 s import (P5-F05) |
  | `uiautomation` | — | — | lazy |
  | `pyautogui` | — | — | lazy |

- **Optional extras installed in the dev venv:** `mediapipe` brings `jax`, `jaxlib` and `matplotlib` (about 245 MB together); `litert-lm-api` is 69 MB.
- **Not required by any Nikki dependency and not imported by `nikki/`:**
  - `gradio` (70 MB, plus `pandas` at 34 MB, which only it needs);
  - `sympy` (26 MB);
  - the `librosa` chain: `numba`, `llvmlite` at 116 MB, `scikit-learn` and part of `scipy`.

  One script (`scripts/`) imports `sklearn`. They are probably leftovers from earlier experiments, and they affect only the developer environment. Removing them is the owner's call; see P5-F17.
- `av` (66 MB) is pulled in by `faster-whisper`, which `stt._stub_av()` replaces with a stub at runtime.
- **Disk outside the venv:**

  | Location | Size | Notes |
  |---|---|---|
  | Ollama models | 29 GB, 19 tags | includes `qwen2.5:14b-instruct` 9.0 GB and `mistral:7b-instruct` 4.4 GB, which no Nikki default uses; the `nikki-*` tuned tags share blobs with their bases |
  | LiteRT | 12 GB | about 4 GB of it generated caches |
  | Hugging Face cache | 3.3 GB | six Whisper variants, including `large-v3-turbo` at 1.6 GB |
  | Repo browser profiles | 1.16 GB | |

The packaged installer was not rebuilt in this audit. Project notes put the slim setup at 106.8 MB.

---

## 11. Hardware compatibility analysis

Memory figures are **estimates**: sums of components measured in isolation and in the live runs. None of the 2, 8 or 16 GB machines was tested.

| Target | Fits today with defaults? | Main problem | What fits |
|---|---|---|---|
| **32 GB RAM, RTX 4060 8 GB (primary)** | Yes, with VRAM 86% full at idle | Three LLM runtimes resident; no room for GPU Whisper; 37 s to ready | Everything, once one model is resident at a time (P5-F01) |
| **16 GB RAM, no or small GPU** (`balanced`, `low_memory()` false) | Mostly | `qwen2.5:7b` router skipped (needs 5.5 GB free VRAM); tool calls go to a CPU tools model (120–150 s first call, measured on this CPU); Kokoro +0.8 GB; Whisper `small` slower than real time on CPU for multilingual users | Gemma E2B on CPU (historical 1.9 s load, n=1) or SmolLM; keyword routing; `base.en` |
| **8 GB RAM, CPU only** (`low`, `low_memory()` true) | Risky | Nikki ≈ 0.7–0.9 GB private + Kokoro + any 1.5B+ CPU model (runner ≈ 2.1 GB RSS seen) + browser + the user's own apps | SmolLM or none, SAPI or Kokoro unloaded quickly, `tiny.en`/`base.en`, no camera features |
| **2 GB available for Nikki** | No, as configured | Kokoro alone can reach +0.83 GB; any tool-capable local model exceeds the budget | Lightweight profile: estimated ≈ 0.4–0.5 GB for Nikki with SAPI, plus 0.12–0.16 GB for `tiny.en`/`base.en`; SmolLM optional (553 MB model, CPU runner RSS not measured); no local browser agent |

---

## 12. Execution profiles: one architecture, three settings

**Principle:** one code path, one user experience. A profile only chooses defaults: which models may be resident, budgets, tick rates and which watchers run. An explicit setting in `.env` or the Hub always wins, as `resources.pick` already guarantees.

**Proposed shape.**
- Replace the three signals (`resources.profile()`, `ollama_manager.low_memory()`, `resources.tiny_machine()`) with one `ExecutionProfile`, chosen once at start from installed RAM, free RAM and detected GPU free VRAM, or forced with `NIKKI_PERFORMANCE_PROFILE`.
- The profile is a frozen dataclass that existing call sites read through `resources.pick` (unchanged API) and a few new fields.
- It gets a Hub surface: the active profile, the estimated resident memory per component, and a switch.

| Setting | A: Lightweight | B: Balanced | C: Performance |
|---|---|---|---|
| Chosen when | < 8 GB RAM or < 2 GB free, or forced | 8–16 GB, or no usable GPU | ≥ 16 GB and ≥ 6 GB free VRAM |
| Resident LLMs | none; SmolLM only on demand (`keep_alive` ≤ 2 min) | one chat model (Gemma E2B CPU or SmolLM); tools model on demand | one GPU model resident; router on demand or the same model routes |
| Routing | keyword intents + `capabilities` embeddings; no LLM routing | AI-first only with a tool shortlist (P5-F02); keywords first otherwise | AI-first with shortlist |
| Context | — | `num_ctx` sized to the shortlisted prompt | explicit `num_ctx`, logged overflow |
| STT | `tiny.en` / `base.en`, or cloud with consent | `base.en` (English) / `small` int8 (multilingual) | GPU `small` / `large-v3-turbo` when VRAM allows |
| TTS | SAPI (`light_voice`) | Kokoro, unloaded after 5 min, capped ORT arena | Kokoro or OmniVoice |
| Wake word | off by default; local keyword gate if on | local gate before full STT (P5-F09) | same |
| Avatar tick | 10 fps idle, 30 fps moving | 15 / 30 fps | 30 fps |
| Watchers | session and reminders only; others event-driven or off | event-driven set | event-driven set |
| Camera features | off | on request only | as configured |
| Hub | built on first open, tabs lazy | lazy tabs | lazy tabs, prebuilt after ready |
| Browser agent | user's own browser (extension) only | on demand, closes after idle | on demand |
| Warm-ups | none at start | staged after ready | staged after ready, GPU first |

All three profiles keep the same gateway, approvals, permission checks, voice-safety rules and memory behaviour. Profiles never switch any of them off.

---

## 13. Prioritized optimization backlog

Severity: **Critical**, a major performance or resource problem; **High**, a substantial opportunity; **Medium**, measurable but less urgent; **Low**, minor.

Priority 1 is the first to do. Ordering also weighs risk and dependencies (section 17).

### P5-F01: Three LLM runtimes resident; router pre-loaded with a 30-minute keep-alive

- **Severity:** Critical
- **Files:** `ai/request_router.py` (`KEEP_ALIVE = "30m"`, `warm()`, `GPU_FREE_NEEDED_MB`); `nikki/main.py` (`_prepare_brain` → `request_router.warm()`); `ai/smol_brain.py`; `ai/local_brain.py`; `ai/ollama_manager.py` (`server_env`, which sets `OLLAMA_MAX_LOADED_MODELS=1` only when `low_memory()`)
- **Current behaviour:** At start, Gemma E2B loads in LiteRT, `qwen2.5:7b-instruct` is warmed in Ollama for 30 minutes, and SmolLM is ensured and later loaded, although Gemma answers first.
- **Evidence:**
  - Idle VRAM was 7,054 / 8,188 MiB (`/api/ps`: router 4,528 + SmolLM 551 MiB).
  - Host RAM held by these processes: Ollama runners 684 + 403 MB RSS, `local_llm_server` 393 MB.
  - The router load took 21.8 s, inside the start-up window.
- **Impact:** No VRAM left for GPU Whisper (the user set `NIKKI_STT_DEVICE=cuda`) or anything else. About 1.5 GB of host RAM. Start-up contention.
- **Proposed improvement:**
  1. A residency policy per profile: at most one GPU model resident.
  2. Warm the router after "ready", or on the first utterance, with `keep_alive` from the profile.
  3. Leave SmolLM unloaded while Gemma is healthy.
  4. Evaluate Gemma E2B for routing as well as chat (tool support in LiteRT Gemma 4 is unverified), so one model does both.
- **Expected benefit (estimate):** About 5 GB of VRAM freed, about 1 GB of host RAM, and about 20 s less contention at start.
- **Regression risk:** Medium. The first routed request may pay a 21.8 s cold load. Routing accuracy must be re-checked if the model changes (`scripts/router_eval.py`, `ai_route_eval.py`; 0 false actions is the bar).
- **Complexity:** Medium
- **Priority:** 4

### P5-F02: Tool-calling prompts of about 3.6k tokens make CPU routing and planning unusable cold

- **Severity:** Critical (for Balanced and Lightweight hardware)
- **Files:** `ai/request_router.py` (`SYSTEM_PROMPT`, `route_tools`); `ai/planner.py` (`TOOL_DEFINITIONS`); `ai/llm.py` (`chat_with_tools`)
- **Current behaviour:** Every routed request sends a 3,486-character system prompt plus 40 tool schemas (12,793 characters). The planner sends 44 tools (14,615 characters).
- **Evidence:**
  - 3,609 prompt tokens (Qwen).
  - CPU first call: 150.3 s (prompt evaluation 143.8 s at 25 tok/s); 120.5 s with 4 threads.
  - GPU (throttled) first call: 25–47 s. Fast later calls depend only on the prefix cache.
- **Impact:** On a CPU machine, any tool call made after a model load or cache eviction takes minutes.
- **Proposed improvement:**
  1. Shortlist 6–10 tools per request using the existing `capabilities` scorer or keyword intents.
  2. Compact the schemas: shorter descriptions, examples moved out of the system prompt.
  3. Keep a byte-stable prefix order so the prefix cache keeps hitting.
  4. The Lightweight profile never routes through a CPU LLM.
- **Expected benefit (estimate):** At the measured 25–34 tok/s, a prompt of about 1k tokens would cut CPU prompt evaluation from about 107–144 s to about 30–40 s. That is still too slow for Lightweight, hence keyword routing there.
- **Regression risk:** High. Routing accuracy and false actions; `planner._permitted` must keep filtering by permission.
- **Complexity:** Medium–High
- **Priority:** 5

### P5-F03: Ollama context fixed at 4,096 while the router prompt is 3,609 tokens

- **Severity:** High
- **Files:** `ai/request_router.py` (`options` has no `num_ctx`); `ai/smol_brain.py` (`CONTEXT_TOKENS = 4096`); `ai/llm.py` (OpenAI-compatible calls cannot set `num_ctx`)
- **Current behaviour:** The router prompt plus 4 history turns plus 120 output tokens is sent into a 4,096-token window.
- **Evidence:** `/api/ps` showed `context_length 4096` for every model, and `prompt_eval_count` was 3,609–3,615 with no history.
- **Impact:** Ollama truncates prompts that overflow, which costs accuracy and also defeats the prefix cache. How often it overflows in real use was not measured.
- **Proposed improvement:**
  1. Send an explicit `num_ctx` per profile.
  2. Log when `prompt_eval_count + num_predict` comes near the context size.
  3. Shrink the prompt (P5-F02).
- **Expected benefit (estimate):** Removes silent truncation and cache misses.
- **Regression risk:** Low–Medium. A larger context uses more KV-cache VRAM; measure it.
- **Complexity:** Low
- **Priority:** 2

### P5-F04: Local OCR silently fails on every real screenshot (functional defect)

- **Severity:** High
- **Files:** `perception/ocr.py` (`_recognize_powershell`, `_in_process_available`)
- **Current behaviour:** With no `winrt` or `winsdk` installed, OCR runs PowerShell with the base64 PNG embedded in `-Command`.
- **Evidence:**
  - A full-screen PNG is 393,640 base64 characters → `[WinError 206] The filename or extension is too long` in 0.04 s, and `ocr_image` returns `""` (measured).
  - A 360×60 image works, taking 1.01 s.
- **Impact:** Proactive vision and screen questions lose OCR text whenever no vision model is available.
- **Proposed improvement:**
  1. Pipe the image through stdin (`-Command -` with the script reading `[Console]::In`), or a temp file under `DATA_DIR` deleted in `finally`. Prefer stdin: screen text should not touch disk.
  2. Downscale to at most 1280 px first.
  3. Optionally offer the small `winrt-Windows.Media.Ocr` packages for in-process OCR (an install decision for the owner).
- **Expected benefit (estimate):** OCR works. Each call costs about 1 s (PowerShell start-up) until in-process OCR is available.
- **Regression risk:** Low. Its tests mock `subprocess.run`.
- **Complexity:** Low
- **Priority:** 2

### P5-F05: The MCP SDK and other heavy modules are imported on the start-up path

- **Severity:** High
- **Files:** `core/mcp/__init__.py` (imports `client`, which imports `mcp`); `agent/gateway.py:20` (`from nikki.core.mcp.server_config import bundled_provider`); `perception/audio_level.py` (`sounddevice` at module level)
- **Current behaviour:** Importing the gateway runs the MCP package `__init__`, which loads the whole MCP client SDK and its pydantic types.
- **Evidence:** `-X importtime`: `nikki.core.mcp.server_config` 2.73 s cumulative, `mcp` 2.57 s, `mcp_types` 1.04 s self; `sounddevice` 0.58 s.
- **Impact:** About 2.6 s, roughly 35–45% of import time, on the main thread before any window appears.
- **Proposed improvement:**
  1. Make `nikki/core/mcp/__init__.py` lazy (a PEP 562 `__getattr__` that keeps the same public names), so `server_config` loads without `client`.
  2. Import `sounddevice` when the level meter starts.
- **Expected benefit (estimate):** About 2.5–3 s off every start (to be re-measured).
- **Regression risk:** Low. This touches the gateway's import chain only: no gateway logic, approval or policy changes. It is a Phase 4 file dependency, documented here.
- **Complexity:** Low
- **Priority:** 1

### P5-F06: The Hub is built eagerly before Nikki is usable

- **Severity:** High
- **Files:** `ui/bubble.py` `_run_application` (`NikkiAppWindow.get_instance` before `worker.start()`); `ui/ui_app_window.py:499-503` (4 eager tabs)
- **Current behaviour:** With `NIKKI_OPEN_APP=true` the Hub's Chat, Devices, AI Brain and Settings tabs are built on the main thread before the worker and the hotkeys start. Devices also starts a camera probe.
- **Evidence:** The gap from window shown to ready was 16.4 s with the Hub (run C) against 0.14 s without it (run L).
- **Impact:** About 16 s longer to ready. The window is visible but nothing works yet.
- **Proposed improvement:**
  1. Start the worker and hotkeys first, then build the Hub with `QTimer.singleShot` after the first paint.
  2. Wrap the four tabs in `ui_hub_shell.LazyPage`, as Help already is, which keeps the fixed tab indices.
  3. Probe cameras only when Devices is shown.
- **Expected benefit (estimate):** Ready about 10–16 s sooner; the exact figure needs a re-measure, because the gap includes contention.
- **Regression risk:** Medium. Hub tests assume built pages; project notes say tab indices are fixed.
- **Complexity:** Medium
- **Priority:** 3

### P5-F07: All warm-ups start at once

- **Severity:** High
- **Files:** `nikki/main.py` (`_prepare_brain` thread, `local_brain.start()`, `_start_local_api()`); `ai/request_router.py` `warm()` → `capabilities.warm()`; `ui/bubble.py` `_warm_up_speech`; `stt.calibrate()`
- **Current behaviour:** The router load, Gemma load, abilities embedding, SmolLM check, Kokoro worker, Whisper preload and mic calibration all start inside the first 40 s.
- **Evidence:**
  - The local API took about 30 s in run A against 3.3 s on its own.
  - Mic calibration took 5.9 s against 1.3 s in the lightweight run.
  - Kokoro's first synthesis ran at RTF 1.9–2.0 live against 0.8 on its own.
- **Impact:** A slow start and a slow first reply.
- **Proposed improvement:** A staged start-up scheduler:
  1. UI and hotkeys.
  2. Microphone and STT.
  3. The chat model.
  4. TTS.
  5. Router and embeddings, each after the previous stage reports ready, with profile-based skips.
- **Expected benefit (estimate):** A shorter time to ready and to the first reply. The size of the gain needs re-measuring.
- **Regression risk:** Medium. Features that assume warm models must handle "not yet". Most already do: `ready()` checks, offline lines.
- **Complexity:** Medium
- **Priority:** 3

### P5-F08: A 1 s main-thread block probing a server that has not started

- **Severity:** Medium
- **Files:** `ai/local_brain.py` (`_start_server` → `_healthy()`, `_HEALTH_TIMEOUT_S = 1.0`)
- **Current behaviour:** Before spawning the server it calls `requests.get(..., timeout=1.0)` on the main thread.
- **Evidence:** 1.01 s `ConnectTimeout` against a closed port (measured); the main-thread samples sat in `create_connection` at 1.4–2.1 s.
- **Impact:** 1 s added to every start in local mode.
- **Proposed improvement:** A 50 ms TCP connect probe first (`socket.create_connection(..., 0.05)`), or run `start()` on the brain-setup thread.
- **Expected benefit (estimate):** About 1 s.
- **Regression risk:** Low
- **Complexity:** Low
- **Priority:** 1

### P5-F09: The wake word runs full STT on every ambient phrase

- **Severity:** High
- **Files:** `interaction/stt.py` (`WakeWordMonitor._run`, `listen(require_wake_word=True)`)
- **Current behaviour:** Each loop opens the mic, waits 0.8 s for energy, records up to 4 s, transcribes with the configured backend, and then checks the phrase.
- **Evidence:** Code reading. A 4 s phrase costs 0.85–4.43 s of local Whisper (measured), or a Google round trip with audio upload. Idle cost not measured.
- **Impact:** CPU and network spent on background speech; ambient audio leaves the machine with Google STT.
- **Proposed improvement:**
  1. Put a local keyword spotter or VAD gate in front of full STT, for example openWakeWord or sherpa-onnx KWS on the existing ONNX Runtime, or `tiny.en` on a 1.5 s window as an interim gate.
  2. Keep one input stream open instead of reopening it every pass.
  3. A new package needs owner approval.
- **Expected benefit (estimate):** Ambient full transcriptions drop to only those that pass the gate.
- **Regression risk:** Medium–High. Wake recall and false accepts. Stop and interrupt phrases must keep working (`check_stop_interrupt`).
- **Complexity:** Medium–High
- **Priority:** 7

### P5-F10: Kokoro voice: 0.8 GB resident, slow first audio, pre-warmed on low-memory machines

- **Severity:** High
- **Files:** `interaction/kokoro_voice.py` (`_onnx_session`); `interaction/tts.py` (`_idle_unload_s`, `_ensure_worker`); `ui/bubble.py` (`_warm_up_speech`)
- **Current behaviour:** ONNX Runtime on CPU with the default arena and intra-op threads. Each sentence is synthesized whole before playback. The worker is pre-warmed on `low` when Kokoro is the backend. The voice never unloads on `high`. If the model files are missing, the speech worker (`tts._worker` → `_load_model` → `_load_kokoro`) downloads the ~311 MB fp32 model before the first queued line is spoken. `kokoro_voice.wanted()` keeps Kokoro on for any machine of 6 GB or more, so an 8 GB laptop gets the download and the 0.8 GB voice.
- **Evidence:** +382 MB after load, +829 MB after synthesis; RTF 0.77–1.28 today, 1.9–2.0 live; 1.26 s for "Okay, done." (measured); historical RTF 0.23. The test suite's 5 teardown errors (section 14.1, class E) are this download path starting inside tests; `tests/conftest.py` blocks the request.
- **Impact:** About 0.8 GB of RAM and 1–11 s to first audio.
- **Proposed improvement:**
  1. Test `enable_cpu_mem_arena=False` or a `kSameAsRequested` arena, and `intra_op_num_threads` equal to the P-core count.
  2. Synthesize the first clause, not the whole first sentence.
  3. Lightweight uses SAPI (10–40 ms, 37 MB, measured) and never starts a Kokoro download on its own; the Hub offers it.
  4. Unload after idle on every profile.
- **Expected benefit (estimate):** Several hundred MB, and a faster first audio; both must be measured.
- **Regression risk:** Low–Medium. Voice quality; arena changes can slow synthesis.
- **Complexity:** Low–Medium
- **Priority:** 6

### P5-F11: Multilingual users get Whisper `small` on CPU, slower than real time

- **Severity:** High (CPU targets)
- **Files:** `core/config.py` (`default_stt_model`, `stt_model_for`); `interaction/stt.py` (`_whisper_pass`, `detect_language`)
- **Current behaviour:** Any non-English language forces `small`. A detection pass runs before transcription. Decoding uses the default `beam_size=5`.
- **Evidence:** `small` on CPU took 4.43 s for 3.95 s of audio and 5.15 s to load (measured), and that was without the detection pass. `base.en` took 1.22 s.
- **Impact:** Voice turns slower than real time for Telugu and Hindi users without a GPU.
- **Proposed improvement:**
  1. Measure `beam_size=1` and `without_timestamps=True`.
  2. Reuse the detection result across a conversation.
  3. Per profile: GPU `small` when VRAM is free (P5-F01 frees it); English-only users keep `base.en`.
- **Expected benefit (estimate):** Not quantified; measure.
- **Regression risk:** Medium. Telugu and Hindi accuracy (`config.default_stt_model` notes that `base` writes Hindi in Urdu script).
- **Complexity:** Low
- **Priority:** 6

### P5-F12: Idle polling, 30 fps repaint and about 100 threads

- **Severity:** Medium
- **Files:** `avatar/ui_animation.py` `_on_anim_tick`; `ui/ui_shared.py` (`_ANIM_TICK_MS = 33`); `ui/bubble.py` (`_TOP_CHECK_MS`); `perception/window_watch.py`; `companion/session_watch.py`, `music_sense.py`, `dev_watch.py`; `ai/context.py`; `ui/ui_wander.py`, `ui_perch.py`
- **Current behaviour:** About six 2-second poll threads, a 30 fps tick that repaints every time, and 84–100 threads at idle.
- **Evidence:** Idle CPU 3.3–5.5% of a core against 0.5% for the lightweight set; 100 against 59 threads (measured). No per-source breakdown yet.
- **Impact:** Battery, background CPU and memory.
- **Proposed improvement:**
  1. Repaint only when the frame or position changes.
  2. Use 10–15 fps while idle or sitting.
  3. Move the window, foreground and lock watchers onto one `SetWinEventHook` / WTS notification thread, and music onto audio-session notifications.
  4. Run the remaining polls from one scheduler thread.
- **Expected benefit (estimate):** Idle CPU toward the 0.5% floor; to be decomposed by A/B runs first.
- **Regression risk:** Medium. Missed events; COM and hook thread affinity, where the user's logs show native crashes.
- **Complexity:** Medium
- **Priority:** 8

### P5-F13: Three different "small machine" signals

- **Severity:** Medium
- **Files:** `core/resources.py` (`LOW_RAM_GB = 8.5`, `BALANCED_RAM_GB = 16.5`, `TINY_RAM_GB = 6.0`); `ai/ollama_manager.py` (`_LOW_MEMORY_BELOW_BYTES = 12 GB`)
- **Current behaviour:** A 10 GB machine is `balanced` for the avatar and STT but `low_memory()` for Ollama. Nothing reads free VRAM except the router.
- **Evidence:** Code.
- **Impact:** Inconsistent defaults, and no way to express a 2 GB budget.
- **Proposed improvement:** A single `ExecutionProfile` (section 12) with one detection pass (RAM, free RAM, VRAM) and a Hub surface.
- **Expected benefit (estimate):** Predictable resource use; a prerequisite for the profiles.
- **Regression risk:** Medium. Defaults change on 8–16 GB machines.
- **Complexity:** Medium
- **Priority:** 4

### P5-F14: Serial LLM fallback with no per-turn deadline

- **Severity:** Medium
- **Files:** `ai/llm.py` (`_complete_message`, `_effective_timeout` ≥ 22 s local, `_MAX_TRANSPORT_RETRIES`)
- **Current behaviour:** Each endpoint is tried in turn with its own timeout and a retry.
- **Evidence:** Code; a refused loopback connect waits out its timeout on Windows (1.01 s measured with a 1 s timeout).
- **Impact:** With a local model hung or stalled, the worst case is well over 44 s before the offline line (not measured).
- **Proposed improvement:**
  1. A per-turn deadline shared across endpoints.
  2. Separate connect and read timeouts (for example `(0.3, 22)`).
  3. One pooled `requests.Session` per endpoint (P5-F15).
- **Expected benefit (estimate):** Bounded worst-case latency.
- **Regression risk:** Low–Medium. Slow but healthy CPU models need a long read timeout, which is profile-dependent.
- **Complexity:** Low
- **Priority:** 2

### P5-F15: No HTTP connection reuse for local endpoints

- **Severity:** Low
- **Files:** `ai/llm.py`, `ai/request_router.py`, `ai/local_brain.py`, `ai/smol_brain.py` (module-level `requests.post` / `get`)
- **Current behaviour:** A new TCP connection per call, including the health checks every 10–15 s.
- **Evidence:** Code; loopback connect cost not measured. It is probably milliseconds.
- **Impact:** Minor.
- **Proposed improvement:** Shared sessions.
- **Expected benefit (estimate):** Small.
- **Regression risk:** Low
- **Complexity:** Low
- **Priority:** 9

### P5-F16: Camera probing and always-on presence capture

- **Severity:** Medium
- **Files:** `perception/camera.py` (`list_available_cameras`); `perception/presence.py`; `ui/ui_app_window.py` (`_refresh_camera_devices`)
- **Current behaviour:** Presence scan probes indices 0–4 (about 1.8 s) and then keeps camera 0 open. The Hub probes again when it is built.
- **Evidence:** Debug log `camera action=probing indices=[0..4]` → `opened` about 1.8 s later (measured). Two native crash stacks sit in `list_available_cameras` (historical).
- **Impact:** CPU, privacy indicator always on, crash surface.
- **Proposed improvement:**
  1. Cache the probe result, so the configured index opens directly.
  2. Sample presence at 1–2 fps and release the camera between bursts, or start it only on request in the Lightweight and Balanced profiles.
- **Expected benefit (estimate):** Not quantified (A/B run needed).
- **Regression risk:** Low–Medium. Presence latency.
- **Complexity:** Low–Medium
- **Priority:** 8

### P5-F17: Heavy optional features in the core install; orphan packages in the dev venv

- **Severity:** Medium
- **Files:** `pyproject.toml`, `requirements.txt`, `packaging/`, `core/deps_check.py`
- **Current behaviour:** The following are core dependencies: `opencv-contrib-python`, `playwright`, `mcp`/`fastapi`/`uvicorn`, `pyautogui`, `uiautomation`. The dev venv also holds `gradio`, `pandas`, `sympy` and the `librosa` chain (`numba`, `llvmlite`, `scikit-learn`), which nothing in `nikki/` imports.
- **Evidence:** Package sizes and an import scan (section 10).
- **Impact:** Install size, and import cost when imported eagerly.
- **Proposed improvement:**
  1. Extras: `[vision]` for OpenCV and face auth, `[browser]` for Playwright, `[api]` for FastAPI, uvicorn and MCP. `deps_check` already turns features off when a package is missing.
  2. The owner decides whether to clean the dev venv; nothing was uninstalled in this audit.
- **Expected benefit (estimate):** Smaller Lightweight installs; up to about 350 MB less in the dev venv.
- **Regression risk:** Medium. A feature silently missing on upgrade; needs a clear Hub notice.
- **Complexity:** Medium
- **Priority:** 9

### P5-F18: Model and cache disk usage

- **Severity:** Low
- **Files:** `ui/ui_hub_runtime.py` (AI Brain page); `core/model_downloader.py`
- **Current behaviour:** Ollama holds 29 GB (including `qwen2.5:14b` 9 GB and `mistral` 4.4 GB, which Nikki's defaults do not use). The Hugging Face cache holds six Whisper variants (`large-v3-turbo` 1.6 GB). LiteRT caches take about 4 GB.
- **Evidence:** Disk scan.
- **Impact:** Disk space only.
- **Proposed improvement:** Show per-model disk use in the Hub and offer removal of models Nikki does not use. Never delete automatically.
- **Expected benefit (estimate):** Up to about 15 GB on this machine, if the owner chooses.
- **Regression risk:** Low
- **Complexity:** Low
- **Priority:** 10

---

## 14. Risks and regression considerations

- **Safety is not tunable.** No optimization may skip or shorten approval prompts, `gateway`/`policy` checks, permission checks (`planner._permitted`, `permissions.is_granted`), execution verification (UIA verify windows, before-and-after screenshots), voice-safety rules (stop and interrupt phrases, distress handling) or memory-deletion behaviour. Each implementation task must re-run `test_agent_approvals.py`, `test_network_lookup_permission.py`, `test_barge_in_handoff.py` and the gateway and policy tests.
- **Routing accuracy.** P5-F01, F02 and F03 change what the router model sees. Before and after each, re-run `scripts/router_eval.py` / `ai_route_eval.py`; project notes give the bar as 186/193 with 0 false actions. Dataset v8 stays as it is.
- **Laziness moves failures later.** P5-F05, F06 and F07 turn start-up crashes into first-use failures. Every lazy component needs a visible "loading" state and a tested failure path.
- **Native stability.** Event hooks (P5-F12), camera changes (P5-F16) and ONNX Runtime threading (P5-F10) sit near the code paths where the user's logs show native faults. Change one thing at a time, with long runs between.
- **Phase 4 files touched by proposals:** `agent/gateway.py`'s import chain (P5-F05, import mechanics only). `ai/request_router.py` and `planner.py` (P5-F02) are not Phase 4 execution files, but they feed `run_task`.
- **Measurement validity.** The GPU was throttled; re-baseline before judging any GPU-side gain.

### 14.1 Existing test-suite results

Run: `pytest tests --ignore=tests/test_every_intent.py -p no:cacheprovider -q --junitxml=…`, 2026-12-23, 02:55–03:18 IST. Totals come from the junit XML. These failures exist before any Phase 5 change and are kept separate from the performance findings: this audit changed no source, test or dataset file.

| Tests | Passed | Failed | Errors | Skipped | Time |
|---|---|---|---|---|---|
| 8,027 | 7,972 | 24 | 5 | 26 | 1,372 s |

Conditions: the run overlapped this audit's live app runs and another session's pytest run. Timing-sensitive tests are less reliable under that load.

Every failing ID belongs to a class the Phase 4 report already lists (`docs/nikki-phase-4/PHASE_4_REMAINING_WORK_COMPLETION_REPORT.md` §5, `P4-R6_APPROVAL_PERMISSION_IMPLEMENTATION_REPORT.md` §8.1):

| Class (Phase 4 label) | Cause | Count | Tests |
|---|---|---|---|
| A | `tests/fixtures/conversation_benchmark/unseen_v1.jsonl` is CRLF in the working copy, so its pinned hash and the training gate fail | 8 | `conversation_benchmark` frozen hash; `dialogue_classifier_scaffold` h2, h4; `dialogue_classifier_shadow` v6 (L3); `dialogue_classifier_train` v5 gate, determinism; `review_workflow` m5 gate; `training_pipeline` duplicate run |
| B | Stale dataset assertions (v4 row count; latest is v8, the test expects v7) | 2 | `review_workflow::test_v4_dataset…`; `training_pipeline::test_latest_dataset…` |
| C | Also failed on the Phase 4 baseline | 12 | `scenarios[file_runner_rename]`; `agent_control_skydive` undo; `e2e_live_skydive` offline; `dashboard`; `day7` env_example (`NIKKI_DIALOGUE_CLASSIFIER*` not documented); `preference_recall` ×2; `routing_eval` timer ×2; `screen_inspector`; `suggestion_flow` ×2 |
| D | Timing or clock | 2 | `tts_lazy_import`; `day6_proactive_focus` |
| E | Leaked Kokoro download thread, failing at teardown through the conftest HTTP guard (P5-F10) | 5 errors | `agent_follow_ups`; `agent_injection` ×3; `agent_idle_close` |

- **New causes: 0.** One ID is new: `test_agent_idle_close::test_browser_the_user_is_using_stays_open`, a class E error. The leaked thread fails whichever test is running when its request fires, so which test gets hit varies from run to run.
- Several Phase 4 baseline failures passed in this run: `scenarios[file_recycle_approved]`, `follow_up_references` entity, `mixed_download_and_move`, `orchestrator_a4`. This is not counted as a fix.
- `suggestion_flow` reports "Your Downloads folder has 38 items", so the test reads the real Downloads folder: it is environment-dependent, not a performance issue.
- The faulthandler printed `Windows fatal exception: code 0x80010108` (`RPC_E_DISCONNECTED`, COM) 7 times. The process carried on each time. Same family as the native faults in the baseline, section 11.
- `test_every_intent.py` was not run in this audit. Phase 4 reported 548/548.

---

## 15. Measurement methodology

- **Isolation.** Each component was loaded in its own fresh interpreter, with RSS read before and after. Each Ollama model was unloaded before its run and measured one at a time in the foreground.
- **Live runs.**
  - The real `main.py` was started with the user's `.env` and a scratch `NIKKI_DATA_DIR` holding copies of the onboarding, setup and permission markers, with a junction to `data/models`.
  - Outbound privacy paths were turned off: proactive vision, wake word, crash uploads.
  - Every stdout line was timestamped against process start.
  - The process tree was sampled every second with psutil: working set, private bytes, threads and CPU-time delta. VRAM came from `nvidia-smi` and models from `/api/ps`.
  - After each run the tree was killed child-first, models were unloaded, and the `.env` hash was checked.
- **Attribution.** A scratch wrapper sampled every thread's stack every 200 ms (`sys._current_frames`), with no source change.
- **Historical data.** The user's `data/local_brain.log*` (135 Gemma starts), the 2026-12-11 debug log and `data/nikki.log`.
- **What was not done:** no source, test, dataset, configuration, memory or model change; no downloads or installs; no reboots; nothing sent to cloud services.

Full commands: [baseline §9](P5-R1_PERFORMANCE_BASELINE.md#9-reproduction-commands).

---

## 16. Missing measurements and how to obtain them

In order of importance:

1. **An unthrottled GPU baseline.** Fix the P8 power cap, then re-run baseline §9.2–9.4: Gemma, router and Whisper on GPU.
2. **End-to-end voice turn latency.** Ten scripted phrases with `NIKKI_DEBUG=true`; read `core/latency.py` stt / llm / tts / turn from the debug HUD. Needs the owner to speak, and consent for Google STT.
3. **Idle CPU broken down by source.** Several 120 s runs that each turn off one thing (presence, app awareness, cursor follow / window sit, voice interrupt, wake word with local Whisper) and compare against run C.
4. **Long-run memory growth.** An 8-hour run sampling RSS and USS every 60 s.
5. **UIA and browser-agent latency.** `scripts/desktop_control_eval.py` against `scripts/desktop_fixture_app.py`, and `scripts/measure_agent.py` with a scratch browser profile.
6. **True cold start.** Once after a reboot.
7. **8, 16 and 2 GB targets.** A VM or real hardware with `NIKKI_PERFORMANCE_PROFILE` forced, building features up from the Lightweight set.
8. **Context overflow rate.** Log `prompt_eval_count` against `num_ctx` from real router calls for a day (after P5-F03's logging).

The baseline's [§10](P5-R1_PERFORMANCE_BASELINE.md#10-metrics-not-measured-and-how-to-get-them) lists the commands.

---

## 17. Recommended implementation order

Each step is one approved task, with before-and-after numbers from the baseline harness and the full test suite green apart from the pre-existing failures in §14.1.

| Step | Task | Findings | Why this order |
|---|---|---|---|
| P5-R2 | **Start-up quick wins + permanent perf harness.** Commit the baseline harness as a dev script (`scripts/perf_baseline.py`); lazy MCP package import; `sounddevice` deferred; local-brain probe off the main thread | F05, F08 | Lowest risk, largest certain start-up gain, gives every later step a one-command measurement |
| P5-R3 | **Correctness-adjacent fixes.** OCR through stdin and downscale; explicit `num_ctx` plus overflow logging; per-turn LLM deadline with connect/read timeouts | F04, F03, F14 | Small, contained, fixes silent failures |
| P5-R4 | **Staged start-up and lazy Hub.** | F06, F07 | Large time-to-ready gain; needs P5-R2's harness to prove it |
| P5-R5 | **Execution profile + model residency policy.** | F13, F01 | Frees about 5 GB of VRAM; the base for every profile-dependent default |
| P5-R6 | **Tool shortlist and prompt diet.** | F02 | Highest accuracy risk; needs the router eval and P5-R5's profiles |
| P5-R7 | **Voice:** Kokoro arena and threads, first-clause synthesis, SAPI in Lightweight; Whisper beam and model per profile | F10, F11 | Per-profile defaults come from P5-R5 |
| P5-R8 | **Local wake-word gate.** | F09 | Needs a new-dependency decision and voice-safety review |
| P5-R9 | **Event-driven watchers and frame-diff repaint;** camera probe caching | F12, F16 | Touches native and COM threading; do it late, one watcher at a time |
| P5-R10 | **Dependency extras and Hub disk view.** | F17, F18, F15 | Packaging change; after the behaviour work |

**Proposed next task: P5-R2, start-up quick wins plus the permanent performance harness.** It is not started; it waits for explicit approval.

### Decisions for the owner

1. Fix the GPU power state before P5-R2, so the "before" numbers are valid.
2. Whether a new wake-word package (openWakeWord or sherpa-onnx) is acceptable (P5-R8).
3. Whether to clean the orphan packages out of the dev venv and remove the Ollama and Whisper models Nikki does not use (P5-F17, F18).
4. Whether Lightweight should default to the SAPI voice (plainer, but 37 MB).
