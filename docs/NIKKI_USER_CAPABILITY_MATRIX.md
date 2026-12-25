# Nikki User Capability Matrix

What a user can do with Nikki, how to turn each capability on, what it needs, and how complete it is. Every row was checked against the source on 2026-12-18 and updated on 2026-12-21 for v4.1.0. Status labels follow [NIKKI_FEATURE_AUDIT.md](NIKKI_FEATURE_AUDIT.md#status-labels): **Implemented**, **Opt-in**, **Partial**, **Experimental**, **Optional extra**.

Settings are `NIKKI_*` environment variables in `.env`, registered in [nikki/core/settings.py](../nikki/core/settings.py) and editable in Hub › Settings. Permissions are the 11 switches in [nikki/core/permissions.py](../nikki/core/permissions.py). Example phrases come from the in-app help list (`HELP_SECTIONS` in [nikki/automation/commands.py](../nikki/automation/commands.py)) or the intent registry.

Columns: **Capability** · **What it does** · **How to activate** · **Needs** (packages, models, permissions) · **Settings** · **Status** · **Limitations**.

---

## 1. Talking to Nikki

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Tap to talk | Opens the mic for one request | Click Nikki | Microphone; `mic_access` permission (on by default) | `NIKKI_MIC` | Implemented | Mic opens only after a click, the hotkey or the wake word |
| Talk hotkey | Same as a tap, from any app | `Ctrl+Alt+N` | Windows `RegisterHotKey` ([talk_hotkey.py](../nikki/interaction/talk_hotkey.py)) | `NIKKI_TALK_HOTKEY` | Implemented | Global hotkeys are Windows-only |
| Wake word | Listens in short windows for "Nikki" / "Niki" | Set `NIKKI_WAKE_WORD=true` | Microphone, STT | `NIKKI_WAKE_WORD` | Opt-in | Mic is open in the background; uses the same STT engine, no dedicated keyword model ([stt.py](../nikki/interaction/stt.py) `WakeWordMonitor`) |
| Typed chat | Type instead of speaking | Hub › Talk to Nikki, or the floating chat bar ([ui_chat_bar.py](../nikki/ui/ui_chat_bar.py)) | — | — | Implemented | Same routing path as voice |
| Conversation mode | Keeps the mic open ~6 s after each answer, up to 10 follow-ups; listens 7.5 s after Nikki asks a question | On by default | Microphone | `NIKKI_CONVERSATION_MODE` | Implemented | Ends on "that's all", "never mind", "bye", "thanks" ([follow_up.py](../nikki/interaction/follow_up.py)) |
| Voice interrupt | Talk over Nikki to stop her | On by default | Microphone | `NIKKI_VOICE_INTERRUPT` | Implemented | Echo-aware, but loud speakers can still trigger it ([voice_interrupt.py](../nikki/interaction/voice_interrupt.py)) |
| Clause streaming | Starts work on a clause after a 350 ms pause; finishes at 900 ms | On by default | — | `NIKKI_STREAM_CLAUSES` | Implemented | [streaming_stt.py](../nikki/interaction/streaming_stt.py) |
| Audio ducking | Lowers other apps to 20 % while listening, restores after | On by default | `pycaw` (Windows) | `NIKKI_DUCK_WHILE_LISTENING` | Implemented | Leftover ducking is restored at the next start ([audio_duck.py](../nikki/interaction/audio_duck.py)) |
| Mute / quiet | "be quiet", "mute", "go to sleep"; "unmute", "wake up" | Voice or right-click menu | — | — | Implemented | Timed forms: "a bit" = 10 min, "some time" = 30 min ([quiet.py](../nikki/automation/quiet.py)) |
| Silent mode | Text-only replies, no speech | Menu, voice ("speak again" to leave) | — | `NIKKI_SILENT_MODE` | Implemented | [silent_mode.py](../nikki/automation/silent_mode.py) |
| Resume | "go on", "continue", "what were you saying" | Voice | — | — | Implemented | Remembers a cut-off line for 180 s ([tts.py](../nikki/interaction/tts.py)) |
| Did-you-mean | Offers the closest command when a phrase is near a known one | Automatic | — | — | Implemented | [commands.py](../nikki/automation/commands.py) |
| "Why did you say that?" | Explains the last unprompted line | Voice | — | — | Implemented | [orchestrator.py](../nikki/core/orchestrator.py) trace |

## 2. Speech recognition (STT) and speech output (TTS)

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Local Whisper STT | faster-whisper on CPU (int8) or CUDA (float16) | Opt-in | `faster-whisper`, `SpeechRecognition`; model download | `NIKKI_STT_BACKEND=whisper`, `NIKKI_STT_MODEL` (`base.en`), `NIKKI_STT_DEVICE` (`cpu`), `NIKKI_STT_PROMPT` | Implemented | CUDA needs an NVIDIA GPU and cuBLAS; hallucination filter drops "thanks for watching" loops ([stt_filter.py](../nikki/interaction/stt_filter.py)) |
| Google STT | Cloud recognition | Default (`NIKKI_STT_BACKEND=google`; change in Hub › AI setup) | Internet | `NIKKI_STT_BACKEND` | Implemented | Sends audio to Google |
| Multilingual STT | English, Hindi, Telugu, mixed, or auto | Hub › AI setup language picker | Multilingual Whisper model (`small` or larger) | `NIKKI_STT_LANGUAGE` (`en`, `en,hi`, `en,te`, `en,te,hi`, `auto`) | Implemented | `.en` models are English-only ([language.py](../nikki/core/language.py)) |
| Kokoro voice | Neural TTS on CPU through ONNX | Default | `onnxruntime`, `phonemizer`, `espeakng_loader`; ~340 MB model files | `NIKKI_TTS_BACKEND`, `NIKKI_KOKORO_MODEL` (`fp32`/`int8`), `NIKKI_VOICE_UNLOAD_MINUTES` | Implemented | ~0.5 GB RAM when loaded (docstring measurement, [kokoro_voice.py](../nikki/interaction/kokoro_voice.py)) |
| OmniVoice | High-quality voice on GPU | `NIKKI_TTS_BACKEND=omnivoice` | Extra `hq-voice` (torch, omnivoice) | `NIKKI_TTS_BACKEND` | Optional extra | Measured 2.9 GB RAM + 2.1 GB VRAM, 20–50 s import |
| Light voice | Windows SAPI voice, a few MB | Used on low/tiny resource profiles or when chosen | `pywin32` | `NIKKI_TTS_BACKEND` | Implemented | Windows-only ([light_voice.py](../nikki/interaction/light_voice.py)) |
| Output device | Choose the speaker | Hub › Devices | — | `NIKKI_SPEAKER` | Implemented | |
| Mood-shaped delivery | Speed and gain follow mood | Automatic | — | — | Implemented | [voice_delivery.py](../nikki/interaction/voice_delivery.py) |
| Thinking sounds | Filler when a reply takes over 2.5 s | On by default | — | `NIKKI_THINKING_SOUNDS` | Implemented | |
| Reply length | Short or longer replies | Settings | — | `NIKKI_RESPONSE_LENGTH` (`short`) | Implemented | |
| Translate | "translate [word]" | Voice | Internet; `network_lookup` permission | `NIKKI_TRANSLATE_TARGET` (`en`) | Implemented | [info.py](../nikki/companion/info.py) |

## 3. AI models ("brains")

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| SmolLM via Ollama | Small local model asked first | Default (`NIKKI_SMOLLM=true`) | Ollama (installed silently per-user on Windows if missing) and a model pull; skipped by default on PCs under ~6 GB RAM | `NIKKI_SMOLLM`, `NIKKI_SMOLLM_MODEL` | Implemented | First start downloads Ollama and a model in the background ([smol_brain.py](../nikki/ai/smol_brain.py)) |
| Other OpenAI-compatible servers | Ollama, LM Studio, Gemini, any compatible server | Hub › AI setup | Server URL, optional key | `NIKKI_LLM_BASE_URL`, `NIKKI_LLM_MODEL`, `NIKKI_LLM_API_KEY` (keystore), `NIKKI_LLM_ALLOW_HTTP` | Implemented | Plain HTTP refused unless loopback or allowed |
| Built-in brain (LiteRT Gemma) | Child-process server on the GPU | `NIKKI_LLM_BACKEND=local` | Extra `local-brain` (`litert-lm-api`) | `NIKKI_LOCAL_LLM_MODEL`, `_DEVICE`, `_PORT` | Optional extra; labelled experimental in the Hub | ~4 s warm, 15–30 s first reply ([local_brain.py](../nikki/ai/local_brain.py)) |
| Role routing | Picks a model per role (chat, tools, work, research, cloud) | Automatic | — | `NIKKI_TOOLS_MODEL`, `NIKKI_LOW_MEMORY` (one model at a time), `NIKKI_AGENT_CLOUD_ESCALATE`, `NIKKI_HYBRID_LOCAL_FIRST` | Implemented | [router.py](../nikki/ai/router.py) |
| AI decides every request | A small router model picks the action, can plan several steps, asks before acting | On by default | A local router model | `NIKKI_AI_FIRST`, `NIKKI_ROUTER_MODEL`, `NIKKI_AI_FIRST_SMALL`, `NIKKI_ACTION_CHECKS` | Implemented | Falls back to the intent registry when no router model is available ([request_router.py](../nikki/ai/request_router.py)) |
| AI tool use | The planner calls intents: LOW runs, MEDIUM asks, HIGH refused | On by default | A tools-capable model | `NIKKI_AI_TOOLS` | Implemented | [planner.py](../nikki/ai/planner.py) |
| Vision | Describe or explain the screen | "look at my screen" | A vision model | `NIKKI_VISION_MODEL` | Implemented | Not available without a vision-capable model ([llm.py](../nikki/ai/llm.py) `vision_available`) |
| Model downloads | 1-click Ollama pulls; STT/TTS/embedding downloads; System Doctor | Hub › AI setup, Settings | Internet | — | Implemented | [model_downloader.py](../nikki/core/model_downloader.py), [ui_app_window.py](../nikki/ui/ui_app_window.py) |
| No-AI operation | Commands, reminders, music, apps, PC health, small talk work without a brain | Automatic | — | — | Implemented | Free conversation, screen help, interviews and planning need a brain ([ui_onboarding.py](../nikki/ui/ui_onboarding.py)) |

## 4. Personality, emotions and the avatar

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Personality | 10 traits rolled once at first start; or a preset | Automatic; preset via setting | — | `NIKKI_PERSONALITY_PRESET` (`calm`, `curious`, `funny`, `lazy`, `active`, `helpful`, `mischievous`, `quiet`, `talkative`) | Implemented | [personality.py](../nikki/ai/personality.py) |
| Behaviour presets | Quiet / Balanced / Playful / Very Social | Right-click menu | — | stored in `data/user_controls.json` | Implemented | [user_controls.py](../nikki/interaction/user_controls.py) |
| Moods and needs | 12 moods, 7 needs; shown in face, body and voice | Automatic | — | — | Implemented | [emotion_engine.py](../nikki/ai/emotion_engine.py) |
| Relationship | Affection 0–100 in 5 tiers; milestones; "how is our relationship" | Automatic | — | — | Implemented | Some games unlock at the Close Friend tier |
| 3D avatar | QtQuick3D character: Robot (default), Michelle, Human, Anime Nikki | Default; switch in menu › Appearance | `PySide6` QtQuick3D | `data/appearance.json` | Implemented | Body posture/talk gestures only on Michelle; facial morphs only on Robot ([posture.py](../nikki/avatar/posture.py)) |
| 2D avatar | Sprite skins | Menu › Appearance | — | `NIKKI_SKIN` | Implemented | |
| Size, speed, accessory | Small/normal/large/custom; slow/normal/fast; hat/bowtie | Menu › Appearance | — | `data/appearance.json` | Implemented | [appearance.py](../nikki/avatar/appearance.py) |
| Lip sync and gestures | Mouth level from speech; word-timed gestures | Automatic | — | — | Implemented | Word timings are estimated ([performance.py](../nikki/avatar/performance.py)) |
| Roaming and moves | "follow me", "stay here", "sit on the window", "get down", "sit on the chair", "stand up", "play ball", "use your phone", "dance", "go to sleep" | Voice or menu › Moves | — | `NIKKI_CURSOR_FOLLOW`, `NIKKI_WINDOW_SIT` | Implemented | [ui_wander.py](../nikki/ui/ui_wander.py), [ui_perch.py](../nikki/ui/ui_perch.py) |
| Physical play | Drag, pet (hold 850 ms), shove, flick, drop | Mouse | — | — | Implemented | [ui_drag.py](../nikki/ui/ui_drag.py) |
| Reactions | Reacts to music, presence, weather, builds, downloads, meetings, hand gestures | Automatic | Sources are opt-in watchers | — | Implemented | Cooldowns per reaction ([reactions.py](../nikki/avatar/reactions.py)) |
| Ambient lines | Quips every 8–20 min, idle antics | Automatic | — | `NIKKI_AMBIENT_SPEECH_GAP_S` (150) | Implemented | Speech arbiter stays quiet in fullscreen/video and while you type |

## 5. Memory

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Remember facts | "remember that I like [thing]" | Voice | — | `NIKKI_MEMORY_SQLITE` (on) | Implemented | [semantic_memory.py](../nikki/ai/semantic_memory.py) |
| Recall | "what do you remember about me / about [topic]", "what did we discuss about X" | Voice | — | `NIKKI_EMBED_RECALL`, `NIKKI_EMBED_MODEL` (`auto`) | Implemented | Fuzzy recall uses an ~87 MB ONNX model only when allowed and downloaded; otherwise lexical + FTS5 ([recall.py](../nikki/mind/recall.py)) |
| Correct memory | "that's wrong, it's [fact]"; conflict questions | Voice | — | — | Implemented | [memory_reconcile.py](../nikki/ai/memory_reconcile.py) |
| Preferences | Tiered preferences used in replies and actions | Voice ("I prefer…") | — | — | Implemented | [preferences.py](../nikki/ai/preferences.py) |
| Follow-up references | "the second one", "same for…", "do that again" | Voice | — | — | Implemented | [references.py](../nikki/ai/references.py) |
| Continue work | "where were we", "continue where we left off", "I'm working on X" | Voice | — | — | Implemented | [work_state.py](../nikki/mind/work_state.py) |
| Passive memory | AI extracts facts from conversation in the background | `NIKKI_PASSIVE_MEMORY=true` | AI brain | `NIKKI_PASSIVE_MEMORY` | Opt-in | [reflection.py](../nikki/ai/reflection.py) |
| Activity insights | Daily/weekly/monthly reports from app usage | `NIKKI_ACTIVITY_INSIGHTS=true` | — | `NIKKI_ACTIVITY_INSIGHTS`, `NIKKI_APP_AWARENESS` | Opt-in | [insights.py](../nikki/mind/insights.py) |
| Forget | "forget this", "forget today's memories", "forget everything about [topic]", "clear all Nikki memory" | Voice | — | — | Implemented | |

## 6. Daily help and companion

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Reminders and timers | "remind me in 10 minutes to stretch", "remind me every 30 minutes…", "remind me when I open [app] to…", "set a timer for 15 minutes", "snooze", "my reminders" | Voice | — | — | Implemented | Stored in SQLite with startup recovery; missed after 1 h grace ([reminders.py](../nikki/companion/reminders.py)) |
| Notes and to-dos | "note this down…", "add [task] to my to-do list", "mark [task] done" | Voice | — | — | Implemented | [notes.py](../nikki/companion/notes.py) |
| Briefings | "brief me" morning briefing; "recap my day" | Voice; also once a day automatically | Calendar, weather optional | `NIKKI_CALENDAR_ICS`, `NIKKI_HOME_LOCATION` | Implemented | [daily.py](../nikki/companion/daily.py) |
| Day planning | "help me plan today", "what should I do next", "move [task] to tomorrow" | Voice | — | — | Implemented | [day_plan.py](../nikki/mind/day_plan.py) |
| Goals, projects, learning | "my goal is to…", "track project [name]", "I want to learn [topic]", "give me an exercise" | Voice | Project git read is read-only | `NIKKI_PROJECTS_DIR` | Implemented | [user_goals.py](../nikki/mind/user_goals.py), [projects.py](../nikki/mind/projects.py), [learning.py](../nikki/mind/learning.py) |
| Proactive suggestions | Meeting prep, focus offers, debug offers, tidy offers, break nudges | Automatic | — | `NIKKI_SUGGESTIONS`, `NIKKI_BREAK_INTERVAL_MIN` (90), `NIKKI_LONG_SESSION_HOURS` (5) | Implemented | "stop suggesting that" mutes a kind for 7 days ([suggestions.py](../nikki/mind/suggestions.py)) |
| Calendar | Reads a `.ics` file or URL | `NIKKI_CALENDAR_ICS` or Setup | — | `NIKKI_CALENDAR_ICS` | Implemented | Read-only; no Google/Microsoft OAuth |
| Meetings | "join my meeting" (Google Meet) | Voice; scheduled auto-join | Playwright browser, signed-in profile | `NIKKI_DEFAULT_MEET_LINK`, `NIKKI_BROWSER_CHANNEL` | Implemented | Depends on a signed-in browser profile ([meetings.py](../nikki/companion/meetings.py)) |
| Info lookups | Weather, "who is", "time in", news, define, currency, "what's my IP" | Voice | Internet; `network_lookup` permission (**off** by default) | `NIKKI_WEATHER_POLL_MINUTES` | Implemented | [info.py](../nikki/companion/info.py) |
| Battery comments | Plug/unplug/low/full | Automatic | `psutil` | — | Implemented | [battery.py](../nikki/companion/battery.py) |
| Special days | Birthday and holidays | Automatic | — | `NIKKI_BIRTHDAY` | Implemented | [special_days.py](../nikki/companion/special_days.py) |
| Interview Buddy | Mock interviews by topic, level, type and length; stats; revise last | "start a 15 minute interview", Hub › Interview | AI brain for scoring | `data/profile.json` | Implemented | No score without AI ([interview.py](../nikki/companion/interview.py)) |
| Games | Trivia, word guess, guess the number, rock paper scissors, hide and seek, memory cards, reaction time, target practice | Voice or menu › Games | Camera for vision games | — | Implemented | Items marked `*` in help unlock at the Close Friend tier ([games.py](../nikki/companion/games.py)) |
| Gold | Prices, carat rates, jewellery cost, buy score, drop alerts | "gold price", Hub › Gold | Internet | `NIKKI_GOLD_FEATURES` (off) | Experimental | History is simulated; not financial advice ([gold_opportunity.py](../nikki/companion/gold_opportunity.py)) |
| Guard mode | Logs when someone appears while you're away | "guard mode on", "guard log" | Presence scan | `NIKKI_PRESENCE_SCAN` | Opt-in | Builds on the presence scan; no frames stored ([guard.py](../nikki/core/guard.py)) |
| Notifications | Comments on Windows toasts | `NIKKI_NOTIFICATIONS=true` | Windows notification access | `NIKKI_NOTIFICATIONS` | Opt-in | [notifications.py](../nikki/companion/notifications.py) |
| Build / download watch | Reacts to build results and finished downloads | `NIKKI_BUILD_STATUS_FILE`, `NIKKI_DOWNLOAD_WATCH` | — | same | Opt-in | [dev_watch.py](../nikki/companion/dev_watch.py) |

## 7. Desktop automation

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Open apps, folders, websites | "open [app or website]", "open downloads" | Voice | `win_control` permission (on) | — | Implemented | Fuzzy match at 0.75 ([app_launcher.py](../nikki/automation/app_launcher.py)) |
| Window control | switch, close, minimize, maximize, restore, snap left/right, save | Voice | `win_control` | — | Implemented | [window_controller.py](../nikki/automation/window_controller.py) |
| Several steps at once | "open notepad, then snap it to the right" | Voice with AI-first on | Router model | `NIKKI_AI_FIRST` | Implemented | Max 3 everyday steps, each verified ([everyday.py](../nikki/agent/everyday.py)) |
| System info and control | time, battery, CPU/RAM, disk, network, processes, uptime, lock screen, screenshot, photo, screen recording, volume, clipboard | Voice | Camera permission for photos | — | Implemented | No shutdown/restart/sign-out by design ([system_control.py](../nikki/interaction/system_control.py)) |
| PC checks (MCP) | Wi-Fi, ping, flush DNS, health check, search files, brightness, organize downloads, backup folder, kill process | Voice | built-in `windows_automation` MCP server | — | Implemented | Protected processes cannot be killed; organize runs a dry run first |
| Tidy folders | "organize my Downloads folder", "undo the last file change" | Voice | `files_write` | — | Implemented | Allowed folders only, with undo ([file_goal.py](../nikki/automation/file_goal.py)) |
| Inside apps | "what can I click in notepad", "click save in notepad", "type hello into notepad" | `NIKKI_UI_AUTOMATION=true` | `uiautomation` package | `NIKKI_UI_AUTOMATION`, `NIKKI_UI_APPS` | Opt-in | Windows-only; allowlisted apps; voice confirmation ([ui_automation.py](../nikki/automation/ui_automation.py)) |
| Desktop task agent | "start a desktop task to…", "open Calculator and calculate 7 times 8" | Voice | Tools model; agent permissions | `NIKKI_AGENT_CURSOR_SPEED`, `NIKKI_AGENT_MOUSE_OVERRIDE_PAUSE_S`, `NIKKI_SENSITIVE_WINDOW_PREFLIGHT` | Implemented | Moving the real mouse pauses it 4 s; sensitive windows checked first |
| Coaching overlay | Circles, arrows, checklists, text on screen | "draw a circle around the search button" | — | `NIKKI_OVERLAY_ENABLED`, `NIKKI_OVERLAY_TEXT_COLOR`, `NIKKI_OVERLAY_BG_COLOR` | Implemented | Click-through; cleared by the kill switch ([ui_coaching_overlay.py](../nikki/ui/ui_coaching_overlay.py)) |
| Developer tools | "git status", "run tests", "diagnose error", "in terminal run [command]" | `NIKKI_DEV_TOOLS=true` | `dev_tools` MCP server | `NIKKI_DEV_TOOLS`, `NIKKI_WORKSPACE_ROOT` | Opt-in | |
| Office files | Read/fill `.docx`, read/write `.xlsx`, read `.pdf` | Voice or agent | `files_read` / `files_write` | — | Implemented | Allowed folders only |
| Email and invites | Read mail, draft, send, calendar invites | `NIKKI_COMMS_ENABLED=true` | IMAP/SMTP credentials in keystore; `comms_send` permission (off) | `NIKKI_COMMS_ENABLED` | Opt-in | Every send is confirmed with a preview hash |
| Screen object detection | YOLO detections for the agent | `NIKKI_YOLO_CONTROLS=true` | Extra `vision-controls` (ultralytics) and local weights | `NIKKI_YOLO_*` | Optional extra | Never downloads weights ([yolo_controls.py](../nikki/perception/yolo_controls.py)) |

## 8. Browser automation

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Music and video | "play [song]", "stop music", "next track", "open youtube [search]" | Voice | `browser` add-on pack (Playwright); your default browser if Chromium-based, else Edge or bundled Chromium | `NIKKI_BROWSER_CHANNEL` | Implemented | [web_actions.py](../nikki/automation/web_actions.py) |
| Books | "open the book [title]" | Voice | Playwright | — | Implemented | Google Books |
| Your own browser tabs | "list browser tabs", "switch to the [name] tab", "new tab", "close this tab", "refresh", "zoom in" | Voice | `browser_tabs` permission (on) | — | Implemented | Keystrokes and UIA on your browser |
| Hands-free browsing | "browse to [site]", "read this page", "scroll down", "click link [name]", "go back" | Voice | Playwright | `NIKKI_ACCESSIBILITY_MODE`, `NIKKI_LARGE_TARGET_MODE` | Implemented | |
| Job search | "Find Full Stack Developer jobs in India with salaries above ₹12 LPA", "look for backend engineer jobs in Bangalore over 20 lpa" | Voice, as a web task | Agent browser; `browser_agent` permission; `data/profile.json` | — | Implemented | Drafts only, nothing submitted ([job_search.py](../nikki/agent/skills/job_search.py)) |
| Research | "research [topic]", "compare [this] and [that]" | Voice | Agent browser; AI brain | `NIKKI_AGENT_RESEARCH_PAGES` (3), search provider | Implemented | Reads up to N pages, page text sanitized ([research.py](../nikki/agent/skills/research.py)) |
| Web tasks | "go to [site] and [do something]", "start a task: [goal]", "find the cheapest iphone on flipkart" | Voice | `browser_agent` permission (**off** by default) | `NIKKI_AGENT_MAX_STEPS`, `NIKKI_AGENT_TIME_CAP_S` (600), `NIKKI_AGENT_HEADLESS`, `NIKKI_AGENT_MAX_TABS` | Implemented | Own browser profile; public http(s) only through the egress proxy; purchases, submits and passwords need approval or are refused |
| Steering a task | "pause the task", "take control", "redirect the current task to…", "after that research…", "what are you doing", "open the second link" | Voice or the task chip | — | `NIKKI_HUD_PINNED` | Implemented | [nikki/agent/intents.py](../nikki/agent/intents.py) |
| Search providers | Agent browser search, Brave API, or SearXNG | Hub › Tasks | Brave key or Docker | `NIKKI_AGENT_SEARCH_URL` | Implemented | SearXNG and the isolated browser run in Docker only when started from Hub › Tasks |
| User-browser extension mode | Agent drives a tab you choose | `NIKKI_USER_BROWSER=extension` | Microsoft Playwright MCP extension | `NIKKI_USER_BROWSER`, `NIKKI_USER_BROWSER_MCP` | Opt-in | Every click/type/Enter asks |

## 9. MCP (tool servers)

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Built-in servers | `windows_automation`, `browser_automation`, `dev_tools`, `office`, `comms` | Automatic (some opt-in) | — | `NIKKI_DEV_TOOLS`, `NIKKI_COMMS_ENABLED`, `NIKKI_MCP_IDLE_S` (300) | Implemented | Idle servers are stopped after 300 s |
| External servers | Add stdio or remote servers | Hub › Settings › Agent & MCP, or `data/mcp_servers.json` | — | — | Implemented | Remote servers must use HTTPS unless loopback ([client.py](../nikki/core/mcp/client.py)) |
| Tool safety | Risk tiers, protected processes, URL checks, confirmation card, output sanitizer | Automatic | — | — | Implemented | [nikki/core/mcp/security/](../nikki/core/mcp/security/) |

## 10. Camera, gestures and eye tracking

| Capability | What it does | How to activate | Needs | Settings | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Gesture control | Head steers the cursor; thumb+index pinch = click/drag; thumb+middle = right click; thumb+pinky = zoom; two fingers = scroll; open palm = pause | "start gesture control" or menu | `gestures` add-on pack (MediaPipe, downloaded on first use with a prompt) or extra; camera; `camera_access` permission (**off**) | `NIKKI_GESTURE_CURSOR_SPEED`, `NIKKI_GESTURE_DEADZONE_DEG`, `NIKKI_CAMERA_*` | Optional extra | Pauses when someone else is in view ([gestures.py](../nikki/perception/gestures.py)) |
| Hands-free clicks (AirCursor) | Dwell click; right wink = left click; long right wink = drag; left wink = right click; double blink = double click; eyes closed 1.5 s = pause; head tilt scroll | Part of gesture control | same | `NIKKI_AIRCURSOR_DWELL_SECONDS`, `_DWELL_RADIUS`, `_SENSITIVITY` | Optional extra | Registry defaults differ from code (audit §5); mouth click is off with no setting |
| Head yes/no | Nod or shake to answer Nikki's question | While gesture control runs | same | `NIKKI_HEAD_NOD_*`, `NIKKI_HEAD_SHAKE_*` | Optional extra | |
| Cursor tuning | "make the cursor faster/slower", "cursor is too jumpy", "recenter", "precision mode" | Voice | same | `data/gesture_tuning.json` | Optional extra | [gesture_tuning.py](../nikki/perception/gesture_tuning.py) |
| Eye tracking | Gaze estimate, 5-point calibration, look-and-pinch, "click here", "switch to this window" | "calibrate my eyes", `NIKKI_GAZE_TRACKING=true` | same | `NIKKI_GAZE_TRACKING`, `NIKKI_GAZE_DWELL_SECONDS` | Opt-in | Needs calibration; refuses ambiguous targets ([fusion.py](../nikki/perception/fusion.py)) |
| Hand play | Move, rotate, scale and animate Nikki with your hands | "start hand play", "rotate mode" | same | — | Optional extra | [hand_play.py](../nikki/perception/hand_play.py) |
| Presence | Notices you came back (face detection every 60 s) | `NIKKI_PRESENCE_SCAN=true` | Camera | `NIKKI_PRESENCE_SCAN` | Opt-in | Frames never stored ([presence.py](../nikki/perception/presence.py)) |
| Face login | Face check on unlock/idle; passphrase fallback | "learn my face", `NIKKI_AUTH_REQUIRED=true` | `opencv-contrib` | `NIKKI_AUTH_REQUIRED`, `NIKKI_FACE_THRESHOLD`, `NIKKI_FALLBACK_PASSPHRASE` | Opt-in | Not strong biometrics |
| Watch the screen | Unprompted help when the working window changes | `NIKKI_PROACTIVE_VISION=true` | Vision model | `NIKKI_PROACTIVE_VISION` | Opt-in | 5-minute cooldown ([proactive_vision.py](../nikki/perception/proactive_vision.py)) |
| Offline screen reading | Structural read of the foreground window, terminal errors, OCR | "look at my screen", "what is this error" | WinRT OCR | — | Implemented | Windows-only OCR ([screen_inspector.py](../nikki/perception/screen_inspector.py), [ocr.py](../nikki/perception/ocr.py)) |

## 11. Hub pages

| Page | What it offers | File |
| --- | --- | --- |
| Home | "Start here, see what needs attention, and reach Nikki's main features." | [ui_hub_shell.py](../nikki/ui/ui_hub_shell.py) `_build_home` |
| Talk to Nikki | Chat with suggestion chips | [ui_hub_chat.py](../nikki/ui/ui_hub_chat.py) |
| History | "Everything you and Nikki said, searchable." | [ui_hub_pages.py](../nikki/ui/ui_hub_pages.py) |
| Today | Meetings, plan, to-dos, notes, and how the week went | [ui_hub_pages.py](../nikki/ui/ui_hub_pages.py) |
| Interview | Set up and run Interview Buddy | [ui_interview_dashboard.py](../nikki/ui/ui_interview_dashboard.py) |
| Gold | Prices, jewellery calculator, alerts | [ui_hub_pages.py](../nikki/ui/ui_hub_pages.py) |
| Activities | Games and help inside other apps | [ui_hub_menu.py](../nikki/ui/ui_hub_menu.py) |
| Desktop Nikki | How Nikki looks and behaves on the desktop | [ui_hub_menu.py](../nikki/ui/ui_hub_menu.py) |
| Voice & desktop controls | Agent tasks, approvals history, audit log, policy, limits, Docker services, undo | [ui_agent_tasks.py](../nikki/ui/ui_agent_tasks.py) |
| Devices | Mic meter, speaker, camera preview | [ui_hub_devices.py](../nikki/ui/ui_hub_devices.py) |
| AI setup | Providers, model downloads, STT mode and language, routing status | [ui_hub_brain.py](../nikki/ui/ui_hub_brain.py), [ui_hub_routing.py](../nikki/ui/ui_hub_routing.py), [ui_hub_runtime.py](../nikki/ui/ui_hub_runtime.py) |
| Settings | All registered settings, permissions, MCP servers | [ui_hub_shell.py](../nikki/ui/ui_hub_shell.py), [ui_agent_mcp_settings.py](../nikki/ui/ui_agent_mcp_settings.py) |
| Help & examples | Phrases with "Try" buttons, what's new, privacy | [ui_hub_help.py](../nikki/ui/ui_hub_help.py) |

## 12. Settings and permissions

| Permission | Title shown | Default |
| --- | --- | --- |
| `win_control` | Control app windows | on |
| `browser_tabs` | Use your browser tabs | on |
| `browser_agent` | Do web tasks for me | **off** |
| `personal_info` | Personal info, calendar and memory | on |
| `files_read` | Read documents and spreadsheets | on |
| `files_write` | Write and fill documents | on |
| `comms_send` | Send emails and calendar invites | **off** |
| `mic_access` | Microphone | on |
| `camera_access` | Camera | **off** |
| `screen_inspection` | See your screen | on |
| `network_lookup` | Look things up online | **off** |

Permissions are stored in `data/permissions.json` and changed in onboarding, Settings, or the permissions dialog ([ui_permissions_dialog.py](../nikki/ui/ui_permissions_dialog.py)). Settings saved in the Hub are written to `.env` by [settings.py](../nikki/core/settings.py).

## 13. Keyboard shortcuts

| Shortcut | Action | Setting | Status |
| --- | --- | --- | --- |
| `Ctrl+Alt+N` | Talk | `NIKKI_TALK_HOTKEY` | Implemented |
| `Ctrl+Alt+Shift+X` | Stop everything (kill switch) | `NIKKI_STOP_HOTKEY` | Implemented |
| `Esc` twice within 400 ms | Kill switch | `NIKKI_DOUBLE_ESC_KILL` | Implemented |
| `Ctrl+Alt+H` | Toggle HUD | — | **Partial**: defined, never registered |
| Up/Down in the chat bar | Previous typed requests | — | Implemented |

## 14. Accessibility

| Capability | What it does | How to activate | Status | Limitations |
| --- | --- | --- | --- | --- |
| Accessibility mode | Larger, calmer interface and pages | "accessibility mode on" | Implemented | [accessibility.py](../nikki/perception/accessibility.py) |
| Large-target mode | 1.5× targets, also in web pages | "large target mode on" | Implemented | |
| Calibration wizard | 4 steps: target size, recenter, speed preset, target test, gaze calibration | "accessibility wizard" | Implemented | Needs the gestures extra |
| Hands-free control | Gestures, AirCursor, eye tracking, voice browsing | See §10 | Optional extra | |
| Themes | Light (default), dark or follow Windows; WCAG-checked | `NIKKI_THEME` | Implemented | [theme.py](../nikki/ui/theme.py) |
| Silent mode | Text instead of speech | Menu or voice | Implemented | |

## 15. Security and safety

| Capability | What it does | Status | Source |
| --- | --- | --- | --- |
| Risk tiers | LOW runs, MEDIUM asks, HIGH refused for AI-planned actions | Implemented | [intents.py](../nikki/core/intents.py), [planner.py](../nikki/ai/planner.py) |
| Agent approvals | Bound to tool, arguments, origin and element; 120 s, single use; values masked | Implemented | [approvals.py](../nikki/agent/approvals.py) |
| Agent policy file | Tighten rules: block domains, require approval for fills/clicks | Implemented | [policy_file.py](../nikki/agent/policy_file.py) |
| Verification | An action is "done" only when its result is verified | Implemented | [verifier.py](../nikki/agent/verifier.py) |
| Network guard | Agent reaches public http(s) only | Implemented | [egress_proxy.py](../nikki/agent/egress_proxy.py) |
| Kill switch | Stops tasks, speech, overlays | Implemented | [kill_hotkey.py](../nikki/interaction/kill_hotkey.py) |
| Audit log | HMAC-chained; "verify log" in Hub › Tasks | Implemented | [audit.py](../nikki/core/audit.py) |
| Secrets | DPAPI on Windows, keyring elsewhere | Implemented | [keystore.py](../nikki/core/keystore.py) |
| Local API | Loopback only, bearer token | Implemented | [nikki/api/auth.py](../nikki/api/auth.py) |
| Redaction | Secrets scrubbed from logs and model input | Implemented | [redact.py](../nikki/core/redact.py) |
