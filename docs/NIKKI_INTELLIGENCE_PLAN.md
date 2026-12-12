# Nikki Intelligence Plan: from watching to understanding

The plan for Nikki V2: an assistant that understands what you are doing,
remembers it, and helps you plan and finish what you set out to do. It
follows the vision brief (user understanding, memory, planning, project,
learning, proactive, decision, analytics engines) and starts, as that
brief asks, with an audit of what the repo already has, so nothing gets
built twice.

- Written: 2026-11-12, after Phase 0 (speech gateway + traces) landed on
  `master` and the Phases 1-4 "everyday productivity" work was built in
  the working tree (2,635 tests green, uncommitted).
- Sizes: **S** ≈ one focused session, **M** ≈ 2-3, **L** ≈ 4+.
- Every task ends with the suite green, its own tests added, one commit.
- Status column is updated when a phase's exit checks pass.

| Phase | Gives Nikki | Size | Depends on | Status |
|---|---|---|---|---|
| P0 Land the current work | Phases 1-4 committed, app launched live once | S | - | **Committed** `2d27473` 2026-11-12; live run not done |
| P1 Speech gateway + traces | One speech door, "why did you say that" | - | - | **Done** (`77d8a5c`) |
| P2 Activity & session history | Activity segments, switch rate, project key, permanent daily digests | M | P0 | **Done** 2026-11-12 (`0634c92`..`a956ab5`); not yet run live |
| P3 User understanding | A situation model with observed/inferred/confirmed and confidence | M-L | P2 | **Done** 2026-11-12 (`d78c969`..HEAD); not yet run live |
| P4 Memory & recall | One recall API over every store, "continue from yesterday", inspect/correct/forget | M | P2 | **Done** 2026-11-12 (`32963b1`..`511fb38`); 4.5 is an offline lexical matcher with a plug-in point for a real model; not yet run live |
| P5 Project intelligence | Project registry, read-only git signals, error loops, next steps | L | P3, P4 | **Done** 2026-11-12 (`d1ad0b5`..HEAD); "same file reopened" skipped (needs window titles); not yet run live |
| P6 Planning & tasks | Task model, realistic daily plan, carry-over, weekly review | L | P4 | **Done** 2026-11-12 (`636961f`..`e5509f7`); habit-seeded work prefs and the wizard step were not done; not yet run live |
| P7 Proactive assistance & feedback | Suggestions with outcomes, learned restraint, new triggers | M | P3, P6 | **Done** 2026-11-12 (`4bc3770`..HEAD); no bubble dismiss button, no end-of-day "mark what you finished" (P9.3); not yet run live |
| P8 Learning & career | Learning topics, roadmap, next exercise, interview tie-in | M | P4, P6 | **Done** 2026-11-12 (`7d5f8a2`..HEAD); no habit-hour trigger (free-time only); no learning from profile skills (never auto-added); not yet run live |
| P9 Analytics & reflection | Weekly/monthly roll-ups, outcome-based, a dashboard window | M | P2, P6 | **Done** 2026-11-12; accomplishments come from "I finished X" with no matching to-do and achieved goals (finished to-dos already count as tasks); not yet run live |
| P10 Advanced autonomy | Multi-step help inside projects, under the same safety tiers | L | all | later |

```text
P0 ──► P2 ──► P3 ──► P5 ──┐
       │      │           ├──► P7 ──► P10
       └────► P4 ──► P6 ──┘
                      ├──► P8
              P2 ─────┴──► P9
```

---

## 1. Audit: what exists for each engine

The point of this table: most of the brief's "missing components" have a
seed in the repo already. The new work is mostly *derivation* over data
Nikki already collects, plus a few genuinely new stores.

| Engine (brief) | Already in the repo | Real gap |
|---|---|---|
| User understanding | `AppFocusSensor` + `DesktopContext.focus_mode` (coding/music/video/fullscreen/normal, opt-in `NIKKI_APP_AWARENESS`); `ContextSnapshot` (one read API); `SessionWatcher` (lock/idle/wake); `SessionTracker` (long session → break); `goals.SUPPORT_FOCUS` (25 min of coding → quiet); `dev_watch` (build success/failure, downloads); `social_awareness` | No activity *segments*, no switch-rate or stuck/error-loop detection, no intent/goal inference, no observed-vs-inferred labelling, `classify_focus` only knows VS Code as "coding" |
| Memory | Six stores: habits (`memory.py`), facts (`semantic_memory.py`, `MemoryRecord` with source/confidence/importance), episodes (`episodic_memory.py`), milestones (`relationship_memory.py`), the 14-day `SessionJournal` with `summarize_day`, rolling `ConversationContext`; `reflection.py` (LLM fact extraction, opt-in); `llm.build_context` keyword-relevance recall; "what do you know about me", "forget today", "forget everything" | No project / decision / experience / user-goal memory; no single recall API (each consumer reads stores by hand); journal and event log are pruned at 14 days so nothing survives for weekly/monthly views; no embedding recall (Phase 2 leftover) |
| Planning | `ReminderStore`, `NotesStore` (todos + notes, voice parsers), `calendar_ics` (read-only ICS, recurring), `meetings.py`, `morning_briefing` / `evening_recap`, the `PLAN_TODAY` thread (free-text answer stored as an action), `ui_day_view`, `AIPlanner` (5-step tool loop: reminder/note/todo/app/weather/search/music/interview/remember/status/focus/ask_user/propose_later/UI automation) | Todos have no priority, estimate, due date, project or carry-over; "plan today" stores a sentence, it does not *build* a plan from calendar + tasks + time; no reschedule logic; no weekly/monthly goals |
| Project intelligence | `profile.Project` (static CV data), `PROJECTS_DIR`, `dev_watch` build status file, `focus_mode == "coding"` | Everything else: project detection, per-project memory, git signals, error loops, task extraction, next-step suggestions |
| Learning & career | `interview.py` (`InterviewStore`: topics, levels, scores, weak areas, "practise weak topic"), `profile.json` skills | Learning topics outside interviews, roadmaps, exercises, time-aware suggestions |
| Proactive | `Agenda` + `character_brain.decide_next` + `speech_arbiter.hold_reason` (the one speak-or-not gate), `Availability`, urgency tiers, `threads` (yes/no, snooze), `user_controls` quiet presets, `scripts/talk_report.py` | No record of whether a suggestion helped (accepted / dismissed / ignored), no learned suppression per kind, triggers missing for build loops, context thrash, project inactivity |
| Decision | LLM chat with context | A "recommend with reasons, alternatives, uncertainty" shape over recall + plan data; small |
| Analytics | `summarize_day` (app minutes, coding minutes, meetings, interviews, games, reminders, exchanges), `ui_report.py`, `ui_day_view` | Weekly/monthly roll-ups, outcome-based accomplishments, a dashboard |
| Architecture | `CompanionOrchestrator` (trace, schedule, speech gateway), `EventBus`, `NikkiState` as the store registry, intents `REGISTRY` with `Risk` tiers and confirm threads, `ContextSnapshot` | A place for the new engines to live and one lifecycle loop that calls them |

Two naming traps, so the new modules do not collide with existing meaning:

- `nikki/ai/goals.py` is **Nikki's own** behavioural goals (nap, explore,
  support focus). The *user's* goals are a new store, named `user_goals`.
- `nikki/ai/agenda.py` is **Nikki's speaking queue**. The user's day plan
  is a new store, named `day_plan`. Neither existing module is renamed.

---

## 2. Architecture decisions

**D1. One new package, `nikki/mind/`, pure and bus-fed.** The engines are
plain modules of dataclasses + pure functions, the shape the repo already
uses for `goals.py`, `character_brain.py`, `summarize_day`: fed from the
bus, run on the existing 60 s tick or on demand, testable without Qt.
No engine speaks; everything reaches the user through `Agenda.propose`
and the Orchestrator's speech door, and every action goes through the
intents `REGISTRY` with its risk tiers. Modules, by phase:

```text
nikki/mind/
  activity.py      P2  ActivitySegment, segments_from_journal, switch_rate
  digests.py       P2  permanent per-day digest (data/digests/YYYY-MM-DD.json)
  beliefs.py       P3  Belief (observed | inferred | confirmed, confidence, evidence)
  situation.py     P3  SituationModel: what/why/stuck/focus right now
  recall.py        P4  one query over all stores + digests
  projects.py      P5  ProjectRegistry (consented roots), git signals, error loops
  tasks.py         P6  Task model (extends NotesStore todos), carry-over
  day_plan.py      P6  plan builder: calendar + tasks + prefs + breaks
  user_goals.py    P6  weekly / monthly / long-term goals
  suggestions.py   P7  Suggestion, outcomes, helpfulness per kind
  learning.py      P8  topics, roadmap, next exercise
  insights.py      P9  weekly / monthly roll-ups from digests
```

**D2. Three kinds of knowledge, one type.** `Belief(subject, claim,
status, confidence, evidence, created_at)` with `status` in
`observed` (a sensor said so), `inferred` (derived, carries confidence
and the evidence it rests on) and `confirmed` (the user said yes through
a thread). Rules, enforced in code and tests: a Belief is never created
`confirmed` except from a thread answer; an inferred Belief under a
confidence floor is never spoken as fact; every spoken inference is
phrased as one ("it looks like you're on Nikki, is that right?"). This
is the brief's non-negotiable "separate facts, intentions and goals".

**D3. The window title stays private; a project key does not.**
`AppFocusSensor` already reads the title but publishes only the app
key. P2 adds a *project key* derived from the title by matching against
the user's consented project roots (names of folders under
`PROJECTS_DIR`, plus any the user adds). The raw title is never
published, logged or sent to a model. Projects not in the registry are
simply `None`, so a bank tab or a private document never becomes a
record.

**D4. One consent switch for the new sensing.** `NIKKI_ACTIVITY_INSIGHTS`
(and a toggle in the setup wizard) gates segments, project keys and
digests; it requires `NIKKI_APP_AWARENESS`. Off means P2+ engines stay
inert, the same `available()` pattern as every sensor. "Forget today"
and "forget everything" cover the new stores from day one.

**D5. Digests are permanent, raw events are not.** The journal keeps
14 days of raw entries; that stays. P2 writes a small per-day digest
(minutes per app and project, segments, switches, tasks done, build
failures, suggestions and their outcomes, user-confirmed
accomplishments) that is kept until the user deletes it. Weekly and
monthly views (P9) read digests only, so analytics never needs longer
raw retention.

**D6. Heuristics first, model second, local first.** Every inference
has a pure heuristic (switch rate, same file re-opened, build failed
three times, meeting in 10 min). The LLM (cloud key or the local
server in `local_llm_server.py`) is used only for what heuristics
cannot do: summarising a day in prose, extracting tasks and decisions
from conversation (`reflection.py` already does this for facts), and
the decision engine's "reasons and alternatives". Everything degrades
to the heuristic path without a key, the way `AIPlanner` is inert
without one.

**D7. Suggestions are measured.** A `Suggestion` wraps an `Agenda`
proposal with a `kind` and an id; the thread it opens records the
outcome (`accepted`, `dismissed`, `snoozed`, `ignored`, `not_shown`).
`helpfulness(kind)` over the last N outcomes scales that kind's urgency
and cooldown in `propose()`. Dismiss twice and that kind waits a day;
accept and it comes back at its normal time. This is "learn when not to
interrupt", built on the arbiter rather than beside it.

**D8. The lifecycle is the existing tick.** Observe (sensors → bus) →
Understand (`situation.update` on the tick and on `app_focused`) →
Remember (stores + digest) → Think (`suggestions.consider`, pure) →
Plan (`day_plan`) → Assist (`Agenda.propose` / intents) → Learn
(outcomes → helpfulness, confirmations → Beliefs). No new scheduler,
no new thread.

---

## 3. Phases in detail

### P0 - Land the current work · S

Nothing below should be built on an uncommitted tree.

1. Commit the Phases 1-4 working tree as the plan's per-phase commits
   (the user said "no need to commit" on 2026-11-12; this plan assumes
   that changes before P2 starts - confirm).
2. Launch the app live once; walk through a tap, a reminder, "plan
   today", the day view. Note anything broken in `NIKKI_MASTER_PLAN.md`.
3. Confirm the three Phase 0 decisions still waiting: faster-whisper as
   a dependency, "forget everything" also erasing `history.txt`, the
   gold tracker labelled simulated.

**Exit:** `git status` clean, app seen running, decisions recorded.

### P2 - Activity & session history · M

**Goal:** Nikki can say what you did, in segments, and keep a day's
shape forever without keeping its raw events.

| # | Task | Size | Touches |
|---|---|---|---|
| 2.1 | `mind/activity.py`: `ActivitySegment(start, end, app, project, kind, switches)`; `segments_from_journal(entries)` merges `context`/`segment` entries, closes on lock/idle, caps a stretch like `summarize_day` does; `switch_rate(segments, window_min)` | S | new; tests seed journal entries |
| 2.2 | Project key: `context.project_key_for(title, roots)` pure; `AppFocusSensor` publishes `app_focused` with `project` when `NIKKI_ACTIVITY_INSIGHTS` is on; registry of roots = folders under `PROJECTS_DIR` + `data/projects.json` | S | `ai/context.py`, `core/config.py`, journal `_EVENTS` |
| 2.3 | Widen `classify_focus`'s "coding" to the `_CODING_APPS` list `session_journal` already has (one list, shared) | S | `ai/context.py`, `ai/session_journal.py` |
| 2.4 | Count `build_failure` events into a rolling window (`activity.build_loop(events)` → failures in last N min) | S | `companion/dev_watch.py` unchanged; derivation only |
| 2.5 | `mind/digests.py`: `Digest.from_day(journal, day)` written on the first tick after midnight and on quit; `data/digests/`; `forget today/everything` delete them; `prune_old` never touches them | S | `core/state.py`, `ui/bubble.py` tick, commands |
| 2.6 | Consent: `NIKKI_ACTIVITY_INSIGHTS` + setup-wizard toggle + README section (what is recorded, what never is) | S | `ui/ui_setup.py`, `README.md` |
| 2.7 | "What did I do today / this morning?" answers from segments, not app minutes ("about 2 hours on Nikki in VS Code, then 40 minutes in Chrome, 6 switches an hour") | S | `automation/command_intents.py` |

**Exit:** seeded journal → expected segments and digest; project key
never leaks a title (test asserts no title substring in any event or
file); the command answers from real data; everything inert with the
switch off.

### P3 - User understanding · M-L

**Goal:** a `SituationModel` any consumer can read, that says what is
observed and what is guessed.

| # | Task | Size | Touches |
|---|---|---|---|
| 3.1 | `mind/beliefs.py`: `Belief` dataclass + `BeliefStore` (jsonl, `MemoryRecord` safeguards), promotion only via `confirm(belief_id)`; a Belief can be contradicted and retired | S | new |
| 3.2 | `mind/situation.py`: `Situation(activity, project, intent_guess, focus_state, stuck_signals, progress_hint)`; `update(snapshot, segments, recent_journal, beliefs)` pure; focus_state from switch rate + idle; stuck from build loop, same-file bounce, error-looking terminal titles are **not** read - only counts of build failures and switches | M | new; `ContextSnapshot` gains `situation` |
| 3.3 | Confirm-to-promote: when `intent_guess.confidence` ≥ floor and the user is free, one question per day per project through a `threads` kind `CONFIRM_SITUATION`; yes → confirmed Belief, no → retire guess and raise the floor for that project | S | `ai/threads.py`, `ui/ui_agenda.py` |
| 3.4 | "What am I doing? / What do you think I'm working on?" answers with the split: "I can see VS Code on Nikki for 50 minutes (observed). My guess is you're fixing the planner tests (inferred, medium). You told me this morning the goal was the P2 commit (confirmed)." | S | commands |
| 3.5 | Feed `Situation` into `llm.build_context` as three labelled lines, replacing the raw `recent_app` | S | `ai/llm.py` |
| 3.6 | `character_brain` reads `situation.focus_state`; `SUPPORT_FOCUS` eligibility uses it instead of only `focus_minutes` | S | `ai/goals.py`, `ui/ui_wander.py` |

**Exit:** situation tests for the brief's example (VS Code on Nikki,
errors, terminal/browser switching, same file reopened → "working on
Nikki, hit issues", confidence stated); no Belief is ever created
`confirmed` outside `confirm()` (test); the question is asked at most
once a day; HUD shows the situation line.

### P4 - Memory & contextual recall · M

**Goal:** one question - "what do we know that matters right now?" -
answered from every store, and the user can see and fix the answer.

| # | Task | Size | Touches |
|---|---|---|---|
| 4.1 | `mind/recall.py`: `recall(state, query, now, limit)` → ranked `Recollection(text, source_store, ts, score)` over facts, episodes, journal, digests, beliefs, tasks, projects; scoring = keyword overlap (reuse `llm._keywords` / `_pick_relevant`) × recency × importance | M | new; `llm.build_context` becomes a thin caller |
| 4.2 | "Continue from yesterday / where was I?" → yesterday's digest + last project + open tasks + last confirmed Belief → one spoken answer and the day view opens on it | S | commands, `ui/ui_day_view.py` |
| 4.3 | Memory inspector: "what do you remember about X" lists Recollections with their store and date; "forget that" / "that's wrong, it's Y" edits the record (semantic facts already support this; extend to beliefs, projects, tasks) | S | commands, stores |
| 4.4 | Decision and experience memory: `reflection.py` prompt gains two kinds, `decision` ("chose X because Y") and `lesson` ("X failed, Y fixed it"), stored as facts with those predicates; heuristic fallback captures "I'll go with …" / "that fixed it" phrases | S | `ai/reflection.py`, `ai/semantic_memory.py` |
| 4.5 | Embedding recall (the Phase 2 leftover) behind `NIKKI_EMBED_RECALL`: a small local model, index rebuilt on the tick, only re-ranks what 4.1 returns | M | new, optional |

**Exit:** "continue from yesterday" test with seeded digest + tasks →
expected project and next step; inspector lists every store a term
appears in; forgetting removes it from all of them; 4.5 off by default
and the suite does not load the model.

### P5 - Project intelligence · L

**Goal:** Nikki knows which project you are in, what state it is in,
and what the next sensible step is - from consented, read-only signals.

| # | Task | Size | Touches |
|---|---|---|---|
| 5.1 | `mind/projects.py`: `ProjectRegistry` (`data/projects.json`: root, name, consent, last_seen, notes); "track this project" / "stop tracking" commands; the P2 project key reads this registry | S | new, commands |
| 5.2 | Git signals, read-only, on the tick for the active project only: branch, dirty file count, last commit age and subject, via `git` subprocess with a timeout; never reads diffs or file contents | S | new |
| 5.3 | `ProjectMemory`: per project - phase, recent modules (from commit subjects, not file contents), decisions and lessons (P4.4 facts tagged with the project), pending tasks (P6), known failing builds | M | new; `recall.py` includes it |
| 5.4 | Error intelligence: build loop (P2.4) + "same file reopened N times" + long dirty tree → `Situation.stuck_signals`; suggestion kind `debug_offer` (P7) | S | `situation.py` |
| 5.5 | Task extraction from conversation: `reflection.py` adds `task` kind ("I need to …", "TODO …") → proposed tasks in a review list, never silently added (D2) | S | `ai/reflection.py`, `tasks.py` |
| 5.6 | Next-step suggestion: pure ranking over pending tasks, failing builds, stale branches, missing README/CHANGELOG entry since last commit; LLM phrasing optional | M | `projects.py` |
| 5.7 | "Where is Nikki at? / What should I do next on Nexus Alpha?" command | S | commands |

**Exit:** a temp git repo + seeded tasks → expected project state and
ranked next steps; no subprocess call outside consented roots (test);
no file content ever read (grep test over the module); works with git
missing (inert).

### P6 - Planning & tasks · L

**Goal:** "help me plan today" builds a realistic plan from what Nikki
knows, and unfinished work moves rather than piles up.

| # | Task | Size | Touches |
|---|---|---|---|
| 6.1 | `mind/tasks.py`: `Task(id, text, project, priority, estimate_min, due, status, created, carried_over, source)`; `TaskStore` wraps `NotesStore`'s todo file (one file, new optional fields, old entries still load); voice parsers extend the existing ones ("high priority", "about an hour", "by Friday") | M | `companion/notes.py`, new |
| 6.2 | `mind/user_goals.py`: `UserGoal(horizon: week/month/long, text, milestones, progress, linked_tasks)`; set only by the user ("my goal this week is …") or by confirmation of a proposed one (D2) | S | new, commands |
| 6.3 | Working preferences: `data/work_prefs.json` (work hours, deep-work block length, break every N min, no-meeting mornings) seeded from habits (`memory.py`) as *inferred* and confirmed once in the wizard | S | `ui/ui_setup.py`, `beliefs.py` |
| 6.4 | `mind/day_plan.py`: `build_plan(now, calendar_events, tasks, prefs, yesterday_digest, goals)` pure → `DayPlan(blocks)`: meetings fixed, tasks by priority/due/goal into free time, breaks inserted, estimates respected, overflow listed as "not today"; `replan(plan, now, done)` after lunch | M | new; `calendar_ics`, `meetings.py` |
| 6.5 | Carry-over: unfinished tasks at the evening digest → `carried_over += 1`; the morning briefing names them; a task carried three times triggers a "drop, shrink or schedule?" question instead of another carry | S | `digests.py`, `companion/daily.py` |
| 6.6 | "Help me plan today" replaces the free-text `PLAN_TODAY` answer: speaks the plan's top three blocks, opens the day view with the full plan; "move X to tomorrow", "I finished X" edit it | M | commands, `ui/ui_day_view.py` |
| 6.7 | Weekly review (Sunday evening or Monday morning, agenda proposal): goals progress, tasks done/carried, top project minutes, one question - "keep, change or drop this goal?" | S | `companion/daily.py`, `insights.py` (P9 shares) |
| 6.8 | Decision engine (brief #7): `mind/decide.py` - `recommend(question, recall_results, plan, situation)` → `Recommendation(option, reasons, alternatives, uncertainty)`; heuristic for "what should I prioritise" (due, goal link, blocking), LLM for open questions; always spoken with the reasons | S | new |
| 6.9 | Planner tools: `add_task`, `plan_today`, `set_goal`, `recommend` added to `AIPlanner.TOOL_DEFINITIONS`, all LOW risk | S | `ai/planner.py` |

**Exit:** `build_plan` tests: meetings never double-booked, breaks
present, estimates sum within work hours, overflow named; carry-over
test for the three-strikes rule; "help me plan today" spoken + day
view updated; no task or goal is created from an inference without a
yes (test).

### P7 - Proactive assistance & feedback · M

**Goal:** Nikki offers help at the right moments, and gets quieter
about what you keep declining.

| # | Task | Size | Touches |
|---|---|---|---|
| 7.1 | `mind/suggestions.py`: `Suggestion(kind, text, urgency, evidence, thread)`; `SuggestionLog` (`data/suggestions.jsonl`): shown/accepted/dismissed/snoozed/ignored; `helpfulness(kind)`; `propose()` gains `kind` and scales urgency/TTL from it (D7) | M | `ai/agenda.py`, `ai/threads.py` |
| 7.2 | Triggers as pure `consider(situation, plan, digest, log)` → list of Suggestions, run on the tick: build loop → `debug_offer`; long deep-work block → `break_offer` (reuse `SessionTracker`); meeting in 10 min with a linked project → `meeting_prep`; task carried → `reschedule_offer`; switch rate high for 20 min → `focus_offer`; tracked project idle past a goal milestone → `milestone_nudge`; end of day → the recap (exists) plus "mark what you finished" | M | new |
| 7.3 | Every suggestion dismissible by voice/nod/shake and from the bubble; "why did you suggest that?" answers from `evidence` through the existing trace | S | `ui/ui_agenda.py`, commands |
| 7.4 | Restraint rules in the arbiter: per-kind cooldown from helpfulness; never more than one suggestion per focus block; none while `focus_state == deep` unless urgency ≥ URGENT | S | `core/speech_arbiter.py` |
| 7.5 | Weekly "suggestions report" in the dashboard (P9): shown vs accepted per kind | S | `insights.py` |

**Exit:** each trigger has a seeded test; a kind dismissed twice is not
proposed again within 24 h (test); `talk_report.py` after a live week
shows unprompted lines/hour at or below the M8 level.

### P8 - Learning & career · M

| # | Task | Size | Touches |
|---|---|---|---|
| 8.1 | `mind/learning.py`: `Topic(name, status, covered_subtopics, last_session, source)`; fed by interview results (`InterviewStore` weak areas), "I'm learning X", and confirmed project tech (profile skills) | S | new |
| 8.2 | Roadmap: ordered subtopics per topic from a small built-in table (NumPy, system design, …) extendable by the user; `next_exercise(topic, available_min)` picks by time | M | new |
| 8.3 | Suggestion kind `learning_next` (P7) when a learning habit's hour arrives or a free block ≥ 30 min exists in the plan | S | `suggestions.py` |
| 8.4 | Career goals live in `user_goals` with horizon `long`; interview topics link to them; the weekly review includes one line on them | S | `user_goals.py` |

**Exit:** the brief's example (days on NumPy arrays → "try a marks
analysis exercise next") from seeded topics; interview weak topic
appears as a learning gap without any new recording.

### P9 - Analytics & reflection · M

| # | Task | Size | Touches |
|---|---|---|---|
| 9.1 | `mind/insights.py`: `weekly(digests)` / `monthly(digests)` → project minutes, segments, switch rate trend, tasks done vs carried, goals progress, suggestion helpfulness, interruptions (meetings, build loops), user-confirmed accomplishments | S | new |
| 9.2 | `ui_dashboard.py` window: today / week / month tabs, read-only, built from 9.1; the same numbers the voice answers use | M | new UI, menu entry |
| 9.3 | Outcome tracking: "I finished X" / "done with the auth bug" → confirmed accomplishment in the digest; the dashboard shows accomplishments first and screen time second | S | commands, `digests.py` |
| 9.4 | Daily/weekly/monthly spoken reports share the heuristic text with the window; LLM prose optional | S | `companion/daily.py` |

**Exit:** roll-ups from seeded digests match by hand; the window renders
with zero digests; no number in the UI comes from anywhere but
`insights.py`.

### P10 - Advanced autonomy · later

Multi-step help inside a project (run the test suite the user names,
read the failing test's name back, open the file) under the existing
`Risk` tiers and UI-automation policy. Not planned in detail until P5-P7
have run live for a few weeks and the suggestion log says what is
actually used.

---

## 4. Production rules (apply to every phase)

- Local processing by default; a model call only where D6 allows it,
  never with titles, file contents or raw journal lines.
- Explicit consent (`NIKKI_ACTIVITY_INSIGHTS`) for everything in P2+;
  the README lists what is recorded and what never is.
- Observed / inferred / confirmed is a field, not a convention (D2);
  tests assert it.
- Every inference carries a confidence and the evidence it rests on;
  "why did you say / suggest that?" answers from it.
- No goal, task or project is created from an inference without a yes.
- Every store answers to "forget today" / "forget everything" and to the
  inspector.
- No screenshots, no window titles leaving the sensor, no keystrokes.
- Every suggestion is dismissible and its outcome recorded.
- Every action goes through the intents `REGISTRY` and its confirm
  threads; nothing new speaks except through `Agenda` and the
  Orchestrator's speech door.
- One phase at a time; each task its own green commit; a live run at the
  end of each phase and a note in this file.

## 5. Decisions to confirm before P2

1. P0 commits the Phases 1-4 tree first (this plan assumes yes).
2. Module home: `nikki/mind/` (recommended) versus spreading the engines
   across `ai/` and `companion/`.
3. Project roots: folders under `PROJECTS_DIR` are auto-offered for
   tracking (recommended) versus each added by voice.
4. Digest retention: forever until deleted (recommended) versus a cap.
5. Embedding recall (P4.5) in scope or stays a leftover.
6. Weekly review day: Sunday evening (recommended) or Monday morning.

## 6. Start here

P0, then P2.1 → 2.2 → 2.5 in that order: segments are pure over
existing journal entries (no new sensing), the project key is the one
new signal and the only privacy-sensitive step, and the digest is what
every later phase reads. After those three, "what did I do today?"
(2.7) is the first user-visible change and the first live check.
