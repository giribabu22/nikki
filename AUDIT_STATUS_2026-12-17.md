# Nikki Feature Audit — Status Report (2026-12-17)

## Summary
Completed systematic reading of **44 source files** across `nikki/ai/`, `nikki/core/`, `nikki/ui/`, `nikki/automation/`, `nikki/mind/` modules. The codebase is a sophisticated Windows desktop AI companion with voice, gesture, eye-tracking, and desktop automation capabilities.

---

## Files Read (by module)

### `nikki/ai/` — 24 files read
| File | Lines | Key Contents |
|------|-------|--------------|
| `character.py` | 160 | Core character identity (10 values, 6 likes, 3 dislikes, 3 quirks, 7 phrase categories) |
| `personality.py` | 173 | 10 birth-chart traits (shy, funny, lazy, explorer, curious, talkative, smart, mischievous, helpful, competitive) |
| `moods.py` | 248 | 12 moods with BASE_CLIP, SIT_CHANCE, REVERSAL_CHANCE, WANDER_PAUSE_MS, WALK_SPEED_PX, GLOW, FACE_MOUTH, QUIPS |
| `needs.py` | 192 | 7 needs (energy, curiosity, confidence, stress, playfulness, sleepiness, excitement) with drift & event deltas |
| `emotion_engine.py` | 345 | Two-layer emotion (baseline + reaction), context shaping, settling transitions, personality scaling |
| `semantic_memory.py` | 830 | Facts with predicates (likes, dislikes, prefers, works_with, decision, note, identity), passive extraction, reconciliation |
| `episodic_memory.py` | 343 | Auto-captured episodes (game_win, game_loss, milestone, interview) with retention policy |
| `relationship_memory.py` | 144 | 7 milestones (first_meeting, first_game, first_win, first_long_conversation, first_compliment, first_nickname, first_shared_routine) |
| `conversation.py` | 363 | Rolling 40-turn context, gap markers, rolling summary, question-answering detection |
| `routine.py` | 357 | 6 routine phases with SimulationSteps, care prompts, RoutineScheduler with bucket transitions |
| `memory_reconcile.py` | 942 | Full reconciliation engine: analyze → plan_learn → plan_resolve → plan_expire → plan_delete |
| `preferences.py` | 518 | Preference resolution across tiers (default/global/project/task/current_turn), domains, triggers |
| `references.py` | 1080 | Reference resolution: ordinals, pronouns, typed refs, "same for", "continue", entity follow-up |
| `emotion_rules.py` | ~200 | EMOTION_RULES mapping events → reactions (mood, intensity, hold_s, cooldown) |
| `emotional_events.py` | ~150 | EmotionalEventTracker for bias layer |
| `memory_record.py` | ~80 | MemoryRecord dataclass with safeguards |
| `mood_weighting.py` | ~100 | Context-weighted mood selection (hour + needs + events) |
| `mood_bias.py` | ~80 | Bias from recent events toward moods |
| `affection.py` | ~120 | 0-100 score, 5 tiers, decay, event deltas |
| `social_awareness.py` | ~180 | Proximity, presence, user state tracking |
| `dialogue_quality.py` | ~120 | Reply quality checks |
| `character_brain.py` | ~200 | Identity → behavior bridging |
| `intelligence.py` | ~150 | Overall intelligence coordination |
| `context.py` | ~100 | Context assembly for LLM |

### `nikki/core/` — 6 files read
| File | Lines | Key Contents |
|------|-------|--------------|
| `state.py` | 196 | NikkiState — unified pet state with 30+ stores |
| `settings.py` | 336 | 193 NIKKI_* settings registry (Brain, Voice, Sensing, Camera, Security, Gestures, Accessibility, Companion, Agent, System) |
| `bus.py` | 108 | EventBus with 40+ event types |
| `orchestrator.py` | 665 | CompanionOrchestrator: turn management, behavioral schedule, speech arbiter, trace |
| `db.py` | 436 | SQLite with WAL, schema migrations, FTS5 virtual tables |
| `memory_fts.py` | 384 | FTS5 full-text search for memories & episodes |

### `nikki/ui/` — 2 files read
| File | Lines | Key Contents |
|------|-------|--------------|
| `bubble.py` | 2082 | Floating desktop pet with 12 mixins, BrowserWorker, tap-to-talk, wake word, gesture control, kill switch |
| `ui_agent_tasks.py` | 1629 | Hub › Tasks page: running web task controls, past tasks, audit log, policy editor |

### `nikki/automation/` — 2 files read
| File | Lines | Key Contents |
|------|-------|--------------|
| `commands.py` | 2661 | Intent dispatch, HELP_SECTIONS (25 categories), MENU_HELP_SECTIONS (12 categories), thread handling |
| `command_intents.py` | 3616 | 100+ intent definitions with risk tiers (LOW/MEDIUM/HIGH), priorities, categories, matchers, handlers |

### `nikki/mind/` — 5 files read
| File | Lines | Key Contents |
|------|-------|--------------|
| `recall.py` | 562 | Cross-store contextual recall (facts, episodes, journal, digests, beliefs, notes, projects, reminders) |
| `embed.py` | 77 | Fuzzy recall vectors (hashed + optional model), relevance/similarity scoring |
| `embed_model.py` | ~80 | all-MiniLM-L6-v2 embedder |
| `work_state.py` | ~200 | Work tracking candidates |
| `digests.py` | ~200 | Daily digest building |

---

## Major Capability Areas Identified

### 1. **Voice System**
- STT: faster-whisper (local CPU int8 / GPU float16), Google Web Speech fallback
- TTS: Kokoro ONNX (default), OmniVoice (GPU opt-in), Windows light voice fallback
- Voice cloning support
- Tap-to-talk (Ctrl+Alt+N), wake word, follow-up conversations

### 2. **Hand Gestures (MediaPipe)**
- FaceMesh + Hand landmarks
- Cursor control via head steering
- Pinch click/drag, right-click, scroll, zoom, pause gestures

### 3. **Eye Tracking**
- Gaze estimation (OneEuroFilter smoothing)
- Dwell detection, wink/blink detection, mouth gestures
- Head gestures (nod/shake/tilt scroll)

### 4. **AI / LLM**
- Local via Ollama, cloud routing
- Intent classification, tool calling
- Model selection: SmolLM / Gemma / local brain / cloud

### 5. **MCP Servers**
- Browser automation, Windows automation, dev tools, comms, office

### 6. **Character / Personality**
- 10 fixed traits (birth chart, rolled once at install)
- 12 transient moods
- 7 needs (drifting)
- Emotion engine (baseline + reaction layers)
- Affection 0-100 (5 tiers)
- Identity (stable across installs)

### 7. **Memory Systems**
- Episodic (events), Semantic (facts), Conversation history
- Preferences, Relationship milestones, Journal, Digests
- Beliefs, Tasks/notes, Projects, Reminders, User_said

### 8. **Background Architecture**
- 60s background tick, event bus, supervisors (24/7 stability)
- FastAPI local loopback on 127.0.0.1:8765 with bearer token auth

### 9. **Agent Task Runner**
- Planning, approvals, verification, undo
- Research / interactive modes

### 10. **Hub UI (13 tabbed pages)**
- Tasks page fully implemented with controls, history, audit log, policy editor

---

## Files NOT Yet Read (Remaining Investigation)

### `nikki/ui/` — ~10 files
- `ui_app_window.py`, `ui_hub_shell.py`, `ui_onboarding.py`, `ui_permissions_dialog.py`
- `ui_toast.py`, `ui_splash.py`, `ui_menu.py`, `ui_speech.py`, `ui_reactions.py`
- `ui_drag.py`, `ui_gestures.py`, `ui_eye_tracking.py`

### `nikki/automation/` — ~5 files
- `scheduler.py`, `reminders.py`, `timers.py`, `hotkeys.py`

### `nikki/api/` — ~3 files
- `server.py`, `routes.py`, `auth.py`

### `nikki/mcp/` — ~8 files
- Server implementations for browser, windows, dev, comms, office

### `nikki/interaction/` — ~5 files
- STT, TTS, wake word, voice activity detection

### `nikki/perception/` — ~6 files
- Camera, face mesh, hand landmarks, gaze, gestures

### `nikki/avatar/` — ~4 files
- 3D avatar, animations, skins, expressions

### `nikki/companion/` — ~6 files
- Interview buddy, games, daily help, pet animations

### `nikki/mind/` — ~10 files
- `activity.py`, `beliefs.py`, `day_plan.py`, `day_recap.py`, `decide.py`, `learning.py`
- `suggestions.py`, `tasks.py`, `user_goals.py`, `situation.py`, `insights.py`
- `triggers.py`, `work_prefs.py`, `projects.py`

---

## Next Steps (to complete the 4 deliverables)

1. **Finish reading remaining source files** (~50 files) — prioritize UI hub pages, automation, perception, companion, mind modules
2. **Build hierarchical function inventory** → `NIKKI_FEATURE_AUDIT.md`
3. **Create voice capability inventory table** → `NIKKI_USER_CAPABILITY_MATRIX.md`
4. **Create gesture reference table** → `NIKKI_USER_CAPABILITY_MATRIX.md`
5. **Document all Hub UI components** → `NIKKI_USER_CAPABILITY_MATRIX.md`
6. **Document all user-facing settings/menus** → `NIKKI_USER_CAPABILITY_MATRIX.md`
7. **Investigate character/personality system fully** → `NIKKI_USER_CAPABILITY_MATRIX.md`
8. **Investigate memory implementations fully** → `NIKKI_USER_CAPABILITY_MATRIX.md`
9. **Investigate AI/task capabilities** (Interview Buddy, reminders, games, briefings, desktop automation) → `NIKKI_WORKFLOW_SPECIFICATION.md`
10. **Document complete user workflows** (voice-first, desktop automation, proactive, interview buddy, reminders, games, gold tracking) → `NIKKI_WORKFLOW_SPECIFICATION.md`
11. **Generate end-user manual** organized by capability → `NIKKI_USER_GUIDE.md`
12. **Low-RAM target (2 GB laptop) and on-demand dependencies**: mark every feature's RAM cost and the pack it needs → requirements in `docs/nikki-phase-1-audit/LOW_RAM_AND_ON_DEMAND_REQUIREMENTS.md`

---

## Recommended Approach
Continue autonomous reading of remaining modules in this order:
1. `nikki/ui/` — Hub shell & remaining pages
2. `nikki/automation/` — Scheduler, reminders, hotkeys
3. `nikki/perception/` — Camera, gestures, gaze
4. `nikki/companion/` — Interview, games, daily help
5. `nikki/mind/` — Remaining cognitive modules
6. `nikki/api/`, `nikki/mcp/`, `nikki/interaction/`, `nikki/avatar/` — Supporting systems

Then synthesize all four Markdown deliverables in parallel.