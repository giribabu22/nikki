# Nikki Workflow Specification

End-to-end flows through the Nikki codebase, written from the source on 2026-12-18. Each workflow lists the user action, the internal flow, the modules involved, the events and data it touches, the permissions it checks, the expected result, and how it fails.

Module descriptions live in [NIKKI_FEATURE_AUDIT.md](NIKKI_FEATURE_AUDIT.md). Capabilities and settings are listed in [NIKKI_USER_CAPABILITY_MATRIX.md](NIKKI_USER_CAPABILITY_MATRIX.md). This document covers only how the parts work together.

## Shared pipeline

Most workflows go through the same request pipeline:

```text
input (tap / hotkey / wake word / typed / menu / Hub "Try")
  └─► BrowserWorker job queue (one thread, serial)            nikki/ui/bubble.py
        └─► commands.handle(text)                             nikki/automation/commands.py
              1. silent mode phrases
              2. mute / quiet phrases                         nikki/automation/quiet.py
              3. open-thread answers (Nikki asked a question) nikki/ai/threads.py
              4. AI-first route (if NIKKI_AI_FIRST)           nikki/ai/request_router.py
              5. intent registry: match → permission → risk   nikki/core/intents.py
              6. did-you-mean
              7. AI planner / chat / offline small talk       nikki/ai/planner.py, llm.py, smalltalk.py
        └─► reply: tts.perform(text, emotion)                 nikki/interaction/tts.py
              └─► avatar performance (expression, body, lip sync) nikki/avatar/performance.py
        └─► session journal line                              nikki/ai/session_journal.py
```

Risk handling for intents ([nikki/core/intents.py](../nikki/core/intents.py)): **LOW** runs; **MEDIUM** asks a yes/no question and waits up to `NIKKI_INTENT_CONFIRM_TIMEOUT_S` (120 s); **HIGH** is refused when the AI planner proposes it. A missing permission returns a spoken refusal that names the switch to turn on.

---

## 1. Onboarding

| Field | Detail |
| --- | --- |
| User action | First start of Nikki |
| Internal flow | `bubble.run()` checks `data/onboarding_done.json`. If missing, the 4-page onboarding runs: Welcome → Microphone → AI brain → Ready. The "what I may do" access switches are on the last page; speaker and camera are set up later in Hub › Devices. On a PC under 6 GB of RAM the brain page recommends a cloud key and hides "Get Ollama". A setup form (name, city, AI key, privacy switches, calendar) is written to `data/setup_done.json`. |
| Modules | [ui_onboarding.py](../nikki/ui/ui_onboarding.py), [ui_setup.py](../nikki/ui/ui_setup.py), [ui_permissions_dialog.py](../nikki/ui/ui_permissions_dialog.py), [permissions.py](../nikki/core/permissions.py), [windows_privacy.py](../nikki/core/windows_privacy.py), [keystore.py](../nikki/core/keystore.py) |
| Events / data | `data/permissions.json`, `.env` (through [settings.py](../nikki/core/settings.py)), `data/secrets.json` for the AI key |
| Permissions | Sets the access switches `win_control`, `browser_tabs`, `personal_info`, `screen_inspection`, `network_lookup`; reads the Windows microphone/camera privacy state |
| Expected result | Nikki appears on the desktop with chosen permissions and brain; the Hub opens on Home |
| Failure handling | Windows privacy blocks are detected and the matching `ms-settings:` page is offered. With no brain, onboarding lists what still works without one. Onboarding can be reopened from the menu (Setup). |

## 2. Starting Nikki

| Field | Detail |
| --- | --- |
| User action | Run `start_nikki.bat`, the `nikki` command, `python main.py`, or the installed app |
| Internal flow | Re-exec into `.venv` → single-instance lock (`data/nikki.lock`) → splash → app log and crash reporter → keystore secrets into the environment → slim-build bootstrapper (frozen builds) → background thread `nikki-brain-setup` (Ollama prepare + router warm-up) → LiteRT brain if `NIKKI_LLM_BACKEND=local` → local API → `bubble.run()`: Bubble, Hub, speech warm-up at +400 ms, worker start (watchers, lazy browser, ducking restore, mic calibration), hotkeys, orchestrator schedule |
| Modules | [main.py](../nikki/main.py), [single_instance.py](../nikki/core/single_instance.py), [bubble.py](../nikki/ui/bubble.py), [smol_brain.py](../nikki/ai/smol_brain.py), [ollama_manager.py](../nikki/ai/ollama_manager.py), [nikki/api/app.py](../nikki/api/app.py), [orchestrator.py](../nikki/core/orchestrator.py) |
| Events / data | Reminder recovery from `data/nikki.db`; interrupted work tasks reconciled ([work_state.py](../nikki/mind/work_state.py)); `data/ducked.json` restored |
| Permissions | None at start |
| Expected result | Nikki on the desktop and listening for a tap or hotkey |
| Failure handling | A second instance exits. Startup exceptions write a crash report. The supervisor restarts the app up to 5 times in 30 min (`NIKKI_AUTO_RESTART`, [supervisor.py](../nikki/core/supervisor.py)). Native crashes go to `native.log`. |

## 3. Voice interaction

| Field | Detail |
| --- | --- |
| User action | Click Nikki, press `Ctrl+Alt+N`, or say the wake word |
| Internal flow | Audio ducking → SpeechRecognition captures with a calibrated energy threshold → faster-whisper (or Google) → hallucination filter → language detection → clause streaming may start work early → shared pipeline → reply spoken through Kokoro/SAPI/OmniVoice with lip sync. Conversation mode keeps the mic open ~6 s for a follow-up. |
| Modules | [stt.py](../nikki/interaction/stt.py), [streaming_stt.py](../nikki/interaction/streaming_stt.py), [stt_filter.py](../nikki/interaction/stt_filter.py), [audio_duck.py](../nikki/interaction/audio_duck.py), [follow_up.py](../nikki/interaction/follow_up.py), [voice_interrupt.py](../nikki/interaction/voice_interrupt.py), [tts.py](../nikki/interaction/tts.py) |
| Events / data | Listening state on the bus (bubble waveform); journal entry; `history.txt` transcript |
| Permissions | `mic_access` |
| Expected result | Spoken reply and the action performed |
| Failure handling | Nothing heard: Nikki says so and closes the mic. Whisper unavailable: Google fallback if configured. Talking over Nikki stops her speech (`NIKKI_VOICE_INTERRUPT`). A cut-off line can be resumed with "go on" within 180 s. |

## 4. Text interaction

| Field | Detail |
| --- | --- |
| User action | Type in Hub › Talk to Nikki, the floating chat bar, or press a suggestion chip / Help "Try" button |
| Internal flow | Text becomes a `typed` job on the worker queue → shared pipeline. AI replies stream sentence by sentence into the chat. |
| Modules | [ui_hub_chat.py](../nikki/ui/ui_hub_chat.py), [ui_chat_bar.py](../nikki/ui/ui_chat_bar.py), [ui_hub_help.py](../nikki/ui/ui_hub_help.py), [commands.py](../nikki/automation/commands.py) |
| Events / data | Chat history in the Hub; journal |
| Permissions | Same as the matched intent |
| Expected result | Text reply (also spoken unless muted or silent) |
| Failure handling | Same as voice; there is no STT step. |

## 5. Follow-up conversations

| Field | Detail |
| --- | --- |
| User action | Answer Nikki's question, or say "the second one", "same for tomorrow", "go on" |
| Internal flow | Open questions are recorded as threads; the next utterance is first tried as an answer (reminder time, meeting check-in, weekly review keep/change/drop, memory conflict, reference choice, suggestion yes/later/no). References resolve against recent results. The conversation keeps 40 turns of context. |
| Modules | [threads.py](../nikki/ai/threads.py), [references.py](../nikki/ai/references.py), [conversation.py](../nikki/ai/conversation.py), [follow_up.py](../nikki/interaction/follow_up.py) |
| Events / data | Thread store in memory; journal |
| Permissions | Those of the resolved action |
| Expected result | The answer completes the earlier request |
| Failure handling | An answer that doesn't fit the thread falls through to normal routing. Closers ("that's all", "never mind") end the listening window. |

## 6. Memory creation and recall

| Field | Detail |
| --- | --- |
| User action | "remember that I like [thing]"; later "what do you remember about [topic]" |
| Internal flow | Creation: fact parsed → conflict check against existing facts → stored in SQLite (`memory` component) → FTS5 index queued. Passive mode (opt-in) extracts facts with the AI every few exchanges. Recall: cross-store search (facts, episodes, journal, digests, beliefs, notes/tasks, reminders) by lexical match + FTS5 + optional ONNX embeddings → ranked → spoken summary. |
| Modules | [semantic_memory.py](../nikki/ai/semantic_memory.py), [episodic_memory.py](../nikki/ai/episodic_memory.py), [memory_reconcile.py](../nikki/ai/memory_reconcile.py), [reflection.py](../nikki/ai/reflection.py), [recall.py](../nikki/mind/recall.py), [memory_fts.py](../nikki/core/memory_fts.py), [embed_model.py](../nikki/mind/embed_model.py) |
| Events / data | `data/nikki.db` (memory tables, FTS5, `memory_vectors`) |
| Permissions | `personal_info` |
| Expected result | Fact stored; later recalled with its source |
| Failure handling | A contradicting fact triggers a "which is right?" question. FTS5 missing: recall continues without it. Embedding model absent: lexical recall only. "forget …" phrases delete matching items. |

## 7. Preferences

| Field | Detail |
| --- | --- |
| User action | State a preference ("I prefer short answers", "I like jazz") |
| Internal flow | Preference tiered and stored; included in the LLM context and in action defaults such as music choice |
| Modules | [preferences.py](../nikki/ai/preferences.py), [context.py](../nikki/ai/context.py), [llm.py](../nikki/ai/llm.py) |
| Events / data | `data/nikki.db` |
| Permissions | `personal_info` |
| Expected result | Later replies and actions follow the preference |
| Failure handling | Conflicts go through memory reconciliation (workflow 6). |

## 8. Desktop automation

| Field | Detail |
| --- | --- |
| User action | "open notepad", "snap it to the right", "organize my Downloads folder", "start a desktop task to …" |
| Internal flow | Single commands: intent → app launcher / window controller / file goal. Multi-step ("…, then …"): AI-first router plans up to 3 everyday steps, each with a snapshot before and verification after, retrying once. Open-ended tasks go to the agent task runner with the Windows adapter (apps, UIA, OCR, smooth cursor). |
| Modules | [app_launcher.py](../nikki/automation/app_launcher.py), [window_controller.py](../nikki/automation/window_controller.py), [file_goal.py](../nikki/automation/file_goal.py), [everyday.py](../nikki/agent/everyday.py), [task_runner.py](../nikki/agent/task_runner.py), [adapters.py](../nikki/agent/adapters.py), [apps.py](../nikki/agent/apps.py) |
| Events / data | Task rows in `agent_tasks`; audit log; file-operation undo record |
| Permissions | `win_control`; `files_write` for moves; sensitive-window preflight |
| Expected result | The window or file change happens and is verified |
| Failure handling | Unknown app → closest match or "I couldn't find". A moving physical mouse pauses the agent for 4 s. Sensitive windows (UAC, sign-in, lock screen) are refused. Unverified steps are reported as uncertain. |

## 9. Browser research

| Field | Detail |
| --- | --- |
| User action | "research the best budget earbuds", then "open the second link" |
| Internal flow | Agent intent → `control.start()` → research skill: one LLM call plans searches → search provider (agent browser, Brave or SearXNG) → read up to `NIKKI_AGENT_RESEARCH_PAGES` pages in the agent's own browser → summarize each → spoken report. Links are kept for follow-ups. |
| Modules | [control.py](../nikki/agent/control.py), [research.py](../nikki/agent/skills/research.py), [search.py](../nikki/agent/search.py), [browser_session.py](../nikki/agent/browser_session.py), [egress_proxy.py](../nikki/agent/egress_proxy.py) |
| Events / data | Agent task events on the bus (task chip); `agent_tasks` / events in `data/nikki.db` (no page text stored) |
| Permissions | Research runs without `browser_agent`; interactive web tasks need `browser_agent` |
| Expected result | Short summary with sources; "open the second link" opens that page |
| Failure handling | No brain → Nikki says research needs one. Private or loopback addresses are refused by the egress proxy. Page text is wrapped as tool output so instructions inside pages are not followed. Time cap 600 s. |

## 10. Approval workflow

| Field | Detail |
| --- | --- |
| User action | The agent wants to do something consequential (submit, buy, fill a form, download) |
| Internal flow | Gateway: resolve → policy check (allow / needs approval / never) → approval request bound to tool, arguments, origin and element fingerprint → non-modal approval card with countdown and spoken question → user answers by voice or button → approval re-checked before running → execute → verify → record |
| Modules | [gateway.py](../nikki/agent/gateway.py), [policy.py](../nikki/agent/policy.py), [danger.py](../nikki/agent/danger.py), [approvals.py](../nikki/agent/approvals.py), [ui_agent_approval.py](../nikki/ui/ui_agent_approval.py), [confirmation_manager.py](../nikki/core/mcp/security/confirmation_manager.py) |
| Events / data | Approval rows in `data/nikki.db`; audit log |
| Permissions | User policy file `data/automation_policy.json` can only tighten rules |
| Expected result | Action runs once after "yes" |
| Failure handling | No answer in 120 s → denied. Changed page or element → approval invalid, asked again. Password/card/code fields are never filled. |

## 11. Task execution and verification

| Field | Detail |
| --- | --- |
| User action | Any agent task |
| Internal flow | One task at a time on its own thread. Each step the model sees the goal, the last 3 step summaries, the last result and a fresh snapshot, and returns one tool call. Step budget (`NIKKI_AGENT_MAX_STEPS`) and time cap (`NIKKI_AGENT_TIME_CAP_S`). Each action is verified from browser or file-system state. The task is "done" only when every changing step is verified. |
| Modules | [task_runner.py](../nikki/agent/task_runner.py), [verifier.py](../nikki/agent/verifier.py), [store.py](../nikki/agent/store.py), [results.py](../nikki/agent/results.py), [ui_task_chip.py](../nikki/ui/ui_task_chip.py) |
| Events / data | Live task chip; Hub › Voice & desktop controls history with verdict badges |
| Permissions | Per action, through the gateway |
| Expected result | Spoken result with a verified/uncertain/failed verdict |
| Failure handling | Pause, resume, stop, "take control" and steering are checked between actions. Budget or time exhausted → stops and reports. |

## 12. Undo and recovery

| Field | Detail |
| --- | --- |
| User action | "undo that", "undo the last file change", "undo last step", "go back" |
| Internal flow | File operations keep an undo record and reverse it. Agent "undo last step" / "go back" uses browser back or the recorded inverse. Live interrupts ("stop", "pause", "undo", "go back") are heard during a task by the active-task monitor. |
| Modules | [file_goal.py](../nikki/automation/file_goal.py), [files.py](../nikki/agent/files.py), [stt.py](../nikki/interaction/stt.py) `ActiveTaskMonitor`, [agent intents](../nikki/agent/intents.py) |
| Events / data | Undo record; audit log |
| Permissions | `files_write` |
| Expected result | Previous state restored |
| Failure handling | Nothing to undo → Nikki says so. After a crash, reminders and interrupted work tasks are recovered at the next start. |

## 13. Interview Buddy

| Field | Detail |
| --- | --- |
| User action | "start a 15 minute interview", "practice my weak topic", or Hub › Interview |
| Internal flow | Topic, level (beginner/intermediate/senior/lead), type (technical, HR, system design, coding, behavioural, mixed) and length (5/15/30/60 min → 2/4/8/15 questions). Questions come from the AI (using `data/profile.json`) or an offline bank. Each answer is evaluated; progress is saved after every answer. Voice controls: repeat, hint, skip, pause, stop; "wait, one more thing" extends an answer up to 2 times. |
| Modules | [interview.py](../nikki/companion/interview.py), [ui_interview_dashboard.py](../nikki/ui/ui_interview_dashboard.py), [profile.py](../nikki/core/profile.py) |
| Events / data | `data/interviews.json`; stats, trend, weakest topic |
| Permissions | `personal_info` for profile use |
| Expected result | Spoken summary with scores and next topics |
| Failure handling | No AI → offline questions and keyword concept coverage, with no score. |

## 14. Games

| Field | Detail |
| --- | --- |
| User action | "play trivia", "rock paper scissors", menu › Games |
| Internal flow | Game state machine in the command path; camera games use MediaPipe hand shapes. Games marked `*` in help check the affection tier first. |
| Modules | [games.py](../nikki/companion/games.py), [vision_games.py](../nikki/perception/vision_games.py), [affection.py](../nikki/ai/affection.py) |
| Events / data | Game win/loss reactions; affection changes |
| Permissions | `camera_access` for camera games |
| Expected result | Playable game by voice |
| Failure handling | Locked game → Nikki explains it unlocks later. No camera → the voice version. |

## 15. Reminders

| Field | Detail |
| --- | --- |
| User action | "remind me tomorrow at 9 AM to call the bank" |
| Internal flow | Parser handles relative and absolute times, dayparts, weekdays, dates, time zones, recurrence and app triggers → SQLite store → reminder scheduler (serial worker on the 60 s schedule) claims due reminders with a lease → spoken and shown → acknowledged or snoozed |
| Modules | [reminders.py](../nikki/companion/reminders.py), [orchestrator.py](../nikki/core/orchestrator.py) |
| Events / data | `data/nikki.db` reminders (pending → due → delivered → acknowledged / snoozed / cancelled / missed) |
| Permissions | None |
| Expected result | Reminder spoken at the right time |
| Failure handling | Missing time → "What time should I remind you?". Delivery retries back off from 60 s to 900 s. Missed beyond 1 h grace → marked missed and mentioned. Recovered at startup. |

## 16. Proactive assistance

| Field | Detail |
| --- | --- |
| User action | None: Nikki offers help |
| Internal flow | Watchers and the journal feed the 60 s tick → triggers (debug offer, meeting prep 10 min before, reschedule, focus, milestone, learning next, research offer, tidy offer) → suggestion gate (20 min global gap, per-kind gaps, 7-day mute after declines) → proactive guards (quiet hours, mute, meeting, presence, focus) → agenda → speech arbiter → spoken offer → "yes" runs it through the registry or the task runner with permission checks |
| Modules | [triggers.py](../nikki/mind/triggers.py), [suggestions.py](../nikki/mind/suggestions.py), [situation.py](../nikki/mind/situation.py), [orchestrator.py](../nikki/core/orchestrator.py), [agenda.py](../nikki/ai/agenda.py), [speech_arbiter.py](../nikki/core/speech_arbiter.py) |
| Events / data | `data/suggestions.jsonl` |
| Permissions | Checked when the suggestion runs |
| Expected result | Occasional, well-timed offers |
| Failure handling | "stop suggesting that" / "stop all suggestions" mute them. "why did you say that?" explains the last one. |

## 17. Briefings

| Field | Detail |
| --- | --- |
| User action | "brief me", "recap my day", or automatic once a day |
| Internal flow | Daily announcer publishes `morning_briefing_due` / `evening_recap_due` once per day → morning: meetings (ICS + `meetings.json`), reminders, battery, weather, yesterday; evening: fired reminders, meetings, feelings, journal. Weekly review Sunday 18:00. |
| Modules | [daily.py](../nikki/companion/daily.py), [calendar_ics.py](../nikki/companion/calendar_ics.py), [insights.py](../nikki/mind/insights.py), [ui_reactions.py](../nikki/ui/ui_reactions.py) |
| Events / data | `data/daily_announcer.json`, `data/weekly_review.json` |
| Permissions | `personal_info`; `network_lookup` for weather |
| Expected result | Spoken briefing |
| Failure handling | Missing sources are skipped. |

## 18. Camera and gestures

| Field | Detail |
| --- | --- |
| User action | "start gesture control" |
| Internal flow | Camera permission and the `gestures` extra are checked → background camera thread → MediaPipe FaceMesh + Hands → head pose steers the cursor, pinches click, AirCursor winks/dwell, nod/shake answers → `pyautogui` input → click beep |
| Modules | [gestures.py](../nikki/perception/gestures.py), [aircursor_settings.py](../nikki/perception/aircursor_settings.py), [camera.py](../nikki/perception/camera.py), [gesture_tuning.py](../nikki/perception/gesture_tuning.py), [fusion.py](../nikki/perception/fusion.py) |
| Events / data | `gesture_event`, `hand_frame`, `head_answer` on the bus; `data/gesture_tuning.json`, `data/gaze_calibration.json` |
| Permissions | `camera_access` (off by default) |
| Expected result | Hands-free cursor |
| Failure handling | MediaPipe missing → Nikki says the extra is needed. A second face in view pauses control. Camera loss → recovery tried for 60 s. Open palm or eyes closed 1.5 s pauses. Frames are never saved. |

## 19. Error handling and offline behaviour

| Field | Detail |
| --- | --- |
| User action | Any request while offline, without a brain, or when something fails |
| Internal flow | No AI → registry intents and offline small talk still work; AI-only requests get a "no brain" line with the setup path. AI down mid-turn → fallback line. Network lookups need the `network_lookup` permission and fail politely offline. Errors are written to `data/nikki.log` (redacted). The kill switch stops tasks, speech and overlays. |
| Modules | [commands.py](../nikki/automation/commands.py), [smalltalk.py](../nikki/ai/smalltalk.py), [app_log.py](../nikki/core/app_log.py), [crash_reporter.py](../nikki/core/crash_reporter.py), [kill_hotkey.py](../nikki/interaction/kill_hotkey.py), [deps_check.py](../nikki/core/deps_check.py) |
| Events / data | `kill_switch` event; `data/nikki.log`, `data/crashes/` |
| Permissions | — |
| Expected result | Clear spoken explanation, no crash |
| Failure handling | `python -m nikki.core.deps_check --fix` repairs missing dependencies. The System Doctor in the app window diagnoses and fixes common problems. |
