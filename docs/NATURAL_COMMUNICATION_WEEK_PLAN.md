# Natural Communication Week Plan: "Nikki Talks Like a True Companion"

**Window:** Saturday, Dec 12, 2026 – Friday, Dec 18, 2026 (7 Days)  
**Scope:** End-to-end voice, text, memory, turn-taking, delivery, avatar lip-sync, companion tone, proactive restraint, configuration sync, and test/smoke stabilization.  
**Sources:** Grounded in read-only codebase and test-suite audits (`#6` Brain/Day 1 & Day 5, `#7` Voice & Avatar/Day 3 & Day 4, `#8` Memory & Proactive/Day 2 & Day 6, `#9` Overall System, Routing, Config, Hub & Baseline/Day 7).

---

## 1. Overview & Cross-Cutting Architecture Map

### 1.1 What Already Works Well (Preserve & Build On)

Do **not** duplicate or rewrite these healthy foundations; wire into them and fix their specific gaps:

| Layer | Healthy Modules & Symbols | Verified Behavior |
|---|---|---|
| **LLM & Context** | `nikki/ai/llm.py` (`_SYSTEM_PROMPT`, `_STRUCTURED_SYSTEM_PROMPT`, `_SMALL_SYSTEM_PROMPT`, `_for_small_model()`, `build_context()`, `_SpeechStream`, `_note_http_error` with `_MODEL_COOLDOWN_S=60.0`, `_MAX_TRANSPORT_RETRIES=1`, `_RETRY_BACKOFF_S=0.4`) | Assembles needs, mood, memory, facts, profile, journal, recall, situation, episodic, threads, tasks, goals, projects, tone, `caring_signals`, `cut_off`, battery, and active app; streams emotion-first JSON and splits sentences. |
| **Intelligence & Guardrails** | `nikki/ai/intelligence.py` (`generate_conversational_response()`, `clean_for_conversation_ux()`, `resolve_body_action()`, `honest_offline_response()`), `nikki/ai/dialogue_quality.py` (`CommunicationQualityEvaluator`, `build_prompt_guidance()`, `evaluate_and_refine()`), `nikki/ai/reply_guard.py` (`ReplyGuard`, `clean()`) | Sync/streaming conversational generation; `[0,1]` repetition scoring; stripping unexecuted action claims, narration, filler, and out-of-character AI leaks on sync replies (and `ReplyGuard` in `llm.stream_complete_with_history`). |
| **STT & Audio Input** | `nikki/interaction/stt.py`, `nikki/interaction/stt_filter.py` (`keep_segment()`, `clean_transcript()`, `_transcribe_whisper()`, `_CancellableStream`), `nikki/interaction/audio_duck.py`, `audio_lock.py`, `talk_hotkey.py` | Drops Whisper hallucination loops/outros; computes `last_confidence` (`"low"` if `mean_lp < MIN_AVG_LOGPROB=-1.0`, else `"high"`); crash-safe audio ducking (`DUCK_LEVEL=0.2`, `data/ducked.json`); shared `audio_lock.LOCK` (`RLock`); Win32 `TalkHotkey` (`ctrl+alt+n` / `ctrl+alt+shift+x`); typed cut-in (`BrowserWorker.submit_typed()`). |
| **Command Pipeline** | `nikki/automation/commands.py:handle()` (L1710-1827) | Runs mute/wake, `_feel_social_cue()`, `llm.detect_distress()` crisis short-circuit, `_resolve_open_thread()`, `_resume_cut_off()`, contextual actions, `request_router`, `_is_conversation()`, `REGISTRY.dispatch()`, `_closest_command()`, and `_report_offline()`. |
| **Threads & Memory** | `nikki/ai/threads.py` (`THREAD_KINDS` 13 kinds, `ThreadStore`, `parse_yes_no`, `parse_done_or_later`, `is_cancel`), `conversation.py` (`_MAX_TURNS=40`, `_GAP_MARK_S=1800s`, `_MAX_HISTORY_CHARS=8000`), `history.py`, `episodic_memory.py`, `semantic_memory.py`, `relationship_memory.py` (7 milestones), `session_journal.py` (21 `_EVENTS`, 14d retention), `reflection.py`, `recall.py`, `mind/digests.py` (`DigestStore.refresh`) | Thread-safe open-thread lifecycle + journal logging; cross-day `conversation.jsonl` with `[2 days ago]` / `[X later]` gap markers; semantic facts + explicit/passive memory + forget commands; daily digests & `daily._yesterday_lines()` morning surfacing. |
| **Turn-Taking & TTS** | `nikki/interaction/follow_up.py` (`FOLLOW_UP_WAIT_S=6.0`, `QUESTION_ANSWER_WAIT_S=7.5`, `MAX_FOLLOW_UPS=10`, `QUESTION_START_WAIT_S=1.5`, `QUESTION_SPEAK_MAX_S=30.0`, `AFTER_QUESTION_PAUSE_S=0.3`), `voice_interrupt.py` (`_echo_aware()`, `HandoffSource` with `PREROLL_S=0.25`, `HANDOFF_CLAIM_S=3.0`, `generation` guard), `tts.py` (single worker + `playback` `maxsize=1`, `cut_off_record` `RESUME_WINDOW_S=180.0`, `_Player` PortAudio refresh) | Pipelined sentence synthesis/playback; adaptive echo-aware barge-in with seamless preroll handoff into STT; cut-off phrase preservation into `llm.build_context()` and `_resume_cut_off()`; 2.5s `_THINKING_AFTER_S` cue in `_stream_ai_reply()`. |
| **Voice Delivery & Avatars** | `nikki/interaction/voice_delivery.py` (12-mood `_MOOD_DELIVERY`, `_MISCHIEVOUS_SPEED_BOOST=0.10`, `_SHY_GAIN_REDUCTION=0.20`), `kokoro_voice.py` (`_INSTRUCT_PITCH` + `shift_pitch()`), `light_voice.py` (`rate_for()`), `avatar/performance.py` (`EMOTION_SPECS` 17 emotions, 50 Hz `speech_envelope()`), `ui_speech.py`, `avatar_3d.py`, `posture.py`, `talk_gestures.py` | Kokoro & OmniVoice support speed, gain, pitch `instruct`, and per-avatar voices; `AvatarDriver.frame()` emits `voiceLevel`, `talkBob` (`3.5°`), `MOOD_POSTURE`, and Robot morphs; `posture.py` and `talk_gestures.py` drive Michelle upper-body gestures. |
| **Empathy & Proactive Gates** | `nikki/ai/emotion_engine.py`, `emotion_rules.py`, `social_cues.py` (19 `user_*` cues), `social_awareness.py`, `smalltalk.py`, `affection.py`, `core/speech_arbiter.py` (14 `hold_reason` rules), `core/orchestrator.py` (`proactive_guards_ok`), `agenda.py`, `context.py` (`AppFocusSensor`, `classify_focus`), `situation.py`, `triggers.py` (8 triggers), `suggestions.py` (D7 backoff), `day_plan.py`, `day_recap.py`, `insights.py` | Two-layer mood engine with decay/settle; activity-based `QUIET/SUPPRESSED/SUBTLE/ENGAGED` policies; 14-condition `SpeechArbiter`; 2s active app/fullscreen/project detection; `deep` focus (`>=25m`, `<4` switches/hr) and `stuck_signals` detection; daily/weekly analytics & Hub Dashboard. |
| **Core State & Settings** | `nikki/core/state.py:61-156` (`NikkiState`), `nikki/core/state_machine.py:34-72`, `nikki/core/settings.py:32-176` (108 `NIKKI_*` settings enforced by `tests/test_settings.py`) | Single owner of 30+ stores + `record_spoken()` hook; clean tier order (`IDLE < AMBIENT < ATTENTION < CONVERSATION < REACTING`); single-source settings registry. |

---

### 1.2 Systemic & Cross-Cutting Issues

1. **Import-Time Config Caching (`nikki/core/config.py:81, 105-163`):**
   - `config.py:105-163` binds `OWNER_NAME`, `HOME_LOCATION`, `AI_TOOLS`, `AMBIENT_SPEECH_GAP_S`, `BREAK_INTERVAL_MIN`, `LONG_SESSION_HOURS`, `STT_BACKEND`, `STT_DEVICE`, `STT_MODEL`, `MIC_DEVICE`, `AUTH_REQUIRED`, `INTENT_CONFIRM_TIMEOUT_S`, `SKIN`, and `GAZE_TRACKING` as module-level constants at import time.
   - Hub (`ui_app_window.py:1648-1652`, `ui_setup.py:83`, `settings.save`) updates `os.environ` / `.env` at runtime without refreshing `config.*`. As a result, `commands.py:28` (`OWNER_NAME`, `AI_TOOLS`), `llm.py:517` (`OWNER_NAME`), `daily.py:57,285` (`OWNER_NAME`, `HOME_LOCATION`, `BREAK_INTERVAL_MIN`), `special_days.py:23`, `speech_arbiter.py:24` (`AMBIENT_SPEECH_GAP_S`), `character_brain.py:32`, and `voice_interrupt.py:353` (`MIC_DEVICE`) keep stale startup values until restart.
   - `config.py:81` also calls `load_dotenv(None)` when unfrozen, silently loading any workspace `.env` during dev/test runs unless overridden.
2. **Dead Meeting Guard & `conversation_mode` Bypass in `bubble.py` (`nikki/ui/bubble.py:551-561`):**
   - `_on_question_asked()` checks `arbiter = getattr(self.state, "speech_arbiter", None)` and `arbiter.is_meeting_active()`. Neither exists (`NikkiState` has no `speech_arbiter`; `SpeechArbiter` lives on `self.orchestrator.arbiter` and has no `is_meeting_active()`; meetings live on `self.state.meeting`). Hands-free question follow-up listening is **not suppressed during meetings**.
   - Unlike `_on_thread_opened()` (`bubble.py:548`), `_on_question_asked()` also ignores `self.conversation_mode`.
3. **Conversational vs. Action Misrouting (`goals.py`, `commands.py`, `request_router.py`, `router.py`):**
   - **Overbroad `_ACTION_RE` (`nikki/agent/goals.py:38-50`):** Matches common conversational words (`time`, `date`, `later`, `tomorrow`, `tonight`, `minutes`, `hours`, `open`, `start`, `play`, `check`, `show`, `list`, `remember`, `note`, `focus`, `music`, `song`, `weather`, `rain`, `app`, `window`, `move`, `switch`, `close`, `save`, `find`, `compare`, `prices`, `website`, `online`, `desktop`). In `commands.py:1538-1540`, `_is_conversation(text)` returns `not _wants_action(text)` when `REGISTRY` doesn't match — so sentences like *"I don't have time tonight"* or *"I remember when we talked about rain"* return `_is_conversation == False`, skip `_stream_ai_reply` at `:1798`, risk false `REGISTRY` keyword matches at `:1804` (only 7 intents are guarded by `_SHORT_ONLY_INTENTS` at `:1461`), and fall into `_ai_reply(..., tools=True)` -> `AIPlanner.plan_and_run` (`:1824`).
   - **`_plan_with_tools` UX Degradation (`commands.py:1304-1333`):** Non-streaming (`chat_with_tools`), lacks the 2.5s `"Hmm, let me think."` timer, bypasses `_STRUCTURED_SYSTEM_PROMPT` (hardcodes `"content"` or `"happy"` at `:1329`), skips `reply_guard.clean` whenever `result.steps` is non-empty (`:1325`), and skips SmolLM (`router.endpoints_for("tools")` only).
   - **`request_router.decide` Cold-Cache Drop & Pronoun Gap (`request_router.py:27, 207, 256-259`):** On `require_loaded=True`, if `qwen2.5:7b-instruct` isn't loaded in Ollama `/api/ps`, `decide()` triggers async `warm()` and returns `None`, silently falling back to keyword `REGISTRY`. `_REFERS_RE` (`:27`) omits `\bit\b` despite `:207` docstring mentioning `"it"`.
   - **Model Routing Priority (`router.py:71-85`):** `endpoints_for("chat")` puts `smol_brain` (SmolLM2 360M) FIRST (`smol + rest_all`) ahead of `local_brain` (Gemma 4 E2B) and cloud whenever `NIKKI_SMOLLM=true` (default).
4. **`settings.py` vs. `.env.example` Drift:**
   - `.env.example:102` has `# NIKKI_AI_FIRST=true` commented out, misleading users into thinking AI-first routing is opt-in while `settings.py:45` defaults `NIKKI_AI_FIRST=True`. `.env.example:103-104` also comment out `NIKKI_ROUTER_MODEL` and `NIKKI_AI_FIRST_SMALL`.
   - 48 of 108 `NIKKI_*` settings in `settings.py` are absent from `.env.example`, including key conversation/voice/companion flags: `NIKKI_ACTION_CHECKS` (`True`, `:48`), `NIKKI_STT_PROMPT` (`""`, `:61`), `NIKKI_VOICE_UNLOAD_MINUTES` (`None`, `:68`), `NIKKI_STOP_HOTKEY` (`ctrl+alt+shift+x`, `:74`), `NIKKI_SUGGESTIONS` (`True`, `:111`), `NIKKI_INTENT_CONFIRM_TIMEOUT_S` (`120.0`, `:116`), `NIKKI_HYBRID_LOCAL_FIRST` (`False`, `:140`), `NIKKI_TOOLS_MODEL` (`None`, `:37`), `NIKKI_LOW_MEMORY` (`None`, `:36`), `NIKKI_AGENT_CLOUD_ESCALATE` (`False`, `:38`), `NIKKI_OPEN_APP` (`True`, `:142`), `NIKKI_PERFORMANCE_PROFILE` (`""`, `:150`), `NIKKI_CALENDAR_ICS` (`""`, `:122`).
5. **Hub Settings Sync & Missing Live Toggles (`ui_app_window.py`, `ui_menu.py`, `ui_hub_*.py`, `ui_setup.py`):**
   - Behavior Presets (`Quiet`/`Balanced`/`Playful`/`Very Social` via `user_controls.py`) exist only in the right-click menu (`ui_menu.py:848`), missing from Hub Settings.
   - `ui_app_window.py:808` `_on_toggle_mute` does not clear `focus_until` (unlike `ui_menu.py:1019`), and menu/Hub mute checkboxes can drift until `showEvent`/`aboutToShow`.
   - `ui_app_window._on_save_profile` is not synced with `semantic_memory`.
   - Key companion flags lack live Hub toggles (env-only or `SetupDialog`-only requiring restart): `NIKKI_THINKING_SOUNDS`, `NIKKI_PASSIVE_MEMORY`, `NIKKI_APP_AWARENESS`, `NIKKI_ACTIVITY_INSIGHTS`, `NIKKI_SUGGESTIONS`, `NIKKI_DUCK_WHILE_LISTENING`, `NIKKI_TTS_BACKEND` (`kokoro`/`omnivoice`/`light`), `NIKKI_TALK_HOTKEY`, `NIKKI_SMOLLM`.
   - `NIKKI_VOICE_INTERRUPT` toggle in Hub (`ui_app_window.py:627`) writes `.env` only and does not recreate/teardown `tts.py`'s `interrupt_listener` live.
6. **State Machine `chasing`/`petting` Gap & Split Agenda Trace:**
   - `ui_reactions.py:128` `_ambient_gate_open()` passes `dragging=self._drag_offset is not None` to `state_machine.effective_tier()`, omitting `chasing` and `petting` (allowing ambient lines to fire while chasing/petting).
   - `ui_agenda.py:77-98` calls `character_brain.decide_next` (via `hold_reason`) then calls `self._speech_arbiter().evaluate(...)` separately just to populate `trace.expect_reason`.
7. **Test Suite Breakage & Instability:**
   - `tests/test_contextual_actions.py::test_planner_stores_and_passes_browser_instance` (`:91-101`) FAILS (patches `REGISTRY.dispatch`, while `planner.py:1233-1261` now calls `REGISTRY.match` + `self._dispatch_matched`).
   - Running all 71 expanded conversation/voice/companion/hub/routing files in one pytest process aborts at 18% (exit code 1, no traceback), despite passing across split batches (cross-test Qt/thread/state teardown interference).
   - Full `pytest` run hits 3 early failures in the first 72 items (`test_agent_*` area).
   - Missing unit tests: `tests/test_social_cues.py`, `_on_question_asked` meeting suppression (`bubble.py:556`), live runtime propagation of `NIKKI_OWNER_NAME` / `NIKKI_HOME_LOCATION` / `NIKKI_AMBIENT_SPEECH_GAP_S` after Hub save, and `request_router._REFERS_RE` pronoun `"it"`.
8. **Stale Documentation:**
   - `docs/CONVERSATION_VOICE_AUDIT.md` (2026-11-13): lists `NIKKI_VOICE_INTERRUPT=true` and `NIKKI_PROACTIVE_VISION=false` as open risks (already committed & green), while live audio/mic/lip-sync validation and phoneme visemes on Michelle/CloneX remain open.
   - `docs/NIKKI_TODO.md` (2026-12-02): §0 uncommitted 19 files, §2 crisis distress + Tele-MANAS 14416, §5 audio-level lip-sync (`test_lip_sync.py` 12/12), and §8 "3 failing tests" (`test_avatar_3d`, `test_dev_tools_server`, `test_props_3d`) are all already fixed/done; structured emotion JSON, STT garble ask-to-repeat, multi-day mood/sad-face detection, window-title/local-OCR stuck detection, yesterday-in-first-chat callback, and live sizing/liveliness measurement remain open.
   - `docs/NIKKI_MASTER_PLAN.md`: §7 line 406 ("STT currently needs Google Web Speech online") is stale (`faster-whisper` local STT is default); M9 Phase 8 live validation remains open.
   - `docs/CHARACTER.md:632-635` and `voice_interrupt.py:1` say voice interrupt is opt-in/off by default, contradicting `voice_interrupt.py:35,77` and `.env.example:185` (`"true"`).
   - `docs/LIVE_SMOKE_CHECKLIST.md`: all 23 manual checks remain unchecked (`[ ]`).

---

### 1.3 Baseline Test Health Summary (Verified via `.venv\Scripts\python.exe -m pytest`)

| Run Group | Scope | Result | Notes |
|---|---|---|---|
| **15 Core Files** | `test_e2e_conversation_voice` (5), `test_natural_conversation` (38), `test_caring_companion` (7), `test_companion_talk` (13), `test_conversation` (29), `test_conversation_voice_upgrade` (24), `test_dialogue_quality` (12), `test_dialogue_quality_wiring` (4), `test_voice_delivery` (21), `test_voice_interrupt` (17), `test_lip_sync` (12), `test_interrupt_resume` (22), `test_relationship_memory` (20), `test_episodic_memory` (24), `test_commands_memory` (17) | **265 passed, 0 failed, 0 skipped** (12.99s) | Clean baseline |
| **9 Cross-Cutting / Previously Broken** | `test_settings` (4), `test_request_router` (40), `test_typed_cut_in` (10), `test_thinking_sound` (6), `test_speech_arbiter` (36), `test_state_machine` (10), `test_avatar_3d` (50), `test_dev_tools_server` (7), `test_props_3d` (4) | **167 passed, 0 failed, 0 skipped** (9.90s) | Previously broken §8 tests are green |
| **Expanded Batch 1 (13 files)** | `test_settings_persist`, `test_ai_router`, `test_routing_eval`, `test_state`, `test_orchestrator`, `test_planner`, `test_pipeline_*`, `test_barge_in*`, `test_*listening`, `test_hearing_upgrade` | **174 passed, 1 skipped** | Skipped: `test_listening.py:206` (global hotkey taken) |
| **Expanded Batch 2 (13 files)** | `test_tts_*`, `test_kokoro_voice`, `test_light_voice`, `test_hub_*`, `test_app_window`, `test_menu_structure`, `test_autonomous_communication_e2e`, `test_brain_upgrade`, `test_communication_*` | **153 passed** | Clean |
| **Expanded Batch 3 (21 files)** | `test_contextual_actions`, `test_character_brain`, `test_*threads`, `test_smol_brain`, `test_local_brain`, `test_llm`, `test_intelligence`, `test_reply_guard`, `test_social_awareness`, `test_emotion_*`, `test_moods`, `test_affection`, `test_daily`, `test_day_recap`, `test_digests`, `test_what_did_i_do`, `test_weekly_decide`, `test_full_duplex_and_proactive_vision`, `test_ai_tts_avatar_integration` | **431 passed, 1 failed** | Fails: `test_contextual_actions.py::test_planner_stores_and_passes_browser_instance` (`:91-101`) |
| **Agenda Pair (2 files)** | `test_agenda`, `test_agenda_wiring` | **45 passed** | Clean |
| **Combined 71-File Batch** | All 71 expanded files in one pytest process | **Aborted at 18%** (exit code 1, no traceback) | Qt/thread/state teardown interference across long batch |
| **Full `pytest` Run** | Entire repository | **3 failures in first 72 items** | `test_agent_*` area |

---

### 1.4 Recommended Sequencing & Dependency Order (Days 1–7)

```
Day 1 (Brain, Structured Emotion & STT Clarification)
  ├── Unifies emotion taxonomy & JSON streaming -> unblocks Day 4 (voice/avatar emotion) & Day 5 (empathy mood mapping)
  ├── Fixes _delegate_conversational parity & commands.handle() ordering -> unblocks Day 2 (first-chat greeting)
  └── Wires STT last_confidence & unclear retry -> pairs with Day 3 (turn-taking & barge-in)
        │
        ▼
Day 2 (Cross-Day Memory Continuity & Thread Handling)
  ├── Fixes open-thread resolution (weekly_review, >6w answers, evening routine) -> unblocks Day 6 (weekly goal action)
  └── Fixes DigestStore refresh, _TOUGH_CAUSES, reminders, & ConversationContext -> unblocks Day 6 (weekly summary)
        │
        ▼
Day 3 (Natural Turn-Taking, Barge-In & Perceived Latency)
  └── Fixes question-triggered mic privacy, 1.8s dead-air, barge-in handoff race, & playback_started_at clock -> required before Day 4 lip-sync & revealed_text alignment
        │
        ▼
Day 4 (Expressive Voice Delivery, Emotion Sync & Lip-Sync)
  └── Uses unified moods (Day 1) and accurate playback clock (Day 3) for voice_delivery, CloneX scene, and 3D/2D mouth lip-sync
        │
        ▼
Day 5 (Companion Tone, Anti-Repetition, Hinglish & Empathy)
  └── Wires streaming evaluator, Hinglish social cues (also used by Day 2 _TOUGH_CAUSES), empathy face/mood (Day 1/4), affection style, & offline distress
        │
        ▼
Day 6 (Proactive Timing, Focus Restraint & Weekly Reflection)
  └── Fixes deep-focus SpeechArbiter & BrainSignals restraint, DailyAnnouncer/SessionTracker, Qt thread safety, & weekly review/insights (building on Day 2)
        │
        ▼
Day 7 (Cross-Cutting Config, Routing, Hub Controls, Stability & Live Smoke Sign-Off)
  └── Eliminates config.py caching, fixes goals._ACTION_RE misrouting & bubble.py meeting guard, syncs Hub/docs/.env.example, fixes 71-file pytest abort, and signs off live Windows smoke test
```

*Cross-cutting note:* `bubble.py:556` (meeting suppression) is touched in Day 3 (`D3.1` `_on_question_asked`) and verified/hardened in Day 7 (`D7.1` + `test_question_listening.py`); `router.endpoints_for("chat")` is assessed in Day 1 (`D1.2`) alongside Day 7's `goals._ACTION_RE` and `request_router` routing cleanup (`D7.3`).

---

## 2. Day-by-Day Execution Plan

### Day 1 (Sat Dec 12, 2026): Brain Reliability, Structured Emotion & STT Clarification

#### Goal & Why It Matters
Ensure Nikki understands what the user actually said (asking naturally when Whisper is unsure instead of hallucinating commands), reliably picks a capable model and retries transient failures, speaks cleanly without leaking JSON or sci-fi robotics, and emits valid emotions on every path.

#### Concrete Bugs & Unwired Gaps Found
1. **STT Confidence & Unclear Speech Unwired (`stt.py`, `stt_filter.py`, `bubble.py`, `commands.py`):**
   - `stt.last_confidence` (`stt.py:58, 206`) is computed in `_transcribe_whisper()` (`"low"` if `mean_lp < MIN_AVG_LOGPROB=-1.0`, else `"high"`, L204-208) but **read nowhere in `nikki/`**. Low-confidence Whisper transcripts (`-1.8 <= avg_logprob < -1.0` with `no_speech_prob <= 0.3`) flow straight into `commands.handle()` -> `history.record()`, `conv.add_user()`, `_closest_command()`, and LLM/tool dispatch.
   - `stt._transcribe()` (L226-238) does **not** reset `last_confidence` on Google Web Speech fallback (stale `"low"` persists).
   - `bubble.py:_listen_and_respond()` (L510-513) on `stt.last_status == "unclear"` speaks `"Sorry, I didn't catch that."` and exits instead of re-opening the mic to retry (unlike `commands._game_listen()` L455-457). In `bubble._converse()` (L535-536), `unclear` silently drops out of conversation mode.
   - `stt._transcribe_whisper()` (L184) hardcodes `language="en"`; `DEFAULT_STT_PROMPT` (L65-68) lacks Hinglish/companion words.
2. **Model Routing & Retry Gaps (`llm.py`, `router.py`):**
   - `router.endpoints_for("chat")` (`router.py:71-72`) puts `smol_brain` (SmolLM2 360M) FIRST ahead of `local_brain` (Gemma 4 E2B) and cloud (`smol + rest_all`), and `_SMALL_SYSTEM_PROMPT` (`llm.py:197-205`) strips all Hinglish, empathy, late-night care, and anti-bot-trope rules.
   - `_complete_message()` (`llm.py:999-1001`) accepts any non-`None` `message` dict even when `content` is `""`/whitespace, blocking fallback to the next endpoint.
   - `chat_stream()` (`llm.py:1195-1215`) catches mid-stream `iter_lines()` exceptions and returns silently without falling back to the next endpoint; `_open_stream()` (L1253-1255) and `_complete_message_at()` (L1046-1047) never retry `ReadTimeout`.
3. **Structured Emotion & JSON Parsing Bugs (`llm.py`, `intelligence.py`, `ui_reactions.py`, `performance.py`, `command_intents.py`):**
   - `llm._EMOTION_KEYWORDS` (`llm.py:1064`) returns `"sad"`, which is **not** in `moods.MOODS` (`moods.py:18-31`) or `performance.EMOTION_SPECS` (`performance.py:39-57`) — silently dropped by `intelligence.py:357` and `ui_reactions._on_llm_emotion()` (`ui_reactions.py:862`). Meanwhile `llm.infer_emotion()` (`llm.py:102`, used by `commands._stream_ai_reply:1427`) maps `"sorry"/"tough"` to `"content"` (two divergent fallback functions).
   - `_parse_structured_reply()` (`llm.py:1084-1117`): (a) if `speech` is `""` and `emotion` is valid, L1112 returns raw JSON `content.strip()` as `speech`; (b) prose + `{...}` fails `json.loads` and leaks raw JSON; (c) `LlmReply` has no `body_action` field even though `intelligence.py:358` reads `getattr(parsed, "body_action", None)`.
   - `_SpeechStream` (`llm.py:1297-1306`) locks into `"text"` mode unless first non-space char is `{` or `` ` ``; any preamble text causes raw JSON to be spoken.
   - `clean_for_conversation_ux()` (`intelligence.py:121-170`): L167 regex `^\s*\{\s*"speech"\s*:` fails whenever `"emotion"` comes first (which `_STRUCTURED_SYSTEM_PROMPT` mandates); L105-106 maps `"nod"/"nods"` to `"agree"` which is absent from `VALID_BODY_ACTIONS` (L20-37); L135 only extracts the first `*stage*` direction.
   - `command_intents._delegate_conversational()` (`command_intents.py:229-283`) uses `stream=False`, never publishes `"llm_emotion"` to `state.bus`, and when `res["offline"]` is True (L246-266) redundantly calls `cmd_mod._ai_reply()` a second time.
4. **`character.py` Unwired & Robotic Phrases (`character.py`, `signature_behaviors.py`, `llm.py`, `commands.py`, `ui_reactions.py`):**
   - Only `NIKKI.name` and `NIKKI.core_values` are read in `llm.build_context()` (`llm.py:486-488`). `likes`, `dislikes`, `quirks`, `favorite_behaviors`, `social_style`, `boundaries` are never injected.
   - `signature_phrases` (`character.py:70-116`) contains robotic lines (`"Systems nominal."`, `"All systems go. What do you need?"`, `"Shutting down..."`, `"Going dark."`, `"Cross-referencing..."`, `"Processing."`, `"No anomalies detected."`) clashing with `_SYSTEM_PROMPT`.
   - `signature_behaviors.py:31` excludes `"caring"`, `"status"`, `"proactive"`, and `"greeting"`/`"thinking"` have no call sites (`commands.py:1337` uses hardcoded `_THINKING_LINES`). In `ui_reactions.py:408-411`, `PEEK_AT_WINDOW` overwrites the `"curiosity"` signature line whenever `app_name` is truthy.
5. **`commands.handle()` Ordering, Noise Filter & Static Intent Text (`commands.py`, `command_intents.py`):**
   - `history.record()`, `_apply_passive_memory()`, and `conv.add_user()` execute **before** mute check, confidence/garble check, and distress check (`commands.py:1710-1827`).
   - No garbled/noise-only utterance filter (e.g., stray Whisper words `"you"`, `"thanks."`, single-token low-confidence noise).
   - `command_intents._handle_what_can_you_do()` (L2640-2651) is not in `_CHAT_INTENTS` and speaks a 65-word robotic list; `_handle_about_nikki()` (L2624-2638) uses hardcoded lines only when offline instead of `_report_offline()`.

#### Detailed Step-by-Step Subtasks

- **D1.1 STT Confidence, Unclear Retry & `commands.handle()` Ordering (`stt.py`, `stt_filter.py`, `bubble.py`, `commands.py`)**
  1. In `stt._transcribe()` (`stt.py:226-238`), reset `self.last_confidence = "high"` (or `None`) on Google Web Speech, empty, and error paths; store `last_avg_logprob: float | None` and add `is_low_confidence()` helper.
  2. Expand `DEFAULT_STT_PROMPT` (`stt.py:65-68`) with common Hinglish/companion vocabulary and evaluate `language` configuration (e.g. `None` / auto or configurable via `NIKKI_STT_PROMPT` / language setting) without breaking English accuracy.
  3. In `bubble._listen_and_respond()` (`L510-513`) and `bubble._converse()` (`L535-536`), when `stt.last_status == "unclear"` (max 1 retry per turn), speak a varied prompt via `dialogue_quality.pick_fresh` and re-open the mic once before returning.
  4. Reorder `commands.handle()` (`L1710-1827`) so mute/wake check, confidence/garble noise filter (stray single-token artifacts when `stt.is_low_confidence()`), and `detect_distress()` run **before** `history.record()`, `_apply_passive_memory()`, and `conv.add_user()`. On low-confidence/garbled input, ask the user to repeat/confirm instead of dispatching commands or recording noise.
  - **AC (D1.1):** Low-`avg_logprob` or `"unclear"` STT prompts to repeat and re-listens once without executing commands or polluting `conversation.jsonl` / `history.txt`; Google fallback resets `last_confidence`; unit tests cover Whisper low-confidence, unclear retry, and noise rejection.

- **D1.2 LLM Routing, Retries & Empty-Response Fallback (`llm.py`, `router.py`)**
  1. Fix `_complete_message()` (`llm.py:999-1001`) to reject empty/whitespace `content` (when `tool_calls` is absent) and fall through to the next endpoint.
  2. Retry once on `requests.exceptions.ReadTimeout` in `_complete_message_at()` (`L1046-1047`) and `_open_stream()` (`L1253-1255`); in `chat_stream()` (`L1195-1215`), if `iter_lines()` raises before yielding any token, fall back to the next endpoint cleanly.
  3. Revisit `router.endpoints_for("chat")` (`router.py:71-72`) so `local_brain` / configured primary model takes priority over `smol_brain` (360M) when healthy (or gate SmolLM-first behind `NIKKI_AI_FIRST_SMALL` / low-memory), and enrich `_SMALL_SYSTEM_PROMPT` (`llm.py:197-205`) with key Hinglish, empathy, late-night care, and anti-bot-trope rules.
  - **AC (D1.2):** Blank/whitespace completions fall through to the next endpoint; `ReadTimeout` retries once; pre-token stream failures fall back seamlessly; unit tests verify fallback chain and prompt rules.

- **D1.3 Structured Reply, Streaming Emotion & UX Sanitization Parity (`llm.py`, `intelligence.py`, `command_intents.py`, `moods.py`, `performance.py`, `ui_reactions.py`)**
  1. Unify `llm.infer_emotion()` (`L102`) and `_infer_emotion_from_text()` (`L1064`); ensure `"sad"`, `"empathetic"`, and `"thoughtful"` map cleanly across `moods.MOODS`, `performance.EMOTION_SPECS`, and `ui_reactions._on_llm_emotion()` (`L862`) without silent drops.
  2. Fix `_parse_structured_reply()` (`L1084-1117`): add `body_action` to `LlmReply`, extract embedded `{...}` JSON from surrounding prose, and never return raw JSON when `speech` is empty.
  3. Fix `_SpeechStream` (`L1297-1306`) to detect JSON objects even after short lead-in text, and fix `clean_for_conversation_ux()` (`intelligence.py:121-170`) to strip `{"emotion": ..., "speech": ...}` regardless of key order, extract multiple `*stage*` directions, and align `"nod"/"nods"` -> `"agree"` with `VALID_BODY_ACTIONS` (`L20-37`).
  4. Fix `command_intents._delegate_conversational()` (`L229-283`) to publish `"llm_emotion"` to `state.bus` and stop double-calling the LLM when `res["offline"]` is True.
  - **AC (D1.3):** Neither sync nor streaming paths ever speak raw JSON or `{"emotion":...}`; inferred emotions always resolve to valid moods/expressions; `_delegate_conversational` publishes `llm_emotion` and makes exactly 1 LLM attempt when offline.

- **D1.4 Wire `character.py` Identity & Clean Robotic Signature Lines (`character.py`, `signature_behaviors.py`, `llm.py`, `commands.py`, `ui_reactions.py`, `command_intents.py`)**
  1. Inject `NIKKI.likes`, `dislikes`, `quirks`, `favorite_behaviors`, `social_style`, and `boundaries` concisely into `llm.build_context()` / `_format_context()` (`llm.py:486-488`).
  2. Replace robotic sci-fi `signature_phrases` (`character.py:70-116`) with warm companion equivalents (keeping required categories non-empty for `test_jarvis_upgrade.py`); wire `signature_behaviors` `"thinking"` into `commands._THINKING_LINES` (`L1337`), evaluate `"caring"`/`"status"`/`"proactive"`/`"greeting"` coverage, and fix `ui_reactions.py:408-411` so `PEEK_AT_WINDOW` preserves/combines the `"curiosity"` signature line instead of overwriting it.
  3. Route `_handle_what_can_you_do()` (`command_intents.py:2640-2651`) naturally (via `_CHAT_INTENTS` or concise companion phrasing) and use `_report_offline()` consistently in `_handle_about_nikki()` (`L2624-2638`).
  - **AC (D1.4):** LLM prompt context reflects `NIKKI` identity fields; zero sci-fi robotic phrases remain; `test_character.py`, `test_signature_behaviors.py`, `test_jarvis_upgrade.py` pass.

#### Verification Commands (Day 1)
```powershell
.venv\Scripts\python.exe -m pytest tests/test_stt.py tests/test_hearing_upgrade.py tests/test_listening.py tests/test_llm.py tests/test_intelligence.py tests/test_ai_router.py tests/test_smol_brain.py tests/test_local_brain.py tests/test_character.py tests/test_signature_behaviors.py tests/test_jarvis_upgrade.py tests/test_speech_cleanup.py tests/test_natural_conversation.py
```
- Live check: Speak a mumbled/short Whisper utterance and verify Nikki asks once to repeat without triggering a command or writing to `data/conversation.jsonl`.

---

### Day 2 (Sun Dec 13, 2026): Cross-Day Memory Continuity & Thread Handling

#### Goal & Why It Matters
A true companion remembers yesterday's tough day, follows up seamlessly across multi-hour or multi-day gaps, and never drops multi-word answers to her own open questions.

#### Concrete Bugs & Unwired Gaps Found
1. **D2-BUG-1 (`commands.py:1147-1154`, `bubble.py:715`):** `_answer_ai_question` immediately returns `None` if `ctx.get("source") != "ai_planner"` and no `remaining_steps`/`plan_steps`. `bubble.py:_propose_weekly_review` opens `(threads.AI_QUESTION, {"source": "weekly_review"})` — answers are always dropped as `"ignored"`. Also `REGISTRY.match(text)` matches `"ok"`/`"okay"`/`"sounds good"` (`CONVERSATIONAL_OK`), clearing `remaining_steps` and dropping the `AI_QUESTION`.
2. **D2-BUG-2 (`commands.py:860-863, 866, 890, 915, 950, 962`):** `_looks_like_command(text)` rejects any utterance with `len(text.split()) > 6` or starting with `"what"`/`"how "`/`"why "`/`"when "`. Free-text answers to `PLAN_TODAY` (*"I want to finish the auth bug and write tests"*), `MEETING_CHECKIN`, `NOTE_CAPTURE`, `TODO_CAPTURE`, and `WEATHER_PLACE` get rejected as `None` -> `"ignored"`.
3. **D2-BUG-3 (`routine.py:157-158`, `ui_reactions.py:569`, `commands.py:1206-1216`):** Evening routine opens `threads.SUGGESTION` with `helper_thread_ctx={"question": ...}` (no `"kind"` and no `"suggestion"` id). When the user replies `"yes"`, `_answer_suggestion` gets `kind=""`, `triggers.command_for("", ...)` returns `None`, and Nikki stays silent.
4. **D2-BUG-4 (`commands.py:1220, 1296`, `threads.py:153-161`, `command_intents.py:287, 295`):**
   - `TASK_STRIKE`: `"forget it"` hits `threads.is_cancel` (L1286) **before** `_answer_task_strike` (`day_plan.py:286` checks `"forget it"` for `"drop"`), cancelling instead of dropping the task.
   - `BREAK_OFFER`: `threads._NO` contains `"later"`, `"not now"`, `"not yet"` (L154), so `"later"` returns `False` (`"no"`) instead of snoozing; `"maybe in 10 minutes"` hits `_UNSURE` -> `None` -> `"ignored"`.
   - `CONFIRM`: re-asks & re-opens indefinitely at `commands.py:1296-1299` even when the user moved on to a new command.
   - `command_intents.py:287, 295` checks `active.expects in ("yes_no", "confirm", "done_or_later")`, but `"confirm"` is not a valid `expects` in `THREAD_KINDS`.
5. **D2-BUG-5 (`llm.py:580-585` vs `reminders.py:301`):** `llm.build_context` calls `reminders_store.list_pending()` and reads `r.text`. `ReminderStore` only has `.pending(now)` returning `list[dict]` with `"what"`/`"due"`. `pending_reminders` in LLM context is **always `[]`**.
6. **D2-BUG-6 (`digests.py:25`, `daily.py:148` vs `social_cues.py:77-115`):** `_TOUGH_CAUSES` only checks `{"user_crisis", "user_distress", "user_sad", "user_tired"}`. Voice/chat social cues emit `"user_expressed_tired"`, `"user_expressed_sad"`, `"user_expressed_stressed"`, `"user_expressed_frustrated"` (`session_journal.py:136`), which never match `_TOUGH_CAUSES`.
7. **D2-GAP-1 (Yesterday's Digest & First-Chat-of-the-Day Greeting — `command_intents.py:2770-2774`, `llm.py`, `daily.py:416`, `bubble.py:747`):**
   - `GREETING_HELLO` / `GREETING_TIME_OF_DAY` calls `_delegate_conversational` -> `llm.build_context`, which never reads `state.digests` and never tracks/flags `first_chat_today`.
   - `daily._yesterday_lines` only runs inside `morning_briefing()` during `06:00-10:59` and only if `NIKKI_ACTIVITY_INSIGHTS=true` refreshed digests. Starting Nikki after 11:00 or saying `"hi"` / `"good morning"` never lightly references yesterday.
8. **D2-GAP-2 (Cross-Day `ConversationContext` & `history.py` — `conversation.py:159-164, 201-213`, `state.py:120`, `reflection.py:98`):**
   - `conversation.py:201-207` drops **all** assistant turns before a `_SESSION_GAP_S` (3h) pause, keeping only user turns (so *"yeah let's do that"* loses what Nikki offered).
   - `conversation.py:209-213` measures `len(t.text)` before adding `[2 days ago]` / `[X later]` prefixes and drops older turns past 8000 chars with no rolling summary.
   - `conversation.py:159-164`: `add_spoken` uses `_REPLY_WINDOW_S = 90s`; slow replies >90s or async proactive remarks go to ephemeral `_ambient` (discarded after 300s), never persisted to `conversation.jsonl`.
   - `state.py:120` dumps raw dropped user turn text into `episodic_memory` when >40 turns roll off; when `NIKKI_PASSIVE_MEMORY=false` (default), `ConversationReflector` (`reflection.py:98`) never runs.
   - `history.py` lacks timestamps/speaker roles, and `forget_today` (`command_intents.py:2194`) cannot clear today's entries from `history.txt` / `word_frequency.json`.
9. **D2-GAP-3 (Memory Stores Feeding `build_context` — `llm.py:556-566`, `episodic_memory.py:83-108`, `context.py:615`, `bubble.py:747`):**
   - `llm.build_context` filters `episodic_memory` to `kind == "conversation"` only, skipping `game_win`, `game_loss`, `interview`, `milestone`, and `meeting`.
   - `episodic_memory.recent_summary()` ignores `kind == "conversation"` and `"meeting"`.
   - `llm.build_context` never injects `relationship_memory.all_reached()` milestones, yesterday's digest summary, or `ContextSnapshot` (`context.py:615`).
   - `bubble.py:747` gates `digests.refresh()` behind `activity_insights_enabled()`, skipping non-app digest fields (`plan`, `tough_day`, `meetings`, `interviews`, `reminders_done`, `exchanges`, `accomplishments`).

#### Detailed Step-by-Step Subtasks

- **D2.1 Fix Open Thread Resolution (`commands.py`, `threads.py`, `routine.py`, `command_intents.py`, `ui_reactions.py`)**
  1. Handle `weekly_review` and generic `AI_QUESTION` sources in `_answer_ai_question`; prevent `CONVERSATIONAL_OK` (`"ok"`, `"sounds good"`) from hijacking `AI_QUESTION` when `text` is a short affirmative or free answer.
  2. Replace `len(text.split()) > 6` in `_looks_like_command()` (`commands.py:860-863`) with intent-confidence / explicit imperative checks so multi-word answers to `PLAN_TODAY`, `MEETING_CHECKIN`, `NOTE_CAPTURE`, `TODO_CAPTURE`, and `WEATHER_PLACE` resolve cleanly.
  3. Fix evening `RoutinePlan` `helper_thread_ctx` (`routine.py:157-158` / `ui_reactions.py:569`) to supply a valid `"kind"`/`"suggestion"` routing `"yes"` to planning/wrap-up (`PLAN_TODAY_NOW` or `DAY_VIEW_SHOW`).
  4. Resolve `TASK_STRIKE` `"forget it"` conflict (let `_answer_task_strike` handle `"forget it"` before `threads.is_cancel`), add snooze/`"later"`/`"in X minutes"` support for `BREAK_OFFER`, stop `CONFIRM` from re-opening indefinitely when a clear new command is spoken, and align `command_intents.py:287, 295` with `THREAD_KINDS` (`expects`).
  - **AC (D2.1):** Multi-word answers (>6 words) to `PLAN_TODAY` and `MEETING_CHECKIN` resolve as `"answered"` and log to `SessionJournal`/`EpisodicMemory`; `"yes"`/`"keep"`/`"drop"`/`"change"` on `weekly_review` `AI_QUESTION` executes the goal action instead of `"ignored"`; `"later"` on `BREAK_OFFER` snoozes instead of closing as `"no"`; `"forget it"` on `TASK_STRIKE` drops the task.

- **D2.2 Fix `build_context` Memory Plumbing & Digests (`llm.py`, `digests.py`, `daily.py`, `bubble.py`, `episodic_memory.py`)**
  1. Fix `llm.py:580-585` to call `reminders_store.pending(now)` and read `r["what"]` / `r["due"]`.
  2. Expand `digests._TOUGH_CAUSES` (`digests.py:25`) and `daily._yesterday_lines` (`daily.py:148`) to include `user_expressed_sad`, `user_expressed_tired`, `user_expressed_stressed`, `user_expressed_frustrated`.
  3. Run `digests.refresh()` on tick even when `activity_insights_enabled()` is False (gating only `app_minutes`/`project_minutes`, preserving `plan`, `tough_day`, `meetings`, `interviews`, `reminders_done`, `exchanges`, `accomplishments`).
  4. Inject yesterday's digest summary (`tough_day`, `plan`, top `project_minutes`/`accomplishments`), recent non-conversation episodes (`interview`, `meeting`, `milestone`, `game_win`/`game_loss`), and `relationship_memory.all_reached()` milestones into `llm.build_context()` + `_format_context()`, and include `"conversation"`/`"meeting"` in `episodic_memory.recent_summary()`.
  - **AC (D2.2):** `build_context(state)` populates real `pending_reminders` from `ReminderStore`, includes yesterday's `tough_day`/work summary and relationship milestones when present, and `DigestStore.build_digest` marks `tough_day=True` after `"I'm exhausted"` or `"I'm stressed"` voice turns.

- **D2.3 First-Chat-of-the-Day Continuity (`command_intents.py`, `llm.py`, `daily.py`)**
  1. Track `first_chat_today` (calendar date marker persisted in `SessionJournal` / `DailyAnnouncer` / state) and pass `first_chat_today=True` + `yesterday_summary` into `llm.build_context()` / `_delegate_conversational()` on today's first greeting or chat turn, instructing Nikki to lightly acknowledge yesterday's mood (`tough_day`) or work/plan without lecturing.
  - **AC (D2.3):** On first chat of a new calendar day (at any hour, even after 11:00), greeting/chat context includes yesterday's digest and `first_chat_today=True`; the second chat on the same day has `first_chat_today=False`.

- **D2.4 Cross-Day `ConversationContext` Preservation (`conversation.py`, `history.py`)**
  1. In `conversation.build_history()` (`L182-224`), retain at least the paired assistant turn immediately preceding pre-gap user turns across `_SESSION_GAP_S` (3h), account for `[X ago]` / `[2 days ago]` prefix lengths in `max_chars`, and generate/persist a lightweight rolling summary when turns roll past `_MAX_TURNS = 40`.
  2. Review `_REPLY_WINDOW_S = 90s` in `add_spoken()` (`L159-164`) so slow LLM replies (>90s) still pair into `conversation.jsonl` instead of expiring in `_ambient`, and support date-scoped cleanup for `forget_today` in `history.py`.
  - **AC (D2.4):** Cross-day `build_history()` preserves `(assistant_question, user_answer)` coherence across a >3h gap, stays strictly `<= max_chars` including gap markers, and rolling turns retain summary context.

#### Verification Commands (Day 2)
```powershell
.venv\Scripts\python.exe -m pytest tests/test_commands_threads.py tests/test_threads.py tests/test_commands_memory.py tests/test_conversation.py tests/test_episodic_memory.py tests/test_relationship_memory.py tests/test_semantic_memory.py tests/test_recall.py tests/test_digests.py tests/test_daily.py tests/test_routine.py tests/test_history.py
```

---

### Day 3 (Mon Dec 14, 2026): Natural Turn-Taking, Barge-In & Perceived Latency

#### Goal & Why It Matters
Make voice turns feel instant and natural: Nikki never opens the mic unprompted on idle chatter or during meetings, never stalls 1.8s before listening after a question, supports seamless voice barge-in on every turn, and hides slow LLM/tool setup behind timely thinking cues without polluting cut-off recovery.

#### Concrete Bugs & Bottlenecks Found
1. **Unprompted Mic-Open Privacy Bug on Idle Quips (`state.py:155`, `bubble.py:551-561`, `moods.py:129-139`):**
   - `NikkiState.record_spoken()` publishes `"question_asked"` for *every* `tts` utterance passing `follow_up.is_question_utterance(text, self)`. Idle quips like `"What are you working on?"` (`curious`), `"Wanna see me walk around?"` (`playful`), `"Everything okay out there?"` (`nervous`) end with `?`, causing `BrowserWorker._on_question_asked()` to queue `("answer_question", text)` and open the mic unprompted — violating `follow_up.py:8-10`.
   - In `_on_question_asked()` (`bubble.py:554-558`): `self.state.speech_arbiter` doesn't exist (`is_meeting_active()` doesn't exist; real flag is `self.state.meeting`), and unlike `_on_thread_opened()` (L548), it ignores `self.conversation_mode`.
2. **1.8s Dead-Air Latency Bug in `_wait_until_question_asked()` (`bubble.py:625-639, 680-683`):**
   - `_wait_until_question_asked()` polls `while not (tts.is_busy() or tts.is_speaking())` for `QUESTION_START_WAIT_S=1.5s` plus `AFTER_QUESTION_PAUSE_S=0.3s`. Because `_run_command()` (`L680-683`) blocks in `_respond()` until TTS finishes, `is_busy()` and `is_speaking()` are already `False`, adding a guaranteed **1.8s dead-air stall** before opening the mic.
3. **`is_question_utterance()` & Follow-Up Endings Gaps (`follow_up.py:47-101`):**
   - L74-76 misses inversion questions lacking `?` (`"Have you eaten yet"`, `"Do you want coffee"`, `"Are you okay"`, `"Should I save this"`) because L75 requires a wh-word, `" or "`, or `"?"`.
   - Multi-sentence replies where sentence 1 is a question and sentence 2 isn't (or rhetorical questions) aren't distinguished; `_QUIET_CLOSERS` lacks casual/Hinglish closers (`"bas"`, `"ho gaya"`, `"nothing else"`, `"all good"`); `ends_conversation("thank you so much")` returns `False` because `_ENDINGS` only checks `endswith("thank you")`.
4. **Voice Barge-In Bugs & Bleed Risks (`voice_interrupt.py`, `tts.py`, `bubble.py`, `ui_app_window.py`):**
   - **Docs vs default mismatch:** `voice_interrupt.py:1` & `docs/CHARACTER.md:632-635` say opt-in/off by default, while `voice_interrupt.py:35,77` and `.env.example:185` default `NIKKI_VOICE_INTERRUPT` to `"true"`.
   - **Hub toggle not live (`ui_app_window.py:627` vs `tts.py:714-717`):** `interrupt_listener` is created once at `tts._worker()` startup; toggling in Hub has zero live effect until restart.
   - **Barge-in dropped in 3 conversation states (`bubble.py:355-362, 525-533`):** `_on_interrupted("voice")` skips `submit_tap()` when `_in_conversation` is True, expecting `_converse()` to loop and listen. If `conversation_mode=False`, or `ends_conversation(spoken)` was True, or on the `MAX_FOLLOW_UPS`-th turn, `_converse()` returns without calling `_listen_once()` — dropping barge-in and leaving `HandoffSource` unclaimed.
   - **Handoff race (`tts.py:926-928, 1086-1088`):** `stop_speaking()` fires `_on_interrupted("voice")` -> `submit_tap()` *before* `_play_loop()`'s `finally` calls `offer_handoff(interrupt_listener.detach())`, so `claim_handoff()` can run before `offer_handoff()`.
   - **`NIKKI_MIC` ignored & stale calibration (`voice_interrupt.py:144-182, 230-254, 353`):** `sd.InputStream()` opens default input ignoring `MIC_DEVICE`; `_noise`, `_coupling`, `_calibrated_s` never reset on speaker/volume change or across restarts; `_REVERB_BLOCKS=2` (40ms) is tight for Bluetooth/WASAPI; `output_latency_s` updates only after `_player.play()` (`tts.py:916`).
5. **Thinking Cue & Audio Clock Bottlenecks (`commands.py:1304-1398`, `tts.py:906-916, 1080-1081`, `bubble.py:1268-1275`, `stt.py:483-505`):**
   - `_THINKING_AFTER_S=2.5` timer only wraps `_stream_ai_reply()` (L1376), not `_plan_with_tools()` (`AIPlanner`, L1304-1333), and starts *after* synchronous `generate_conversational_response()` -> `llm.build_context()` (embedding recall runs before timer starts).
   - Interrupting `"Hmm, let me think."` records the filler in `tts._cut_off` (`tts.py:1080-1081`), leaking it into LLM context and `"go on"`.
   - `playback_started_at = time.monotonic()` (`tts.py:906`) is captured *before* `_apply_speaker_from_env()` and `_player.play()` (`L914-915`), skewing `is_speaking()` and latency tracking.
   - `_warm_up_speech()` (`bubble.py:1274`) skips `tts._ensure_worker()` on `resources.is_low()`; `stt.cancel_listen()` does not abort post-capture `_transcribe()` when a typed message arrives.

#### Detailed Step-by-Step Subtasks

- **D3.1 Question-Triggered Mic Privacy & 1.8s Latency Fix (`state.py`, `bubble.py`, `follow_up.py`, `ui_speech.py`)**
  1. Tag utterances with whether they are eligible for follow-up listening (skip `"question_asked"` for ambient/unprompted flavor lines in `ui_speech._speak_unprompted` / `state.record_spoken`).
  2. Fix `bubble._on_question_asked()` (`L551-561`) to check `bool(getattr(self.state, "meeting", None))` (instead of non-existent `state.speech_arbiter.is_meeting_active()`) and respect `conversation_mode` (or distinguish explicit `threads.active()` questions from ambient chatter).
  3. Fix `_wait_until_question_asked()` (`bubble.py:625-639`): pass `already_spoken` / `started_hint` or check `tts.last_said_at` so a finished synchronous `_respond()` does not sleep `QUESTION_START_WAIT_S=1.5s`; keep only `AFTER_QUESTION_PAUSE_S=0.3s` (or `0` when already past).
  4. Expand `follow_up.is_question_utterance()` for inversion questions without `?` (`"do you..."`, `"have you..."`, `"are you..."`, `"should i..."`), `_QUIET_CLOSERS` for casual/Hinglish closers (`"bas"`, `"ho gaya"`, `"nothing else"`, `"all good"`), and `_ENDINGS` for `"thank you so much"` / `"thanks a lot"`.
  - **AC (D3.1):** Idle quips ending in `?` never open the mic; `question_asked` does not enqueue `answer_question` during `state.meeting`; `_run_command()` with a question opens the mic in `<= 0.4s` after speech ends (not `1.8s+`); unit tests cover inversion questions without `?` and Hinglish closers.

- **D3.2 Echo-Aware Voice Barge-In Hardening & Live Toggle (`voice_interrupt.py`, `tts.py`, `bubble.py`, `ui_app_window.py`)**
  1. Make `tts._play_loop()` check `voice_interrupt.enabled()` dynamically per utterance (lazily creating/tearing down `VoiceInterruptListener`), so Hub's `NIKKI_VOICE_INTERRUPT` toggle works live without restart; align `voice_interrupt.py:1` and `docs/CHARACTER.md:632-635` with the actual default.
  2. Fix `_converse()` + `_on_interrupted("voice")` (`bubble.py:355-362, 525-533`): record an explicit `_barge_in_pending` flag on `source == "voice"` so `_converse()` ALWAYS continues into `_listen_once()` even if `conversation_mode=False`, `ends_conversation(spoken)` was True, or on turn `MAX_FOLLOW_UPS`.
  3. Eliminate the `offer_handoff()` / `submit_tap()` race (`tts.py:926-928, 1086-1088`): detach and `offer_handoff()` *before* firing `_interrupt_listeners` (or synchronize via event/lock) so `claim_handoff()` never misses preroll.
  4. Pass dynamic `NIKKI_MIC` device index to `voice_interrupt`'s `sd.InputStream` (aligning with `stt._resolve_device()`), reset/re-adapt calibration on `set_output_device()` or speaker changes, and widen `_REVERB_BLOCKS` / incorporate `output_latency_s`.
  - **AC (D3.2):** Toggling `NIKKI_VOICE_INTERRUPT` in Hub takes effect on the very next TTS line; voice barge-in works with `conversation_mode=False`, after `"okay thanks"`, and on turn 10 with preroll intact (`tests/test_barge_in_handoff.py`); `offer_handoff` always precedes `claim_handoff`.

- **D3.3 Perceived Latency, Thinking Cue & Audio Clock (`commands.py`, `tts.py`, `bubble.py`, `stt.py`)**
  1. Start `_THINKING_AFTER_S=2.5` timer *before* synchronous `build_context()` / `generate_conversational_response()` and cover `_plan_with_tools()` as well; never record thinking fillers (`record_as == ""`) in `tts._cut_off`.
  2. Move `playback_started_at = time.monotonic()` (`tts.py:906`) to immediately *after* `_player.play()` returns (before `_announce_said`).
  3. Pre-warm Kokoro/Light in `_warm_up_speech()` (`bubble.py:1274`) unless `tiny_machine()`, and allow `stt.cancel_listen()` to abort/skip post-capture `_transcribe()` when a typed message is waiting.
  - **AC (D3.3):** Slow `AIPlanner` and slow `build_context()` trigger the thinking cue at `2.5s`; interrupting `"Hmm, let me think."` leaves `tts.cut_off_lines() == []`; `playback_started_at` reflects actual stream start; typed cut-in is not blocked by post-capture Whisper transcription.

#### Verification Commands (Day 3)
```powershell
.venv\Scripts\python.exe -m pytest tests/test_question_listening.py tests/test_listening.py tests/test_barge_in.py tests/test_barge_in_handoff.py tests/test_voice_interrupt.py tests/test_interrupt_resume.py tests/test_typed_cut_in.py tests/test_thinking_sound.py tests/test_latency.py tests/test_tap_interrupt_wiring.py
```

---

### Day 4 (Tue Dec 15, 2026): Expressive Voice Delivery, Emotion Sync & Lip-Sync

#### Goal & Why It Matters
Ensure Nikki's voice prosody, body gestures, facial expressions, and mouth movement stay in tight emotional and temporal sync across all TTS engines and all 4 avatars (Anime Nikki, CloneX, Robot, Michelle, plus 2D sprites).

#### Concrete Bugs & Model Mismatches Found
1. **CloneX (`"human"`) 3D Scene Aliased to Michelle (`avatar_3d.py:326-337`, `ui_avatar_3d.py:37`, `posture.py:21`):**
   - `_SCENES["human"]` and `_BLENDED["human"]` point to `MICHELLE_SCENE_FILE` / `MichelleBlend.qml` instead of `ClonexDesktopScene.qml` / `ClonexBlend.qml` (unused on disk). Selecting `CloneX (3D)` renders **Michelle** with CloneX's low-pitch British voice (`bf_emma`) and skips `posture.MODELS` (`"michelle"` only).
2. **Zero Audio-Driven Mouth/Lip Movement on All 4 3D Avatars (`avatar_3d.py:283-321`, QML scenes):**
   - `AvatarDriver.frame()` only outputs `voiceLevel` (PointLight brightness) and `talkBob` (head pitch `3.5°`, 110ms easing, `level` rounded to `0.1`).
   - **Michelle (`MichelleBlend.qml`):** no facial morph targets or jaw bone.
   - **CloneX (`ClonexBlend.qml`):** has `jawbone_X` and `MorphTarget`, neither wired to `voiceLevel`/`mouthLevel`.
   - **Anime Nikki (`"girl"`, `MiraBlend.qml`):** ships 6 mouth meshes (`mouth_angry`, `mouth_neutral`, `mouth_sad`, `mouth_shy`, `mouth_sleepy`, `o_mouth`) and 6 face nodes (`face_happy/sad/surprised/angry/shy/sleepy` + `blink`), none exposed as dynamic properties to toggle from `mouthLevel`/`expression`.
   - **Robot (`"robot"`, `RobotExpressiveBlend.qml`):** only exposes `expressionAngry`, `expressionSurprised`, `expressionSad` morphs (`expressions.py:21`); no jaw/mouth morph, and `mouth_level` does not drive facial animation.
3. **Emotion-to-Voice & Emotion-to-Avatar Dropouts (`voice_delivery.py`, `commands.py`, `light_voice.py`, `ui_reactions.py`, `ui_animation.py`, `ui_avatar_3d.py`, `ui_speech.py`, `avatar_3d.py`):**
   - `_MOOD_DELIVERY` (`voice_delivery.py:30-43`) only defines 12 moods; `"sad"`, `"empathetic"`, `"thoughtful"`, `"surprised"`, `"confused"`, `"concerned"`, `"angry"`, `"neutral"` fall back to `(1.0, 1.0, None)`.
   - `traits=state.personality.traits()` (`mischievous` speed / `shy` softness) is only passed in `ui_speech.py:722` and `ui_reactions.py:118`, never in `commands.py:470-480, 807, 1331, 1433` conversational replies, tool speech, or interview.
   - `LightVoice` (`light_voice.py:96-98`, `tts.py:623-624`) ignores `instruct` (`"high pitch"`/`"low pitch"`) and per-avatar voice differences.
   - `ui_reactions._on_llm_emotion()` (`L862`) drops `"sad"`, `"empathetic"`, `"thoughtful"`, `"surprised"`, `"confused"` because they aren't in `moods.MOODS`.
   - `ui_animation.py:459` and `ui_avatar_3d.py:178` pass persistent `self.mood` instead of `self._performance_mood or self.mood` for `_LISTEN_GLOW`, `_moodTint`, and `MOOD_POSTURE`.
   - `ui_speech._BODY_CLIP_ATTR` (`L468-504`) lacks `"dance"`, `"celebrate"`, `"sulk"`, `"slide"`, `"surprised"`, `"spin"`, `"agree"`, `"die"` from `intelligence.VALID_BODY_ACTIONS` / `performance.BODY_ACTION_ALIASES`. And `_stream_ai_reply()` (`commands.py:1433`) passes `emotion=...` on *every* streamed sentence, re-triggering `perf.body` (`jump` bounce) per sentence.
   - Anime Nikki (`"girl"`) expression clip (`avatar_3d.py:269-270`) only fires on `voice_live` False->True when `target == self.idle`, missing streamed sentences 2+ and seated state.
4. **2D Mouth & Timeline Sync Bugs (`ui_speech.py:456`, `ui_animation.py:301-332, 427-430`, `tts.py:500-501, 780`):**
   - `ui_speech.py:456`: `revealed_text(perf, elapsed)` uses `time.monotonic() - started` without subtracting `tts.output_latency_s` (unlike `heard_s` on L442).
   - `ui_animation.py:301-332, 427-430`: `_draw_mood_mouth()` is gated by `_action in _MOOD_NEUTRAL_ACTIONS` (skipped whenever mood sets `_action` to `"happy"`, `"curious"`, etc.) and draws a fixed circle ignoring `_mouth_level`; drawn fallback smiling mouth also ignores `_mouth_level`.
   - `tts.py:500-501, 780`: gain scaling >1.0 / `_robotize()` lacks soft-clipping to `[-1.0, 1.0]`.

#### Detailed Step-by-Step Subtasks

- **D4.1 Complete `voice_delivery` Moods, Traits & `LightVoice` Parity (`voice_delivery.py`, `commands.py`, `light_voice.py`, `tts.py`)**
  1. Add `"sad"`, `"empathetic"`, `"thoughtful"`, `"surprised"`, `"confused"`, `"concerned"`, `"angry"`, and `"neutral"` to `voice_delivery._MOOD_DELIVERY`.
  2. Pass `traits=state.personality.traits()` from `commands._stream_ai_reply()`, `_plan_with_tools()`, `_say()`, and `interview` (`commands.py:470-480, 807, 1331, 1433`) to `tts.perform()` / `say()`.
  3. Add optional SAPI XML `<pitch absmiddle="...">` (or `kokoro_voice.shift_pitch` post-processing) in `light_voice.py` so `LightVoice` honors `"high pitch"` / `"low pitch"` `instruct`; add soft-clipping `[-1, 1]` after gain scaling in `tts.py:780`.
  - **AC (D4.1):** All `performance.EMOTION_SPECS` keys have non-trivial `voice_delivery` rows (`tests/test_voice_delivery.py`); `mischievous`/`shy` traits measurably alter conversational reply speed/gain; `LightVoice` honors pitch `instruct` (or documented parity); gain >1.0 never clips harshly above `1.0`.

- **D4.2 Fix CloneX 3D Model Mapping & Unify Emotion/Body Sync (`avatar_3d.py`, `ui_avatar_3d.py`, `ui_speech.py`, `ui_reactions.py`, `ui_animation.py`, `posture.py`)**
  1. Wire `_SCENES["human"]` and `_BLENDED["human"]` (`avatar_3d.py:328, 334`) to `CLONEX_SCENE_FILE` / `ClonexBlend.qml` (and add `"human"` to `posture.MODELS` if `ClonexBlend.qml` exposes posture pivots, verifying `ClonexDesktopScene.qml` props match `AvatarDriver.frame()`).
  2. Map all `intelligence.VALID_BODY_ACTIONS` / `performance.BODY_ACTION_ALIASES` in `ui_speech._BODY_CLIP_ATTR` (`dance`, `celebrate`, `sulk`, `slide`, `surprised`, `spin`, `agree`, `die`), and trigger body action only on the *first* sentence of a streamed `_stream_ai_reply()` (not re-bouncing every sentence).
  3. Accept all `performance.EMOTION_SPECS` emotions in `ui_reactions._on_llm_emotion()` (preserving transient `_performance_mood` cleanly), and pass `self._performance_mood or self.mood` to `ui_animation._paint_active()` (`L459`) and `ui_avatar_3d._sync_avatar_3d()` (`L178`) so speaking glow and posture match the line's emotion.
  - **AC (D4.2):** Selecting CloneX loads `ClonexDesktopScene.qml` (not Michelle); `"sad"` / `"empathetic"` / `"thoughtful"` LLM emotions update face, glow, and voice instead of being dropped; multi-sentence streamed replies play their body flourish once.

- **D4.3 Real Audio-Driven Mouth / Jaw Lip-Sync Across All 4 3D Models & 2D Sprites (`avatar_3d.py`, QML scenes, `ui_animation.py`, `ui_speech.py`)**
  1. **Anime Nikki (`MiraBlend.qml` / `NikkiDesktopScene.qml`):** Expose `mouthLevel` (`mouthOpen`) and expression visibility properties on `MiraBlend.qml` to switch/blend `o_mouth` vs mood mouth (`mouth_happy`/`sad`/`angry`/`shy`/`sleepy`/`neutral`) and drive `face_*` from `AvatarDriver.frame()` even mid-stream and while seated.
  2. **CloneX (`ClonexBlend.qml` / `ClonexDesktopScene.qml`):** Drive `jawbone_X` rotation (and/or `MorphTarget`) from `mouthLevel` (`voiceLevel`).
  3. **Robot (`RobotExpressiveBlend.qml` / `RobotDesktopScene.qml`):** Drive subtle `Surprised` morph or jaw/head-visor modulation from `mouthLevel` during speech alongside `talkBob` + glow.
  4. **Michelle (`MichelleBlend.qml`):** Document lack of mouth morphs/jaw bone and add subtle chest/breath + `talkBob` without `0.1` coarse rounding (`avatar_3d.py:284`).
  5. **2D & Subtitles (`ui_animation.py`, `ui_speech.py`):** Allow `_draw_mood_mouth()` during all mood base clips (not just `_MOOD_NEUTRAL_ACTIONS`) and scale mouth aperture by `_mouth_level` on both sprites and drawn-face fallback; subtract `tts.output_latency_s` in `revealed_text()` (`ui_speech.py:456`).
  - **AC (D4.3):** `tests/test_lip_sync.py` verifies `mouth_level` drives CloneX `jawbone_X`, Anime Nikki `o_mouth`/expression props, Robot speech modulation, and 2D sprite mouth aperture proportional to `mouth_level`; subtitle reveal aligns with `heard_s`.

#### Verification Commands (Day 4)
```powershell
.venv\Scripts\python.exe -m pytest tests/test_voice_delivery.py tests/test_kokoro_voice.py tests/test_light_voice.py tests/test_tts_performance.py tests/test_tts_gateway.py tests/test_lip_sync.py tests/test_avatar_3d.py tests/test_posture.py tests/test_talk_gestures.py tests/test_mood_mouth_overlay.py tests/test_poll_speech_wiring.py tests/test_ai_tts_avatar_integration.py
```

---

### Day 5 (Wed Dec 16, 2026): Companion Tone, Anti-Repetition, Hinglish & Empathy

#### Goal & Why It Matters
Make Nikki sound genuinely warm, varied, and emotionally attuned in both English and Hinglish — never repeating canned openers/closers during streaming, never smiling when the user is sad, adapting tone with relationship closeness, and staying supportive during distress even when offline.

#### Concrete Bugs & Unwired Gaps Found
1. **`dialogue_quality.py`, `intelligence.py`, `smalltalk.py` Anti-Repetition Gaps:**
   - **Streaming bypass (`intelligence.py:369-431`):** `_stream_conversational_response()` (used by live voice chat via `commands._stream_ai_reply`) **never** calls `evaluator.evaluate_and_refine()` — repeated openers and boilerplate closers go straight to TTS.
   - **False-positive stripping on 1st/2nd turn (`dialogue_quality.py:345-347, 360-363, 416-435`):** `evaluate()` flags `candidate_opener` at `opener_count == 1` (turn 2 strips `"Hey"` after one use) and flags `candidate_closer` at `closer_count == 0` (stripping genuine friendly questions like `"What do you think?"` / `"How about you?"` in `BOILERPLATE_CLOSER_PATTERNS` L90-91 on first use).
   - **Ephemeral memory & narrow coverage:** `_history` is never seeded from `state.conversation` on startup; `role="user"` is never recorded; `evaluate()` hardcodes `window_turns=6` (L321); `build_prompt_guidance()` ignores `overlapping_ngrams`; no Hinglish/casual tics (`"arre"`, `"haan"`, `"yaar"`, `"acha"`, `"basically"`, `"literally"`).
   - **Template bug (`smalltalk.py:66, 161-165`):** `history.pick_fresh(list(replies))` records raw unformatted templates (`"...{part}..."`) instead of formatted lines; L66 still has `"Happy to help."`.
2. **`reply_guard.py` Precision & Recall:**
   - **False positives:** `_CLAIMS` L16 (`r"^(?:confirmed|done|all set|all done|there you go|there we go)\s*[!.]"`) blocks encouraging chat like `"All set! Good luck!"` or `"Done! You earned a break."`; L23 (`"i'll handle/sort out that"`) can block figurative chat; `_SENTENCE_SPLIT` (L88) splits abbreviations (`"Dr."`, `"e.g."`).
   - **False negatives:** `_OUT_OF_CHARACTER` misses `"virtual companion"`, `"I don't have personal feelings/a body"`, `"my developers"`, `"large language model"`, `"I'm just software/code"`. `_FILLER_MAX_WORDS = 18` skips filler in >18-word sentences, and `_FILLER` misses `"always happy to help"` / `"happy to assist"`.
3. **Hinglish & Social Cues (`social_cues.py`, `smalltalk.py`):**
   - `social_cues.py` has **zero Hinglish patterns** (`"thak gaya"`, `"neend aa rahi"`, `"mood off"`, `"tension"`, `"pareshan"`, `"mast"`, `"shukriya"`, `"namaste"`, `"kaise ho"`, `"yaar"`), so Hinglish inputs miss `EmotionEngine` reactions and `user_tone` in `build_context()`.
   - `social_cues.py:66-69` anchors `good morning/afternoon/evening` with `^...$`, missing `"hey nikki good morning"` or `"good morning how are you"`. `user_expressed_sad` misses `"not feeling great"`, `"feeling low"`, `"heartbroken"`.
4. **Empathy Mood Expression & Affection Tone (`moods.py`, `emotion_rules.py`, `affection.py`, `llm.py`):**
   - **Smiling while user is sad/stressed:** `emotion_rules.py` maps `user_expressed_sad` (L338), `user_expressed_stressed` (L330), `user_expressed_tired` (L322), and `user_expressed_frustrated` (L418) to mood `"content"`, whose `moods.FACE_MOUTH["content"]` is **`"smile"`** (`moods.py:120`) and `BASE_CLIP` is `"sleepy"` (`moods.py:42`).
   - `affection.RELATIONSHIP_STYLE` / `style_for()` (`affection.py:51-89`) and `affection.nickname()` (L164-172) are not wired into `llm.build_context()`/`_format_context()` (`bubble.py:493` discards the string).
5. **Distress / Crisis & Late-Night Care (`llm.py`, `commands.py`, `daily.py`):**
   - **Offline distress bug (`commands.py:1775`):** `if distress_level == "distress" and llm.available():` skips empathetic handling when offline — `"nobody cares about me"` falls through to `_report_offline()` (`"My local brain is offline right now..."`).
   - **`detect_distress()` (`llm.py:67-90`):** misses English contractions/variants (`"suicidal"`, `"commit suicide"`, `"wanna die"`, `"don't wanna live"`, `"no point living"`, `"can't take it anymore"`) and all Hinglish distress/crisis phrases (`"jeena nahi"`, `"mar jana"`, `"sab khatam"`, `"bohot akela"`).
   - **Late-night care (`llm.py:623-627`):** `0..5`am caring signal says `"Nikki sleeps quietly during night hours unless helping"` which can make the LLM tell an awake user it's sleeping; `build_context()` omits `daily.water_count_today()` and `state.session` continuous work hours in `caring_signals`.

#### Detailed Step-by-Step Subtasks

- **D5.1 Streaming Anti-Repetition & `CommunicationQualityEvaluator` Fixes (`dialogue_quality.py`, `intelligence.py`, `smalltalk.py`)**
  1. Wire sentence/post-stream `reply_guard` + `evaluator.evaluate_and_refine()` into `_stream_conversational_response()` (`intelligence.py:369-431`) — buffer/strip repetitive opener on the first emitted sentence and strip repeated/boilerplate closers on finish.
  2. Fix `evaluate()`: do not trigger `repeated_opener` at `opener_count == 1`; separate hard bot-trope closers (always strip) from genuine conversational questions (`"What do you think?"`, strip only if `closer_count >= 1`); include `overlapping_ngrams` in `build_prompt_guidance()`; seed `evaluator` from recent `state.conversation` assistant turns on init; add Hinglish/casual filler tics.
  3. Fix `smalltalk.py:161-165` to format before `history.pick_fresh()` (so `"{part}"` is never recorded) and replace `"Happy to help."` (`L66`).
  - **AC (D5.1):** Streaming replies strip repeated openers (`>=2` prior uses) and bot-trope closers; 1-time `"What do you think?"` is preserved; `smalltalk` never stores raw `"{part}"` templates.

- **D5.2 `ReplyGuard` Precision & Recall (`reply_guard.py`)**
  1. Narrow `_CLAIMS` (`L16, L23`) so encouraging chat (`"All set! Good luck!"`, `"Done! You got this."`) is not replaced with `HONEST_LINES`; add abbreviation-aware `_SENTENCE_SPLIT` (`_ABBREVIATIONS` such as `"Dr."`, `"e.g."`).
  2. Expand `_OUT_OF_CHARACTER` (`"virtual companion"`, `"large language model"`, `"don't have personal feelings"`, `"my developers"`, `"just software"`) and `_FILLER` (`"always happy to help"`, `"happy to assist"`, removing/raising the 18-word limit on known tropes).
  - **AC (D5.2):** Unit tests verify zero false positives on encouraging chat/abbreviations and catch new OOC/filler variants.

- **D5.3 Hinglish Social Cues, Smalltalk & Empathy Mood Mapping (`social_cues.py`, `smalltalk.py`, `emotion_rules.py`, `moods.py`, `performance.py`)**
  1. Add Hinglish patterns across `social_cues.py` (greetings, thanks, tired, stressed, sad, frustrated, happy, bored, goodnight, goodbye), un-anchor `good morning/afternoon/evening` in `user_greeted` (`L66-69`), and expand `user_expressed_sad` + `smalltalk.py` Hinglish coverage.
  2. Stop mapping `user_expressed_sad`/`stressed`/`tired`/`frustrated` (`emotion_rules.py:322-338, 418`) to `"smile"`-mouthed `"content"`: map to `"nervous"` / `"concerned"` or add `"empathetic"` / `"concerned"` expression support across `moods.py`, `performance.py`, and `emotion_rules.py`.
  - **AC (D5.3):** Hinglish emotional lines trigger `social_cues.classify()` -> `EmotionEngine` + `user_tone`; sad/stressed reactions never render a `"smile"` mouth.

- **D5.4 Wire Affection Style, Offline Distress & Late-Night Care (`affection.py`, `llm.py`, `commands.py`, `smalltalk.py`)**
  1. Inject `affection.style_for(aff_level)` (formality, teasing, personal references, celebration intensity) and `affection.nickname()` (when `"best friend"`) into `llm.build_context()` / `_format_context()`.
  2. Expand `llm.detect_distress()` (`L67-90`) with English contractions/variants and Hinglish crisis/distress phrases; add an empathetic offline distress fallback in `commands.py:1775` / `smalltalk.py` so `distress_level == "distress"` never receives `"My local brain is offline"` when `llm.available()` is False.
  3. Refine `caring_signals` (`llm.py:623-627`) to remove `"Nikki sleeps quietly"` phrasing during active late-night chats and include `daily.water_count_today()` + continuous session work duration.
  - **AC (D5.4):** `style_for` and `nickname` appear in formatted LLM context; offline `"distress"` returns warm empathetic support; `detect_distress()` catches Hinglish & colloquial crisis/distress phrasing.

#### Verification Commands (Day 5)
```powershell
.venv\Scripts\python.exe -m pytest tests/test_dialogue_quality.py tests/test_dialogue_quality_wiring.py tests/test_reply_guard.py tests/test_caring_companion.py tests/test_companion_talk.py tests/test_affection.py tests/test_relationship_style.py tests/test_emotion_engine.py tests/test_emotion_rules.py tests/test_moods.py tests/test_social_awareness.py tests/test_social_cues.py
```
*(Note: `tests/test_social_cues.py` is newly created across D5.3 / D7.4 to directly cover `nikki/ai/social_cues.py`.)*

---

### Day 6 (Thu Dec 17, 2026): Proactive Timing, Focus Restraint & Weekly Reflection

#### Goal & Why It Matters
Ensure Nikki has real social awareness — never interrupting deep coding focus, meetings, or rapid typing, never falling back to random canned quips when the LLM deliberately chose silence, tracking break/recap timing accurately across idle/lock cycles, and delivering meaningful weekly reflection.

#### Concrete Bugs & Unwired Gaps Found
1. **D6-BUG-1 (LLM Silence Overridden on App Focus — `character_brain.py:263-286`, `context.py:111-146`, `intelligence.py:501`):**
   - `decide_app_focus` calls `decide_proactive_opportunity`, which returns `None` when the LLM outputs `should_speak: false`. `decide_app_focus` treats `None` as failure and calls `context.reaction_for(signals.app, state=state)` (L284), which calls `intelligence.evaluate_proactive_opportunity` a *second* time (`context.py:121`), and if still `None`, emits a random canned `APP_REACTIONS` line (`context.py:139`).
2. **D6-BUG-2 (Incomplete `BrainSignals` & Missing Focus Restraint — `ui_reactions.py:470-483`, `character_brain.py:144`, `intelligence.py:469-473`):**
   - `ui_reactions.py:470-483` constructs `BrainSignals` without `in_meeting`, `muted`, `input_quiet_s`, `away`, `idle`, or `since_unprompted_s` — all stay permissive, letting background LLM calls fire during meetings, mute, rapid typing, and away states. `BrainSignals` lacks `chatter_ok` and `deep_focus` (`check_user_availability` never blocks `focus_mode == "coding"` or `situation.focus_state == "deep"`).
   - `intelligence.evaluate_proactive_opportunity` checks `focus_mode in ("fullscreen", "dnd", "meeting")` (`classify_focus` never emits `"dnd"` or `"meeting"`, and misses `"video"`, `"coding"`, `deep_focus`, `away`, `idle`, `input_quiet_s`), and uses a separate 60s `state.last_proactive_at` instead of `SpeechArbiter`'s 150s `AMBIENT_SPEECH_GAP_S`.
   - `decide_proactive_opportunity` is only called by `decide_app_focus` (not `meeting_ended`, `break_suggested`, `long_session`, `routine_phase_changed`, `build_failure`, `welcome_back`).
3. **D6-BUG-3 (`situation.py:55-63` & `context.py:638-657`):**
   - `situation._current(entries)` returns `(None, None, entry.ts)` as soon as it hits any `"segment"` entry (`"back from idle"`, `"screen unlocked"`, `"woke from sleep"`). Because `DesktopContext._poll_app` only publishes `app_focused` on app change, returning to the same app sets `situation.app = None` and `focus_state = "unknown"` (breaking `deep` focus).
   - `context.snapshot()` calls non-existent `state.agenda.availability()`, `state.journal.tail()`, and `state.journal.entries` — `availability`/`in_meeting`/`recent_journal` stay at stale defaults.
4. **D6-BUG-4 (Deep Focus Bypass & `SUPPORT_FOCUS` Lag — `speech_arbiter.py:123`, `daily_life.py:50`, `triggers.py:599`):**
   - `SpeechArbiter.hold_reason` only holds for `"user_focused"` if `signals.goal == "SUPPORT_FOCUS"`, not when `situation.focus_state == "deep"` directly; `DailyLifeScheduler.check` waits up to 4 min for the incumbent goal to expire.
   - `triggers.propose_logged` (used by `break_suggested` and `long_session` at urgency `0.6`) never checks `situation.focus_state == "deep"` or `proactive_guards_ok`.
5. **D6-BUG-5 (`DailyAnnouncer` & `SessionTracker` Timing Bugs — `daily.py:354-425`, `state.py:110`):**
   - `DailyAnnouncer.check()` (L421) triggers `evening_recap_due` on `bucket == "night"` (**23:00-05:59**!) instead of evening/late-evening, triggers `morning_briefing_due` only in `06:00-10:59`, and persists `_briefed_on`/`_recapped_on` at *proposal* time rather than *delivery* time.
   - `SessionTracker.tick()` (L369-380) increments `_ticks` while locked/away/OS-idle (triggering an immediate `break_suggested` on return from a 90-min lock), isn't persisted across restarts, and ignores `work_prefs.load().break_every_min`.
6. **D6-BUG-6 (Qt Thread-Safety Violation — `ui_emotion.py:198-227`, `ui_reactions.py:553-590`, `bubble.py:276`):**
   - `background_tick` runs on `"nikki-tick"` thread; `_on_check_on_user_tick` (`ui_emotion.py:220-227`) calls `_set_action`, `_face_cursor`, and `QTimer.singleShot` off the UI thread, and `routine_phase_changed` -> `_run_routine_simulation` (`ui_reactions.py:589`) runs on `"nikki-tick"` without `_post_to_ui`.
7. **D6-GAP-1 (Weekly Summary Completeness & `tidy_offer` — `insights.py:28-64`, `bubble.py:715`, `triggers.py:166, 463-471`, `llm.py`):**
   - `insights.rollup` / `weekly` omits `tough_days`, breaks taken, meetings attended, interviews practiced, water logged, and coding/app minutes; depends solely on `DigestStore` (empty for activity when `NIKKI_ACTIVITY_INSIGHTS=false`) instead of falling back to `SessionJournal` (14d).
   - Weekly review `AI_QUESTION` is broken (`D2-BUG-1`), and `weekly` highlights aren't exposed in `llm.build_context` for queries like `"how was my week?"`.
   - `tidy_offer` (`triggers.py:166`) is in `_TRIGGERS`, yet `triggers.build_context` (`L463-471`) never populates `tidy_folder` or `tidy_file_count` (dead trigger).

#### Detailed Step-by-Step Subtasks

- **D6.1 Unify Focus Restraint & Fix `BrainSignals` / `decide_app_focus` (`character_brain.py`, `ui_reactions.py`, `intelligence.py`, `speech_arbiter.py`, `context.py`)**
  1. Populate `in_meeting`, `muted`, `input_quiet_s`, `away`, `idle`, `since_unprompted_s`, `chatter_ok`, and `deep_focus` in `BrainSignals` from live state in `ui_reactions.py:_on_app_focused` (`L470-483`).
  2. Distinguish explicit LLM `should_speak: false` from LLM offline/error in `decide_proactive_opportunity` / `decide_app_focus` so intentional silence does **not** fall back to `context.reaction_for` / `APP_REACTIONS`.
  3. Add `deep_focus: bool` (from `situation.focus_state == "deep"`) to `SpeechSignals` and check it in `SpeechArbiter.hold_reason` (blocking `urgency < URGENT` unless `allow_during_focus`), and check `proactive_guards_ok` / `deep_focus` in `triggers.propose_logged`.
  4. Align `intelligence.evaluate_proactive_opportunity` focus checks with `classify_focus` (`fullscreen`, `video`, `coding` when not stuck, `deep_focus`, `away`, `idle`, `input_quiet_s < 2.5`).
  - **AC (D6.1):** Mocking LLM `{"should_speak": false}` in `decide_app_focus` returns `None` (no second LLM call, no canned `APP_REACTIONS`); `decide_app_focus` makes 0 LLM calls while `in_meeting`, `muted`, `away`, `mid_typing`, or `deep_focus`; `SpeechArbiter` holds non-urgent proposals immediately when `deep_focus=True`.

- **D6.2 Fix `situation._current` & `ContextSnapshot` (`situation.py`, `context.py`)**
  1. Update `situation._current` (`L55-63`) to handle `_RESUME` segment entries (`"back from idle"`, `"screen unlocked"`, `"woke from sleep"`) consistently with `activity.segments_from_journal`, preserving active `(app, project)`.
  2. Fix `context.snapshot()` (`L638-657`) to call `state.journal.recent(5)` and read `state.availability` / `state.meeting`.
  - **AC (D6.2):** After lock->unlock or idle->active in the same app, `situation.assess` retains `(app, project)` and `deep` focus state; `context.snapshot(state)` returns real `in_meeting`, `availability`, and `recent_journal` entries.

- **D6.3 Fix `DailyAnnouncer`, `SessionTracker` & Qt Thread Safety (`daily.py`, `ui_emotion.py`, `ui_reactions.py`, `state.py`)**
  1. Move `DailyAnnouncer` evening recap window (`L421`) to evening/late-evening (e.g. `hour >= 19`, before 23:00 sleep), allow morning briefing anytime before afternoon/evening (or first active window), and mark `_briefed_on`/`_recapped_on` on *delivery* (or re-propose if expired undelivered).
  2. Pause `SessionTracker.tick()` when `availability.away or availability.idle`, persist/clamp cleanly, and honor `work_prefs.load().break_every_min` when set.
  3. Marshal `_on_check_on_user_tick` (`ui_emotion.py:198-227`) and `_on_routine_phase_changed` (`ui_reactions.py:553-590`) UI/QTimer operations onto the Qt thread via `_post_to_ui`.
  - **AC (D6.3):** `DailyAnnouncer` fires `evening_recap_due` in evening hours (e.g. 20:00); `SessionTracker` does not advance while `away=True` or `idle=True`; `_on_check_on_user_tick` never mutates Qt widgets or `QTimer` off the UI thread.

- **D6.4 Enrich Weekly Reflection & Wire `tidy_offer` (`insights.py`, `triggers.py`, `commands.py`, `llm.py`)**
  1. Extend `insights.rollup` / `describe_weekly` / `report_lines` with `tough_days`, `breaks`, `meetings`, `interviews`, `water`, and `coding_minutes`, falling back to `SessionJournal` when `digests` are absent; feed a concise `weekly_highlights` line into `llm.build_context` on reflection/review queries.
  2. Implement `weekly_review` goal-action handling (`"keep"`, `"change"`, `"drop"`) in `_answer_ai_question` (or a dedicated thread kind), and populate `tidy_folder`/`tidy_file_count` in `triggers.build_context` (or remove dead `tidy_offer` if unconsented).
  - **AC (D6.4):** `insights.weekly` + `describe_weekly` accurately reports `tough_days`, `breaks`, and `coding_minutes` even when `NIKKI_ACTIVITY_INSIGHTS=false` (within 14d journal window), and answering `"keep"`/`"drop"` to Sunday's weekly review resolves the thread and updates/retains weekly goals.

#### Verification Commands (Day 6)
```powershell
.venv\Scripts\python.exe -m pytest tests/test_character_brain.py tests/test_app_focused_brain_wiring.py tests/test_speech_arbiter.py tests/test_orchestrator.py tests/test_agenda.py tests/test_agenda_wiring.py tests/test_context.py tests/test_situation.py tests/test_daily.py tests/test_daily_life.py tests/test_daily_life_tick_wiring.py tests/test_triggers.py tests/test_weekly_decide.py tests/test_what_did_i_do.py tests/test_day_recap.py tests/test_full_duplex_and_proactive_vision.py
```

---

### Day 7 (Fri Dec 18, 2026): Cross-Cutting Config, Routing, Hub Controls, Stability & Live Smoke Sign-Off

#### Goal & Why It Matters
Eliminate systemic configuration, routing, state-tier, and Hub sync discrepancies so live settings changes work immediately without restarts, ordinary conversation never gets hijacked into the tool planner, all docs match reality, the full test batch runs cleanly without process aborts, and the Windows live smoke checklist is verified end-to-end.

#### Concrete Bugs & Unwired Gaps Found
1. **Dead Meeting Guard in `bubble.py:556-558`:** `getattr(self.state, "speech_arbiter", None).is_meeting_active()` checks nonexistent symbols instead of `self.state.meeting` (and `proactive_guards_ok` / `focus_mode`).
2. **Import-Time Config Caching (`nikki/core/config.py:81, 105-163`):** Static imports of `OWNER_NAME`, `HOME_LOCATION`, `AI_TOOLS`, `AMBIENT_SPEECH_GAP_S`, `BREAK_INTERVAL_MIN`, `MIC_DEVICE`, etc. in `commands.py:28`, `llm.py:517`, `daily.py:57,285`, `special_days.py:23`, `speech_arbiter.py:24`, `character_brain.py:32`, and `voice_interrupt.py:353` ignore Hub saves until restart; `config.py:81` calls `load_dotenv(None)` when unfrozen.
3. **Routing Collisions (`goals.py:38-50`, `commands.py:1304-1333, 1461, 1538-1540`, `request_router.py:27, 207, 256-259`):**
   - `goals._ACTION_RE` hijacks conversational sentences containing `"time"`, `"tonight"`, `"remember"`, `"rain"`, `"focus"`, `"music"`, etc., routing them out of `_stream_ai_reply` into blocking `_plan_with_tools` (which also skips `reply_guard.clean` when `result.steps` is non-empty and hardcodes `"content"`/`"happy"`).
   - `request_router._REFERS_RE` (`:27`) omits `\bit\b` despite `:207` docstring; `request_router.decide` (`:256-259`) drops a turn to keyword fallback if `qwen2.5:7b-instruct` isn't warm yet.
4. **Broken Test, State-Machine Tier Gap & Batch Abort:**
   - `tests/test_contextual_actions.py::test_planner_stores_and_passes_browser_instance` (`:91-101`) fails (mocks `REGISTRY.dispatch` instead of `REGISTRY.match` + `_dispatch_matched`).
   - `ui_reactions.py:128` `_ambient_gate_open()` omits `chasing` and `petting` when calling `state_machine.effective_tier()`.
   - `ui_agenda.py:77-98` splits gate decision vs `trace.expect_reason` across two calls.
   - Combined 71-file pytest run aborts at 18%; missing `tests/test_social_cues.py`, meeting suppression test, live config propagation test, and `_REFERS_RE` `"it"` test.
5. **Hub Controls, `.env.example` & Stale Docs:**
   - Hub lacks Behavior Presets (`user_controls.py`), `NIKKI_THINKING_SOUNDS`, `NIKKI_PASSIVE_MEMORY`, `NIKKI_APP_AWARENESS`, `NIKKI_DUCK_WHILE_LISTENING`; `ui_app_window._on_toggle_mute` (`:808`) doesn't clear `focus_until` and drifts with `ui_menu.py:98`; `ui_app_window._on_save_profile` doesn't sync `semantic_memory`.
   - `.env.example:102-104` comments out `NIKKI_AI_FIRST=true` (actually `True` by default in `settings.py:45`) and hides 48 settings (`NIKKI_ACTION_CHECKS`, `NIKKI_SUGGESTIONS`, `NIKKI_STOP_HOTKEY`, `NIKKI_TOOLS_MODEL`, etc.).
   - Stale sections in `docs/CONVERSATION_VOICE_AUDIT.md`, `docs/NIKKI_TODO.md`, `docs/NIKKI_MASTER_PLAN.md`, `docs/CHARACTER.md:632-635`, and unchecked `docs/LIVE_SMOKE_CHECKLIST.md`.

#### Detailed Step-by-Step Subtasks

- **D7.1 Harden `bubble.py:556` Meeting & Focus Guard (`bubble.py`, `tests/test_question_listening.py`)**
  1. Replace `getattr(self.state, "speech_arbiter", ...).is_meeting_active()` in `_on_question_asked()` with `bool(getattr(self.state, "meeting", None))` plus `proactive_guards_ok` / `focus_mode in ("fullscreen", "video")`.
  2. Add regression test in `tests/test_question_listening.py`.
  - **AC (D7.1):** `question_asked` does NOT enqueue `answer_question` while `state.meeting` is set.

- **D7.2 Eliminate Stale Import-Time Config Reads (`config.py`, `settings.py`, `commands.py`, `llm.py`, `daily.py`, `special_days.py`, `speech_arbiter.py`, `character_brain.py`, `voice_interrupt.py`, `ui_app_window.py`)**
  1. Replace static module-level imports of mutable user settings (`OWNER_NAME`, `HOME_LOCATION`, `AI_TOOLS`, `AMBIENT_SPEECH_GAP_S`, `MIC_DEVICE`, `BREAK_INTERVAL_MIN`) in downstream modules with dynamic `settings` getters/helpers.
  2. Sync `ui_app_window._on_save_profile` with `semantic_memory`, and review `config.py:81` `load_dotenv(None)` behavior during test runs.
  - **AC (D7.2):** Unit test verifies changing `NIKKI_OWNER_NAME`, `NIKKI_AMBIENT_SPEECH_GAP_S`, or `NIKKI_MIC` via `settings.save()` takes effect immediately in `commands`, `llm`, `speech_arbiter`, and `voice_interrupt` without re-importing.

- **D7.3 Fix Conversational vs. Action Routing Collisions (`goals.py`, `commands.py`, `request_router.py`, `.env.example`)**
  1. Tighten `goals._ACTION_RE` (`:38-50`) — or separate `wants_tool()` from loose time/topic nouns (`time`, `tonight`, `tomorrow`, `remember`, `rain`, `focus`, `music`) in `commands._is_conversation()` — so natural chat streams via `_stream_ai_reply` with emotion JSON and the 2.5s thinking cue instead of blocking in `AIPlanner`.
  2. Add `\bit\b` to `request_router._REFERS_RE` (`:27`) to match its `:207` docstring; mitigate cold-cache `require_loaded` drops in `request_router.decide` (`:256-259`).
  3. Update `commands._plan_with_tools()` (`:1325`) to apply `reply_guard.clean` even when `result.steps` is non-empty and preserve/infer emotion rather than hardcoding `"content"`/`"happy"`.
  - **AC (D7.3):** Regression tests in `test_natural_conversation.py` and `test_request_router.py` confirm *"I don't have time tonight"*, *"I remember it rained"*, and *"play it again"* route cleanly; `.env.example:102` accurately reflects `NIKKI_AI_FIRST=true` default.

- **D7.4 Fix Broken Test, State-Machine Tier Gap & Cross-Suite Stability (`tests/test_contextual_actions.py`, `ui_reactions.py`, `ui_agenda.py`, `tests/test_social_cues.py`)**
  1. Update `tests/test_contextual_actions.py:98-101` to match `planner.py:1233-1261` (`REGISTRY.match` + `_dispatch_matched`) so `test_contextual_actions.py` passes 100%.
  2. Pass `chasing` and `petting` to `state_machine.effective_tier()` in `ui_reactions.py:128` `_ambient_gate_open()`, and consolidate `ui_agenda.py:77-98` single-pass `SpeechArbiter` evaluation/trace.
  3. Add `tests/test_social_cues.py` and isolate/fix the Qt/thread/state teardown leak causing the combined 71-file batch abort at 18% (and inspect the 3 early `test_agent_*` failures).
  - **AC (D7.4):** Combined 71-file conversation/voice/companion/routing/hub pytest command completes in a single process with 0 failures and 0 process aborts.

- **D7.5 Hub Settings, Live Companion Toggles, `.env.example` & Docs Sync (`ui_hub_*.py`, `ui_app_window.py`, `ui_menu.py`, `.env.example`, `docs/*`)**
  1. Surface Behavior Presets (`user_controls`), `NIKKI_THINKING_SOUNDS`, `NIKKI_PASSIVE_MEMORY`, `NIKKI_APP_AWARENESS`, and `NIKKI_DUCK_WHILE_LISTENING` in Hub Settings/Chat; unify mute toggle (`ui_app_window._on_toggle_mute` clears `focus_until` and syncs bubble menu checkbox).
  2. Document hidden settings (`NIKKI_ACTION_CHECKS`, `NIKKI_SUGGESTIONS`, `NIKKI_STOP_HOTKEY`, `NIKKI_TOOLS_MODEL`, etc.) in `.env.example`; update stale notes in `docs/NIKKI_TODO.md`, `docs/CONVERSATION_VOICE_AUDIT.md`, `docs/NIKKI_MASTER_PLAN.md`, and `docs/CHARACTER.md:632-635`.
  3. Execute `docs/LIVE_SMOKE_CHECKLIST.md` steps 1–23 on Windows with `NIKKI_DEBUG=true` and record results.
  - **AC (D7.5):** `test_hub_audit_and_runtime.py`, `test_settings_persist.py`, `test_app_window.py`, and `test_settings.py` pass; all 23 live smoke checklist items verified and signed off on Windows.

#### Verification Commands (Day 7 & Final Sign-Off)
```powershell
# 1. Core 15 + Cross-cutting 9 + Contextual Actions fix
.venv\Scripts\python.exe -m pytest tests/test_e2e_conversation_voice.py tests/test_natural_conversation.py tests/test_caring_companion.py tests/test_companion_talk.py tests/test_conversation.py tests/test_conversation_voice_upgrade.py tests/test_dialogue_quality.py tests/test_dialogue_quality_wiring.py tests/test_voice_delivery.py tests/test_voice_interrupt.py tests/test_lip_sync.py tests/test_interrupt_resume.py tests/test_relationship_memory.py tests/test_episodic_memory.py tests/test_commands_memory.py tests/test_settings.py tests/test_request_router.py tests/test_typed_cut_in.py tests/test_thinking_sound.py tests/test_speech_arbiter.py tests/test_state_machine.py tests/test_avatar_3d.py tests/test_dev_tools_server.py tests/test_props_3d.py tests/test_contextual_actions.py tests/test_question_listening.py tests/test_social_cues.py

# 2. Hub, Settings Persistence & App Window
.venv\Scripts\python.exe -m pytest tests/test_hub_audit_and_runtime.py tests/test_hub_help.py tests/test_hub_menu_pages.py tests/test_hub_polish.py tests/test_hub_routing.py tests/test_hub_shell.py tests/test_settings_persist.py tests/test_app_window.py tests/test_menu_structure.py tests/test_user_controls.py

# 3. Single-process combined 71-file stability check (must finish with 0 failures and 0 aborts)
```
- **Live Windows Verification (`NIKKI_DEBUG=true`):** Run `docs/LIVE_SMOKE_CHECKLIST.md` steps 1–23 end-to-end (cold start, mic clarity retry, barge-in mid-reply, meeting mute suppression, CloneX/Anime/Robot lip-sync, Hinglish emotional turn, Hub live toggles, and first-chat-of-day continuity).
