# Nikki Feature Audit

A hierarchical inventory of what the Nikki codebase contains, module by module, with the implementation status of each feature. It was written from the source on 2026-12-18 and brought up to date on 2026-12-21 for app version `4.1.0` ([nikki/core/version.py](../nikki/core/version.py)), up to commit `f4bb2350`.

Companion documents:

- [NIKKI_USER_CAPABILITY_MATRIX.md](NIKKI_USER_CAPABILITY_MATRIX.md): what a user can do, and how.
- [NIKKI_WORKFLOW_SPECIFICATION.md](NIKKI_WORKFLOW_SPECIFICATION.md): end-to-end flows.
- [NIKKI_USER_GUIDE.md](NIKKI_USER_GUIDE.md): the end-user manual.
- [NIKKI_COMPLETE_FEATURE_AUDIT_REPORT.md](NIKKI_COMPLETE_FEATURE_AUDIT_REPORT.md): findings, Lite-mode preparation, open questions.

## Status labels

| Label | Meaning |
| --- | --- |
| **Implemented** | Wired into the running app and on by default. |
| **Opt-in** | Implemented, but off until a setting, permission or menu toggle turns it on. |
| **Partial** | Some of it is wired; a named part is missing or not reachable. |
| **Experimental** | Implemented and reachable, but labelled experimental in code or UI, or built on simulated data. |
| **Optional extra** | Needs a `pip install nikki[...]` extra that the default install leaves out. |

---

## 1. Architecture overview

### 1.1 Size

| Package | Modules | Lines (approx.) | Role |
| --- | ---: | ---: | --- |
| `nikki/agent` | 38 | 21,000 | Multi-step browser and desktop task agent |
| `nikki/ai` | 47 | 23,000 | Character, emotion, memory, conversation, LLM routing, planner |
| `nikki/api` | 3 | 1,000 | Local loopback HTTP API |
| `nikki/automation` | 21 | 11,000 | Command routing, intents, app/window/web/UI automation |
| `nikki/avatar` | 16 | 4,000 | 2D sprites, 3D avatar, body language, reactions |
| `nikki/companion` | 19 | 8,200 | Reminders, daily help, interview, games, gold, calendar, watchers |
| `nikki/core` | 55 | 13,500 | Config, settings, DB, bus, permissions, keystore, MCP, orchestrator |
| `nikki/interaction` | 16 | 6,100 | STT, TTS, hotkeys, interrupts, face auth, system control |
| `nikki/mind` | 20 | 5,400 | Situation, plans, goals, learning, recall, suggestions |
| `nikki/perception` | 45 | 9,900 | Camera, gestures, gaze, OCR, screen capture, windows |
| `nikki/ui` | 55 | 25,000 | Desktop pet widget, Hub, dialogs, overlays |
| **Total** | **~300** | **~95,000** | |

Tests: 410 test modules in [tests/](../tests/). Entry points: [main.py](../main.py) → [nikki/main.py](../nikki/main.py) (also the `nikki` console script in [pyproject.toml](../pyproject.toml)), and [start_nikki.bat](../start_nikki.bat).

### 1.2 Runtime shape

```text
main.py ──► nikki/main.py:main()
             ├─ single_instance lock, splash, toasts, app log, crash reporter
             ├─ keystore → environment (API key, passphrase)
             ├─ slim-build bootstrapper (frozen builds only)
             ├─ thread "nikki-brain-setup": ollama_manager.prepare_brain() + request_router.warm()
             ├─ local_brain.start()            (only when NIKKI_LLM_BACKEND=local)
             ├─ Local API (FastAPI, 127.0.0.1:8765)
             └─ ui/bubble.run()
                  ├─ QApplication, EventBus, BrowserWorker (one serial job thread)
                  │    └─ starts watchers: music, notifications, app context, window_watch,
                  │       session_watch, dev_watch, weather_watch, proactive_vision
                  ├─ Bubble (desktop pet, 3D avatar window, mixins)
                  ├─ Nikki Hub window (when NIKKI_OPEN_APP=true, the default)
                  ├─ warm-up at +400 ms: stt.preload(), tts worker
                  ├─ global hotkeys: talk (Ctrl+Alt+N), stop-all (Ctrl+Alt+Shift+X), double-Esc kill switch
                  └─ CompanionOrchestrator 60 s schedule + ReminderScheduler
```

Every user request — a tap, the hotkey, typed chat, a menu pick, the wake word — becomes a job on `BrowserWorker`'s queue ([nikki/ui/bubble.py](../nikki/ui/bubble.py)) and goes through `commands.handle()` ([nikki/automation/commands.py](../nikki/automation/commands.py)). There is one command and policy path.

### 1.3 Communication

- **EventBus** ([nikki/core/bus.py](../nikki/core/bus.py)): named events with keyword payloads, delivered on the Qt thread through one signal. Used for state changes, sensor events (`app_focused`, `session_locked`, `weather_state`, `gesture_event`, `hand_frame`), agent events, overlays and the kill switch.
- **Agenda** ([nikki/ai/agenda.py](../nikki/ai/agenda.py)): proactive features propose lines instead of speaking. The beat loop ([nikki/ui/ui_agenda.py](../nikki/ui/ui_agenda.py)) asks `character_brain.decide_next` what to say, if anything.
- **Speech arbiter** ([nikki/core/speech_arbiter.py](../nikki/core/speech_arbiter.py)): one speak-or-not verdict, with one reason, for every unprompted line.
- **Threads** ([nikki/ai/threads.py](../nikki/ai/threads.py)): questions Nikki is waiting on, so the next utterance is heard as an answer.
- **Session journal** ([nikki/ai/session_journal.py](../nikki/ai/session_journal.py)): `data/journal/<date>.jsonl`, the timeline everything in `nikki/mind` reads.

### 1.4 Persistence

- SQLite `data/nikki.db` in WAL mode, with versioned components for memory, workflows, reminders, the agent and the audit log ([nikki/core/db.py](../nikki/core/db.py)). FTS5 derived index in [nikki/core/memory_fts.py](../nikki/core/memory_fts.py).
- JSON/JSONL files in `data/` written atomically through [nikki/core/save.py](../nikki/core/save.py): permissions, appearance, personality, affection, notes, interviews, gold, goals, learning, projects, suggestions, beliefs, digests and others.
- Secrets through DPAPI (`data/secrets.json`) on Windows, or `keyring` on macOS/Linux ([nikki/core/keystore.py](../nikki/core/keystore.py)).
- `DATA_DIR` is `NIKKI_DATA_DIR`, or `<writable root>/data` ([nikki/core/config.py](../nikki/core/config.py)).

---

## 2. Module inventory

### 2.1 Interface layer — `nikki/ui`

| Subsystem | Files | Responsibility | Status |
| --- | --- | --- | --- |
| Desktop pet | [bubble.py](../nikki/ui/bubble.py) + mixins `ui_agenda`, `ui_avatar_3d`, `ui_director`, `ui_drag`, `ui_emotion`, `ui_hand_play`, `ui_menu`, `ui_perch`, `ui_reactions`, `ui_speech`, `ui_wander` | Always-on-top character; tap-to-talk; roaming; dragging, petting, falling; sitting on windows; reactions; speech balloon | Implemented |
| Worker | `BrowserWorker` in [bubble.py](../nikki/ui/bubble.py) | Owns the Playwright browser and the serial job queue: tap, typed, command, 60 s tick, quit; wake-word jobs; startup recovery of reminders and work | Implemented |
| Nikki Hub shell | [ui_hub_shell.py](../nikki/ui/ui_hub_shell.py) | 13 pages, built lazily on first show; nav sections "Your day", "More with Nikki", "Setup & privacy" | Implemented |
| Hub pages | `ui_hub_chat`, `ui_hub_devices`, `ui_hub_brain`, `ui_hub_help`, `ui_hub_menu`, `ui_hub_pages` (Today/History/Gold), `ui_hub_routing`, `ui_hub_runtime`, `ui_agent_tasks`, `ui_interview_dashboard`, `ui_agent_mcp_settings` | Chat, devices, AI setup, help with "Try" buttons, menu-mirrored pages, Today, History, Gold, routing diagnostics, runtime/model choice, Tasks, Interview, MCP servers | Implemented |
| Legacy app window | [ui_app_window.py](../nikki/ui/ui_app_window.py) | `NikkiAppWindow` hosts the Hub; also holds the System Doctor (diagnose and auto-fix), model downloads, LLM test, overlay colours, YOLO toggle | Implemented |
| First run | [ui_onboarding.py](../nikki/ui/ui_onboarding.py), [ui_setup.py](../nikki/ui/ui_setup.py), [ui_permissions_dialog.py](../nikki/ui/ui_permissions_dialog.py), [ui_model_downloader.py](../nikki/ui/ui_model_downloader.py) | 4-page onboarding (Welcome, Microphone, AI brain, Ready; speaker and camera moved to the Hub); setup form (name, city, key, privacy, calendar); permission consent; model and package downloader | Implemented |
| Agent UI | [ui_task_chip.py](../nikki/ui/ui_task_chip.py), [ui_agent_approval.py](../nikki/ui/ui_agent_approval.py), [ui_confirmation_dialog.py](../nikki/ui/ui_confirmation_dialog.py), [ui_coaching_overlay.py](../nikki/ui/ui_coaching_overlay.py) | Floating live-control HUD; non-modal approval card with countdown; HIGH-risk confirmation card; click-through coaching overlay | Implemented |
| Accessibility | [ui_accessibility_wizard.py](../nikki/ui/ui_accessibility_wizard.py), [ui_gaze_calibration.py](../nikki/ui/ui_gaze_calibration.py) | 4-step calibration wizard; 5-dot gaze calibration overlay | Implemented |
| Chrome | `ui_chat_bar`, `ui_toast`, `ui_splash`, `ui_debug_hud`, `theme`, `ui_material`, `ui_rows`, `ui_polish`, `ui_logo`, `ui_menu_icons` | Floating chat bar with history; snackbar toasts; splash; debug HUD (`NIKKI_DEBUG`); WCAG-checked palettes, light by default (`NIKKI_THEME=dark` or `system`) | Implemented |

Known gaps:

- `talk_hotkey.make_hud_toggle_hotkey()` (default `ctrl+alt+h`) is defined but never instantiated. The HUD has no global toggle hotkey. **Partial.**
- The Hub is constructed at startup because `NIKKI_OPEN_APP` defaults to `true`. Since `7d22453d`, OpenCV loads on the first camera preview frame and the camera scan runs when Devices is first shown.

### 2.2 Command routing and automation — `nikki/automation`

| Subsystem | Files | Responsibility | Status |
| --- | --- | --- | --- |
| Dispatcher | [commands.py](../nikki/automation/commands.py) | Order: silent mode → mute → conversation shortcut (AI only) → intent registry → did-you-mean → AI planner / small talk ([route_preview.py](../nikki/automation/route_preview.py)). Open-thread answers, resume-after-interruption, thinking filler after 2.5 s, sentence-streamed AI replies | Implemented |
| Intent registry | [command_intents.py](../nikki/automation/command_intents.py), [planning_intents.py](../nikki/automation/planning_intents.py), [learning_intents.py](../nikki/automation/learning_intents.py), [ui_intents.py](../nikki/automation/ui_intents.py), [nikki/agent/intents.py](../nikki/agent/intents.py) | **264 registered intents** in 27 categories, each with a risk tier (LOW/MEDIUM/HIGH) and a priority | Implemented |
| Quiet/silent | [quiet.py](../nikki/automation/quiet.py), [silent_mode.py](../nikki/automation/silent_mode.py) | "Be quiet" in natural forms (10 min, 30 min or until woken); text-only silent mode | Implemented |
| Apps | [app_launcher.py](../nikki/automation/app_launcher.py) | Start Menu `.lnk` index, Store apps via `Get-StartApps`, App Paths registry; macOS/Linux discovery; fuzzy match at 0.75 | Implemented |
| Windows | [window_controller.py](../nikki/automation/window_controller.py), [nikki/perception/win32_windows.py](../nikki/perception/win32_windows.py) | Focus, maximize, minimize, restore, close, snap, Ctrl+S, terminal run/Ctrl+C, open file at line; user-browser tab control by keystrokes and UIA | Implemented |
| Inside apps | [ui_automation.py](../nikki/automation/ui_automation.py), [ui_policy.py](../nikki/automation/ui_policy.py) | Windows UI Automation: list, read, click, type through control patterns (never the mouse); allowlist; blocks UAC/sign-in/lock screens; destructive-name refusal | **Opt-in** (`NIKKI_UI_AUTOMATION`) |
| Web | [browser.py](../nikki/automation/browser.py), [web_actions.py](../nikki/automation/web_actions.py), [web_goal.py](../nikki/automation/web_goal.py) | Lazy Playwright browser driving the OS default browser when it is Chromium-based ([default_browser.py](../nikki/core/default_browser.py)), else Edge or bundled Chromium; YouTube/YouTube Music playback; Google Meet join; Google Books; hands-free browsing; parsing of web requests into play/search/open/agent job | Implemented |
| Files | [file_goal.py](../nikki/automation/file_goal.py) | Parse tidy/move/rename-by-date/undo requests | Implemented |
| Misc | [calc.py](../nikki/automation/calc.py), [active_context.py](../nikki/automation/active_context.py) | Safe AST calculator; "what can we do here"; find on the current page | Implemented |
| Evaluation | [routing_eval.py](../nikki/automation/routing_eval.py), [ai_routing_eval.py](../nikki/automation/ai_routing_eval.py) | Score routing against `tests/fixtures/routing_cases.jsonl` | Dev tooling |

### 2.3 Intelligence — `nikki/ai`

| Subsystem | Files | Responsibility | Status |
| --- | --- | --- | --- |
| Character | [character.py](../nikki/ai/character.py), [personality.py](../nikki/ai/personality.py), [character_brain.py](../nikki/ai/character_brain.py), [intelligence.py](../nikki/ai/intelligence.py) | Fixed identity; 10 birth-chart traits rolled once; identity-to-behaviour bridge | Implemented |
| Emotion | [moods.py](../nikki/ai/moods.py), [needs.py](../nikki/ai/needs.py), [emotion_engine.py](../nikki/ai/emotion_engine.py), [emotion_rules.py](../nikki/ai/emotion_rules.py), [emotional_events.py](../nikki/ai/emotional_events.py), [mood_weighting.py](../nikki/ai/mood_weighting.py), [mood_bias.py](../nikki/ai/mood_bias.py) | 12 moods, 7 needs, baseline + reaction layers | Implemented |
| Relationship | [affection.py](../nikki/ai/affection.py), [relationship_memory.py](../nikki/ai/relationship_memory.py), [social_awareness.py](../nikki/ai/social_awareness.py), [social_cues.py](../nikki/ai/social_cues.py) | Affection 0–100 in 5 tiers; 7 milestones; social cue reading | Implemented |
| Autonomy | [goals.py](../nikki/ai/goals.py), [daily_life.py](../nikki/ai/daily_life.py), [routine.py](../nikki/ai/routine.py) | Autonomous goals on the 60 s tick; 6 routine phases | Implemented |
| Memory | [semantic_memory.py](../nikki/ai/semantic_memory.py), [episodic_memory.py](../nikki/ai/episodic_memory.py), [memory.py](../nikki/ai/memory.py), [memory_reconcile.py](../nikki/ai/memory_reconcile.py), [preferences.py](../nikki/ai/preferences.py), [references.py](../nikki/ai/references.py), [history.py](../nikki/ai/history.py), [session_journal.py](../nikki/ai/session_journal.py), [reflection.py](../nikki/ai/reflection.py), [memory_record.py](../nikki/ai/memory_record.py) | Facts, episodes, habits, conflict reconciliation, tiered preferences, references ("the second one", "same for"), transcript, journal, AI fact extraction | Implemented; passive extraction **Opt-in** (`NIKKI_PASSIVE_MEMORY`) |
| Conversation | [conversation.py](../nikki/ai/conversation.py), [threads.py](../nikki/ai/threads.py), [agenda.py](../nikki/ai/agenda.py), [smalltalk.py](../nikki/ai/smalltalk.py), [dialogue_quality.py](../nikki/ai/dialogue_quality.py), [reply_guard.py](../nikki/ai/reply_guard.py), [context.py](../nikki/ai/context.py) | 40-turn context; open questions; proactive queue; offline small talk (with Hinglish); reply quality and hallucinated-action guard; app context | Implemented; app awareness **Opt-in** (`NIKKI_APP_AWARENESS`) |
| LLM | [llm.py](../nikki/ai/llm.py), [router.py](../nikki/ai/router.py), [request_router.py](../nikki/ai/request_router.py), [planner.py](../nikki/ai/planner.py) | Chat, tools, streaming and vision; endpoint ordering per role; AI-first routing (`NIKKI_AI_FIRST`); planner acting through the registry (LOW runs, MEDIUM confirms, HIGH prohibited) | Implemented |
| Local models | [smol_brain.py](../nikki/ai/smol_brain.py), [ollama_manager.py](../nikki/ai/ollama_manager.py), [local_brain.py](../nikki/ai/local_brain.py), [local_llm_server.py](../nikki/ai/local_llm_server.py) | SmolLM2 via Ollama (installs Ollama on Windows if missing); 1-click Ollama pulls; LiteRT-LM Gemma server | SmolLM/Ollama Implemented; LiteRT brain **Optional extra** (`local-brain`), labelled experimental in the Hub |
| Reports | [talk_report.py](../nikki/ai/talk_report.py), [ui_report.py](../nikki/ai/ui_report.py) | Chattiness and in-app automation metrics from the journal | Implemented |

### 2.4 Understanding engines — `nikki/mind`

Pure, bus-fed modules. Nothing here speaks or touches the UI ([package docstring](../nikki/mind/__init__.py)).

| Feature | File | Status |
| --- | --- | --- |
| App activity stretches, switch rate, build loops | [activity.py](../nikki/mind/activity.py) | Implemented (fed by app awareness, which is opt-in) |
| Situation: "what am I working on?" with observed/inferred split | [situation.py](../nikki/mind/situation.py), [beliefs.py](../nikki/mind/beliefs.py) | Implemented |
| Day plan around meetings, with breaks and 3-strike slip question | [day_plan.py](../nikki/mind/day_plan.py) | Implemented |
| Recommendations, time check, proactive plans | [decide.py](../nikki/mind/decide.py) | Implemented |
| Daily digests, day/week/month roll-ups, weekly review on Sunday 18:00 | [digests.py](../nikki/mind/digests.py), [insights.py](../nikki/mind/insights.py), [day_recap.py](../nikki/mind/day_recap.py) | Implemented |
| Learning topics, roadmaps, exercises, interview gaps | [learning.py](../nikki/mind/learning.py) | Implemented |
| Tracked projects via read-only git | [projects.py](../nikki/mind/projects.py) | Implemented |
| Cross-store recall, FTS, vectors, "where did we leave off" | [recall.py](../nikki/mind/recall.py), [embed.py](../nikki/mind/embed.py), [embed_model.py](../nikki/mind/embed_model.py) | Implemented; model-based recall **Opt-in** (`NIKKI_EMBED_RECALL`, `NIKKI_EMBED_MODEL`) |
| Suggestions with outcome log and back-off; 8 triggers | [suggestions.py](../nikki/mind/suggestions.py), [triggers.py](../nikki/mind/triggers.py) | Implemented (`NIKKI_SUGGESTIONS` on) |
| Tasks with priority/estimate/due; user goals; work prefs | [tasks.py](../nikki/mind/tasks.py), [user_goals.py](../nikki/mind/user_goals.py), [work_prefs.py](../nikki/mind/work_prefs.py) | Implemented |
| Work-state continuity (R7) | [work_state.py](../nikki/mind/work_state.py) | Implemented |

### 2.5 Agent — `nikki/agent`

| Subsystem | Files | Responsibility | Status |
| --- | --- | --- | --- |
| Control and intents | [control.py](../nikki/agent/control.py), [intents.py](../nikki/agent/intents.py), [goals.py](../nikki/agent/goals.py) | Start/pause/resume/stop/status; research vs interactive; checks the `browser_agent` permission | Implemented; web tasks **Opt-in** (`browser_agent` off by default) |
| Runner | [task_runner.py](../nikki/agent/task_runner.py), [gateway.py](../nikki/agent/gateway.py), [adapters.py](../nikki/agent/adapters.py), [mcp_link.py](../nikki/agent/mcp_link.py) | One task at a time; model sees goal, last 3 summaries, last result and snapshot; one tool call per step; per-action pipeline resolve → gate → approve → execute → verify → record | Implemented |
| Safety | [policy.py](../nikki/agent/policy.py), [policy_file.py](../nikki/agent/policy_file.py), [danger.py](../nikki/agent/danger.py), [approvals.py](../nikki/agent/approvals.py), [net_guard.py](../nikki/agent/net_guard.py), [egress_proxy.py](../nikki/agent/egress_proxy.py), [window_guard.py](../nikki/agent/window_guard.py), [shell.py](../nikki/agent/shell.py), [page_scripts.py](../nikki/agent/page_scripts.py) | Element-based classification; policy file that can only tighten; action-bound approvals (120 s, single use, fingerprint re-check); public-only network with DNS and redirect checks; sensitive-window pre-flight; confined shell; fixed page JS | Implemented |
| Verification | [verifier.py](../nikki/agent/verifier.py), [results.py](../nikki/agent/results.py), [milestones.py](../nikki/agent/milestones.py) | Verify from browser/filesystem state; "done" only when verified | Implemented |
| Browsers | [browser_session.py](../nikki/agent/browser_session.py), [user_browser.py](../nikki/agent/user_browser.py), [docker_services.py](../nikki/agent/docker_services.py), [search.py](../nikki/agent/search.py) | Own visible Edge/Chromium; user's own browser through the Playwright MCP extension; Docker isolated browser and SearXNG; search providers (browser page, Brave API, SearXNG) | Own browser Implemented; user browser **Opt-in** (`NIKKI_USER_BROWSER=extension`); Docker **Opt-in** |
| Desktop | [apps.py](../nikki/agent/apps.py), [mouse_motion.py](../nikki/agent/mouse_motion.py), [overlay_tools.py](../nikki/agent/overlay_tools.py), [files.py](../nikki/agent/files.py), [everyday.py](../nikki/agent/everyday.py) | App/UIA/OCR actions; smooth cursor with physical-mouse override; coaching overlay; allowed-folder file ops with undo; multi-step everyday commands (max 3) with snapshot/verify/retry | Implemented |
| Skills | [skills/research.py](../nikki/agent/skills/research.py), [files_tidy.py](../nikki/agent/skills/files_tidy.py), [play_media.py](../nikki/agent/skills/play_media.py), [site_search.py](../nikki/agent/skills/site_search.py) | Fixed recipes; research is N + 2 LLM calls with sanitized page text | Implemented |
| Job search | [skills/job_search.py](../nikki/agent/skills/job_search.py) | Search words from the request and `data/profile.json`; postings ranked against the CV; draft notes saved for review; nothing is submitted. Browser search falls back DuckDuckGo → Bing → Brave | Implemented (`ec54dd34`) |
| Paint evidence | [skills/paint.py](../nikki/agent/skills/paint.py) | Evidence and proposals for Paint drawings; no input or approval APIs | **Uncommitted** work in progress in the tree |
| Computer drivers | [drivers/](../nikki/agent/drivers/) | `ComputerDriver` interface behind `WindowsAdapter`; `WindowsDriver`; macOS and Linux are stubs | **Partial** (`f4bb2350`) |
| Storage | [store.py](../nikki/agent/store.py), [workflow_store.py](../nikki/agent/workflow_store.py), [tool_registry.py](../nikki/agent/tool_registry.py) | Tasks, events and approvals in `nikki.db` with HMAC'd arguments; saved workflows; tool contract | Implemented |

### 2.6 Voice and interaction — `nikki/interaction`

| Feature | File | Status |
| --- | --- | --- |
| STT: SpeechRecognition capture + faster-whisper (CPU int8 / CUDA float16), Google fallback, multi-language, hallucination filter | [stt.py](../nikki/interaction/stt.py), [stt_filter.py](../nikki/interaction/stt_filter.py), [nikki/core/language.py](../nikki/core/language.py) | Implemented |
| Streaming clauses (early start, live interrupts) | [streaming_stt.py](../nikki/interaction/streaming_stt.py) | Implemented (`NIKKI_STREAM_CLAUSES` on) |
| TTS: Kokoro ONNX (default), OmniVoice (GPU), Windows SAPI; silent mode; per-mood delivery; lip-sync envelope | [tts.py](../nikki/interaction/tts.py), [kokoro_voice.py](../nikki/interaction/kokoro_voice.py), [light_voice.py](../nikki/interaction/light_voice.py), [voice_delivery.py](../nikki/interaction/voice_delivery.py) | Kokoro/SAPI Implemented; OmniVoice **Optional extra** (`hq-voice`) |
| Follow-up conversation, question listening, quiet closers | [follow_up.py](../nikki/interaction/follow_up.py) | Implemented (`NIKKI_CONVERSATION_MODE` on) |
| Wake word "Nikki" | [stt.py](../nikki/interaction/stt.py) `WakeWordMonitor` | **Opt-in** (`NIKKI_WAKE_WORD`) |
| Barge-in (talk over her to stop her) | [voice_interrupt.py](../nikki/interaction/voice_interrupt.py) | Implemented (`NIKKI_VOICE_INTERRUPT` on) |
| Ducking other apps while listening | [audio_duck.py](../nikki/interaction/audio_duck.py) | Implemented (`NIKKI_DUCK_WHILE_LISTENING` on) |
| Global hotkeys and double-Esc kill switch | [talk_hotkey.py](../nikki/interaction/talk_hotkey.py), [kill_hotkey.py](../nikki/interaction/kill_hotkey.py) | Implemented; HUD toggle hotkey **Partial** |
| System utilities (time, battery, CPU, disk, network, screenshot, photo, screen recording, volume, media, clipboard). No shutdown/restart/sign-out, by design | [system_control.py](../nikki/interaction/system_control.py) | Implemented |
| Face recognition gate (OpenCV LBPH + passphrase fallback; not strong biometrics) | [face_auth.py](../nikki/interaction/face_auth.py) | **Opt-in** (`NIKKI_AUTH_REQUIRED`) |
| Behaviour presets Quiet / Balanced / Playful / Very Social | [user_controls.py](../nikki/interaction/user_controls.py) | Implemented |

### 2.7 Perception — `nikki/perception`

| Feature | Files | Status |
| --- | --- | --- |
| Head-steered cursor + hand gestures (MediaPipe FaceMesh + Hands + pyautogui) | [gestures.py](../nikki/perception/gestures.py), [head_pose.py](../nikki/perception/head_pose.py), [gesture_*.py](../nikki/perception/) | **Optional extra** (`gestures`) + voice/menu toggle |
| AirCursor hands-free: dwell click, winks, double blink, emergency eye-close pause, head-tilt scroll, head-shake pause, nod/shake yes/no | [aircursor_settings.py](../nikki/perception/aircursor_settings.py), [cursor_dwell.py](../nikki/perception/cursor_dwell.py), [eyes/wink_detector.py](../nikki/perception/eyes/wink_detector.py), [head_gestures/](../nikki/perception/head_gestures/) | Implemented inside gesture control (`hands_free_enabled=True`) |
| Smile/mouth-open click | [mouth_gesture.py](../nikki/perception/mouth_gesture.py) | Implemented, **off** in `AirCursorSettings` (no setting to turn it on) |
| Gaze tracking, 5-point calibration, gaze dwell, look-then-pinch, "click this" | [eyes/](../nikki/perception/eyes/), [fusion.py](../nikki/perception/fusion.py) | **Opt-in** (`NIKKI_GAZE_TRACKING`) |
| Hand play: pinch to carry, rotate, scale, pose Nikki; hand shapes | [hand_play.py](../nikki/perception/hand_play.py) | **Optional extra** (`gestures`) |
| Facial expression (smile/sad/tired) from the gesture camera | [face_expression.py](../nikki/perception/face_expression.py) | Implemented while gesture control runs |
| Presence scan (face detection only, every 60 s) and guard mode | [presence.py](../nikki/perception/presence.py), [nikki/core/guard.py](../nikki/core/guard.py) | **Opt-in** (`NIKKI_PRESENCE_SCAN`) |
| Screen help on request; unprompted screen monitor | [proactive_vision.py](../nikki/perception/proactive_vision.py) | On request: needs a vision model. Unprompted: **Opt-in** (`NIKKI_PROACTIVE_VISION`) |
| Structural screen inspection (UIA), offline OCR (WinRT), screen capture chain (WGC → dxcam → mss → PIL) | [screen_inspector.py](../nikki/perception/screen_inspector.py), [ocr.py](../nikki/perception/ocr.py), [capture.py](../nikki/perception/capture.py), [desktop_scene.py](../nikki/perception/desktop_scene.py) | Implemented |
| YOLO control detection | [yolo_controls.py](../nikki/perception/yolo_controls.py) | **Optional extra** (`vision-controls`) + `NIKKI_YOLO_CONTROLS`, local weights only |
| Accessibility Mode, Large-Target Mode (1.5×) | [accessibility.py](../nikki/perception/accessibility.py) | Implemented |
| Window watching, avoidance, DPI mapping, icon peeking, cursor play | `window_watch`, `window_avoid`, `dpi`, `icon_targets`, `cursor_play` | Implemented |

### 2.8 Body — `nikki/avatar`

| Feature | Files | Status |
| --- | --- | --- |
| 3D avatar (QtQuick3D): Robot (default), Michelle, CloneX, Anime Nikki; head and eye contact; listening nods | [avatar_3d.py](../nikki/avatar/avatar_3d.py) | Implemented (models only if their assets are present) |
| 2D sprite skins, procedural skin generator, accessories (hat, bowtie; contextual headphones/sunglasses/umbrella) | [sprites.py](../nikki/avatar/sprites.py), [make_avatar.py](../nikki/avatar/make_avatar.py), [appearance.py](../nikki/avatar/appearance.py), [ui_animation.py](../nikki/avatar/ui_animation.py) | Implemented |
| Behaviour Director (10 modes, flourish gating) | [director.py](../nikki/avatar/director.py) | Implemented |
| Performance (text + voice + expression + body on one clock), lip sync | [performance.py](../nikki/avatar/performance.py) | Implemented |
| Talk gestures, posture | [talk_gestures.py](../nikki/avatar/talk_gestures.py), [posture.py](../nikki/avatar/posture.py) | Implemented for Michelle only |
| Facial morph expressions | [expressions.py](../nikki/avatar/expressions.py) | Implemented for Robot only |
| Declarative reactions table | [reactions.py](../nikki/avatar/reactions.py), [signature_behaviors.py](../nikki/avatar/signature_behaviors.py) | Implemented |
| Body log (3-day retention) and animation gap registry | [body_log.py](../nikki/avatar/body_log.py), [animation_registry.py](../nikki/avatar/animation_registry.py) | Implemented; registry lists `not_implemented` animations as known gaps |

### 2.9 Companion features — `nikki/companion`

| Feature | File | Status |
| --- | --- | --- |
| Reminders: one-shot, recurring, app-triggered, timers; SQLite with lifecycle, delivery leases, retry, startup recovery | [reminders.py](../nikki/companion/reminders.py) | Implemented |
| Morning briefing, evening recap, break nudges, water log, long-session watch | [daily.py](../nikki/companion/daily.py) | Implemented |
| Notes and to-dos | [notes.py](../nikki/companion/notes.py) | Implemented |
| Read-only calendar (.ics file or https/webcal feed) | [calendar_ics.py](../nikki/companion/calendar_ics.py) | Implemented; no OAuth calendars |
| Scheduled meetings and Google Meet auto-join | [meetings.py](../nikki/companion/meetings.py) | Implemented; Meet scrape is best-effort |
| Interview Buddy | [interview.py](../nikki/companion/interview.py) | Implemented; honest scores need an AI brain |
| Voice and camera games | [games.py](../nikki/companion/games.py), [nikki/perception/vision_games.py](../nikki/perception/vision_games.py) | Implemented; three games unlock at the Close Friend tier |
| Gold rates, buy score, jewellery cost | [gold_opportunity.py](../nikki/companion/gold_opportunity.py) | **Experimental**: price is live, history is simulated (`SIMULATION_NOTE`); alerts behind `NIKKI_GOLD_FEATURES` |
| Lookups without a browser: weather, Wikipedia, time zones, news, translate, define, currency, IP | [info.py](../nikki/companion/info.py) | Implemented; needs the `network_lookup` permission (off by default) |
| Watchers: battery, music, OS notifications, session lock/idle, weather, builds/downloads | `battery`, `music_sense`, `notifications`, `session_watch`, `weather_watch`, `dev_watch` | Battery/music/session/weather Implemented; notifications **Opt-in** (`NIKKI_NOTIFICATIONS`); downloads **Opt-in** (`NIKKI_DOWNLOAD_WATCH`) |
| Birthdays and holidays; idle activities; jokes | `special_days`, `activities`, `jokes` | Implemented |

### 2.10 Platform — `nikki/core` and `nikki/api`

| Feature | Files | Status |
| --- | --- | --- |
| Settings registry: **155** `NIKKI_*` settings with group and privacy tag; enforced by `tests/test_settings.py` | [settings.py](../nikki/core/settings.py) | Implemented |
| Permissions: 11 switches (`data/permissions.json`) + Windows privacy check | [permissions.py](../nikki/core/permissions.py), [windows_privacy.py](../nikki/core/windows_privacy.py) | Implemented |
| Intent language with risk tiers and confirmation | [intents.py](../nikki/core/intents.py) | Implemented |
| Orchestrator: turn, 60 s schedule, reminder scheduler, "why did you say that?" trace, proactive guards | [orchestrator.py](../nikki/core/orchestrator.py) | Implemented |
| Audit log (HMAC chain, verifiable) | [audit.py](../nikki/core/audit.py) | Implemented |
| Keystore, redaction, child-process env allowlist | [keystore.py](../nikki/core/keystore.py), [redact.py](../nikki/core/redact.py), [child_env.py](../nikki/core/child_env.py) | Implemented |
| Reliability: app log, crash reporter (local; upload opt-in), supervisor auto-restart (5 per 30 min), single instance, lifecycle health | `app_log`, `crash_reporter`, `supervisor`, `single_instance`, `lifecycle` | Implemented |
| Resource profile low/balanced/high from RAM; EcoQoS opt-out for camera loops | [resources.py](../nikki/core/resources.py), [power.py](../nikki/core/power.py) | Implemented |
| Add-on packs: camera, gestures and browser support downloaded on first use as pinned, SHA-256-checked wheels ([packs.py](../nikki/core/packs.py), [ui_packs.py](../nikki/ui/ui_packs.py)); listed in Hub › Devices | Implemented (`74469a35`) |
| Downloads: model downloader, dependency check (`python -m nikki.core.deps_check`), resumable SHA-256 fetch, Playwright Chromium fallback | `model_downloader`, `deps_check`, `fetch`, `browser_install` | Implemented |
| Updater (HTTPS feed + SHA-256) | [updater.py](../nikki/core/updater.py) | **Opt-in** (`NIKKI_UPDATE_URL`) |
| MCP client and servers | [nikki/core/mcp/](../nikki/core/mcp/) | See §2.11 |
| Local API: FastAPI on `127.0.0.1:8765`, bearer token, tasks/approvals/chat, bus event forwarding | [nikki/api/app.py](../nikki/api/app.py), [auth.py](../nikki/api/auth.py) | Implemented (`NIKKI_LOCAL_API` on) |

### 2.11 MCP integration — `nikki/core/mcp`

| Component | Status |
| --- | --- |
| `MCPClient`: one asyncio loop thread; stdio servers with backoff (1/2/4 s) and a 60 s down cooldown; remote SSE/HTTP (HTTPS unless loopback); idle reaper (`NIKKI_MCP_IDLE_S`, 300 s) | Implemented |
| Category-based tool subsetting to keep prompts small ([tool_registry.py](../nikki/core/mcp/tool_registry.py)) | Implemented |
| Security: risk engine, permission manager (protected processes, URL validation), confirmation manager (voice + UI card), output sanitizer (secrets, tool-call markup, 12k cap) | Implemented |
| `windows_automation` server: Wi-Fi, ping, flush DNS, read/search files in safe roots, zip backup, organize Downloads (dry run first), system summary, list/kill process, brightness | Implemented |
| `browser_automation` server: list desktop tabs, SSRF-safe page summary, open URL | Implemented |
| `dev_tools` server: git status/diff, run pytest/npm tests, diagnose terminal error, open file at line | **Opt-in** (`NIKKI_DEV_TOOLS`) |
| `office` server: read/fill .docx, read/write .xlsx, read .pdf inside allowed folders with read-back verification | Implemented (`files_read` / `files_write`) |
| `comms` server: IMAP list/read, drafts, SMTP send, calendar event with preview hash | **Opt-in** (`NIKKI_COMMS_ENABLED` + `comms_send` permission + keystore credentials) |
| `agent_browser` server: agent-only browser tools (snapshot refs, fill refuses password/card/code fields, downloads refuse programs) | Implemented, started only by the runner |
| External servers from `data/mcp_servers.json`, edited in Hub › Settings › Agent & MCP | Implemented |

---

## 3. Internal dependencies

```text
ui ───────► automation ───► core.intents ◄─── agent.intents
 │              │                ▲
 │              ├──► companion ──┘
 │              ├──► ai (llm, planner, request_router, memory)
 │              └──► agent.control ──► agent.task_runner ──► agent.gateway/policy/approvals/verifier
 │                                                     └──► core.mcp (agent_browser, windows tools)
 ├──► interaction (stt, tts, hotkeys)
 ├──► perception (gestures, hand_play, presence, vision)
 ├──► avatar (director, performance, avatar_3d, reactions)
 └──► core (bus, state, orchestrator, settings, permissions, db)
mind ◄── session_journal / notes / reminders / calendar (read-only inputs)
```

`nikki/mind` depends only on stores and the journal. `nikki/core` imports `nikki/ui` only lazily, in two places: the MCP confirmation manager (Qt confirmation card) and `day_replay.py` (replaying reaction gates).

---

## 4. Missing capabilities and technical limitations

Each item below is backed by a source reference.

1. **No OS shutdown/restart/sign-out** by voice, deliberately ([system_control.py](../nikki/interaction/system_control.py) docstring).
2. **No OAuth** for Google or Microsoft accounts. Calendar is read-only `.ics`. Google Meet join depends on a signed-in browser profile ([calendar_ics.py](../nikki/companion/calendar_ics.py), [meetings.py](../nikki/companion/meetings.py)).
3. **Gold analysis is not real advice.** Only the current price is live; trend and score use simulated history ([gold_opportunity.py](../nikki/companion/gold_opportunity.py) `SIMULATION_NOTE`).
4. **Face auth is not strong biometrics** (LBPH; module docstring in [face_auth.py](../nikki/interaction/face_auth.py)).
5. **Screen help needs a vision-capable model** through `NIKKI_LLM_BASE_URL`: a cloud key, or a loopback server such as Ollama ([llm.py](../nikki/ai/llm.py) `vision_available`). Onboarding text mentions only the cloud key ([ui_onboarding.py](../nikki/ui/ui_onboarding.py) `NEEDS_BRAIN`).
6. **Interview scoring needs an AI brain.** Offline sessions run from a built-in bank, and Nikki says she can't score honestly ([interview.py](../nikki/companion/interview.py) `_CLOSING_UNSCORED_TEMPLATES`).
7. **UI automation is Windows-only**, opt-in, and limited to an allowlist. Defaults disagree: see §5.
8. **Posture/talk gestures exist only for Michelle**, and facial morphs only for Robot ([posture.py](../nikki/avatar/posture.py) `MODELS`, [expressions.py](../nikki/avatar/expressions.py) `EXPRESSION_MODELS`).
9. **Mouth/smile click** exists but is hard-coded off, with no setting to enable it ([aircursor_settings.py](../nikki/perception/aircursor_settings.py)).
10. **HUD toggle hotkey** is defined but never registered ([talk_hotkey.py](../nikki/interaction/talk_hotkey.py)).
11. **macOS/Linux** builds exist ([docs/MAC_AND_LINUX.md](MAC_AND_LINUX.md)), but Win32-only features (UIA, hotkeys via `RegisterHotKey`, pycaw, DPAPI, WinRT OCR, notifications) degrade or are absent.

---

## 5. Inconsistencies found during the audit

| # | Where | What disagrees |
| --- | --- | --- |
| 1 | [AUDIT_STATUS_2026-12-17.md](../AUDIT_STATUS_2026-12-17.md) | Says 193 settings; the registry has **155**. Says `nikki/mcp/`; the package is `nikki/core/mcp/`. Lists `scheduler.py`, `timers.py`, `hotkeys.py`, `nikki/api/server.py`, `routes.py`; these files do not exist. |
| 2 | `NIKKI_UI_APPS` | Registry default `notepad,explorer,code`; [ui_policy.py](../nikki/automation/ui_policy.py) `DEFAULT_APPS` also includes `windowsterminal, powershell, cmd, pwsh`. |
| 3 | `NIKKI_AIRCURSOR_DWELL_SECONDS` / `_DWELL_RADIUS` | Registry 1.2 s / 24 px; code default 1.0 s / 26 px ([aircursor_settings.py](../nikki/perception/aircursor_settings.py)). |
| 4 | `NIKKI_AIRCURSOR_SENSITIVITY` | Registry: float `1.0`; code reads a string `low`/`medium`/`high`. |
| 5 | `.env.example` | Mentions `NIKKI_UI_LIVE_TESTS`, which is not in the registry. |
| 6 | Registry vs code | `NIKKI_API_TOKEN` is read in code ([nikki/api/auth.py](../nikki/api/auth.py)) and kept in the keystore, but not registered. |
| 7 | `.env` on this machine | `python-dotenv` reports a parse failure at line 73 (lines 70 and 73 on 2026-12-18) while importing `commands.py`. The file was not changed. |
