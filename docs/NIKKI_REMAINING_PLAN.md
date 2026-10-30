# Nikki — Remaining Work in Detail (M3–M8)

Detailed task breakdown for every milestone still open after M0–M2.
[NIKKI_MASTER_PLAN.md](NIKKI_MASTER_PLAN.md) stays the status tracker;
this file is the "how" for each remaining step.

- Written: 2026-10-30, after M2 (branch `m2-one-brain`, 1,756 tests passing)
- Sizes: **S** ≈ one focused session, **M** ≈ 2–3, **L** ≈ 4+
- Every task ends with the full suite green and its own tests added.

## Where things stand

| Done | What it gave Nikki |
|---|---|
| M0 Safe ground | Committed reorg, green tests, test data isolation, bus guard, browser on demand, fixed docs |
| M1 She remembers | Every spoken line recorded, 14-day session journal, questions answered by the next tap, no re-greeting |
| M2 One brain | Unprompted lines held/merged/expired by one decision, meetings quiet with a proper end, SUPPORT_FOCUS goal |

| Open | Goal | Size | Depends on |
|---|---|---|---|
| M3 Days connect | Recap, briefing and greetings built from what actually happened | M | M1, M2 |
| M4 One intent language | Voice, gestures, AI and brain share intents, context, safety | L | M2 |
| M5 Eyes | Gaze tracking to dwell; hand regression suite | M–L | — (parallel) |
| M6 Planner | The AI can act through safe tools and schedule follow-ups | L | M4 |
| M7 Multimodal | Gaze + pinch / nod / voice fused into one action | L | M4, M5 |
| M8 Production | Reliability, performance, calibration, first-run setup | M–L | all |

```text
M3 ──► M4 ──► M6
        │
M5 ─────┴──► M7 ──► M8
```

---

## M3 — Days connect · M

**Goal:** today's evening knows today's morning, and tomorrow knows today.
Right now the recap only counts fired reminders, joined meetings and water;
the briefing never mentions yesterday; welcome-back is a generic line.

### M3.1 `journal.today_summary()` · S
- Add to [session_journal.py](../nikki/ai/session_journal.py): returns a
  dict built from today's entries — `plan` (latest `plan_today` action),
  `apps` (minutes per focused app, from consecutive `app_focused` entries),
  `coding_minutes`, `meetings` (started/ended), `interviews` (topic, score),
  `games` (won/played), `reminders` (due / done / snoozed), `breaks`,
  `conversations` (user_said count).
- App minutes: time between an `app_focused` entry and the next context
  or segment entry, capped at 30 min per gap so an idle evening doesn't
  count as work. Locked/idle segments end the interval.
- Tests: a seeded day of entries → exact summary dict.

### M3.2 Evening recap from the journal · S
- Rewrite `daily.evening_recap(state)` in
  [daily.py](../nikki/companion/daily.py) to use `today_summary()` plus
  episodic memory. Order: the morning plan and whether it got attention
  ("This morning you said the auth bug — you spent about 3 hours in VS
  Code"), meetings, interview score, reminders done vs snoozed, one
  closing line.
- Only say what the data supports; skip empty sections; keep it to ~4
  sentences.
- Fix the existing wording bug: `describe_needs` speaks Nikki's own needs
  as if they were the user's — use them only as her own feeling ("I'm
  winding down too").
- Tests: seeded journal → expected sentences; empty day → short honest line.

### M3.3 Morning briefing remembers yesterday · S
- In `daily.morning_briefing`: add one "yesterday" sentence from the
  previous day's journal file and episodic memory — unfinished plan,
  interview weak topic ("Yesterday's DSA round was 62 — want to practice
  arrays first?"), reminders snoozed but never done.
- If yesterday had a weak interview topic, open a `practice_offer` thread
  (new kind, yes/no): yes → start an interview on that topic.
- Tests: yesterday's file seeded → line present; no file → no line.

### M3.4 Welcome-back that knows what you were doing · S
- On return from lock/idle longer than ~10 min, propose (agenda, urgency
  0.5) a line from the journal segment that just ended: "Welcome back —
  you were in VS Code on the auth bug."
- Replace the generic `welcomed_back` reaction line when this fires, so
  she doesn't greet twice (merge key `welcome`).
- Tests: segment before lock → line; short absence → nothing extra.

### M3.5 Semantic memory before asking · S
- Extend the M1 weather fix to other questions: time-in ("time at home"),
  project names, and the user's name in greetings (`name` fact).
- Tests per command.

### M3.6 Interview Buddy depth · M
From [INTERVIEW_BUDDY_REVIEW.md](INTERVIEW_BUDDY_REVIEW.md):
1. **Incremental session persistence** — save after every answer so a
   crash mid-interview keeps the session.
2. **Recency-aware `weakest_topic()`** — weight recent sessions higher.
3. **Better offline feedback** — score answers on keyword/concept coverage
   per question instead of length only.
4. **"Cancel interview" that works** — today it only speaks a line; make
   the interview's listen loop check a cancel flag / phrase and end
   cleanly, recording the partial session.
5. LLM-path tests (currently untested).

### M3.7 Habit memory knows weekdays · S
- [memory.py](../nikki/ai/memory.py) learns `(event, value, hour)`; add
  weekday so "Monday standup" isn't predicted on Saturday. Migrate the
  stored file shape (old entries count for all days).

### M3 exit checks
- Recap and briefing produced from a seeded journal match expected text.
- No callback line is ever produced without a journal/episodic entry
  behind it (property test over random journals).
- Live: say a plan in the morning, hear it back in the evening.

---

## M4 — One intent language · L

**Goal:** one vocabulary of actions (`intents`) used by voice, gestures,
the brain and (later) the AI, each with a risk level. `commands.handle()`
becomes a thin router instead of a 90-branch `if/elif`.

### M4.1 Intent registry · M
- New `nikki/core/intents.py`:
  `Intent(name, phrases/matcher, run(state, text) -> ActionResult, risk, priority)`.
- `ActionResult(intent, ok, speech, emotion, data, follow_up)` and
  `respond()` (moved here from M1): speaks in her current mood, publishes
  `action_done` for **every** intent, opens `follow_up` threads.
- Move `handle()` branches one HELP_SECTIONS group at a time (System →
  Reminders → Info → Apps → Music → Games → Memory → Interview → misc).
  The current implicit ordering ("full system report" before "cpu")
  becomes explicit `priority`.
- Keep the keyword fast path and the "did you mean" fallback.
- Safety net: existing `tests/test_commands_*.py` must pass unchanged at
  every step; add a table test: phrase → intent name for all HELP phrases.

### M4.2 Risk tiers and confirmation · S
- `risk`: LOW (lookups), MEDIUM (lock screen, open apps, focus mode),
  HIGH (anything deleting/sending — none today; reserved).
- MEDIUM from a non-voice source (gesture, AI) asks first via a
  `confirm` thread (yes/no).

### M4.3 Gestures emit intents · M
- Map `GestureEvent`s to intents: CLICK, CONFIRM, CANCEL, OPEN, SCROLL.
- **Nod/shake (moved from M1):** wire the head-gesture coordinator into
  gesture control's loop; nod → CONFIRM, shake → CANCEL; while a yes/no
  thread is open, pause head-steered cursor movement so a nod doesn't
  move the pointer.
- Tests: fake landmark streams → intents; cursor frozen during a thread.

### M4.4 One context read API · S
- `context.snapshot()`: focus mode, app, meeting, availability, goal, open
  thread, last journal entries — one object every consumer reads.

### M4.5 Central config (HCI T003) · S
- Move gesture/head/eye thresholds and agenda timings into
  [config.py](../nikki/core/config.py) with env overrides; needed before
  calibration (M8).

### M4 exit checks
- `handle()` under ~100 lines; every intent has risk + tests.
- A spoken "yes", a nod and a pinch on a confirm prompt reach the same
  `CONFIRM` intent.

---

## M5 — Eyes · M–L (can run anytime, independent)

From [hci/backlog.md](hci/backlog.md):

| Task | What | Notes |
|---|---|---|
| T022 | Hand regression suite | click, drag, release, accidental pinch, repeated pinch, two hands, lost tracking — needed before fusion |
| G006 | Gaze smoothing | rolling buffer over `GazeEstimate`, real Δt, jitter rejection (same design as `HeadMotionHistory`) |
| G007 | Gaze confidence | iris detection + eye open + left/right agreement + stability |
| G008 | Gaze state machine | IDLE → TRACKING → CANDIDATE → STABLE → LOST |
| G009–G010 | Screen calibration | 5-point flow (center + corners), persisted via M4.5 config |
| G011 | Virtual gaze cursor | drawn only, never clicks |
| G012 | Gaze targets | which window/element is looked at |
| G013 | Dwell detection | ENTER / STABLE / EXIT events, no auto-click |
| G014–G015 | Logging + 20+ tests | blinking, corners, jitter, calibration |

Rule kept: one camera, one FaceMesh session — eyes reuse gesture
control's session.

**Exit:** HCI-M2 milestone; gaze suite green.

---

## M6 — Planner (AI with tools) · L · needs M4

**Goal:** the optional AI can *do* things, not only talk, and plan
follow-ups. Without an API key nothing changes.

### M6.1 Richer AI context · S
- `llm.build_context`: add character identity
  ([character.py](../nikki/ai/character.py)), semantic facts, last ~15
  journal entries, open thread, current goal, pending reminders, today's
  meetings, today's plan.

### M6.2 Tools from the intent registry · M
- Expose LOW-risk intents as OpenAI-style tools: set_reminder, open_app,
  weather, search, play_music, start_interview, remember_fact,
  list_reminders, system_status, focus_mode.
- MEDIUM-risk → the AI must get a confirm thread first; HIGH never exposed.
- Multi-step: loop tool calls up to N steps; every call journaled.

### M6.3 AI can ask and schedule · S
- Tools: `ask_user(question)` (opens a free thread), `propose_later(text,
  delay)` (agenda proposal) — "I'll check in after your meeting."

### M6.4 Deferred from M2 · S
- FOLLOW_UP: the planner decides whether an unanswered question is worth
  asking once more (never automatic re-asking).
- WIND_DOWN / CELEBRATE as planner-chosen proposals.

### M6 exit checks
- "I have an interview tomorrow at 10, help me prepare" → sets a 9:15
  reminder + starts a warm-up on the weakest topic, all journaled.
- No-key mode: identical behavior to M3/M4.
- Mocked-API tests for each tool path and for confirm gating.

---

## M7 — Multimodal · L · needs M4 + M5

HCI Phases 5, 6, 8 on the shared intent engine:
- Gaze + pinch → click at gaze target.
- Gaze + nod → CONFIRM what you look at; gaze + shake → CANCEL.
- Voice + gaze → "open **this**" / "close that" (pronoun = gaze target).
- Conflict engine: close-confidence conflicts resolve to "do nothing".
- Temporal fusion window (~500 ms) with combined confidence.

**Exit:** HCI-M3, M4, M5 milestones.

---

## M8 — Production · M–L

### M8.1 Reliability (HCI Ph 18)
- Camera unplug/replug recovery without restart.
- Tracking loss → graceful pause, not cursor jumps.
- **Multiple people:** a second face/hand in frame never controls the
  cursor (only the enrolled/primary user).

### M8.2 Performance (HCI Ph 17)
- HUD: camera FPS, inference ms, CPU %, action latency (<150 ms target).
- Startup time measured; heavy imports (voice model) loaded lazily.

### M8.3 Calibration (HCI Ph 12)
- Per-user gesture thresholds and gaze calibration saved via M4.5 config;
  "recalibrate" voice command.

### M8.4 First-run experience
- Guided setup window: name, home city, optional AI key, app awareness,
  presence scan, meetings file — no manual `.env` editing.

### M8.5 Live measurement of M2
- Use the HUD's unprompted-lines-per-hour over a few real days; tune
  urgencies/TTLs if chatty.

### M8 exit checks
- Fresh machine → talking to Nikki without touching `.env`.
- 8-hour soak run: no crash, no memory growth, no stuck states.

---

## Small backlog (slot in anywhere)

| Item | Where | Why |
|---|---|---|
| Replace `who_is` / `time_in` Google HTML scraping | [info.py](../nikki/companion/info.py) | Breaks whenever Google changes CSS; use Wikipedia REST + `zoneinfo` |
| Start `GoldWatcher` when gold monitoring is enabled, route `gold_alert` through the agenda | [gold_opportunity.py](../nikki/companion/gold_opportunity.py) | Alerts never fire today |
| Merge welcome-back greeting with held reminders | [ui_agenda.py](../nikki/ui/ui_agenda.py) | Today: greeting, then reminder ~21 s later |
| Offline speech recognition option | [stt.py](../nikki/interaction/stt.py) | STT needs Google online; decision, not default |
| Notification batching during focus | agenda | "3 messages while you were heads-down" |

## Open decisions

| # | Decision | Blocks |
|---|---|---|
| 1 | Merge M0–M2 into `master` now or after trying them | nothing technical |
| 2 | Auto-start an interview from a "yes" to the practice offer (M3.3), or only suggest | M3.3 |
| 3 | Which intents the AI may run without confirmation | M6.2 |
| 4 | Agent track first (M3→M4→M6) or eyes (M5) next | ordering |
