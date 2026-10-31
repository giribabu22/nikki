# Nikki Master Plan

The one place to look for "what's next for Nikki." It sets the order and how
the pieces depend on each other. The detailed task lists live in the
sub-plans, so this file never duplicates them:

| Sub-plan | Covers |
|---|---|
| [NIKKI_AGENT_PLAN.md](NIKKI_AGENT_PLAN.md) | Agent behavior: session journal, open threads, one brain, memory that talks back, LLM tools |
| [hci/backlog.md](hci/backlog.md) | Hands, head, eyes: task-by-task (T0xx / G0xx) |
| [hci/architecture.md](hci/architecture.md) | Perception → Intent → Context → Safety → Action layer contract |
| [INTERVIEW_BUDDY_REVIEW.md](INTERVIEW_BUDDY_REVIEW.md) | Interview Buddy improvements |

- Created: 2026-10-30
- Update the **Status** column below whenever a milestone's exit checks pass.

| Milestone | What it gives you | Track | Size | Status |
|---|---|---|---|---|
| M0 Safe ground | Committed, green, documented, starts cleanly | Foundation | S–M | **Done** 2026-10-30 (branch `m0-safe-ground`) |
| M1 She remembers | Session journal, follow-ups, no re-greeting | Agent | M | **Done** 2026-10-30 (branch `m1-she-remembers`) |
| M2 One brain | Proactive lines arbitrated, held, merged | Agent | M–L | **Done** 2026-10-30 (branch `m2-one-brain`) |
| M3 Days connect | Recaps, callbacks, Interview Buddy depth | Agent + Features | M | **Done** (offline interview scoring built but off — rewards echoing the question) |
| M4 One intent language | Voice, gestures, LLM, brain share intents, context, safety | Agent + Perception | L | **Done** (other agent; reviewed + fixed). `handle()` is 58 lines; nod/shake answer via the worker queue |
| M5 Eyes | Gaze tracking to dwell, hand regression suite | Perception | M–L | **Done**: G006–G013 + "calibrate my eyes" 5-dot flow (saved, loaded at start); gaze stays opt-in (`NIKKI_GAZE_TRACKING`) until M7 uses it. Not tried on a real camera |
| M6 Planner | LLM can act through safe tools | Agent | L | **Done** (other agent; reviewed, fixed, wired into the fallback). Not tried against a live API — **next: verify** |
| M7 Multimodal | Gaze + pinch / nod / voice fusion | Perception | L | **Done** (opt-in, needs calibration): look-then-pinch, "click this" / "move the cursor here" / "switch to this window" / "what am I looking at". Gaze + nod deferred. Not tried on a real camera |
| M8 Production | Reliability, performance, calibration, first run | Quality | M–L | **Done** except a re-measurement: first real journal showed ~10 unprompted lines/hour; reactions tuned (window line dropped, longer cooldowns). Re-check with `scripts/talk_report.py` after a few days |

Sizes: **S** ≈ one focused session, **M** ≈ 2–3, **L** ≈ 4+.

**2026-10-30 review of M4–M6** (built by another agent): 1,876 tests pass on
`m3-days-connect`. Fixed in review: nod answers ran on the camera thread
(froze the cursor during replies); the planner called a journal method
that doesn't exist and reported unmatched actions as successes; its
questions were never spoken and were filed as "today's plan"; replies
never used Nikki's mood; crashing commands were silent; bare yes/no spoke
twice; six config values were never read; two tests spoke aloud. Details:
commits `0e8b4e9`–`1dc1b34`.

---

## 1. Where Nikki is today

Updated after M0. The pre-M0 state is described in §5's M0 section.

| Area | State | Biggest gap |
|---|---|---|
| Code | 8 packages, ~28k lines; branches stacked `m0-safe-ground` → `m1-she-remembers` → `m2-one-brain` | None merged into `master` yet (your call) |
| Tests | **1,756 passed, 0 failed**; temp data folder, and no test loads the voice model | None |
| Character (mood, needs, personality, affection) | Complete and well connected internally | Command replies mostly ignore mood |
| Agent behavior | One session (M1) and one brain for unprompted speech (M2): lines held while you're away or in a meeting, merged, never two questions at once | Days don't connect yet: recap and briefing don't use the journal; no callbacks to yesterday (M3) |
| Voice commands | ~90 offline keyword intents, reliable | Return nothing, can't chain, mostly unrecorded |
| AI | Optional fallback, OpenAI-compatible endpoint | Talk-only: no tools, thin context |
| Perception | Hand control mature; head nod/shake built and tested; gaze 5 of 15 tasks | Nod/shake not wired live. No fusion yet. |
| Proactive features | Reminders, briefing, recap, weather, gold, habits, meetings, build/download watch | Each speaks on its own. Reminders are lost while you're away. |
| Docs | Indexed at [INDEX.md](INDEX.md); module links fixed; the stale audit is annotated | None |
| Startup | Chromium launches only when a command needs it | None |

---

## 2. The vision

> **Nikki V4: one character who lives through your day with you.** She
> remembers, follows up, acts when it helps, and stays quiet when you're
> busy. She understands voice, hands, head, and eyes as one language.

Measured by behavior, not feature count:

- She never greets you twice in a minute, and never forgets a question she asked.
- News waits until you're free and arrives as one sentence, not three.
- Today's evening knows about today's morning, and tomorrow knows about today.
- A nod, a "yes", and a pinch on a confirm prompt all mean the same thing.
- Total unprompted speech per hour stays flat or goes down as she gets smarter.

---

## 3. How the existing plans fit together

The HCI backlog's Phases 7–11 (Intent, Voice integration, Context, Action,
Safety) and the agent plan's pieces (intent registry, session journal, brain,
risk tiers) describe **the same layers from two directions**. One comes from
gestures, the other from voice and behavior. Build each layer once, shared by
every input:

| Layer | Agent plan | HCI backlog | Build once as |
|---|---|---|---|
| Intent | Intent registry (Phase E) | Intent Engine (Ph 7), voice intent schema (Ph 8) | `nikki/core/intents.py`: one vocabulary used by voice, gestures, LLM tools, and the brain |
| Context | Session Journal + DesktopContext | Context Engine (Ph 9) | One read API over the journal and DesktopContext |
| Decision | `brain.decide_next()` | Fusion (Ph 5–6) feeds it | The brain also consumes fused gesture intents |
| Safety | Risk tiers for LLM tools | Safety (Ph 11) | A `risk` field on every intent; confirmation through open threads (voice yes / nod / pinch) |
| Action | `respond()` / `ActionResult` | Action Engine (Ph 10) | Intent handlers return results; only this layer touches the OS |

```text
 voice ──┐                                         ┌──► speak + animate (performance.py)
 hands ──┤                                         │
 head ───┼──► INTENTS ──► BRAIN ──► ACTION ────────┼──► apps · web · OS · reminders
 eyes ───┤      ▲        │ journal │               │
 LLM ────┘      │        │ threads │               └──► journal  (closes the loop)
 sensors ───────┘        │ goals   │
                         │ safety  │
```

---

## 4. Tracks

Work is split into tracks so a solo developer can switch between them
without losing the thread:

- **Foundation:** do first, keep short. Makes everything after it safe.
- **Agent:** *the priority.* This is what makes Nikki feel alive.
- **Perception:** eyes, hands, head. Independent of Agent until M7, so it's a
  good change of pace.
- **Features:** depth on existing features (Interview Buddy, info lookups,
  habits). Slots in wherever it fits.
- **Quality:** tests, reliability, performance, first-run. Cross-cutting,
  closes out in M8.

---

## 5. Milestones

### M0 — Safe ground · Foundation · S–M · ✅ Done 2026-10-30

**Outcome:** on branch `m0-safe-ground` (10 commits, starting at
`6f43561`). Clean tree; 1,618 tests passing; 0 broken module links; no
browser at startup. The state before M0 was saved to
`refs/backup/pre-m0-index`.

- The 11 "pre-existing" failures had nothing to do with the TTS/UI reorg.
  Ten came from one test class leaking `tts.say`/`tts.perform` stubs into
  every later test. One was a stale LLM mock that also made a real HTTP
  request during the test run.
- **Found along the way:** every test run was writing into the real
  `data/` folder (test phrases in `history.txt`, test values over
  `user_controls.json`, `needs.json`, `reminders_fired.json`). Fixed with a
  `NIKKI_DATA_DIR` override and `tests/conftest.py`. Data written by past
  runs is still in `data/`, left for the owner to clean up. Real and test
  lines in `history.txt` can't be told apart automatically, and the
  Behavior preset needs re-picking from the right-click menu.

Original scope:

1. Put the reorg and hand play on a branch and commit in logical chunks:
   package moves, hand play, tests, docs. Right now one bad checkout could
   lose all of it.
2. Get the suite fully green. Fix the 11 pre-existing failures instead of
   carrying them forward. Four are in `test_tts_performance.py`, two in
   `test_say_ambient_delivery_wiring.py`, and the rest are e2e/scenario
   wiring. M1 rewires exactly these speech paths, so they have to be
   trustworthy first.
3. Guard `EventBus._dispatch` ([core/bus.py:95](../nikki/core/bus.py#L95))
   so one failing subscriber can't stop the others or crash the Qt
   callback.
4. Lazy-launch the browser: start Chromium on the first intent that needs
   it, not at startup. Reminders, chat, games, and system commands keep
   working if Playwright fails.
5. Docs: fix the 143 broken links, merge `docs/README.md` into the root
   README, mark `NIKKI_PROJECT_AUDIT_AND_FIXES.md` as superseded, and add a
   short `docs/INDEX.md`.

**Exit checks:** clean `git status`; 100% green; 0 broken doc links; Nikki
starts without opening a browser window.

### M1 — She remembers · Agent · M · ✅ Done 2026-10-30

**Outcome:** branch `m1-she-remembers` (3 code commits on top of M0);
1,709 tests passing, including end-to-end exit checks
(`tests/test_m1_session_flow.py`). An offscreen smoke run of the real
`BrowserWorker` showed a command, an ambient remark, a break offer with its
answer, and a reminder snooze all landing in the journal and the LLM
history, without the browser launching.

Where the build differed from the plan:

- **Recording happens at the voice layer, not through `respond()`.** A
  said-listener on `tts.say` captures *every* line, including companion
  modules that speak for themselves, which routing `handle()`'s 85 call
  sites through `respond()` would have missed. `respond()`/`ActionResult`
  moves to M4, where intent handlers return results anyway. Replies taking
  on her mood is a visible behavior change, so it moves with it.
- **`action_done` is tagged on 27 lasting-effect actions**, not every
  branch. Plain lookups are already captured by what she says; full
  per-intent tagging falls out of M4's registry.
- **Nod/shake as yes/no moved to M4.** FaceMesh only runs during gesture
  control, where head movement steers the cursor, so a nod would also drag
  the pointer. This needs M4's gesture → `CONFIRM`/`CANCEL` design.
- **The break offer's "back yet?" follow-up moved to M2**, which adds
  scheduled proposals.
- Added beyond the plan: "remember that I live in X" now stores `lives_in`,
  so "what's the weather" can skip the question.

Original scope:

1. `respond()` / `ActionResult`; `user_said` / `nikki_said` events;
   `SessionJournal`; an `action_done` intent tag on every `handle()` branch.
2. `ThreadStore`. The tap flow stops re-greeting within ~90s or while a
   thread is open. Break offer, briefing close, "weather where", and
   reminder acknowledgment become threads.
3. Fill payload gaps: game name on win/loss; `interview_ended` → episodic
   memory; listeners for `goal_changed` and `gold_alert`.
4. Wire head nod/shake live (the HCI T017 follow-up, pulled forward) as
   yes/no, only while the camera is already on.

**Exit checks:** e2e tests showing (a) a question is answered by the next
tap, (b) a command and an ambient line both land in the journal and LLM
history, (c) no greeting within 90s of the last exchange.
**You'll notice:** she stops re-greeting, handles follow-ups, and "what did
we do today" is real.

### M2 — One brain · Agent · M–L · ✅ Done 2026-10-30

**Outcome:** branch `m2-one-brain` (2 code commits plus a test-hygiene
fix, on top of M1); 1,756 tests passing. Exit checks:
`decide_next` table tests (held while locked, merged at unlock, survives a
meeting, low-value lines expire) in `tests/test_agenda.py`. A simulated
40-minute absence in `tests/test_m2_scenarios.py` shows six sources
producing four lines, none into the empty room, where all six used to be
spoken immediately. An offscreen smoke run of the real `BrowserWorker` and
`Bubble` confirmed the wiring.

Fixed along the way: meeting quiet mode never unmuted Nikki (she stayed
muted until "unmute"); a briefing that found her busy was lost for the
day; reminders were spoken to a locked screen; ambient lines and
reminders still spoke during meetings, because nothing passed
`meeting_active` to the chatter policy; and an M0 test loaded the voice
model and spoke out loud during test runs.

Where the build differed from the plan:

- **Gold alerts aren't routed.** `GoldWatcher` is never started
  persistently (the menu runs one-off checks with no bus), so
  `gold_alert` never fires. Wire it when gold monitoring is actually
  turned on.
- **Notifications, quips and app-focus comments stay on the immediate
  path** by design: an in-the-moment remark held for later makes no
  sense. They now share the gap with the agenda and are silent in
  meetings.
- **User-serving goals:** SUPPORT_FOCUS is a real goal. CHECK_IN became an
  agenda proposal on `meeting_ended` rather than a goal, plus the
  break-return "welcome back". WIND_DOWN, CELEBRATE and FOLLOW_UP are
  deferred. A build-success reaction already exists, and re-asking
  unanswered questions risks nagging, so it waits for M6, where the
  planner can judge.
- Added beyond the plan: never two questions at once (`question_pending`);
  "Earlier" vs "While you were away" wording; mute/focus mode holding all
  but reminders.
- **Not yet measured on the live app:** unprompted lines per hour. The
  HUD now shows the number (with `NIKKI_DEBUG=true`).

Original scope:

1. `Proposal` + `decide_next()`: defer instead of drop, merge related lines,
   threshold set by the Quiet/Balanced/Playful/Very Social presets.
2. Move reminders first (fixes "spoken to an empty room"), then briefing,
   recap, break, habit, routine, weather, gold, notifications, and quips.
3. `meeting_ended` detection; user-serving goals (`SUPPORT_FOCUS`,
   `CHECK_IN`, `FOLLOW_UP`, `WIND_DOWN`, `CELEBRATE`); quips chosen by goal.
4. Debug HUD counters: ambient lines per hour, proposals held / merged /
   expired.

**Exit checks:** pure `decide_next` table tests (held while locked, merged
at unlock, survives a meeting, quips expire); ambient lines per hour no
higher than the M0 baseline.
**You'll notice:** quiet while you work, news waits until you're free, one
line instead of three.

### M3 — Days connect · Agent + Features · M

From agent plan Phase D, plus the top Interview Buddy items:

1. Episodic memory for interviews, meetings, coding stretches, reminders
   done/snoozed, and the morning plan.
2. Recap and briefing built from the journal; morning plan ↔ evening recap;
   welcome-back and next-day callbacks.
3. Commands check semantic memory before asking (`lives_in` → weather).
4. Interview Buddy ([review §Suggested priority](INTERVIEW_BUDDY_REVIEW.md#suggested-priority-order)):
   incremental session persistence, recency-aware `weakest_topic()`, better
   offline feedback.
5. Habit memory learns weekday as well as hour ([PHASE_AUDIT open item](PHASE_AUDIT.md#open-items-deliberate-documented--not-defects)).

**Exit checks:** recap/briefing content tests from a seeded journal;
callbacks only fire when backed by real entries.
**You'll notice:** "This morning you said the auth bug, how'd it go?",
"Yesterday's DSA round was 6/10, want arrays first?"

### M4 — One intent language · Agent + Perception · L

Agent plan Phase E merged with the core of HCI Phases 7–11 (§3 above):

1. `nikki/core/intents.py` registry. Move `handle()` branches over one help
   section at a time, keeping the keyword fast path. Ordering rules become
   explicit priorities.
2. `GestureEvent`s map onto intents (`CLICK`, `CONFIRM`, `CANCEL`, `OPEN`,
   ...); nod → `CONFIRM`, shake → `CANCEL`. Wire the head-gesture
   coordinator live (moved from M1); head-steered cursor movement pauses
   while a yes/no thread is waiting on a nod.
3. One context read API (journal + DesktopContext). A `risk` tier on every
   intent, with confirmation through threads.
4. Central config (HCI T003), so intent, gesture, and calibration thresholds
   have one home.
5. `respond()` / `ActionResult` (moved from M1): intent handlers return
   results, and replies are spoken in her current mood.

**Exit checks:** `handle()` is a thin router; every intent has a risk tier
and tests; voice and gesture both reach `CONFIRM`/`CANCEL`.

### M5 — Eyes · Perception · M–L (runs alongside M1–M3)

From [hci/backlog.md](hci/backlog.md):

1. T022 hand regression suite, needed before fusion builds on the hand
   baseline.
2. G006–G015: gaze smoothing, confidence, state machine, screen calibration
   (5-point), virtual cursor, target detection, dwell, observability, test
   suite.

**Exit checks:** HCI-M2 declared; 20+ gaze tests; still one camera and one
FaceMesh session.

### M6 — Planner · Agent · L (needs M4)

Agent plan Phase F:

1. LLM context: identity, facts, journal tail, threads, goal, reminders,
   agenda.
2. Tools come from the intent registry. Low-risk intents run automatically;
   medium-risk ones need a confirm thread; destructive ones are never
   exposed.
3. The LLM can open threads and schedule follow-ups. Every tool call is
   journaled.

**Exit checks:** "Help me prep for tomorrow's 10am interview" sets a 9:15
reminder and starts a warm-up on the weakest topic; no-key mode is unchanged.

### M7 — Multimodal · Perception · L (needs M4 + M5)

HCI Phases 5, 6, and 8 on the shared intent engine: gaze + pinch click,
gaze + nod confirm, gaze + shake cancel, voice + gaze ("open *this*") with
pronoun resolution from the journal.
**Exit checks:** HCI-M3, M4, M5.

### M8 — Production · Quality · M–L

1. Reliability (HCI Ph 18): camera disconnect recovery, tracking-loss
   recovery, multiple-people safety (a bystander can't drive the cursor).
2. Performance (HCI Ph 17): FPS, CPU, and latency in the HUD; startup time.
3. Calibration (HCI Ph 12) persisted through the central config.
4. First-run experience: guided setup for optional features (LLM key, app
   awareness, presence, home location).

**Exit checks:** HCI-M7 to M9; a fresh machine reaches "talking to Nikki"
with no manual `.env` edits.

### M9 — Hands inside apps · Agent + Perception · L (needs M4 + M6) · Phases 0–7 and 9 done 2026-10-31

Seeing and using the controls inside app windows (Notepad, File Explorer,
VS Code) through Windows UI Automation, by voice and as AI planner tools:
list, read, click, type, each click and type confirmed first and verified
afterwards. Off by default (`NIKKI_UI_AUTOMATION`).
Plan and per-phase results:
[NIKKI_UI_AUTOMATION_PLAN.md](NIKKI_UI_AUTOMATION_PLAN.md).
Audit: [NIKKI_UI_AUTOMATION_AUDIT.md](NIKKI_UI_AUTOMATION_AUDIT.md).
**Open:** Phase 8, real-world validation. The first real-model session
waits on approval to contact the AI provider, and on the decision whether
file names may reach the model.
**Exit checks:** the Phase 8 release criteria in the plan: zero unintended
actions; every click and type confirmed; failures reported honestly; the
full suite green.

---

## 6. Dependency map

```text
M0 ──► M1 ──► M2 ──► M3
 │             │
 │             └──────► M4 ──► M6 ──► M9
 │                       │
 └──► M5 ────────────────┴──► M7 ──► M8
```

- **Now:** M0, then M1.
- **Next:** M2 and M3. Pick up M5 whenever you want a perception break.
- **Later:** M4, M6, M7, M8.

---

## 7. Feature-depth backlog (slot in anywhere)

Not tied to a milestone. Pick one up when it's convenient:

- Replace the fragile `who_is` / `time_in` Google-HTML scraping
  ([companion/info.py](../nikki/companion/info.py)) with stable sources:
  the Wikipedia REST summary, and `zoneinfo` + geocoding.
- "Cancel interview" currently only speaks a line
  ([automation/commands.py:893](../nikki/automation/commands.py#L893)).
  Make it actually end a running session.
- The morning briefing reports Nikki's own stress as if it were yours
  ([companion/daily.py:125](../nikki/companion/daily.py#L125)). Reword it,
  or base it on the user's session length instead.
- Interview Buddy follow-ons: question bank depth and difficulty scaling,
  dashboard polish, schema versioning.
- An offline speech-recognition option (STT currently needs Google Web
  Speech online). Treat it as a decision, not a default.

---

## 8. First ten tasks

1. ✅ Create a branch and commit the reorg and hand play in logical chunks.
2. ✅ Fix the 11 failing tests (baseline: 1,597 passed / 11 failed).
3. ✅ Add exception isolation to `EventBus._dispatch`, with a test.
4. ✅ Lazy-launch the browser, with a test that non-browser intents work
   without it.
5. ✅ Fix the doc links, merge the duplicate README, retire the stale audit,
   add `docs/INDEX.md`.
6. ✅ Record every spoken line (done via a voice-layer listener; `respond()`
   moved to M4, see M1 outcome).
7. ✅ Add `SessionJournal` with its bus subscriptions, and feed
   `ConversationContext` from the same voice-layer hook.
8. ✅ Add `ThreadStore`, with greeting suppression in the tap flow.
9. ✅ Convert the break offer, briefing close, and reminder acknowledgment
   into threads.
10. ✅ Add the game name to win/loss events, send `interview_ended` to
    episodic memory, and add the `goal_changed` / `gold_alert` listeners.

**M2 done** (see its outcome above). **Next up: M3.** Build the evening
recap and morning briefing from the session journal and episodic memory,
so the morning plan, the day's work and yesterday's events connect.

---

## 9. Decisions needed

| # | Decision | Options | Recommendation | Blocks |
|---|---|---|---|---|
| 1 | How Nikki hears answers to her own questions | Tap-only · ~5s listen window after a question · nod/shake when the camera is on | Tap-only for now (built in M1); nod/shake in M4 | M4 |
| 2 | Journal persistence | Session-only · per-day JSONL with ~14 days of retention | ✅ Decided: persisted, 14 days, covered by forget/clear | — |
| 3 | Track priority if working solo | Agent first · gaze first | Agent first (it's the "feels alive" work) | Ordering only |
| 4 | Proactivity ceiling | Use existing presets · new setting | Existing presets | M2 |
| 5 | LLM tool permissions | Which intents run without confirmation | Low-risk only | M6 |

---

## 10. Ground rules (apply to every milestone)

- **Suite green after every step.** A milestone isn't done until its exit
  checks pass.
- **Connected doesn't mean chattier.** Track ambient lines per hour from M2
  on.
- **Offline-first.** Everything up to M5 works with no LLM key.
- **One camera, one FaceMesh, one Hands session.** No second reader, ever.
- **Brain decides, existing systems execute.** No new module calls TTS or
  sprites directly.
- **Privacy.** The journal stores summaries only, and every forget/clear
  command covers it.
- **Don't rewrite working features.** Re-route their inputs and outputs
  instead.
