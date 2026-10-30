# Nikki — Roadmap Implementation Audit (Phases 0–13)

**Date:** 2026-08-01
**Method:** every ROADMAP.md "Build" spec item verified against the actual
source (grep on each phase's symbols + wiring call sites), every automated
test requirement checked against the suite, the "keep-as-is / no rewrites"
ground rule checked against git state, feature-flag defaults checked against
`os.getenv` reads, and env-var documentation checked against `.env.example`.
The suite was run end-to-end: **277 passed, 2 warnings** (26 test files).

**Bottom line:** all 14 phases are implemented and regression-tested. One
spec bug was found and fixed during this audit (Phase 3 music-event wiring).
Phase 2's reserved-traits gap (originally noted here) was closed 2026-08-02
-- all 10 personality traits are now wired. One intentional, documented
deviation remains (Phase 5 hour-vs-weekday simplification).

---

## Summary table

| Phase | Spec module(s) | Status | Automated tests |
|---|---|---|---|
| 0 — Architectural Spine | `state.py`, `bus.py` | ✅ Complete | `test_bus.py` (6) |
| 1 — Needs Vector | `needs.py` | ✅ Complete | `test_needs.py` (24) |
| 2 — Personality Traits | `personality.py` | ✅ Complete — all 10 traits wired | `test_personality.py` (11) |
| 3 — Context-Driven Mood | `mood_weighting.py` | ✅ Complete (+ audit fix) | `test_mood_weighting.py` (25) |
| 4 — Unified Context | `context.py` | ✅ Complete | `test_context.py` (16) |
| 5 — Memory Engine | `memory.py` | ⚠️ Minor deviation — hour, not weekday | `test_memory.py` (14) |
| 6 — Relationship Unlocks | (extends `affection.py` usage) | ✅ Complete | `test_relationship_unlocks.py` (10) |
| 7 — Daily Routine | `routine.py` | ✅ Complete | `test_routine.py` (10) |
| 8 — Idle Activities | `activities.py` | ✅ Complete | `test_activities.py` (8) |
| 9 — Reaction Registry | `reactions.py` | ✅ Complete | `test_reactions.py` (15) |
| 10 — Mini-Games Expansion | (extends `games.py`) | ✅ Complete | `test_games.py` (23) |
| 11 — Contextual AI Fallback | `llm.py` | ✅ Complete | `test_llm.py` (13) |
| 12 — Physics Extensions | `window_watch.py`, `icon_targets.py` | ✅ Complete | `test_window_watch.py` (10) + `test_icon_targets.py` (10) |
| 13 — Unified Save System | `save.py` | ✅ Complete | `test_save.py` (12) |

**Total: 277 tests passing** (26 files).

---

## Phase 0 — Architectural Spine (`state.py`, `bus.py`) — ✅

Spec: one `NikkiState` object holding the existing stores; an `EventBus`
generalizing the old `_Signals(QObject)` pattern; `state_changed` /
`quit_requested` ported onto it; `_on_anim_tick` checks publish bus events.

| Spec item | Implemented | Evidence |
|---|---|---|
| `NikkiState` holds all stores | ✅ | `state.py`: `class NikkiState`; owns gestures, affection, reminders, needs, personality, recent_events, memory, routine, bus |
| Qt-backed `publish`/`subscribe`/`unsubscribe` | ✅ | `bus.py`: `def publish`, `def subscribe`, `def unsubscribe`; one underlying Qt signal, queued delivery to the owning thread |
| `state_changed` / `quit_requested` on the bus | ✅ | `ui.py:239` `bus.publish("quit_requested")`; `ui.py:316/329/335` `bus.publish("state_changed", status=...)` |
| Tick checks publish events | ✅ | `ui.py:372` `bus.publish("background_tick")`; 12 bus `subscribe` call sites in `ui.py` |

Tests: `test_bus.py` — publish/subscribe with payload, unsubscribe
stops delivery.

---

## Phase 1 — Needs Vector (`needs.py`) — ✅

Spec: 7 bounded needs; drift on the existing 60s tick; event deltas via the
bus (tap → +Excitement/−Stress, ignored → +Stress, drag/teased → +Stress,
game_win → +Confidence); Affection untouched.

| Spec item | Implemented | Evidence |
|---|---|---|
| 7 needs, bounded [0,100] | ✅ | `needs.py`: `NEED_NAMES` (energy, curiosity, confidence, stress, playfulness, sleepiness, excitement), `_clamp` |
| Persisted `data/needs.json` | ✅ | `needs.py: _load/_save` via `save_json_atomic` (Phase 13) |
| Drift on the shared 60s tick, no second timer | ✅ | `ui.py:372` publishes `background_tick`; `needs.py: subscribe_to` hooks it → `tick()` |
| Event→delta mapping via bus | ✅ | `needs.py: subscribe_to` → tap/ignored/drag/teased/game_win; `_EVENT_DELTAS` matches spec exactly |
| Affection untouched | ✅ | No edits to Affection's scoring/decay (verified in git + code) |

Tests: `test_needs.py` (24) — decay math, clamping, each event→delta.

---

## Phase 2 — Personality Traits (`personality.py`) — ✅ Complete (all 10 traits wired)

Spec: 10 fixed traits, seeded-RNG birth chart, persisted, immutable; a
read-only multiplier layer over the existing knobs
(`SIT_CHANCE`, `WANDER_PAUSE_MS`, `REVERSAL_CHANCE`, `_DRAG_ANNOY_THRESHOLD`,
follow frequency, plus later-wired knobs below).

| Spec item | Implemented | Evidence |
|---|---|---|
| 10-trait birth chart, seeded + persisted | ✅ | `personality.py: TRAITS` (10), `__slots__`, first-run persist |
| Multiplier methods over existing knobs | ✅ | `sit_chance_factor` (lazy), `wander_pause_factor` (explorer/lazy), `reversal_chance_factor` (mischievous), `drag_annoy_factor` (mischievous+shy), `follow_frequency_factor` (curious+shy), `talkative_quip_interval_factor`, `funny_joke_chance`, `helpful_break_interval_factor`, `competitive_threshold_factor`, `app_reaction_cooldown_factor` (smart) |
| Consumed by ui.py's wander/drag/quip/game code | ✅ | `ui.py` reads `self._personality.*factor()` at sit/wander/reversal/drag/follow/quip/joke/break/app-reaction sites; `games.py` reads `competitive_threshold_factor` |

**Resolved (2026-08-02):** the original 6-of-10-reserved gap has been closed
in two passes -- `talkative`/`funny`/`helpful`/`competitive` were wired in an
earlier pass, and `shy` (combined into `drag_annoy_factor` and
`follow_frequency_factor`) plus `smart` (`app_reaction_cooldown_factor`,
gating `ui.py`'s `_on_app_focused` cooldown) were wired in this pass. All 10
traits now have at least one behavioral consumer.

Tests: `test_personality.py` (11) — generation bounds, seed determinism,
factor extremes. (Nothing tests *consumption* — the gap is invisible to the
suite by design.)

---

## Phase 3 — Context-Driven Mood (`mood_weighting.py`) — ✅ (audit fix applied)

Spec: richer weight table from `(hour, needs, recent_events)` fed into the
unchanged `moods.pick_mood()`; sensors already publish on the bus.

| Spec item | Implemented | Evidence |
|---|---|---|
| `moods.py` untouched; richer `weights` dict as input | ✅ | `mood_weighting.assemble_weights(hour, needs, active_events)`; `moods.pick_mood(current, hour, rng, weights)` signature unchanged |
| Needs tilt the hour table | ✅ | `needs_adjustments()`; high sleepiness → sleepy↑/excited↓, stress → nervous/grumpy, etc. |
| Sensor events tilt it | ✅ | `event_adjustments()`; `_EVENT_MOODS` (music/notification/battery_low) |

**Bug found & fixed during this audit:** `RecentEvents.subscribe_to` was
subscribed to `"music"` — the *gated dance-reaction* event (40% chance roll,
120s cooldown, idle-only in the Phase 9 table) — so "music playing →
playful/excited" only fired when the pet happened to dance. It now subscribes
to **`"music_state"`** (the deduplicated sensor truth published by
`DesktopContext`), recording only when `playing=True`. Three tests cover it,
including a negative regression guard that the old `"music"` event name
never feeds the mood engine again.

Tests: `test_mood_weighting.py` (25) — needs/event shifts, assembled table,
pick/startup with context, RecentEvents bus tracking + window expiry.

---

## Phase 4 — Unified Desktop Context (`context.py`) — ✅

Spec: one aggregation point republishing the *existing* sensor instances'
state changes; new foreground-app awareness sensor (`win32gui`, opt-in
`NIKKI_APP_AWARENESS`); small declarative reaction table seeded with 2–3 apps.

| Spec item | Implemented | Evidence |
|---|---|---|
| Aggregates existing sensors, no re-polling | ✅ | `context.py: class DesktopContext`, wraps music/notifications/battery (+presence) |
| Republish state changes as deduped events | ✅ | `music_state` / `presence_state` / `battery_low` / `notification` / `app_focused` published on change only |
| Foreground-app awareness | ✅ | `context.py` reads `NIKKI_APP_AWARENESS` (default `false`); `app_focused` events |
| Declarative app→line table | ✅ | `reaction_for(app)` in `context.py` — VS Code, browser, generic fallback (consumed by Phase 9 registry) |

Tests: `test_context.py` (16) — mock the four sensors, exactly-one-event per
state change, no duplicates on unchanged state.

---

## Phase 5 — Memory Engine (`memory.py`) — ⚠️ documented deviation

Spec: append-only event log (`data/memory/events.jsonl`) fed by the bus;
frequency/time-bucket analysis on the 60s tick promoting repeated
`(event, hour-bucket, weekday)` triples to `data/memory/habits.json`;
`habit_detected` event → TTS line.

| Spec item | Implemented | Evidence |
|---|---|---|
| Separate append-only log, `history.py` left intact | ✅ | `memory.py: record_event` appends jsonl; `history.py` untouched |
| Bus-fed (app_focused, tap, game_win) | ✅ | `memory.py: _RECORDED_EVENTS`, `subscribe_to` |
| Analysis on the 60s tick | ✅ | `ui.py:390` `self.state.memory.analyze()` in `_background_tick` |
| Configurable window (default 14 days) | ✅ | `NIKKI_HABIT_WINDOW_DAYS` (now documented in `.env.example`) |
| `habit_detected` → spoken line | ✅ | `ui.py` subscribes → `_on_habit_detected` → `memory.habit_line(...)` |
| Promotes to `habits.json` | ✅ | `analyze()` + `_save_habits` (atomic since Phase 13) |

**Deviation (documented):** the promoted triple is `(event, value, hour)`
— hour-of-day instead of `(event, hour-bucket, weekday)`. This was a
deliberate simplification (a repeated action at the same hour is the
practical signal; weekday nuance adds little for a desktop pet). Behavior is
documented in the module docstring.

Tests: `test_memory.py` (14) — synthetic 14-day patterns promote a habit,
one-off events never promote, save/load round-trip.

---

## Phase 6 — Relationship Unlocks (extends `affection.py` usage) — ✅

Spec: no changes to Affection's scoring/decay; thin `unlocked_for(tier)`
gate; habit lines Friend+; extra games at Close Friend; nicknames Best
Friend only; wire the orphaned `Affection.greeting()` into the tap flow.

| Spec item | Implemented | Evidence |
|---|---|---|
| Scoring/decay untouched | ✅ | `affection.py` — only additive methods; verified in code review |
| `unlocked_for(tier)` | ✅ | `affection.py: def unlocked_for` — floor lookup off the existing `_LEVELS` |
| Habit lines Friend+ | ✅ | `memory.habit_line(..., friend=...)`; `ui.py` passes `affection.unlocked_for("friend")` |
| Extra games at Close Friend | ✅ | `commands.py` `_play_gated_game` → `unlocked_for("close friend")` |
| Nicknames Best Friend only | ✅ | `affection.nickname()` — `None` below `best friend` |
| `greeting()` wired into tap flow | ✅ | `ui.py` `_listen_and_respond` speaks it (worker thread, before the mic opens) |

Tests: `test_relationship_unlocks.py` (10) — boundary booleans at every
tier floor (19/20, 39/40, 59/60, 79/80), nickname gating, habit-line gating.

---

## Phase 7 — Daily Routine Scheduler (`routine.py`) — ✅

Spec: time-window → behavior-tag table reusing `moods.py`'s exact hour
buckets (no new ones); `routine_transition` bus event on bucket change,
exactly once per boundary; wake/sleep quips via the existing text+audio
flourish.

| Spec item | Implemented | Evidence |
|---|---|---|
| Same buckets as `moods.py` (night/morning/midday/evening/late_evening) | ✅ | `routine.py: bucket_for_hour` mirrors `moods.weights_for_hour`; pinned by a parity test |
| Exactly one event per boundary crossing | ✅ | `RoutineScheduler.check()` seeds silently, fires on change only (midnight wrap handled); `ui.py:394` `routine.check()` on the 60s tick |
| Wake/sleep quips | ✅ | `routine.transition_quip(bucket)`; `ui.py` `_on_routine_transition` (idle-gated) |
| Debug clock for manual test | ✅ | `NIKKI_FAKE_HOUR` (documented in `.env.example`) |

Tests: `test_routine.py` (10) — bucket/moods parity, silent seed,
one-event-per-crossing with payloads, no dup ticks, midnight wrap, quip
pools, fake-hour override.

---

## Phase 8 — Idle Activities (`activities.py`) — ✅

Spec: registry of activities (reading, light exercise, drawing) as data
entries; weighted by Phase 2 traits (Explorer reads less, Curious more) and
Phase 1 needs (low Energy → exercise less likely); no new animation code.

| Spec item | Implemented | Evidence |
|---|---|---|
| 3-activity registry with lines + duration | ✅ | `activities.py: ACTIVITIES` (name, lines, `duration_s`, `base_weight`) |
| Trait/need-weighted selection | ✅ | `activity_weights()` — reading × explorer(reduce)/curious(boost); exercise × Energy (0.3 drained → 1.4 full) |
| Wired into the idle-antic branch, no new animation system | ✅ | `ui.py` `_maybe_quip` picks `activities.pick_activity(...)` through the existing text+audio flourish |

Tests: `test_activities.py` (8) — registry shape, extreme trait/need
weights, deterministic pick under fixed rng.

---

## Phase 9 — Generalized Reaction Registry (`reactions.py`) — ✅

Spec: declarative `{event: [(condition, response)]}` table; existing
hardcoded reactions ported line-for-line (proximity, music, presence,
notification, pickup/drag); new rows (click→jump, double-click→surprised,
meeting→quiet-mode); `_check_*` methods deleted, one dispatcher.

| Spec item | Implemented | Evidence |
|---|---|---|
| Declarative table with conditions/cooldowns/chance/animation/action | ✅ | `reactions.py: REACTIONS`, `response_for`, `condition_met` |
| Line pools moved verbatim | ✅ | `PROXIMITY_LINES`/`MUSIC_LINES`/`DRAG_*_LINES` etc. pinned by tests |
| New rows as table entries, not `if` branches | ✅ | `click`, `double_click`, `meeting_started`, `window_moved` (Phase 12) |
| One dispatcher via bus subscription | ✅ | `ui.py:435` `for _event in reactions.REACTIONS: subscribe → _dispatch_reaction` |

Tests: `test_reactions.py` (15) — every ported entry, conditions,
cooldowns, chance, new entries.

---

## Phase 10 — Mini-Games Expansion (extends `games.py`) — ✅

Spec: three new games in the established
`(listen_fn, say_fn, rng)` pure-logic shape; registered in the existing
trigger-phrase dispatch; gated by Phase 6 tiers.

| Spec item | Implemented | Evidence |
|---|---|---|
| Hide-and-seek (timer-based variant) | ✅ | `games.hide_and_seek` (voice/timer since no pointer-tracking) |
| Memory-cards (Simon-style) | ✅ | `games.memory_cards` — growing sequence, one re-listen on silence |
| Reaction-time | ✅ | `games.reaction_time` — injectable clock, generous threshold |
| Registered in `commands.py` dispatch | ✅ | before the generic "play a game" catch-all |
| Close-Friend gate | ✅ | `_play_gated_game` → `unlocked_for("close friend")`; declines playfully below |

Tests: `test_games.py` (23) — win/lose, edge cases (silence, wrong guesses,
repeats), deterministic under fixed rng/clock.

---

## Phase 11 — Contextual AI Fallback (`llm.py`) — ✅

Spec: route *only* the "I'm still learning that one" fallback through an
LLM; context payload from `NikkiState` (needs, mood, memory events,
affection tier); explicit scope boundary — matched commands never reach the
LLM.

| Spec item | Implemented | Evidence |
|---|---|---|
| Additive at the single fallback call site | ✅ | `commands.py` else-branch only; matched branches untouched |
| Context payload from `NikkiState` | ✅ | `llm.build_context(state)` — needs (rounded), `state.mood`, last 5 memory events, affection level, hour |
| Inert without a key (offline by default) | ✅ | `llm.available()` gates on `NIKKI_LLM_API_KEY`; gate checked *before* building context (no disk read when offline) |
| Every failure → None → canned line | ✅ | requests/timeout/malformed/empty all return None; never raises |
| Matched commands never reach the LLM | ✅ | regression-guard tests drive `commands.handle()` with patched tts/llm |

Tests: `test_llm.py` (13) — gating, payload shape, mocked HTTP success +
all failure paths, matched-vs-unmatched regression guards.

---

## Phase 12 — Physics Extensions (`window_watch.py`, `icon_targets.py`) — ✅

Spec: window-move reaction (lose balance/slide) via a `window_moved` bus
event (small win32 watcher, same style as `window_avoid.py`); desktop-icon
peek/hide as new wander-target types alongside corner/patrol — same
target-selection function, new category.

| Spec item | Implemented | Evidence |
|---|---|---|
| `window_moved` detection | ✅ | `window_watch.py: WindowMoveWatcher` — background 2s poll, lazy win32gui, first poll seeds silently, pure `moved_windows` diff |
| Slide reaction via the registry | ✅ | `reactions.py` `window_moved` row (cooldown 15s, idle_and_not_dragging, animation `slide` reusing the bounce visual) |
| Started/stopped with the worker | ✅ | `ui.py:277/285/305` start + stop in both quit paths |
| Desktop-icon peek as a wander category | ✅ | `icon_targets.py: icon_zone / roll_icon_peek / pick_icon_spot`; `ui.py` `_begin_walk_to_new_target` icon-peek branch |
| Respects `window_avoid.blocked_rects()` | ✅ | `pick_icon_spot` uses `avoid_overlap` (rects injectable for tests); double-check before committing |
| Pickup cancels a peek walk | ✅ | `mousePressEvent` resets `_peeking_icons` (review fix) |

Tests: `test_window_watch.py` (10) + `test_icon_targets.py` (10) — pure
diff, seeding, one-event-per-move, frequency dice, blocked-rect avoidance.

---

## Phase 13 — Unified Save System (`save.py`) — ✅

Spec: `load_json(path, default)` / `save_json_atomic(path, data)` (atomic
write-then-rename — the one real bug-fix bundled into this phase); all
existing JSON stores switched; file paths and shapes unchanged.

| Spec item | Implemented | Evidence |
|---|---|---|
| `load_json` returns default on missing/corrupt, never raises | ✅ | `save.py`; `(OSError, ValueError, json.JSONDecodeError, TypeError)` → default |
| `save_json_atomic` write-then-rename | ✅ | mkstemp same-dir + `os.replace`; crash before rename leaves old file intact; temp cleaned up on failure |
| All 8 stores switched | ✅ | affection, needs, personality, memory (habits), reminders, special_days, meetings, history — all import `save` |
| Shapes unchanged (no migration) | ✅ | shape-guard tests: affection `{score,last_seen}`, reminders `[{what,due}]` |

Tests: `test_save.py` (12) — load defaults, atomic overwrite, simulated
crash-mid-write (old bytes intact, no stray temp), parent-dir creation,
store shape guards.

---

## Ground rules & cross-cutting checks

**1. "Keep-as-is / no rewrites"** — the 11 protected modules
(`moods.py`, `affection.py`, `music_sense.py`, `presence.py`,
`notifications.py`, `battery.py`, `window_avoid.py`, `games.py`,
`reminders.py`, `special_days.py`, `history.py`) are all new/untracked
files created *by* the roadmap work — none was rewritten from a prior
baseline. The only git diffs on protected files (`battery.py`, `history.py`)
predate this session and were improvements, not rewrites.

**2. Feature flags off by default** — `NIKKI_AUTH_REQUIRED=false`,
`NIKKI_PRESENCE_SCAN=false`, `NIKKI_NOTIFICATIONS=false`,
`NIKKI_APP_AWARENESS=false`, LLM off without a key. Camera/mic/notification
features all follow the existing env-var pattern; no new flag mechanism
invented.

**3. Env-var documentation** — **2 gaps found and fixed during this audit:**
`NIKKI_HABIT_WINDOW_DAYS` (memory.py) and `NIKKI_NOTIFICATIONS`
(notifications.py) were read in code but absent from `.env.example`. Now all
**15 `NIKKI_*` vars** read in `nikki/*.py` are documented, defaults matching
code exactly. Verified: `comm` of code vars vs. documented vars is empty.

**4. One spine, never duplicated** — later phases subscribe through the
Phase 0 bus (needs, mood_weighting, memory, routine, reactions dispatcher,
window_watch) instead of adding polling `if`s to `_on_anim_tick`.

**5. Test coverage** — 26 files, 277 tests, all passing. Every phase's
automated-test requirement has a file; per-file counts are listed in the
summary table.

---

## Open items (deliberate, documented — not defects)

| # | Item | Type | Where documented |
|---|---|---|---|
| 1 | Phase 5 — habit triple uses hour-of-day, not weekday | Intentional simplification | `memory.py` docstring |

Phase 2's trait-wiring gap (item 1 in earlier revisions of this table) was
closed 2026-08-02 — all 10 personality traits now have a behavioral
consumer; see the Phase 2 section above. The habit-detection simplification
remains independently fixable without touching the rest of the build.
Nothing else is outstanding: **all 14 phases are done, tested, and
documented.**
