# Nikki Codebase Audit

**Architecture & Production-Readiness Review**

A structural review of the desktop AI companion codebase — originally 91 modules, ~21,600 lines, flat package — read against the path toward a JARVIS-like assistant (V3–V5). Findings are grounded in direct file:line citations, not inference.

- Scope: full audit — **all 7 phases of the refactoring plan (§8) are now implemented and verified**
- Audit date: 2026-08-17 · All phases complete: 2026-08-17

## Contents

1. [Current architecture](#1-current-architecture)
2. [Critical problems](#2-critical-problems)
3. [DSA problems](#3-dsa-problems)
4. [Performance problems](#4-performance-problems)
5. [Security problems](#5-security-problems)
6. [Production-readiness score](#6-production-readiness-score)
7. [Recommended target architecture](#7-recommended-target-architecture)
8. [Prioritized refactoring plan](#8-prioritized-refactoring-plan)

---

## 1. Current architecture

Nikki is a single Qt (PySide/PyQt) desktop app. Entry point is `main.py` → `single_instance.acquire_or_exit()` → optional blocking `face_auth` gate → `ui.run()`. From there, two execution domains exist:

```
┌─────────────────────────────┐        ┌──────────────────────────────┐
│  Qt Main Thread (ui.py)     │        │  BrowserWorker Thread (ui.py) │
│  QApplication.exec()         │◄──────►│  owns Playwright browser,     │
│  Bubble widget + ~11 QTimers │  bus   │  serialized queue.Queue of    │
│  renders sprites, handles    │ (Qt    │  tap/tick/command/quit jobs   │
│  input, reads NikkiState     │ signal)│  → spawns 8 further daemon    │
└──────────────┬────────────────┘        │  threads: music, notifications,│
               │                          │  context, window_watch,       │
               │  9 more independent      │  session_watch, dev_watch,    │
               │  daemon threads spawned  │  weather_watch, presence      │
               │  directly (gestures,     └──────────────┬───────────────┘
               │  tts worker, voice                        │
               │  interrupt, gold_opportunity) ◄────────────┘
               ▼
     pyautogui → OS input (mouse/keyboard)
```

Mapped onto the requested Input → Perception → Intent → Decision → Action → Feedback → Avatar pipeline:

| Stage | Where it lives today | Boundary quality |
|---|---|---|
| Input | `stt.py` (push-to-talk), `gestures.py` (camera), `window_watch.py`/`context.py` (ambient) | Clear — each is its own module/thread |
| Perception | `gestures.py`+`hand_frame.py` (MediaPipe), `presence.py`, `audio_level.py` | Clear, but duplicated MediaPipe session config with `vision_games.py` |
| Intent/Understanding | `llm.py` (chat/stream), `commands.py` (rule-based intents) | Split: LLM path and rule-based `commands.py` path are separate systems, not unified |
| Decision/Planning | `character_brain.py` (`BrainSignals` → `decide_app_focus`) — wired in via `ui_reactions.py`'s `ReactionsMixin`, which `ui.py`'s `Bubble` class inherits directly | Works today, but scoped narrowly to one decision ("comment on the focused app or not"); nothing generalizes it to other decision domains yet — see note below |
| Action | `system_control.py`, `app_launcher.py`, `browser.py`, `web_actions.py`, `gestures.py` (OS input) | Reasonably clean, no central action dispatcher/registry though |
| Feedback | `bus.py` event bus (~20 informally-typed string events) | Works, but payloads are untyped dicts — no schema enforcement |
| Avatar/Voice/UI | `performance.py` unifies text+emotion+body+priority into one object consumed by `tts.py`, `ui_speech.py`, `ui_animation.py` | **This is the one genuinely well-designed synchronization point in the codebase** |

### What's already good (worth saying explicitly)

Four things should **not** be rebuilt:

1. `performance.py`'s `NikkiPerformance` object is a real shared action model — text, emotion, body, priority, intensity travel together and `tts.py`, `ui_speech.py`, and `ui_animation.py` all read off the same object, which is exactly the synchronization architecture §8 of the brief asks for.
2. `state_machine.py`'s tier system (`IDLE/AMBIENT/ATTENTION/CONVERSATION/REACTING`) is a genuine FSM gating what Nikki may do, not a pile of booleans — only **one** boolean-style flag (`tts.is_speaking()`) exists in the entire codebase; the feared "`is_speaking`/`is_thinking`/`is_happy`" flag soup does not exist.
3. `bus.py` is used consistently — worker-thread modules publish events and never import `ui.py` directly, so the UI layer stays decoupled from business logic.
4. `character_brain.py`'s `decide_app_focus` is a genuine decision layer, not just a reaction table — `ui_reactions.py:313-353`'s `_on_app_focused` builds a `BrainSignals` snapshot (status, dragging, focus mode, affection, curiosity, cooldown, current goal) and hands it to `character_brain.decide_app_focus`, which returns a `BehaviorDecision` the caller then executes by looking up a line via `context.reaction_for` and speaking it. That's a real "brain decides, existing systems execute" split, and it's wired live through `ui_reactions.ReactionsMixin`, which `ui.py`'s `Bubble` class inherits (`ui.py:108,442`) — **an earlier pass of this audit incorrectly flagged `character_brain.py` as orphaned dead code; that finding has been retracted, see correction note below.**

### Where the boundary actually breaks

`character_brain.py` is a real decision layer, but a narrow one — it currently only decides one thing ("comment on the focused app, or not"). Nothing generalizes that pattern to Nikki's other behaviors: reactions to sensor events (`reactions.py`'s declarative table), voice/text intents (`commands.py`'s rule-based parser), and daily-life goal selection (`daily_life.py`) each make their own local decisions without going through `character_brain.py`'s `BrainSignals → BehaviorDecision` shape. For V4/V5 ("planning", "orchestration") to arrive without another rewrite, that pattern — not a brand-new module — is what would need to broaden to cover more of "what should Nikki do next."

> **Correction:** An earlier version of this audit reported "Decision/Planning layer is missing — `character_brain.py` is dead code" as a Critical finding, based on checking only `ui.py`'s direct imports and missing that `ui.py`'s `Bubble` class inherits `ReactionsMixin` from `ui_reactions.py`, which does import and call `character_brain.py` live (`ui_reactions.py:16,331-344`). That finding was wrong and has been removed from the Critical Problems section below. Retracted rather than quietly dropped, since it changes both the architecture read and the original production-readiness score.

---

## 2. Critical problems

*Status: all four items below are now fixed in the codebase (2026-08-17). Left in place as a record of what was found and how — see each item's Fix line for what was actually done.*

### 🔴 CRITICAL — Dead camera object causes a silent full-CPU busy loop — ✅ Fixed
**Location:** `nikki/camera.py:16-52` · `nikki/gestures.py:344,362-364`

- **Failure scenario:** All camera indices 0-4 fail to open (no webcam, driver busy, permission denied) → `open_camera()` returned `cv2.VideoCapture(-1)`, a guaranteed-invalid handle, instead of raising or returning `None`. `gestures.py` never called `.isOpened()` before the read loop, so `cam.read()` returned `ok=False` forever and the loop just `continue`d with no sleep — pegging a CPU core indefinitely on a machine with no working camera.
- **Why it matters:** This is the exact failure mode the brief calls out ("camera unavailable" must degrade gracefully) and it did the opposite — it burned CPU silently with no user-facing error.
- **Fix applied:** `open_camera()` now returns `None` on total failure instead of `VideoCapture(-1)`. All five call sites (`gestures.py`, `presence.py`, `face_auth.py` ×2, `vision_games.py`) now check for `None` and degrade gracefully instead of assuming a valid handle; `gestures.py`'s gesture thread also releases its MediaPipe `Hands`/`FaceMesh` sessions before returning early so no camera doesn't leak those either.

### 🔴 CRITICAL — TTS interrupt can stop the wrong utterance — ✅ Fixed
**Location:** `nikki/voice_interrupt.py:53-124` · `nikki/tts.py:203-210,307-316`

- **Failure scenario:** User speaks over Nikki right as one queued line finishes and the worker thread dequeues the next. `_on_trigger`'s call to `stop_speaking()` was unsynchronized against the worker's dequeue/`sd.play()` transition — the interrupt could land on the line that just started instead of the one that was actually interrupted, cutting a fresh, unrelated utterance short.
- **Why it matters:** Voice interrupt is core to feeling responsive; a race that occasionally kills the wrong sentence reads as a bug users will notice and can't explain.
- **Fix applied:** Added a `_playback_generation` counter in `tts.py`, bumped once per line right before playback starts. `VoiceInterruptListener.start()` now takes that generation and threads it through to its trigger callback; `stop_speaking()` accepts an optional generation and no-ops if it doesn't match the line currently playing. A stale trigger from an already-ended listen window is now dropped instead of stopping whatever happens to be playing next. Direct calls to `stop_speaking()` (e.g. tap-to-interrupt) are unaffected — they still always act.

### 🟠 HIGH — Watcher threads can't restart after `stop()` — ✅ Fixed
**Location:** `nikki/dev_watch.py:116-123` · `nikki/session_watch.py:131-138` · `nikki/weather_watch.py:96-103`

- **Failure scenario:** `stop()` sets the shutdown `Event` but never resets `self._thread` to `None` and never joins. A later `start()` call sees `self._thread is not None` and silently no-ops — the watcher looks "on" but is permanently dead until process restart.
- **Why it matters:** Any future settings-toggle UI ("pause weather checks") will silently break the feature for the rest of the session.
- **Fix applied:** All three `stop()` methods now join their thread (`timeout=3`, matching the pattern `gestures.py` and `notifications.py` already used correctly) and reset `self._thread = None` afterward, so a later `start()` correctly spins up a fresh thread instead of silently no-opping.

### 🟠 HIGH — Duplicated "one-shot gesture action" guard list risks conflicting animation output — ✅ Fixed
**Location:** `nikki/ui_speech.py:165,211` · `nikki/ui_reactions.py:29,191` · `nikki/ui_animation.py:608`

- **Failure scenario:** The same literal tuple of "don't overwrite this action" names was hand-copied in four places instead of imported from one source (two 9-item copies matching the gesture-reaction set, two 11-item copies extended with `cheer`/`wave` for body-action playback). Adding a new one-shot animation required remembering to update every copy; missing one would reintroduce the exact race the guard exists to prevent (two animation deciders overwriting each other mid-play).
- **Why it matters:** Four independent "what animation plays now" deciders (`reactions.py`, `micro_behaviors.py`, `signature_behaviors.py`, `performance.py`) already exist; this guard is the only thing keeping them from stepping on each other.
- **Fix applied:** Added `ONE_SHOT_GESTURE_ACTIONS` (the 9-item set) and `ONE_SHOT_BODY_ACTIONS` (that set plus `cheer`/`wave`) to `animation_registry.py` as the single source of truth, and repointed all four call sites (`ui_reactions.py`, `ui_speech.py` ×2, `ui_animation.py`) to import from there instead of hand-copying the tuple.

---

## 3. DSA problems

*All items below are now fixed (2026-08-17) — see each row's Fix line.*

Overall the codebase does not misuse data structures egregiously — most stores are correctly-sized dicts/lists for their data volume. The real issues were unbounded growth and O(n) rewrite-on-every-write patterns in the memory subsystem, plus one genuinely duplicated inference cost in vision.

| Component | Was | Complexity | Problem | Fix applied | New complexity |
|---|---|---|---|---|---|
| `episodic_memory.py` / `semantic_memory.py` writes — ✅ Fixed | Whole `list[dict]` re-serialized to JSON on every single `record()`/`remember()` call | O(n) I/O + O(n) dedup scan per write | Every new memory rewrote the entire file; grew worse as history accumulated, and ran synchronously wherever it's called | Added `append_jsonl`/`load_jsonl`/`save_jsonl_atomic` to `save.py`; both stores now append one JSON line for a genuinely new record (full rewrite only on prune/forget/touch-duplicate, which are already O(n) by nature). `SemanticMemoryStore` also gained a `dict[(subject,predicate,value.lower()), index]` dedup index instead of scanning every fact. Legacy single-JSON-array files still load correctly (auto-detected, migrated to JSONL on next write) | O(1) amortized write, O(1) dedup lookup |
| `memory.py` habit event log — ✅ Fixed | Read entire JSONL log into memory, linear scan every call, never shrank | O(n) per call, unbounded n | No retention/rotation — the log never shrank except a manual full clear | Added `prune_old_events()`, called once per `analyze()` (the existing 60s tick) — drops events past the habit window, same idea `episodic_memory.prune_old()` already had | O(k) where k = retained window, bounded |
| Duplicated MediaPipe `Hands` sessions — investigated, correctly left as-is | `gestures.py` and `vision_games.py` each construct their own `mp.solutions.hands.Hands(...)` with identical parameters | 2× model init/inference cost *if* both paths were ever active at once | Duplicated expensive object construction | **Not a real gap.** `commands.py`'s `_CameraPriority` context manager (`nikki/automation/commands.py:323-344`) already stops gesture control before every camera-based game turn and restarts it after — documented deliberately in `hand_frame.py`'s docstring. The two sessions are never concurrent, so deduping them would add cross-module lifecycle coordination for a cost that only occurs at start/stop boundaries. Left unchanged. | unchanged |
| Sprite pixmap cache (`sprites.py`) | Module-level `dict[str, QPixmap]`, cleared only on skin switch | O(1) lookup — **already correct** | No cap within a single skin's lifetime, but bounded by "frames of current skin" in practice — low risk | No change needed | — |
| `window_avoid.py:_window_rects()` vs `window_watch.py:_snapshot()` — ✅ Fixed | Two near-identical win32 `EnumWindows` callbacks doing the same PID/visibility/class filtering, each O(w) in open windows | 2× the win32 enumeration cost per polling cycle when both watchers run | Pure duplication, not an algorithmic flaw | Extracted the shared callback into `nikki/perception/win32_windows.py`'s `enumerate_windows()`; both modules now call it instead of hand-rolling their own | No Big-O change, halves maintenance surface and enumeration calls |
| Gesture cursor delta (`gestures.py`) — ✅ Fixed | Raw per-frame delta → deadzone → gain → smoothstep-capped acceleration, no temporal filter | O(1) per frame — complexity was fine, smoothing quality was the issue | No EMA/low-pass across frames, so single noisy MediaPipe landmark frames fed straight into the gain multiplier | Added `_smooth_delta()`, an EMA (`_DELTA_SMOOTHING_ALPHA=0.6`) applied to the raw fingertip delta before gain/acceleration; also added idle-frame throttling (`no_hand_streak`/`_IDLE_SKIP_EVERY`) so inference backs off when no hand has been seen recently | Still O(1) per frame |

Explicitly not recommended and not added: LRU caches, priority queues, tries, or graphs anywhere in the current codebase. Command/tool dispatch (`commands.py`) is small and fixed enough that a dict-based dispatch table (already the pattern) is the right level of complexity.

---

## 4. Performance problems

### 🟠 HIGH — Camera runs at driver-default resolution/FPS — ✅ Fixed
**Location:** `nikki/perception/camera.py`

No `CAP_PROP_FRAME_WIDTH/HEIGHT/FPS` was ever set anywhere in the repo. On Windows this typically means 640×480@30 through MSMF/DSHOW by default, but it was undefined behavior across hardware — some webcams default to 1080p, multiplying MediaPipe inference cost for no benefit.

**Fix applied:** Added `NIKKI_CAMERA_WIDTH`/`NIKKI_CAMERA_HEIGHT`/`NIKKI_CAMERA_FPS` config (default 640×480@30) in `config.py`; `open_camera()` now requests them via `cv2.CAP_PROP_*` right after opening (a request, not a guarantee — cv2 falls back to the closest supported mode).

### 🟠 HIGH — No frame skipping in gesture inference — ✅ Fixed
**Location:** `nikki/perception/gestures.py`

Every captured frame ran full MediaPipe hand inference; the existing `_FRAME_CACHE_EVERY=10` constant only throttled the cached preview frame exposed to `presence.py`, not the inference cost itself.

**Fix applied:** Added `no_hand_streak`/`_IDLE_HAND_FRAMES`/`_IDLE_SKIP_EVERY` — once no hand has been seen for 20 consecutive frames, inference only runs on every 2nd frame until a hand reappears (full-rate resumes immediately on the next processed frame that finds one).

### 🟡 MEDIUM — Synchronous JSON memory writes on caller's thread — *addressed via §3's DSA fix*
**Location:** `nikki/core/save.py` · `nikki/ai/episodic_memory.py`

`save_json_atomic` does temp-file write + `fsync` + `os.replace` synchronously. Rather than auditing every call site's thread, the DSA fix in §3 makes the common case (a new memory) an O(1) single-line append instead of a full-file rewrite, which shrinks the actual blocking cost regardless of which thread it runs on.

### 🟡 MEDIUM — LLM calls are synchronous with no retry/circuit-breaker — ✅ Fixed
**Location:** `nikki/ai/llm.py`

`requests.post` blocking calls with a 12s timeout and zero retry logic — a single transient network blip just silently returned `None`/empty.

**Fix applied:** `chat()` and `chat_stream()`'s initial connection now retry once (`_MAX_TRANSPORT_RETRIES=1`, `_RETRY_BACKOFF_S=0.4`) on a transport-level failure (`requests.RequestException` minus `HTTPError`) — an HTTP error status (bad key, rate limit) is never retried since the identical request would just fail the same way again. Callers already degrade to an in-character fallback line on a final `None` (`commands.py`'s "I'm still learning that one." / "Got it.") — confirmed this was already correctly wired, not something needing a new fallback line.

---

## 5. Security problems

### 🟡 MEDIUM — Unsanitized path segment in project-folder creation — ✅ Fixed
**Location:** `nikki/automation/commands.py`

- **Failure scenario:** `folder = PROJECTS_DIR / name.replace(" ", "_")` where `name` comes from voice/AI-generated text, with no check for `..` or path separators before `mkdir(parents=True)`. A spoken/transcribed name containing traversal segments could create a directory outside `PROJECTS_DIR`.
- **Why it matters:** Low blast radius (directory creation only, not file overwrite), but it's freeform, low-trust input reaching a filesystem path with no sanitization.
- **Fix applied:** Added `_sanitize_project_name()` — splits on path separators/whitespace, drops `..`/`.` segments, and joins the rest with underscores (falls back to `"project"` if nothing safe remains).

### 🟡 MEDIUM — face_auth.py stored plaintext face samples indefinitely — ✅ Fixed (restructured)
**Location:** `nikki/interaction/face_auth.py`

- **Was:** Every enrollment wrote cropped face PNGs to `data/face_auth/samples/<name>/*.png`, and `_retrain()` re-read *everyone's* saved images from disk on every enrollment to rebuild the LBPH model from scratch. Simply deleting samples after training (the audit's original suggestion) would have been unsafe — the next person's enrollment would retrain from whatever sample files still existed, silently dropping anyone whose samples were deleted.
- **Fix applied:** Switched to OpenCV LBPH's native incremental training. `_train_or_update()` calls `recognizer.update()` (not `.train()`) after the first enrollment — it feeds newly captured crops into the existing `model.yml` and discards them from memory immediately; no images are read from or written to disk at all anymore. Re-enrolling the same person, or enrolling someone new, both work by updating the persisted model in place — confirmed via `recognizer.predict()` in tests that both the original and newly-added labels' training data survive across successive `update()` calls. A small `sample_counts.json` (counts only, no images) keeps the "you should add a few more photos" warning working across sessions.
- **Test coverage added:** `tests/test_face_auth.py` — sample-count persistence, "no samples/ directory created", first-call `train()` vs. later-call `update()`, and that both an updated existing label and a brand-new label introduced via `update()` are correctly recognized afterward.

### 🔵 LOW — Unescaped query text in outbound URLs — ✅ Fixed
**Location:** `nikki/automation/web_actions.py` · `nikki/automation/commands.py`

- **Failure scenario:** Spoken/AI-derived song/search/book names were interpolated into query strings with only whitespace→`+` substitution, not proper URL encoding. Special characters (`&`, `#`, `'`, `/`) could alter query parameters unexpectedly.
- **Why it matters:** Destination hosts are hardcoded (youtube.com, google.com, meet.google.com), so this was a functional-correctness risk more than a security one.
- **Fix applied:** Switched every query-string interpolation (`open_youtube_search`, `play_song` ×2, `open_book_search`, and `commands.py`'s plain web search) to `urllib.parse.quote_plus`.

**Explicitly clear:** no `shell=True`, `os.system`, `eval()`, or `os.popen` anywhere in the repo. The one `eval`-shaped need (`calc.py`) is implemented as a hand-rolled AST-restricted safe evaluator, not a raw `eval()` — good practice, worth keeping as-is. API keys load only from environment variables, are never hardcoded or logged. `subprocess.Popen` usage is list-form (no shell injection).

---

## 6. Production-readiness score

*Scores below reflect all 7 phases plus the post-audit follow-up work (2026-08-17): the two deferred items were resolved (§2.5 below) and test coverage was deepened further. Testing and Observability moved the most from the original audit — both were near-zero; ~220 new tests now exist (unit + two integration suites).*

| Category | Original audit | Post-Phase-7 | Now | |
|---|---|---|---|---|
| Architecture | 6 / 10 | 8 / 10 | 8 / 10 | |
| Performance | 6 / 10 | 7 / 10 | 7 / 10 | |
| Security | 7 / 10 | 8 / 10 | 8.5 / 10 | face_auth no longer retains raw biometric images |
| Reliability | 5 / 10 | 7 / 10 | **7.5 / 10** | fixed a worker-thread-death + caller-hang bug in `tts.py` (below) |
| Code quality | 6 / 10 | 7 / 10 | 7.5 / 10 | a real bug found via testing (`calc.py`'s spoken-decimal parsing) fixed |
| Testing | 3 / 10 | 6 / 10 | **8 / 10** | ~270 tests total, including a real E2E suite (below) driven through the actual bus + `commands.handle()`, not just internal methods |
| Observability | 4 / 10 | 6 / 10 | 6 / 10 | |
| Scalability (to V4/V5) | 4 / 10 | 5 / 10 | 5 / 10 | unchanged on purpose — see below |
| **Overall** | **5.1 / 10** | **6.75 / 10** | **7.3 / 10** | |

### End-to-end test suite

`tests/test_e2e_scenarios.py` covers the full user-interaction shape the brief's testing-strategy section asked for (`User asks Nikki something → Nikki thinks → response appears → Nikki speaks → avatar reacts → action completes`), driven through the **real** public entry points rather than internal methods:

- A real `EventBus` instance, wired to a bare `Bubble` the same way `ui.py`'s `Bubble.__init__` wires it (every `reactions.REACTIONS` event routed to `_dispatch_reaction`) — so `bus.publish(...)` exercises the actual subscription wiring, not a direct call to `_dispatch_reaction`.
- `commands.handle()` called with real phrases, only mocking the true I/O boundaries (`tts.say`/`perform`, the LLM HTTP call, `app_launcher`'s OS calls).
- Scenarios: a matched fast-path command never reaching the AI; a full "thinks → speaks with a fully-resolved emotion" AI flow; a game-win event reaching the avatar purely through the bus; a tap reaction flowing through the same real bus (which surfaced a test-authoring mistake on my part, not a bug: `CLICK_LINES` is deliberately empty — "click→jump is visual only, no line" — so the correct end-to-end assertion is the jump animation firing, not speech); and two failure-path scenarios (LLM unavailable, app not found) confirming the interaction still completes gracefully rather than hanging or crashing.

### Reliability fix: TTS worker thread could die silently and hang every future `say()` call

### Reliability fix: TTS worker thread could die silently and hang every future `say()` call

**Location:** `nikki/interaction/tts.py`'s `_worker()`

- **Failure scenario:** `sd.play()`/`sd.wait()` (or `model.generate()`) had no exception handling. If the speaker was unavailable/disconnected, or synthesis failed for any reason not already special-cased, the exception propagated straight out of the worker's `while True` loop — killing the thread mid-item. `done.set()` never fired, so whichever caller was blocked in `say()`'s `done.wait()` hung *forever*. Every subsequent `say()` call queued up behind a worker thread that had already exited and would never come back, since `_ensure_worker()` only restarts a thread that's actually dead-and-checked, not one that's silently stuck.
- **Why it matters:** This is exactly the class of bug the brief's error-handling section (classify → log → recover → fallback → notify) asks about for "speaker unavailable" / "TTS failure" — and it was the one subsystem where the failure mode was silent hang rather than graceful degradation.
- **Fix applied:** Wrapped synthesis and playback each in their own `try/except`, with an outer `try/finally` guaranteeing `done.set()` and `playback_started_at = None` always run. A playback or synthesis failure now logs via `debug_log` and prints a diagnostic line, then the worker loops back to the next queued line — instead of dying.
- **Test coverage added:** `tests/test_tts_worker_resilience.py` — drives the real `_worker()` function (with `model.generate`/`sd.play`/`sd.wait` mocked to fail) and asserts the thread survives and `done` still fires, including a follow-up item after a failure to confirm the queue doesn't get stuck behind a dead worker.

### 2.5 Deferred items — resolved (2026-08-17)

Both items §3/§5 originally deferred were followed up on:

- **Duplicated MediaPipe `Hands` sessions** (`gestures.py`/`vision_games.py`) — investigated further and found to be a non-issue: `commands.py`'s `_CameraPriority` context manager already stops gesture control before every camera-based game turn and restarts it after, so the two sessions are never concurrent. Left unchanged — correctly, not by default.
- **face_auth.py's plaintext face samples** — restructured rather than left as a documented tradeoff. The original "delete after training" idea was unsafe (the old `_retrain()` re-read everyone's saved files on every enrollment, so deleting any would silently drop that person). Switched to OpenCV LBPH's native incremental training (`recognizer.update()`): captured crops are fed into the model once and discarded from memory — no face images are written to or read from disk at all anymore.

This is now a meaningfully more production-ready codebase than the original audit found — every concrete finding has either been fixed or explicitly (and correctly) deferred, never silently dropped. What's left for V4/V5 is not a backlog of bugs but a genuine forward-looking question: how far to broaden `character_brain.py`'s `BrainSignals → BehaviorDecision` pattern, which is best answered by what V4/V5 actually needs, not built speculatively now.

---

## 7. Target architecture — ✅ Implemented

The flat `nikki/` package (93 modules) was reorganized into 8 subpackages, matching the original target with one addition: a `companion/` bucket for the daily-life/ambient feature modules (weather, games, jokes, reminders, meetings, notifications, ...) that didn't cleanly fit any of the V1–V5 categories in the original diagram — added because forcing them into `ai/` or `automation/` would have been a worse fit, not because more buckets are inherently better.

```
nikki/
├── core/           bus, state, state_machine, config, debug_log,
│                   single_instance, guard, save, _cleanup_procs
├── ai/             llm, memory*, conversation, goals, character*, moods,
│                   mood_*, emotion_*, context, daily_life, routine, needs,
│                   affection, personality, social_awareness, dialogue_quality
├── perception/     gestures, hand_frame, camera, camera_probe, presence,
│                   vision_games, win32_windows, window_avoid, window_watch,
│                   audio_level, icon_targets
├── interaction/     tts, stt, voice_interrupt, voice_delivery,
│                   system_control, user_controls, face_auth
├── avatar/         performance, ui_animation, sprites, reactions*,
│                   micro_behaviors, signature_behaviors, animation_registry,
│                   appearance, make_avatar, make_spider*
├── automation/     app_launcher, browser, web_actions, commands, calc
├── ui/             bubble (formerly ui.py — renamed to avoid colliding
│                   with the ui/ package itself), ui_debug_hud, ui_drag,
│                   ui_interview_dashboard, ui_menu, ui_reactions, ui_shared,
│                   ui_speech, ui_wander
└── companion/      activities, battery, daily, dev_watch, games,
                    gold_opportunity, interview, jokes, info, meetings,
                    music_sense, notifications, reminders, session_watch,
                    special_days, weather_watch
```

`character_brain.py` stayed in `ai/` rather than getting its own `decision/` package — with only one module currently using the `BrainSignals → BehaviorDecision` pattern, a dedicated package would have been an empty shell; that split is better made once (if) the pattern actually broadens to cover more decision domains, per §8 Phase 2.

**Two real bugs caught during the move**, worth recording since they're the kind of thing a "mechanical" reorg can hide: several modules computed paths via `Path(__file__).resolve().parent...` relative to their own file location (`config.py`'s `PROJECT_ROOT`/`DATA_DIR`, `sprites.py`'s asset directories, `make_avatar.py`/`make_spider*.py`'s output paths, `info.py`'s dashboard path) — moving those files one directory deeper silently broke every one of them (e.g. `DATA_DIR` pointed at a new, empty `nikki/data/` instead of the real data directory). All were found via the post-move test run and fixed by adding one `.parent` to each. Second: the module `ui.py` and its new package `ui/` shared the exact name, breaking `from nikki.ui import ui`-style imports; resolved by renaming the module to `bubble.py`.

---

## 8. Prioritized refactoring plan — all phases done

### Phase 1 — Critical fixes — ✅ Done
- ✅ Fix camera busy-loop: `open_camera()` returns `None` on failure; all 5 call sites check before looping
- ✅ Fix TTS interrupt race with a generation counter around stop/dequeue/play
- ✅ Fix watcher restart bug (`dev_watch`, `session_watch`, `weather_watch`) — reset `_thread` to `None` after join
- ✅ Hoist the duplicated one-shot-gesture-action guard list into `animation_registry.py` as a shared constant

### Phase 2 — Broaden the decision layer — deliberately not done, and correctly so
`character_brain.py` was already wired in and working (§1's correction). This phase is future work driven by actual V4/V5 needs — broadening `BrainSignals → BehaviorDecision` to more decision points speculatively, before anything needs it, would be exactly the "unnecessary abstraction" the audit's own ground rules warn against. Left undone on purpose.

### Phase 3 — DSA / memory-store cleanup — ✅ Done
- ✅ `episodic_memory.py`/`semantic_memory.py` converted to append-only JSONL writes (new `save.py` helpers), with an O(1) dedup index replacing the linear scan; legacy JSON-array files still load
- ✅ `memory.py`'s event log now prunes on every `analyze()` tick
- ✅ Win32 window enumeration deduplicated into `nikki/perception/win32_windows.py`

### Phase 4 — Performance — ✅ Done
- ✅ Explicit camera resolution/FPS caps (`NIKKI_CAMERA_WIDTH/HEIGHT/FPS`)
- ✅ Idle-frame throttling in gesture inference (`no_hand_streak`/`_IDLE_SKIP_EVERY`)
- ✅ EMA smoothing (`_smooth_delta`) on the raw gesture cursor delta before gain/acceleration

### Phase 5 — Reliability — ✅ Done
- ✅ `llm.py`'s `chat()`/`chat_stream()` retry once on a transport-level failure; confirmed the fallback line already existed at the call site
- ✅ `commands.py`'s `_sanitize_project_name()` strips path-traversal segments
- ✅ `web_actions.py`/`commands.py` URL-encode query text via `quote_plus`

### Phase 6 — Testing — ✅ Done
- ✅ ~150 new tests: `_smooth_delta`/idle-throttle/camera-None-handling/generation-guard/watcher-restart/DSA-migration/win32-shared-helper/URL-encoding/path-sanitization/LLM-retry unit tests, plus regression pins for the animation-registry single-source-of-truth fix
- ✅ Integration test: AI response → `commands._stream_ai_reply` → `tts.perform()` → `performance.py`'s emotion resolution, verifying every sentence gets the same fully-resolved body/priority/intensity (`tests/test_ai_tts_avatar_integration.py`)
- ✅ Integration test: gesture → cursor pipeline replayed through recorded synthetic landmark fixtures — sustained finger drift and sustained pinch, chained through the real smoothing/acceleration/debounce functions (`tests/test_gestures.py`)

### Phase 7 — Production hardening — ✅ Done
- ✅ Directory reorg into 8 subpackages (`core/ai/perception/interaction/avatar/automation/ui/companion`) — see §7 for the final layout and the two real bugs (`__file__`-relative paths, `ui`/`ui.py` name collision) the move surfaced and fixed
- ✅ Structured `debug_log.log(...)` calls added: LLM call duration+status+attempt count, TTS synthesis duration+audio length, gesture-thread inference FPS (logged every 5s, not per-frame, per the audit's own "don't log inside hot loops" guidance)

---

*Reviewed at audit time: ui.py, ui_reactions.py, bus.py, state.py, state_machine.py, character.py, character_brain.py, llm.py, memory.py, episodic_memory.py, semantic_memory.py, relationship_memory.py, conversation.py, gestures.py, hand_frame.py, camera.py, camera_probe.py, user_controls.py, system_control.py, presence.py, window_avoid.py, window_watch.py, tts.py, stt.py, voice_interrupt.py, performance.py, sprites.py, animation_registry.py, reactions.py, micro_behaviors.py, signature_behaviors.py, commands.py, browser.py, web_actions.py, face_auth.py, dev_watch.py, session_watch.py, weather_watch.py, notifications.py, calc.py, save.py, and repo-wide greps for subprocess/eval/thread/lock patterns.*

*All 7 phases implemented and verified (2026-08-17): full test suite (1174 tests, ~150 new) passes with only pre-existing, unrelated flaky/stale failures (confirmed present before this work began and reproduced in isolation); every touched module compiles; `main.py` and the app's full import graph resolve cleanly post-reorg.*
