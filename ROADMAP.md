# Nikki — Living Companion Roadmap

Ground rules for this roadmap:

- **No rewrites.** `moods.py`, `affection.py`, `music_sense.py`, `presence.py`, `notifications.py`,
  `battery.py`, `window_avoid.py`, `games.py`, `reminders.py`, `special_days.py`, `history.py` are
  kept as-is and *wrapped*, not reimplemented. Every phase below states which existing module it
  reuses and what thin new layer it adds on top.
- **One new architectural spine, added early, never duplicated later.** Phase 0 introduces a
  single `NikkiState` object and an event bus built on the `_Signals(QObject)` pattern already in
  `ui.py`. Every later phase publishes/subscribes through that bus instead of adding its own
  polling `if` into `Bubble._on_anim_tick()`.
- **Every phase ends with a manual smoke test and, where the logic is pure (no Qt/hardware), an
  automated test in `tests/`.** A phase is not "done" until its test step passes. Do not start the
  next phase until the current one's tests pass.
- **Feature flags stay off by default** for anything hardware/privacy sensitive (camera, mic,
  notifications) — this already exists as an env-var pattern (`NIKKI_PRESENCE_SCAN`,
  `NIKKI_NOTIFICATIONS`); new sensors follow the same pattern rather than inventing a new one.

---

## Phase 0 — Architectural Spine (event bus + unified state)

**Goal:** stop the two disconnected state pools (`commands.State` vs. `Bubble`'s instance
attributes) from growing further apart, before adding anything new to either.

**Build:**
- `nikki/state.py` — `NikkiState`: a single dataclass-like object holding references to the
  *existing* stores (`Affection`, `ReminderStore`, gesture controller) plus new fields added in
  later phases (needs, traits, context). It does not reimplement any of those stores' logic — it
  just holds one instance of each so there's one object to pass around.
- `nikki/bus.py` — `EventBus`: generalizes the existing `_Signals(QObject)` pattern in `ui.py`
  into `publish(event_name, **payload)` / `subscribe(event_name, callback)`, still backed by Qt
  signals so it stays thread-safe across the worker thread / Qt UI thread split that already
  exists. `ui.py`'s two current signals (`state_changed`, `quit_requested`) become the first two
  events on this bus — ported, not duplicated.
- Wire `Bubble._on_anim_tick()`'s existing checks (`_check_proximity`, `_check_music`,
  `_check_presence`, `_check_notifications`) to publish events on the bus *in addition to* their
  current direct behavior, so later phases can subscribe without touching `ui.py` again.

**Test after this phase:**
- Automated (`tests/test_bus.py`): publish an event with a payload, assert a subscribed callback
  receives it; assert an unsubscribed callback does not.
- Manual: run Nikki as today (`start_nikki.bat`), confirm existing behavior is bit-for-bit
  unchanged — proximity greeting, music dance, notification speech, tap response, drag/teasing,
  affection persistence across restart. This phase must be invisible to the user.

---

## Phase 1 — Needs Vector

**Goal:** replace "nothing but Affection" with the multi-need model from the vision doc, without
touching how Affection itself is scored.

**Build:**
- `nikki/needs.py` — `Needs`: Energy, Curiosity, Confidence, Stress, Playfulness, Sleepiness,
  Excitement as bounded floats (reuses the same JSON-file persistence pattern as `affection.py` —
  same shape, new file `data/needs.json`, not folded into `affection.json`). Passive decay/drift
  on a tick, same cadence as the existing 60s `_BACKGROUND_TICK_MS` worker-thread timer — hook
  into that timer, don't add a second one.
- Subscribe `Needs` to Phase 0 bus events (tap → +Excitement/-Stress, ignored-timeout → +Stress,
  drag/teased → +Stress, game_win → +Confidence) instead of adding new direct calls into `ui.py`.
- `Affection` is untouched; `Needs` is additive state alongside it in `NikkiState`.

**Test after this phase:**
- Automated (`tests/test_needs.py`): decay math (values move toward baseline over N ticks),
  clamping at bounds, each event→delta mapping fires the right change.
- Manual: leave Nikki idle 10+ minutes, confirm Sleepiness rises and is visible in a debug log/tray
  tooltip; interact (tap, drag) and confirm Excitement/Stress respond; restart the app and confirm
  needs persist from `data/needs.json`.

---

## Phase 2 — Personality Traits

**Goal:** make each install of Nikki behave slightly differently, using traits as *weights* on
top of the existing mood tables — not a parallel mood system.

**Build:**
- `nikki/personality.py` — `Personality`: Shy, Funny, Lazy, Explorer, Curious, Talkative, Smart,
  Mischievous, Helpful, Competitive as fixed floats generated once at first run (seeded RNG),
  persisted (same JSON pattern), effectively immutable afterward (a "birth chart", not a need).
- Personality does not add new animations. It multiplies existing knobs already in `moods.py`
  (`SIT_CHANCE`, `WANDER_PAUSE_MS`, `REVERSAL_CHANCE`) and existing wander code in `ui.py`
  (`_DRAG_ANNOY_THRESHOLD`, follow-session frequency) by trait-derived factors, e.g.
  `sit_chance * (1 + Lazy_trait)`. This is a read-only multiplier layer, no new state machine.

**Test after this phase:**
- Automated (`tests/test_personality.py`): generation stays within bounds and is deterministic
  under a fixed seed; multiplier functions produce expected scaled values at trait extremes (0 and
  1).
- Manual: delete `data/personality.json`, restart Nikki twice, confirm two visibly different
  behavior profiles (e.g. one sits much more, one wanders more) — the goal is a human-observable
  difference, not just a data change.

---

## Phase 3 — Context-Driven Mood Engine

**Goal:** make `moods.py`'s existing `pick_mood()` respond to more than time-of-day, without
replacing its table or its weighted-random selection logic.

**Build:**
- Extend `MOOD_WEIGHTS_BY_HOUR`-style weighting with a second weighting pass driven by
  `Needs` (Phase 1) and bus events from existing sensors (music playing, battery low, notification
  arrived) — these sensors already exist and already publish on the Phase 0 bus, so this phase is
  pure consumption, no new sensor code.
- `Bubble._change_mood()`'s random 3–7 min timer is replaced by: still-timed, but the weight table
  passed to `moods.pick_mood()` is now assembled from `(hour, needs, recent_events)` instead of
  `hour` alone. `moods.py`'s function signature/table format does not change shape — just gets a
  richer weights dict as input, which is how it's already designed to be called.

**Test after this phase:**
- Automated (`tests/test_mood_weighting.py`): given synthetic needs/event inputs, assert the
  assembled weight dict shifts the expected mood up/down (e.g. high Sleepiness increases "sleepy"
  weight; music playing increases "playful"/"excited" weight).
- Manual: play music and observe mood drifts toward playful/excited faster than silence; let
  battery run low (or simulate via `NIKKI_FAKE_BATTERY` if such a debug hook is added) and observe
  mood drifting toward sleepy/concerned.

---

## Phase 4 — Unified Desktop Context Engine

**Goal:** stop each sensor (`music_sense`, `presence`, `notifications`, `battery`,
`window_avoid`) from being a silo Bubble polls individually; give them one aggregation point, and
add the one real gap — foreground app/window-title awareness.

**Build:**
- `nikki/context.py` — `DesktopContext`: holds references to the *existing* sensor instances
  (`MusicMonitor`, `PresenceMonitor`, `NotificationMonitor`, `BatteryMonitor`) — does not
  reimplement their polling — and republishes their state changes as bus events in one place
  instead of `ui.py` calling each `.check()`/`.playing`/`.present` individually across five
  different `_check_*` methods.
- New sensor, same pattern as the others (background thread, `NIKKI_APP_AWARENESS` opt-in gate,
  `available()`/`.current_app` accessor): foreground window title/process via `win32gui`
  (already a dependency, used in `window_avoid.py`) — publishes `app_focused` events with an app
  name.
- A small declarative reaction table (app name → line/animation) consumed by Phase 9's reaction
  registry, seeded with 2-3 apps (VS Code, browser, a generic fallback) — not the full "Photoshop
  paints beside window" fantasy yet, just proving the pipe works end-to-end.

**Test after this phase:**
- Automated (`tests/test_context.py`): mock the four existing sensors, assert `DesktopContext`
  republishes each state change as exactly one bus event with correct payload, no duplicate
  events on unchanged state.
- Manual: switch focus between VS Code and browser, confirm Nikki's line/reaction changes
  accordingly within one poll interval; confirm toggling `NIKKI_APP_AWARENESS=0` fully disables the
  new sensor with zero behavior change (regression check against Phase 0's baseline).

---

## Phase 5 — Memory Engine (habit learning)

**Goal:** turn `history.py`'s write-only transcript log into something read back, and add the
first learned-routine behavior from the vision doc ("every day at 2pm you open Figma").

**Build:**
- `nikki/memory.py` — `MemoryStore`: does not replace `history.py`'s transcript/word-frequency
  files; adds a separate append-only event log (`data/memory/events.jsonl`) fed by the Phase 0 bus
  (app_focused, tap, game_win, etc.) with timestamps. A simple frequency/time-bucket analysis run
  on the 60s background tick detects repeated (event, hour-bucket, weekday) triples over a
  configurable window (default 14 days, matching the vision doc's example) and promotes them to
  `data/memory/habits.json`.
- Habit hits publish a `habit_detected` bus event; a subscriber speaks a line using the app name
  from the habit (e.g. "Design time!") — reuses the existing TTS call path in `ui.py`/`tts.py`,
  no new speech plumbing.

**Test after this phase:**
- Automated (`tests/test_memory.py`): feed synthetic timestamped events spanning 14+ simulated
  days with a repeating pattern, assert a habit is promoted; assert a one-off event never gets
  promoted; assert habits.json round-trips through save/load.
- Manual: cannot realistically wait 14 real days — instead, temporarily lower the detection window
  via an env var for manual testing (e.g. `NIKKI_HABIT_WINDOW_DAYS=1`), repeat an action at the
  same hour on 2 consecutive test days, confirm the line fires on the 2nd/3rd occurrence. Remove
  or reset the debug window after testing.

---

## Phase 6 — Relationship Unlocks

**Goal:** make `affection.py`'s existing 5-tier system actually gate content, closing the gap the
module's own docstring admits ("never access control or behavioral locks").

**Build:**
- No changes to `Affection`'s scoring/decay logic. Add a thin `unlocked_for(tier)` check,
  consulted by: Phase 5's habit lines (some only speak once Friend+), Phase 10's mini-game roster
  (extra games unlock at Close Friend), a small set of nickname strings (Best Friend only) used
  wherever `ui.py` currently addresses the user generically.
- Confirm/fix the existing gap noted in assessment: `Affection.greeting()` exists but had no
  confirmed call site — wire it into the tap flow in `ui.py` if still disconnected.

**Test after this phase:**
- Automated (`tests/test_relationship_unlocks.py`): assert `unlocked_for` returns correct
  booleans at each tier boundary (off-by-one at tier thresholds is the likely bug class here).
- Manual: use a debug command or manually edit `data/affection.json` score to cross each tier
  threshold, restart, confirm greeting/nickname/extra-game changes appear exactly at the
  documented thresholds (20/40/60/80) and not before.

---

## Phase 7 — Daily Routine Scheduler

**Goal:** autonomous time-of-day behavior blocks (wake/work/lunch/evening/night), distinct from
the existing manual "start my routine" voice command in `commands.py` (which stays as-is — it
opens apps on request; this phase is about unprompted behavior).

**Build:**
- `nikki/routine.py` — `RoutineScheduler`: a small table of (time-window → behavior-tag) reused
  by `moods.py`'s existing hour-bucket concept (morning/midday/evening/late_evening/night — same
  buckets, do not invent new ones). On bucket transition, publishes a `routine_transition` bus
  event; subscribers already built in earlier phases (mood weighting, idle antics) react — this
  phase adds no new animation code, just the transition trigger and a couple of one-line
  wake/sleep quips reusing the existing `_IDLE_ANTICS` text+audio flourish mechanism in `ui.py`.

**Test after this phase:**
- Automated (`tests/test_routine.py`): given synthetic clock times crossing bucket boundaries,
  assert exactly one `routine_transition` event fires per boundary crossing (not per tick).
- Manual: use a debug clock override (or wait across a real bucket boundary) and confirm the
  wake/sleep quip fires once, mood weighting visibly shifts, no duplicate firing on subsequent
  ticks within the same bucket.

---

## Phase 8 — Idle Activities Library

**Goal:** give idle time content beyond wander/sit, using the existing `_IDLE_ANTICS` mechanism
as the template rather than building a new animation system.

**Build:**
- Extend the existing idle-antic pattern (`ui.py`) with a small registry of activities (reading,
  light exercise, drawing) as data entries — text/audio flourish plus a duration — selected
  probabilistically weighted by Phase 2 personality traits (Explorer picks "reading" less,
  Curious picks it more) and Phase 1 needs (low Energy → exercise less likely). No new sprite
  work required if activities reuse existing sit/idle poses; if new sprites are wanted, that is a
  separate art task, not in scope here.

**Test after this phase:**
- Automated (`tests/test_activities.py`): weighted selection respects trait/need inputs at
  extremes (deterministic under fixed seed).
- Manual: observe idle periods over a session, confirm variety (not the same antic every time) and
  confirm no antic overlaps/interrupts an active wander or drag.

---

## Phase 9 — Generalized Reaction Registry

**Goal:** replace the hardcoded `if` chain in `_on_anim_tick` (proximity/music/presence/
notification checks) with a declarative table, now that Phase 0's bus carries all these events
anyway.

**Build:**
- `nikki/reactions.py` — a `{event_name: [(condition, response)]}` table. Existing hardcoded
  reactions (proximity greeting, music dance, presence greeting, notification speech, pickup/drag
  teasing) are ported into table entries — same trigger conditions and same response lines/anims,
  verified against `_PROXIMITY_LINES`/`_MUSIC_LINES` etc. line-for-line so no content is lost. New
  entries (click→jump, double-click→surprised, meeting-started→quiet-mode using the existing
  `meetings.py` data) are added as table rows, not new `if` branches in `ui.py`.
- `ui.py`'s `_check_*` methods are deleted once ported and replaced by one dispatcher that
  consults the table via bus subscription.

**Test after this phase:**
- Automated (`tests/test_reactions.py`): every ported entry produces the same output as the old
  hardcoded logic did (regression table, one case per migrated reaction).
- Manual: full regression pass over every reaction listed in the Phase 0 baseline, plus explicit
  test of the new click/double-click/meeting reactions.

---

## Phase 10 — Mini-Games Expansion

**Goal:** add to `games.py`'s existing 4 games using its established pattern
(`listen_fn`/`say_fn` injection, pure logic, `affection.record("game_win")` on win) — no new game
architecture.

**Build:**
- Add hide-and-seek (cursor-based, reuses Phase 4's mouse-position awareness if added, or a
  simple timer-based variant), memory-cards, reaction-time game — each as a new function in
  `games.py` following the exact signature shape of the existing four, registered in
  `commands.py`'s existing trigger-phrase dispatch, gated by Phase 6 relationship tiers where the
  vision doc calls for gating.

**Test after this phase:**
- Automated (`tests/test_games.py`, extending existing game tests if present): each new game's
  pure logic — win/lose conditions, edge cases (empty input, repeated guesses) — matches the
  existing test style for the 4 current games.
- Manual: play each new game end-to-end via voice, confirm `game_win` still correctly updates
  affection/needs (Confidence, per Phase 1), confirm tier-gated games are actually hidden below
  their unlock threshold.

---

## Phase 11 — Contextual AI Conversation

**Goal:** replace `commands.py`'s flat 40-phrase `if/elif` for *unmatched* input only — matched
commands keep their exact current fast-path behavior, this phase does not touch them.

**Build:**
- Route only the existing "I'm still learning that one" fallback path through an LLM call, with a
  context payload assembled from `NikkiState` (Phase 0): recent needs, current mood, last N
  memory-log events (Phase 5), affection tier. This is additive at the single fallback call site
  in `commands.py` — the dispatcher's matched-phrase branches are untouched.
- Explicit scope boundary: no cloud call for anything already handled by existing intents (that
  would regress reliability and cost for zero benefit).

**Test after this phase:**
- Automated: mock the LLM client, assert the context payload assembled from `NikkiState` matches
  expected shape/content for a fixed fake state; assert matched-phrase commands never reach the
  LLM path (regression guard).
- Manual: say something outside the existing 40 phrases (e.g. "I'm tired"), confirm the reply
  references actually-current session context (not generic), confirm existing commands ("what
  time is it", trivia trigger, etc.) are unaffected in latency/behavior.

---

## Phase 12 — Physics Extensions

**Goal:** add climbing/sliding/desktop-icon interaction on top of the existing wander/drag state
machine in `ui.py`, not a new physics module — the vision doc's "physics" is really more
animation-state-machine than a real physics sim, matching what's already there.

**Build:**
- Window-move reaction (lose balance/slide) subscribes to a `window_moved` bus event (new
  small win32 hook, same style as `window_avoid.py`); reuses existing drag-state visuals where
  possible.
- Desktop-icon peek/hide as new wander-target types alongside the existing corner/edge-patrol
  targets in `_start_new_wander` — same target-selection function, new target category.

**Test after this phase:**
- Automated: target-selection unit test confirms icon-type targets are chosen at expected
  frequency and respect `window_avoid.blocked_rects()`.
- Manual: move a window under/near Nikki, confirm slide/grab reaction; confirm icon peek/hide
  looks intentional, not glitchy, across a few desktop icon layouts.

---

## Phase 13 — Unified Save System

**Goal:** now that ~8 modules each do their own "plain JSON, best-effort, swallow OSError" save
(by this point: affection, needs, personality, memory/habits, reminders, special_days, meetings,
history), collapse the *pattern* into one helper without migrating file formats or breaking
existing save files.

**Build:**
- `nikki/save.py` — `load_json(path, default)` / `save_json_atomic(path, data)` (atomic
  write-then-rename, which the current ad hoc implementations don't all do — this is the one
  actual bug-fix bundled into this phase, since concurrent 60s-tick saves + Qt-thread saves are a
  real corruption risk). Existing modules are switched to call this helper; file paths and JSON
  shapes are unchanged so old `data/*.json` files load without migration.

**Test after this phase:**
- Automated (`tests/test_save.py`): atomic write survives a simulated crash mid-write (kill
  before rename, confirm old file intact); load returns `default` on missing/corrupt file without
  raising.
- Manual: run full app, force-quit mid-session a few times, confirm no `data/*.json` file is ever
  left truncated/corrupted; confirm all existing data (affection score, reminders, memory habits)
  survives across restarts exactly as before the refactor.

---

## Summary table

| Phase | Adds | Reuses (no rewrite) | New module |
|---|---|---|---|
| 0 | Event bus, unified state | `_Signals` pattern | `state.py`, `bus.py` |
| 1 | Needs vector | Affection's persistence pattern, 60s tick | `needs.py` |
| 2 | Personality traits | `moods.py` tables as multiplier targets | `personality.py` |
| 3 | Context-driven mood | `moods.pick_mood()`, `MOOD_WEIGHTS_BY_HOUR` | (extends `moods.py` caller, no new file) |
| 4 | Unified context + app awareness | `music_sense`, `presence`, `notifications`, `battery`, `window_avoid` | `context.py` |
| 5 | Habit memory | `history.py` (left intact), TTS path | `memory.py` |
| 6 | Relationship unlocks | `affection.py` tiers (untouched logic) | (extends `affection.py` usage) |
| 7 | Daily routine | `moods.py` hour buckets, `_IDLE_ANTICS` | `routine.py` |
| 8 | Idle activities | `_IDLE_ANTICS` pattern | (extends `ui.py` registry) |
| 9 | Reaction registry | Ports existing `_check_*` logic verbatim | `reactions.py` |
| 10 | More mini-games | `games.py` function pattern | (extends `games.py`) |
| 11 | Contextual AI fallback | `NikkiState`, existing fallback call site | (extends `commands.py`) |
| 12 | Physics extensions | `window_avoid.py`, drag state machine | (extends `ui.py`) |
| 13 | Atomic save helper | All existing JSON stores, paths unchanged | `save.py` |

Each phase is independently shippable and testable; none require a later phase to function, so
this can pause at any boundary with a working, regression-tested build.
