# Nikki Complete Feature Audit Report

Final report of the read-only feature audit carried out 2026-12-18 to 2026-12-21 against Nikki **v4.1.0** (tree at commit `f4bb2350`, plus uncommitted work by other tools). No application source, schema, setting or dependency was changed. Lite mode was not implemented: section 9 is preparation only.

## 1. Deliverables

| File | Contents |
| --- | --- |
| [NIKKI_FEATURE_AUDIT.md](NIKKI_FEATURE_AUDIT.md) | Architecture, module inventory with status, internal dependencies, missing capabilities, inconsistencies |
| [NIKKI_USER_CAPABILITY_MATRIX.md](NIKKI_USER_CAPABILITY_MATRIX.md) | Every user capability with activation, dependencies, settings, status and limitations; Hub pages; permissions; shortcuts; accessibility; security |
| [NIKKI_WORKFLOW_SPECIFICATION.md](NIKKI_WORKFLOW_SPECIFICATION.md) | 19 end-to-end workflows plus the shared request pipeline |
| [NIKKI_USER_GUIDE.md](NIKKI_USER_GUIDE.md) | Beginner manual with verified phrases |
| This report | Totals, findings, heavy components, Lite-mode preparation, open questions |

## 2. What was investigated

| Package | Modules | Approx. lines |
| --- | ---: | ---: |
| `nikki/ui` | 55 | 25,000 |
| `nikki/ai` | 47 | 23,000 |
| `nikki/agent` (incl. `skills/`, `drivers/`) | 38 + 10 | 21,000+ |
| `nikki/core` (incl. `mcp/`) | 55 + `packs.py`, `default_browser.py` | 13,500+ |
| `nikki/automation` | 21 | 11,000 |
| `nikki/perception` | 45 | 9,900 |
| `nikki/companion` | 19 | 8,200 |
| `nikki/interaction` | 16 | 6,100 |
| `nikki/mind` | 20 | 5,400 |
| `nikki/avatar` | 16 | 4,000 |
| `nikki/api` | 3 | 1,000 |
| **Total** | **~300** | **~95,000** |

Also read: entry points ([main.py](../main.py), [nikki/main.py](../nikki/main.py), [start_nikki.bat](../start_nikki.bat)); [pyproject.toml](../pyproject.toml) and its extras; [.env.example](../.env.example); packaging ([packaging/](../packaging/): two PyInstaller specs, two Inno Setup scripts, an MSIX manifest, macOS entitlements); [scripts/](../scripts/); 410 test modules in [tests/](../tests/) (by name and fixtures, not executed); the existing docs.

**Method.** An AST skeleton of every module (classes, functions, docstrings, constants) was generated and read. Every user-facing table (help sections, Hub pages, onboarding lists, phrase lists, settings registry, permission defaults, presets) was read in full, along with the gating code for every optional feature. The live intent registry (264 intents in 27 categories) and the settings registry (155 settings) were exported in a sandbox with `NIKKI_DATA_DIR` pointed at a scratch folder, so the real `data/` folder was not touched.

## 3. Verification performed

| Check | Result |
| --- | --- |
| Every relative link in the five files resolves to an existing file | Pass (scripted check) |
| 189 quoted phrases in the user guide run through the live intent registry | 161 match an intent. The rest are UI labels, or phrases handled before the registry (mute, silent mode, resume, follow-up closers, interview controls), or agent phrases that only exist while a task runs or with `browser_agent` on. Two were corrected: "which links…" → "what links did you find", and "play [song]" (AI only) vs "play [song] on youtube" (built-in) |
| Settings names and defaults against the registry export | Pass. Mismatches between the registry and code are reported in §5 |
| Shortcuts against [talk_hotkey.py](../nikki/interaction/talk_hotkey.py) and [kill_hotkey.py](../nikki/interaction/kill_hotkey.py) | Pass |
| Permission defaults against [permissions.py](../nikki/core/permissions.py) | Pass |
| Re-check after the 15 commits that landed during the audit (v4.1.0: 4-page onboarding, add-on packs, light theme, default browser, job search, ComputerDriver, lazy OpenCV in the Hub) | Docs updated to match |
| Test suite (2026-12-21, `pytest -q`, `test_every_intent.py` run on its own) | `test_every_intent.py`: all pass. Rest of the suite: about 7,300 pass, **10 fail**, and **5 error at teardown**. The teardown errors are agent-browser fixtures timing out on close. The failures: 2 TTS tests made real Kokoro downloads; 2 preference-recall tests ("Keep speech very short" missing from the chat prompt); 2 suggestion-flow tests (a real 39-item Downloads folder produced a tidy offer); 2 routing-eval timer tests; plus 1 each in dashboard, offline Skydive e2e and screen inspector. None comes from these docs. The suite was already failing before this audit (11 pre-existing failures recorded 2026-12-17) |
| Placeholder text renders (no `<word>` read as inline HTML) | Pass |
| No application source modified by this audit | Pass. The only files this audit created are the five Markdown files in `docs/`. Other modified and untracked files in the tree come from other tools working at the same time |

## 4. Important discoveries

1. **One command path.** Every input (tap, hotkey, wake word, typed text, menu pick, Help "Try" button) is queued on `BrowserWorker` and goes through `commands.handle()`. Policy and permissions therefore apply the same way everywhere.
2. **Layered safety for the agent.** Element-level policy, action-bound single-use approvals (120 s), verification before "done", an egress proxy limited to public addresses, sensitive-window preflight, an HMAC-chained audit log, a kill switch in three forms, and a policy file that can only tighten.
3. **Much works without AI.** 264 deterministic intents cover reminders, apps, windows, music, PC checks, notes and small talk, so Nikki stays useful offline or without a brain.
4. **Privacy defaults are conservative where it matters.** The camera, web tasks, sending email, online lookups, wake word, presence, gaze, notifications, passive memory and proactive vision are all off by default.
5. **Startup does network work by default** on PCs with about 6 GB RAM or more: `smol_brain.ensure()` may install Ollama per-user and pull a model in a background thread.
6. **Gold features run on simulated history.** Only the current price is live ([gold_opportunity.py](../nikki/companion/gold_opportunity.py) `SIMULATION_NOTE`). The features are gated by `NIKKI_GOLD_FEATURES` (off).
7. **Two unfinished hooks:** the HUD toggle hotkey `Ctrl+Alt+H` is defined but never registered; mouth/smile click is implemented but hard-coded off.
8. **Cross-platform agent layer is new and partial.** `ComputerDriver` has a Windows implementation; macOS and Linux are stubs ([drivers/](../nikki/agent/drivers/)).

## 5. Conflicting or inaccurate documentation

| # | Source | Conflict |
| --- | --- | --- |
| 1 | [AUDIT_STATUS_2026-12-17.md](../AUDIT_STATUS_2026-12-17.md) | Says 193 settings (the registry has 155); gives `nikki/mcp/` (it is `nikki/core/mcp/`); lists `scheduler.py`, `timers.py`, `hotkeys.py`, `nikki/api/server.py` and `routes.py`, which do not exist |
| 2 | Settings registry vs code | `NIKKI_UI_APPS` default (3 apps vs 7 in `ui_policy.DEFAULT_APPS`); `NIKKI_AIRCURSOR_DWELL_SECONDS` 1.2 vs 1.0; `NIKKI_AIRCURSOR_DWELL_RADIUS` 24 vs 26; `NIKKI_AIRCURSOR_SENSITIVITY` float vs `low`/`medium`/`high` string |
| 3 | Registry gaps | `NIKKI_API_TOKEN` is read in code but not registered; `NIKKI_UI_LIVE_TESTS` is in `.env.example` but not registered |
| 4 | [README.md](../README.md) | Says the mic stays open "~6 seconds" (line 68) and "about 8 seconds" (line 218). Code: 6 s after an answer, 7.5 s after a question ([follow_up.py](../nikki/interaction/follow_up.py)). The README also says "no always-listening loop"; that holds by default, but an opt-in wake word exists (`NIKKI_WAKE_WORD`) |
| 5 | [ui_onboarding.py](../nikki/ui/ui_onboarding.py) `NEEDS_BRAIN` text | Says screen help needs a cloud key; code also accepts a loopback vision model (`llm.vision_available`) |
| 6 | Local `.env` | `python-dotenv` cannot parse line 73. The file was not changed |

## 6. Strengths

- Clear separation of concerns: `mind` is pure and fed by the event bus; proactive lines are proposed through the agenda and approved by one speech arbiter.
- A registry-driven settings system with privacy tags, enforced by a test.
- Strong recovery: reminders and interrupted work are recovered at startup, a supervisor restarts the app, and crash reports and `native.log` are kept locally.
- Honest degradation: interviews refuse to score without AI; gold is labelled simulated; missing add-ons are explained.
- Accessibility goes deep: head/hand/eye control, an AirCursor for hands-free clicking, a calibration wizard, large-target mode that extends into web pages, and WCAG-checked themes.
- Test coverage is wide (410 modules), including a routing-evaluation fixture.

## 7. Missing capabilities and limitations

From [NIKKI_FEATURE_AUDIT.md §4](NIKKI_FEATURE_AUDIT.md#4-missing-capabilities-and-technical-limitations), summarized: no OS shutdown/restart (by design); no Google/Microsoft OAuth (calendar read-only `.ics`; Meet relies on a signed-in profile); gold is simulated; face auth is not strong biometrics; screen help needs a vision model; interview scoring needs AI; UI automation is Windows-only and allowlisted; posture only on the Michelle model and facial morphs only on Robot; mouth click is off; the HUD hotkey is unregistered; on macOS and Linux, Win32-only features are missing or degraded and the agent drivers are stubs.

## 8. Heavy dependencies and background work

### 8.1 Optional features

| Feature | How it is optional |
| --- | --- |
| OmniVoice HQ voice | Extra `hq-voice` (torch, omnivoice) |
| YOLO screen detection | Extra `vision-controls` (ultralytics); never downloads weights |
| Gestures / hand play / eye control | Extra `gestures` or the `gestures` add-on pack (MediaPipe) |
| LiteRT Gemma brain | Extra `local-brain` (`litert-lm-api`) |
| Camera, browser support | Add-on packs downloaded on first use ([packs.py](../nikki/core/packs.py)) |
| Embedding recall | ~87 MB ONNX model, fetched only on request (`NIKKI_EMBED_MODEL`) |
| Opt-in watchers | Presence, gaze, notifications, downloads, proactive vision, app awareness, passive memory, insights |

### 8.2 What starts at launch

| Component | When | Source |
| --- | --- | --- |
| Qt app, Bubble, 3D avatar window | Always | [bubble.py](../nikki/ui/bubble.py), [avatar_3d.py](../nikki/avatar/avatar_3d.py) |
| Hub window | `NIKKI_OPEN_APP=true` (default). OpenCV now loads only on the first camera preview | [ui_app_window.py](../nikki/ui/ui_app_window.py) |
| `nikki-brain-setup` thread: Ollama prepare and router warm-up; may install Ollama and pull a model | Always (skipped on PCs under ~6 GB RAM) | [smol_brain.py](../nikki/ai/smol_brain.py) |
| LiteRT local LLM child process | `NIKKI_LLM_BACKEND=local` | [local_brain.py](../nikki/ai/local_brain.py) |
| Local API (FastAPI) thread | `NIKKI_LOCAL_API=true` (default) | [nikki/api/app.py](../nikki/api/app.py) |
| STT preload and TTS worker at +400 ms | Always; TTS skipped on low/tiny profiles | [bubble.py](../nikki/ui/bubble.py) |
| Watchers: music, notifications, app context, window, session, dev, weather, proactive vision | Started by the worker; most return early when their setting is off | [bubble.py](../nikki/ui/bubble.py) |
| Orchestrator 60 s schedule, reminder scheduler | Always | [orchestrator.py](../nikki/core/orchestrator.py) |
| Playwright browser | Lazily, on first browser need | [browser.py](../nikki/automation/browser.py) |
| MCP servers (child processes) | On first tool use; reaped after 300 s idle | [client.py](../nikki/core/mcp/client.py) |
| Camera loops | Only after the user starts gestures, hand play, presence or a camera game | [gestures.py](../nikki/perception/gestures.py) |

49 source files create threads.

### 8.3 Memory figures

**Measured in this audit** (2026-12-21, this development PC: 20 logical CPUs, 31.7 GB RAM; `scripts/measure_memory.py`):

| What | Working set |
| --- | ---: |
| Import `nikki.core.config` / `settings` | 20 MB |
| Import `nikki.ui.ui_splash` | 38 MB |
| Import `nikki.ai.local_brain` / `request_router` | 33 MB |
| Import `nikki.ui.bubble` (pulls numpy, sounddevice, speech_recognition, mcp, pydantic, lxml, bs4, PIL); 16.9 s import | 156 MB |
| The user's running Nikki session (all processes; enabled features unknown) | **893 MB** total, of which the main process is 783 MB and a second Python process 94 MB |

**Per feature, measured in this audit** (2026-12-21, same PC, `python scripts/measure_memory.py features`; each feature loaded alone in a fresh process; real model files, no camera opened, MediaPipe fed a blank image):

| Feature | Adds (MB) | Process total (MB) |
| --- | ---: | ---: |
| Whisper `base` (CPU int8), one transcription | 181 | 215 |
| Whisper `small` (CPU int8), one transcription | 365 | 399 |
| Kokoro voice, one sentence synthesized | 385 | 419 |
| MiniLM memory embeddings | 143 | 178 |
| MediaPipe hands + face mesh | 177 | 211 |
| Playwright driver (no browser opened) | 105 | 139 |
| Whisper `tiny` | not measured: model not cached on this PC | |

These are separate loads. They do not add up to a session figure, because shared libraries (numpy, onnxruntime) are counted in each row.

**Measured earlier by others, not re-measured here:**

| What | Figure | Source |
| --- | --- | --- |
| Kokoro TTS | ~0.5 GB RAM, ~1 s load, ~340 MB files | [kokoro_voice.py](../nikki/interaction/kokoro_voice.py) docstring (2026-11-26) |
| OmniVoice | 2.9 GB RAM + 2.1 GB VRAM, 20–50 s import | same |
| Agent browser | peak 490 MB live, 192 MB fixture | [AGENT_MEASUREMENTS.md](AGENT_MEASUREMENTS.md) |
| `agent_browser_server` | 126 MB | same |
| `local_llm_server` | 1,086 MB | same |
| Ollama with qwen2.5:1.5b | ~1.42 GB peak | same |
| Spare VRAM with the user's setup | ~450 MB (2026-12-14) | [NIKKI_LOCAL_AI_AUDIT_2026-12-16.md](NIKKI_LOCAL_AI_AUDIT_2026-12-16.md) |

**Sizes from docstrings or file sizes (not RAM):** the MediaPipe extra is ~350 MB on disk; the MiniLM embedding model is ~87 MB; Kokoro is 311 MB (fp32) + 27 MB of voices.

**Not measured:** the QtQuick3D avatar, the Hub window, a real browser page, Ollama/LiteRT in this session, and per-watcher cost.

## 9. Lite-mode preparation (recommendations only)

The user's stated target is a 2 GB laptop. The budget in `measure_memory.py` is 250 MB idle and 450 MB peak for all Nikki processes. The one full-session measurement above (893 MB) is from a feature-rich setup and is **not** a Lite baseline. None of the items below has been measured, so no saving is claimed.

| Area | Today | Candidate for Lite mode |
| --- | --- | --- |
| `nikki.ui.bubble` import (156 MB measured) | Imports MCP, pydantic, lxml/bs4, PIL, speech stack at load | Lazy-import the MCP client, HTML parsing and PIL on first use |
| Hub window | Built at startup (`NIKKI_OPEN_APP=true`) | Build on first open (on demand) |
| 3D avatar (QtQuick3D) | Default | Use the 2D sprite avatar by default on low profiles |
| STT | Preloaded at +400 ms | Load on first listen; `base.en` int8 on CPU, or cloud STT |
| TTS | Kokoro (~0.5 GB documented) | Use the SAPI light voice (already used on low/tiny profiles), or load Kokoro on demand and unload when idle (`NIKKI_VOICE_UNLOAD_MINUTES`) |
| Local LLM | SmolLM via Ollama (skipped under ~6 GB); LiteRT ~1 GB documented | Cloud brain, or no brain (deterministic intents) |
| Embedding recall | Off unless allowed | Keep off; FTS5 + lexical recall |
| Camera / MediaPipe | Already on demand, packs on first use | No change needed |
| Playwright | Already lazy; agent browser ~490 MB documented peak | Keep on demand; close on idle (`NIKKI_AGENT_IDLE_CLOSE_MIN`) |
| MCP servers | On demand, 300 s idle reaper | Shorter idle timeout |
| Watchers | Started; most no-op when off | Don't start disabled watchers at all |
| Local API | On by default | Off unless something uses it |

## 10. Open questions for the owner

1. Should `NIKKI_OPEN_APP` stay on by default, or should the Hub open on demand?
2. Which registry/code default wins for the four mismatched settings in §5 #2?
3. Should the HUD toggle hotkey be wired up or removed? And should mouth click get a setting or be removed?
4. Should first start keep installing Ollama and pulling a model in the background on PCs with about 6 GB RAM or more, or ask first?
5. Is the cloud brain the intended brain for the 2 GB Lite target? This is still open in [LOW_RAM_AND_ON_DEMAND_REQUIREMENTS.md](nikki-phase-1-audit/LOW_RAM_AND_ON_DEMAND_REQUIREMENTS.md).
6. Should `AUDIT_STATUS_2026-12-17.md` be corrected or retired now that these documents exist?
7. Should Gold stay in the main navigation while its history is simulated?

## 11. Remaining gaps in this audit

- The 15 failing or erroring tests (§3) were not investigated or fixed, since this audit is read-only.
- macOS and Linux behaviour was not checked on a real machine.
- Uncommitted work in the tree from other tools (for example [paint.py](../nikki/agent/skills/paint.py)) is noted but may change.
- No live app session was driven; phrases were checked against the registry and the routing preview, which have no conversation context.
