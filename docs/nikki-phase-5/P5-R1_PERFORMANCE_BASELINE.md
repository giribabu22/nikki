# P5-R1 Performance Baseline

Measured 2026-12-23 on the primary development machine, against the working tree as of commit `689e0881` plus the uncommitted Phase 4 changes (not modified). Every number below was measured in this session unless it is labelled **historical** (read from the user's own logs) or **not measured**.

Companion document: [P5-R1_PERFORMANCE_AUDIT.md](P5-R1_PERFORMANCE_AUDIT.md).

---

## 1. Read this first: the conditions behind these numbers

Two conditions affected the measurements. Without them the numbers are easy to misread.

### 1.1 The GPU was power-throttled

During every GPU measurement the RTX 4060 stayed in performance state **P8 at 210 MHz** while at 100% utilization. Its maximum clock is 3105 MHz, and it drew 5.9–6.6 W.

`nvidia-smi -q -d PERFORMANCE` reported **SW Power Cap: Active** and **SW Thermal Slowdown: Active**. The HW Power Braking counter stood at about 86 s. The machine was on AC power with the battery reporting 0%, under the Windows "Balanced" power plan.

Effect: `qwen2.5:1.5b-instruct`, fully in VRAM, generated **6.1 tok/s**. An unthrottled RTX 4060 is normally an order of magnitude faster.

**Treat every GPU timing in this document as a throttled-state measurement.** Re-run section 9's commands once the GPU reaches P0/P2 under load. Fixing power settings was out of scope: the audit may not change system settings.

The CPU may have been limited too. Kokoro synthesis ran at RTF 0.77–1.28 today. The user's own debug log from 2026-12-11 shows RTF 0.23 for the same model: 0.594 s of synthesis for 2.556 s of audio (historical).

### 1.2 The machine was not idle

- System CPU before the benchmarks was 8–55%, from VS Code, Opera, WSL and Defender.
- A `pytest` run started by another session was running during the live app runs; I did not stop it.
- One live run overlapped Ollama loading a 7B model.

The CPU percentages for Nikki's own processes are per-process, so that load does not add to them. Wall-clock timings are inflated by it.

---

## 2. Environment

| Item | Value | How obtained |
|---|---|---|
| OS | Windows 11 Home Single Language 10.0.26300 | session environment |
| Python | 3.11.15 (`.venv`) | `.venv/Scripts/python.exe --version` |
| RAM | 31.7 GB total, 12.0–14.9 GB available during runs | `psutil.virtual_memory()` |
| CPU | 14 physical / 20 logical cores | `psutil.cpu_count()` |
| GPU | NVIDIA GeForce RTX 4060 Laptop, 8188 MiB, driver 617.71, CUDA UMD 13.4 | `nvidia-smi` |
| Ollama | 0.32.5, 19 model tags installed | `ollama list`, `/api/version` |
| LiteRT-LM | `litert-lm-api` 0.19.0, models `gemma4-e2b`, `gemma4-e4b` | `~/.litert-lm/models` |
| Nikki profile chosen | `high` (32 GB RAM) | startup log line |
| User config (relevant) | `NIKKI_LLM_BACKEND=local` (Gemma E2B on GPU), `NIKKI_ROUTER_MODEL=qwen2.5:7b-instruct`, `NIKKI_STT_BACKEND=google`, `NIKKI_STT_DEVICE=cuda`, `NIKKI_STT_LANGUAGE=en,te,hi`, `NIKKI_WAKE_WORD=true`, `NIKKI_PROACTIVE_VISION=true`, `NIKKI_PRESENCE_SCAN=true`, `NIKKI_OPEN_APP=true`, `NIKKI_EMBED_RECALL=true` | `.env` (read only) |

`.env` lines 69, 70 and 73 (`;(M434SP))`, `;(OnePlus …))`) cause three `python-dotenv could not parse statement` warnings on every start. They were left as they are.

---

## 3. Start-up

### 3.1 Import cost, fresh interpreter (three runs)

Command: section 9.1.

| Stage | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| `nikki.core.config` | 0.19 s | 0.17 s | 0.09 s |
| `PySide6.QtWidgets` | 0.33 s | 0.32 s | 0.18 s |
| `nikki.ai.local_brain` | 1.06 s | 0.82 s | 0.63 s |
| `nikki.ui.bubble` | **8.02 s** | **4.56 s** | **5.27 s** |
| Total | 9.60 s | 5.87 s | 6.18 s |
| RSS after imports | 157 MB | 157 MB | 156 MB |
| Modules loaded | 1223 | 1223 | 1223 |

### 3.2 Heaviest imports (`python -X importtime`, one run, 7.09 s total)

| Module | Cumulative | Note |
|---|---|---|
| `nikki.ui.bubble` | 5.68 s | top-level UI module |
| `nikki.automation.commands` | 3.68 s | imported by bubble |
| `nikki.agent.intents` → `control` → `task_runner` → `gateway` | 2.86 → 2.77 s | one chain |
| `nikki.core.mcp.server_config` → `nikki.core.mcp` → `mcp` SDK | **2.73 s / 2.57 s** | `gateway` needs only `bundled_provider`; the package `__init__` pulls the whole MCP client SDK |
| `mcp_types` (self) | 1.04 s | generated pydantic types for two protocol versions |
| `requests` | 0.72 s | |
| `nikki.interaction.tts` | 0.72 s | |
| `sounddevice` (self) | 0.58 s | imported by `perception.audio_level` at bubble import |
| `numpy` | 0.58 s | |

### 3.3 Live app start: time to milestones

Harness: section 9.5. The app was started from `main.py` with the user's `.env`, plus these overrides:

- **Privacy overrides:** `NIKKI_PROACTIVE_VISION=false`, `NIKKI_WAKE_WORD=false`, `NIKKI_CRASH_REPORTS=false`.
- **Measurement overrides:** `NIKKI_AUTO_RESTART=false`, `NIKKI_DEBUG=true`.
- **Data:** a scratch `NIKKI_DATA_DIR` holding copies of the onboarding, setup and permission markers, with a junction to `data/models`. The user's real memory database was not used.

Times are seconds from process start.

| Milestone (stdout line) | A: user config, first launch | C: user config, repeat | L: lightweight config |
|---|---|---|---|
| first output | 0.95 | 0.67 | 0.49 |
| `brain:` status (SmolLM/Ollama check) | 6.26 | 2.71 | 1.73 |
| local brain launch requested | 7.30 | 3.58 | (off) |
| `local API listening` | 36.99 | 15.46 | (off) |
| `Initializing companion window` | 39.13 | 18.83 | 4.75 |
| `Showing companion window` | **41.63** | **20.68** | **5.73** |
| `local brain ready` (Gemma E2B, GPU) | 48.40 | 34.99 | (off) |
| `press Ctrl+Alt+N anywhere to talk` (**ready**) | not reached ¹ | **37.09** | **5.87** |
| `Pre-warming voice & speech services` | — | 37.88 | 7.51 |
| microphone calibrated | — | 43.75 | 8.82 |
| `using the Kokoro voice` (first speech) | 74.52 | 47.35 | 13.16 |

¹ Run A and the first sampled run did not have `setup_done.json` in their scratch data dir. A modal Setup dialog opened from the splash screen and held the main thread, so "ready" never printed. Setup's Save writes the real repo `.env`, and it did once: section 8 has the details and the fix.

Lightweight config L means: `NIKKI_PERFORMANCE_PROFILE=low`, no local or cloud brain, `NIKKI_AI_FIRST=false`, `NIKKI_SMOLLM=false`, STT on CPU, Hub not opened, and UI automation, app awareness, embedding recall, local API, passive memory, presence, voice interrupt and conversation mode all off.

**Window shown → ready:** 16.4 s in run C, where `NIKKI_OPEN_APP=true` builds the Hub on the main thread, against 0.14 s in run L, where the Hub is off.

### 3.4 Where the main thread spent its time (stack sampling)

A scratch wrapper sampled every thread's stack every 200 ms (section 9.6).

| Window | Main thread was mostly in |
|---|---|
| 0–9 s | module imports (`importlib` path stats and `get_data`); about 1 s in `requests.get` → `create_connection` |
| 9–14.5 s | `bubble` import (`perception.audio_level` → `sounddevice`), then `Bubble.__init__` building `ui_chat_bar`, `ui_interview_dashboard`, menu icons |
| 14.5 s → | the modal Setup dialog (artifact, see note ¹) |

The `requests.get` block is `local_brain._healthy()` probing the not-yet-started server on port 9379. On Windows a refused loopback connect waits out the whole timeout, measured at **1.01 s** (`ConnectTimeout` with `timeout=1.0`). Ollama answered in 0.01 s.

Isolated cost of the local API: importing `nikki.api.app` took 1.30 s and `start_local_api()` 2.01 s. In run A the same step took about 30 s, because it overlapped the router warm-up (Ollama loading `qwen2.5:7b-instruct`), the Gemma load and `capabilities.warm()` on other threads.

---

## 4. Memory

### 4.1 Live app, whole process tree

Sampled once a second. RSS is the Windows working set; "private" is psutil USS, sampled every tenth sample.

| Process | C: user config, idle 69–120 s | C: start-up 0–37 s | L: lightweight, idle 69–120 s |
|---|---|---|---|
| Nikki main (`main.py`) | **509 MB** RSS, **884 MB** private; peak RSS 1044 MB | 160 MB mean RSS | **414 MB** RSS, **722 MB** private; peak RSS 825 MB |
| `local_llm_server` (Gemma E2B, LiteRT, GPU) | 393 MB RSS, 532 MB private; peak 818 MB | 256 MB | — |
| Ollama runner for `nikki-smollm2-360m` (GPU) ² | 403 MB RSS, 319 MB private | | — |
| Ollama runner for `qwen2.5:7b-instruct` router (GPU) ² | 684 MB RSS, 601 MB private | | — |
| **Total host RAM** | **≈ 2.9 GB RSS** (1.81 GB Nikki tree + 1.09 GB Ollama runners) | | **≈ 0.41 GB RSS / 0.72 GB private** |
| Threads in Nikki main | 100 (runs A and B: 84 and 81) | 40 | 59 |
| VRAM in use | **7054 MiB of 8188 (86%)** | peak 6337 MiB | 0 MiB |
| Ollama models resident | `qwen2.5:7b-instruct` 4528 MiB + `nikki-smollm2-360m` 551 MiB | | none |

² The runners are children of `ollama.exe`, not of Nikki. They were measured separately by loading each model the way Nikki does (section 9.4).

The VRAM total breaks down as 7054 MiB = 4528 (router) + 551 (SmolLM) + about 1975 for LiteRT Gemma E2B and the desktop. No STT model was on the GPU, because the user's STT backend is Google.

### 4.2 Components in isolation

Each was loaded in a fresh interpreter (section 9.3).

| Component | Load time | RSS added | Notes |
|---|---|---|---|
| Kokoro-82M fp32 (ONNX Runtime CPU) | 1.80 s | +382 MB after load, **+829 MB after three syntheses** | ORT arena growth |
| MiniLM-L6 embeddings (ONNX) | 1.34 s | +143 MB | |
| Whisper `tiny.en` CPU int8 | 1.91 s | +116 MB | |
| Whisper `base.en` CPU int8 | 2.17 s | +163 MB | |
| Whisper `small` CPU int8 (the user's `en,te,hi` needs `small`) | 5.15 s | +349 MB | |
| Whisper `small` CUDA fp16 | 7.70 s (throttled GPU) | +655 MB host | |
| Windows SAPI "light voice" | 0.00 s | +37 MB | |
| Python + Nikki imports to `bubble` | 5.9–9.6 s | 157 MB | section 3.1 |

---

## 5. CPU

### 5.1 Live app (percent of one core; 100% = one logical core)

| Process / phase | Mean | p95 | Max |
|---|---|---|---|
| Nikki main, start-up 0–37 s (run C) | 71.4% | 205% | 271% |
| `local_llm_server`, start-up (run C) | 60.8% | 188% | 195% |
| **Nikki main, idle (run C, user config)** | **5.5%** | 19.0% | 97.1% |
| Nikki main, idle (run A, user config) | 3.3% | 8.3% | 82.9% |
| Nikki main, idle (sampled run B, includes the sampler's own cost) | 11.1% | 19.7% | 350% |
| `local_llm_server`, idle | 0.1–0.9% | 1.2–4.1% | 3.7–25% |
| **Nikki main, idle (run L, lightweight)** | **0.5%** | 1.7% | 8.5% |

"Idle" means nobody was talking to her. The 2D avatar still animates, she may walk, and her background watchers run.

### 5.2 Background activity found in code

Polling periods (see audit section 9):

- 2D avatar tick: 33 ms, repaints every tick.
- Window-on-top check, `WindowMoveWatcher`, `SessionWatcher`, `DevWatcher`, music sensing (pycaw COM) and the app-awareness poll: 2 s each, each on its own thread.
- Wander: 600 ms; perch follow: 1 s.
- Notifications poll: 3 s (off by default).
- Proactive vision: 15 s; local-brain health: 10 s; SmolLM recheck: 15 s.
- Orchestrator tick: 60 s; weather: 30 min.
- Presence scan (camera): probes indices 0–4, then opens the camera. Seen at 102 s in run C.

---

## 6. LLM

### 6.1 Prompt sizes (measured from the code)

| Prompt | Size |
|---|---|
| Router system prompt (`request_router.SYSTEM_PROMPT`) | 3,486 chars |
| Router tool schemas (`route_tools()`, 40 tools) | 12,793 chars JSON |
| → router prompt as tokenized by Qwen 2.5 | **3,609–3,615 tokens** before any history |
| Planner tool schemas (`planner.TOOL_DEFINITIONS`, 44 tools) | 14,615 chars JSON |
| Conversation system prompt (`llm._STRUCTURED_SYSTEM_PROMPT`) | 3,592 chars, plus context |
| Ollama context length for every model loaded | **4,096 tokens** (`/api/ps`); no `num_ctx` is sent |

### 6.2 Ollama, routing prompt with tools, GPU (throttled, P8 / 210 MHz)

Method: unload the model, then send three utterances in a row: "put on some chill music", "i had a long day at work", "remind me to call rahul tomorrow at 5". Settings: `temperature 0`, `num_predict 120`. SmolLM was sent the system prompt only, without tools, because it cannot call tools.

| Model | Run | Wall | Load | Prompt tokens | Prompt eval | Gen tok/s | VRAM |
|---|---|---|---|---|---|---|---|
| `smollm2:360m-instruct-q8_0` | cold | 7.17 s | 4.91 s | 989 | 1.46 s (679 tok/s) | 14.0 | 657 MiB |
| | warm ×2 | 1.20–1.37 s | 0.26 s | 991–996 | 0.14–0.15 s (prefix cache) | 14.1–14.2 | |
| `qwen2.5:1.5b-instruct` | cold | **25.37 s** | 7.98 s | 3,609 | 15.87 s (228 tok/s) | 6.1 | 1219 MiB |
| | warm ×2 | 1.31–8.36 s | 0.70–0.81 s | 3,611–3,615 | 0.25 s (cache) | 5.7–10.8 | |
| `qwen2.5:3b` | cold | **46.52 s** | 9.71 s | 3,609 | 30.49 s (118 tok/s) | 3.5 | 2171 MiB |
| | warm ×2 | 1.55–10.78 s | 0.75–1.04 s | 3,611–3,615 | 0.43–0.44 s (cache) | 3.5–6.6 | |

Load only, GPU: `gemma3:4b` took 32.35 s and used 3741 MiB of VRAM. `qwen2.5:7b-instruct` (Nikki's router) took **21.82 s** and used **4633 MiB**. Generation for these two was not benchmarked: at the throttled clock it would have taken many minutes and measured the power cap, not the model.

### 6.3 Ollama, routing prompt with tools, CPU only (`num_gpu: 0`): the Lightweight target

| Model | Run | Wall | Prompt eval | Gen tok/s |
|---|---|---|---|---|
| `smollm2:360m-instruct-q8_0` (no tools, 989 tokens) | cold | 20.13 s | 16.81 s (58.8 tok/s) | 11.8 |
| | warm ×2 | 1.52–1.76 s | 0.24–0.36 s | 12.9–18.3 |
| `qwen2.5:1.5b-instruct`, default threads | cold | **150.28 s** | **143.82 s (25.1 tok/s)** | 4.9 |
| | warm ×2 | 2.81–22.83 s | 0.95–1.37 s | 3.4–9.4 |
| `qwen2.5:1.5b-instruct`, `num_thread: 4` | cold | **120.50 s** | 106.64 s (33.8 tok/s) | 8.8 |
| | warm ×2 | 1.34–7.02 s | 0.39–0.53 s | 7.6–25.6 |

Four threads beat the default thread count on this hybrid CPU, which has performance and efficiency cores. The second and third calls were fast only because Ollama's prefix cache kept the 3.6k-token system and tools prefix.

### 6.4 On-device Gemma (LiteRT-LM)

**Historical**, from `data/local_brain.log` and `local_brain.log.1`, "ready in" lines:

| Model / device | n | Median | p90 | Min | Max |
|---|---|---|---|---|---|
| gemma4-e2b / GPU | 135 | **6.7 s** | 10.6 s | 3.0 s | 39.7 s (plus one 2176 s outlier) |
| gemma4-e4b / GPU | 9 | 10.2 s | 10.8 s | 8.1 s | 12.6 s |
| gemma4-e2b / CPU | 1 | 1.9 s | — | — | — |

**Live, today, throttled GPU:** 41.1 s in run A (7.3 s → 48.4 s) and 31.4 s in run C (3.58 s → 34.99 s).

Model files: `gemma4-e2b` takes 6.4 GB on disk, 2.47 GB of it the model and about 4 GB generated XNNPACK and ML Drift caches. `gemma4-e4b` takes 5.5 GB.

---

## 7. Voice and perception

### 7.1 Text to speech

Kokoro fp32 on CPU, three runs per line (section 9.3):

| Line | Audio | First | Warm median | RTF (warm) |
|---|---|---|---|---|
| "Okay, done." | 0.98 s | 3.79 s | 1.26 s | 1.28 |
| 13-word sentence | 3.95 s | 2.88 s | 3.17 s | 0.80 |
| 3 sentences, 37 words | 10.82 s | 8.44 s | 8.32 s | 0.77 |

In the live app, run C's debug log shows `synthesize` taking 4.77 s for 2.50 s of audio and 11.53 s for 5.65 s (RTF 1.9–2.0), while the Gemma load and Ollama warm-up were competing. Run A's log shows 10.16 s for 5.65 s.

**Historical** (2026-12-11 debug log): 0.594 s for 2.556 s of audio, RTF 0.23.

Windows SAPI light voice: 316 ms on first call, then **10–40 ms** per sentence; adds 37 MB.

### 7.2 Speech to text

Input: the 13-word sentence above, spoken by Kokoro and resampled to 16 kHz (3.95 s of audio). Settings: `vad_filter=True`, `language="en"`, warm median of runs 2–3. All four models transcribed it correctly.

| Model | Device | Load | First transcribe | Warm |
|---|---|---|---|---|
| `tiny.en` | CPU int8 | 1.91 s | 1.43 s | **0.85 s** |
| `base.en` | CPU int8 | 2.17 s | 1.27 s | 1.22 s |
| `small` (multilingual) | CPU int8 | 5.15 s | 3.84 s | **4.43 s** |
| `small` (multilingual) | CUDA fp16, throttled | 7.70 s | 3.65 s | 3.35 s |

CUDA Whisper loads only after `stt._add_cuda_library_dirs()` borrows Ollama's cuBLAS DLLs. Without it the load fails with `cublas64_12.dll is not found`.

Google Web Speech (the user's backend) was **not measured**: that would have sent microphone audio to Google.

Microphone calibration (`stt.calibrate`) finished 5.9 s after the speech pre-warm in run C and 1.3 s after it in run L.

### 7.3 Screen capture and OCR (1920×1080 primary screen)

| Operation | Median | Max |
|---|---|---|
| `capture.capture_image()` (WGC and DXcam missing → `mss`) | 35.0 ms | 114 ms |
| `PIL.ImageGrab.grab()` | 27.9 ms | 32.5 ms |
| proactive-vision `_grab()` (work-window rect) | 13.5 ms | 15.8 ms |
| JPEG encode, quality 70 | 51.0 ms | — |
| dHash change check | 4.4 ms | — |
| `win32_windows.enumerate_windows()` | 0.2 ms | 7.5 ms |
| **OCR (`ocr.ocr_image`, full screen)** | **returns `""` in 0.17 s** | — |
| OCR, PowerShell fallback, 360×60 synthetic image | 1.01 s | — |

In-process WinRT OCR is unavailable: neither `winrt` nor `winsdk` is installed. The PowerShell fallback puts the base64 PNG on the command line. For the full-screen frame that is 393,640 characters, so `CreateProcess` fails at once with `[WinError 206] The filename or extension is too long` and OCR silently returns nothing. Audit finding P5-F04.

Windows UI Automation and Playwright browser automation were **not measured**; see section 10.

---

## 8. Disk

| Item | Size |
|---|---|
| `.venv` installed distributions (sum of package file sizes, 167 dists) | ≈ 1,992 MB |
| Largest: PySide6_Addons 295, jaxlib 212, PySide6_Essentials 186, opencv-contrib 121, llvmlite 116, playwright 112, scipy 105, mediapipe 95, gradio 70, litert-lm-api 69, av 66, ctranslate2 62, numpy 56 MB | |
| `data/models/kokoro` | 338 MB |
| `nikki/assets` | 76 MB |
| Browser profiles in the repo root (`.browser_profile*`, five folders) | 1.16 GB (378 + 232 + 150 + 121 + 281 MB) |
| `~/.ollama/models` | 29 GB |
| `~/.litert-lm` | 12 GB (e2b 6.4, e4b 5.5) |
| Hugging Face cache (Whisper tiny.en/base/base.en/small/small.en/large-v3-turbo, MiniLM, Qwen3.5-0.8B GGUF) | 3.3 GB (large-v3-turbo alone 1.6 GB) |
| `ms-playwright` browsers | 3.3 GB |
| Ollama program folder | 2.8 GB |

`du` on `.venv` did not finish within 100 s on this disk. The figure above comes from package metadata and leaves out `__pycache__`.

### 8.1 Incident during measurement (resolved)

In the first sampled run, the Setup dialog described in note ¹ appeared on screen and its Save was triggered at 02:46:41. Save writes the real repo `.env`, pre-filled from the process environment, so my `NIKKI_CRASH_REPORTS=false` override was persisted: `NIKKI_CRASH_REPORTS` went from `true` to `false`.

Every other key the dialog writes kept its previous value. I restored the line to `true`. Every key and value now matches the snapshot taken at the start of the session. That snapshot masked secret values, but none of the code paths that ran write `NIKKI_BLOG_PASSWORD` or `NIKKI_FALLBACK_PASSPHRASE`, and `NIKKI_LLM_API_KEY` had already been moved to the keystore on 2026-12-22. The real `data/setup_done.json`, `data/crash_reports.json` and `data/secrets.json` were not touched; the API key lives in `data/secrets.json`.

Later runs copied `setup_done.json` and checked a hash of `.env` before and after: `822ba3f29739a4f0` → `822ba3f29739a4f0`, unchanged.

---

## 9. Reproduction commands

All commands run from the repo root in Git Bash. They need a scratch folder outside the repo; put its path in `$S`, and keep `NIKKI_DATA_DIR` in that scratch folder so no real data is touched. The scripts below were removed after the audit; their full logic is reproduced here.

### 9.1 Import cost

```bash
export NIKKI_DATA_DIR=$S/data
for i in 1 2 3; do .venv/Scripts/python.exe -c "
import time,psutil,sys;t=time.perf_counter();p=psutil.Process()
import nikki.core.config;t1=time.perf_counter()
import PySide6.QtWidgets;t2=time.perf_counter()
import nikki.ai.local_brain;t3=time.perf_counter()
import nikki.ui.bubble;t4=time.perf_counter()
print(f'config {t1-t:.2f} qt {t2-t1:.2f} local_brain {t3-t2:.2f} bubble {t4-t3:.2f} total {t4-t:.2f} rss {p.memory_info().rss/2**20:.0f}MB modules {len(sys.modules)}')"; done
.venv/Scripts/python.exe -X importtime -c "import nikki.core.config, PySide6.QtWidgets, nikki.ai.local_brain, nikki.ui.bubble" 2> $S/importtime.txt
```

### 9.2 GPU state

```bash
nvidia-smi --query-gpu=pstate,clocks.sm,clocks.max.sm,power.draw,utilization.gpu,memory.used,clocks_event_reasons.active --format=csv
nvidia-smi -q -d PERFORMANCE
```

Run both while a model is generating. A valid GPU baseline needs P0 or P2 and no "SW Power Cap" or "SW Thermal Slowdown".

### 9.3 Components (Kokoro, Whisper, embeddings, capture, OCR)

Run one Python process per component: `NIKKI_DATA_DIR=$S/data HF_HUB_OFFLINE=1`.

- **Kokoro:**
  1. Set `kokoro_voice.MODEL_DIR = Path("data/models/kokoro")` before `kokoro_voice.load()`, so nothing downloads.
  2. Call `voice.generate(text, voice_clone_prompt=voice.style())` three times per line and time each call.
- **Whisper:**
  1. `WhisperModel(name, device, compute_type)`.
  2. Warm it with `transcribe(np.zeros(8000))`.
  3. Time `transcribe(audio_16k, language="en", vad_filter=True, condition_on_previous_text=False)` three times.
  4. For CUDA, call `nikki.interaction.stt._add_cuda_library_dirs()` first.
- **Embeddings:** time `nikki.mind.embed_model._load()`, then `embed_model.embed_text()` twenty times.
- **Capture and OCR:** time ten calls each of `capture.capture_image()`, `ImageGrab.grab()`, `proactive_vision._grab()`, `_jpeg(img, 70)` and `_dhash(img)`; twenty calls of `win32_windows.enumerate_windows()`; three calls of `ocr.ocr_image(img)`.
- **SAPI:** `light_voice.LightVoice(24000).generate(text)`.

Record `psutil.Process().memory_info().rss` before and after each load.

### 9.4 Ollama

```python
import requests, time
from nikki.ai import request_router
U = "http://127.0.0.1:11434"
body = {"model": M, "stream": False, "keep_alive": "2m",
        "messages": [{"role": "system", "content": request_router.SYSTEM_PROMPT},
                     {"role": "user", "content": TEXT}],
        "tools": request_router.route_tools(),
        "options": {"temperature": 0, "num_predict": 120}}
```

1. Before each model, unload it with `POST /api/generate {"model": M, "keep_alive": 0}`.
2. Send the request three times.
3. From each response, record `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_count` and `eval_duration`. Also record `nvidia-smi memory.used` and `/api/ps`.
4. For CPU only, add `"num_gpu": 0`. For the thread variant, also add `"num_thread": 4`.
5. For runner RAM, find the `llama-server.exe` children of `ollama.exe` with psutil.
6. Unload every model afterwards.

Run models **one at a time in the foreground**. A killed or overlapping run leaves `llama-server.exe` busy and spoils the next measurement.

### 9.5 Live app

Make the scratch data dir and link the models:

```bash
mkdir -p $S/live/data
cp data/onboarding_done.json data/setup_done.json data/permissions.json data/appearance.json $S/live/data/
cmd //c mklink //J "$(cygpath -w $S/live/data/models)" "$(cygpath -w data/models)"
sha256sum .env
```

Start `main.py` with the user's `.env` plus these environment overrides:

```
NIKKI_DATA_DIR=$S/live/data
NIKKI_PROACTIVE_VISION=false NIKKI_WAKE_WORD=false NIKKI_CRASH_REPORTS=false
NIKKI_AUTO_RESTART=false NIKKI_DEBUG=true PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1
```

For the lightweight run, also add:

```
NIKKI_PERFORMANCE_PROFILE=low NIKKI_LLM_BACKEND=cloud NIKKI_LLM_API_KEY= NIKKI_LLM_BASE_URL=
NIKKI_AI_FIRST=false NIKKI_SMOLLM=false NIKKI_STT_DEVICE=cpu NIKKI_OPEN_APP=false
NIKKI_UI_AUTOMATION=false NIKKI_APP_AWARENESS=false NIKKI_ACTIVITY_INSIGHTS=false
NIKKI_EMBED_RECALL=false NIKKI_LOCAL_API=false NIKKI_PASSIVE_MEMORY=false NIKKI_PRESENCE_SCAN=false
NIKKI_VOICE_INTERRUPT=false NIKKI_CONVERSATION_MODE=false
```

1. Timestamp every stdout line against process start.
2. Once a second, sample the process tree with psutil: per process, `rss`, `uss` on every tenth sample, `num_threads`, and the CPU-time delta. Also sample `nvidia-smi memory.used` and `/api/ps`.
3. After 120 s, kill the tree child-first.
4. Unload Ollama models.
5. Check that `sha256sum .env` is unchanged.

**Without `setup_done.json` the Setup dialog opens, and its Save writes the real `.env`.**

### 9.6 Main-thread stack sampling (no source change)

Use a wrapper script: start a daemon thread that, every 200 ms, writes `traceback.extract_stack(frame)` for each entry in `sys._current_frames()`. Then call `runpy.run_path("main.py", run_name="__main__")` with `sys.argv = ["main.py"]`. Run 9.5 through this wrapper.

The wrapper adds load of its own; run B's idle CPU of 11.1% includes it. One sampled run ended with a native heap-corruption fault, `0xC0000374` (section 11).

### 9.7 Historical Gemma load times

```bash
cat data/local_brain.log.1 data/local_brain.log | grep -oE "ready in [0-9.]+s \([^)]*\)"
```

---

## 10. Metrics not measured, and how to get them

| Metric | Why not measured | How to get it |
|---|---|---|
| GPU generation speed for `gemma3:4b`, `qwen2.5:7b-instruct` and Gemma E2B; GPU Whisper; any **unthrottled** GPU figure | GPU stuck at P8 / 210 MHz under SW power cap and thermal slowdown | Fix the power state (adapter wattage, NVIDIA power mode, Windows "Best performance"), confirm P0/P2 with 9.2, re-run 9.3 and 9.4 |
| True cold start after a reboot | Rebooting was out of scope; run A had a partly warm disk cache | Reboot, wait 2 min, then run 9.5 once |
| End-to-end voice turn latency (speech end → first audio) | Needs real speech into the microphone and Google STT, which sends audio off the machine | With consent: `NIKKI_DEBUG=true`, speak 10 scripted phrases, read `latency.summary()` (stt / llm / tts / turn) from the debug HUD or `debug_log` `stt`/`tts`/`llm` events |
| Google STT latency | Sends audio to Google | As above, with `NIKKI_STT_BACKEND=google`; compare with `whisper` |
| Wake-word idle cost | Disabled in live runs so ambient audio was not sent to Google | Run 9.5 with `NIKKI_WAKE_WORD=true NIKKI_STT_BACKEND=whisper` (local) and compare idle CPU with and without |
| Proactive vision cycle | Would send screenshots to a cloud vision model | Run with `NIKKI_PROACTIVE_VISION=true` and no cloud key (local text path) and time `check_once()` |
| Windows UI Automation snapshot and act latency | Would read and act in the user's real foreground apps | Use the scratch fixture `scripts/desktop_fixture_app.py` and `scripts/desktop_control_eval.py`, which records per-step timings |
| Playwright browser task latency and RAM | Would start a browser on the user's profile | `scripts/measure_agent.py` against a scratch profile; record the browser process-tree RSS |
| Camera and presence CPU | Not isolated; included in run C's idle 3.3–5.5% | Two 120 s runs that differ only in `NIKKI_PRESENCE_SCAN` |
| Long-run memory growth and leaks | Runs lasted 2 min | 8-hour run of 9.5, sampling every 60 s; check that RSS and USS stay flat |
| 8 GB and 16 GB machines | Not available | Run 9.5 with `NIKKI_PERFORMANCE_PROFILE=low` / `balanced` on real hardware; `profile()` cannot emulate available RAM |
| 2 GB budget | Not available | A Windows VM with 4 GB RAM; measure the Nikki tree with the Lightweight profile and every optional feature off, then add features one at a time |

---

## 11. Existing test-suite results

Command: `.venv/Scripts/python.exe -m pytest tests --ignore=tests/test_every_intent.py -p no:cacheprovider -q --junitxml=<scratch>/pytest.xml`

`test_every_intent.py` was left out on purpose: project notes say to run it on its own.

Result (2026-12-23, 1,372 s, totals from the junit XML): **8,027 tests: 7,972 passed, 24 failed, 5 errors, 26 skipped.** All failures fall into classes the Phase 4 reports already list; there are no new causes. The classification is in the audit document, section 14.1.

### Stability observations (not performance findings)

- `data/nikki.log` records **22 native faults** since 2026-12-08: access violation `0xC0000005`, `0x8001010d` (`RPC_E_CANTCALLOUT_ININPUTSYNCCALL`) and `0xCFFFFFFF`. The supervisor restarted the app after 1.5–40 minutes.
- Two crash stacks in `data/crashes/native.log` sit in `perception/camera.py:list_available_cameras`.
- In this session, one instrumented run ended with `0xC0000374` (heap corruption), reported at `ui_agenda._init_agenda` (a `QTimer` construction) while ONNX Runtime embedded abilities on another thread. Not attributed: the stack sampler was active.
- `UnicodeEncodeError: 'charmap' … '\u20b9'` crashes (2026-12-17 and 2026-12-21) come from printing to a cp1252 console from a thread.
