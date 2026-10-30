# Gesture/Camera System Audit

Purpose: inventory what already exists before building a new multimodal
(hand + head + eye) interaction layer, so new work extends rather than
duplicates or collides with what's here.

Naming note: this repo already has two "Phase 1-N" roadmaps —
`ROADMAP.md` (Phases 0-13, companion/memory/personality systems) and
`CHARACTER.md` ("Character 2.0", Phases 1-15+, identity/emotion/behavior
systems, still being extended per recent commits). **The new multimodal
gesture plan should not be called "Phase 1"** — use a distinct name
(e.g. "Gesture 2.0") in docs/commits to avoid ambiguity.

Related existing docs, already read so their findings aren't repeated
here: `NIKKI_AUDIT.md` (camera busy-loop fix, cursor EMA smoothing,
config centralization, idle-frame throttling — covers much of sections
1, 2, 5, 6, 9, 10 below), `PHASE_AUDIT.md`, `CHARACTER.md`.

---

## Project health tracker

Kept separate on purpose: gesture-milestone status should never be
conflated with unrelated pre-existing suite failures (or vice versa —
fixing the failures below is its own task, not bundled into gesture work).

**Gesture suite:** 112/112 passing as of Day 10 (head pose, motion
history, nod, shake, gesture state, gesture event/confidence, head
gesture coordinator).

**Resolved 2026-10-30 (commit `65ee214`):** all 11 failures below are
fixed and the full suite is green. Ten were order-dependent:
`test_conversation.py` replaced `tts.say`/`tts.perform` without restoring
them. One mocked an LLM function the code no longer calls. Neither cause was
the TTS/UI reorg suspected below. The original record follows.

**Overall suite:** 11 pre-existing failures, unrelated to gesture work —
confirmed present before any gesture-system changes were made, caused by
an in-progress TTS/UI module reorganization (not the multimodal gesture
plan). Needs its own tracking item/owner:

```
tests/test_commands_help.py::test_unrelated_unmatched_phrase_still_reaches_the_llm
tests/test_e2e_scenarios.py::test_unmatched_phrase_flows_through_ai_to_a_fully_resolved_performance
tests/test_e2e_scenarios.py::test_game_win_reaches_the_avatar_through_the_real_bus
tests/test_say_ambient_delivery_wiring.py::test_say_ambient_passes_mood_and_traits_to_tts
tests/test_say_ambient_delivery_wiring.py::test_say_ambient_mood_override_wins_for_that_one_line
tests/test_scenarios.py::test_scenario_c_returning_wakes_and_greets
tests/test_tts_performance.py::test_perform_resolves_the_full_performance_from_the_emotion
tests/test_tts_performance.py::test_perform_body_override_wins_over_the_matrix
tests/test_tts_performance.py::test_perform_without_emotion_is_exactly_plain_say
tests/test_tts_performance.py::test_perform_passes_traits_through
tests/test_ui_game_reactions.py::test_game_win_then_game_loss_back_to_back_both_speak
```

---

## 1. Camera pipeline

**Current capability**
- `nikki/perception/camera.py` — single shared `open_camera()` helper
  used by every consumer (gestures, presence, face_auth, vision_games).
  Env-configurable resolution/FPS/backend/index
  (`nikki/core/config.py:39-59`). Returns `None` cleanly on failure
  (fixed dead-camera busy-loop bug, per `NIKKI_AUDIT.md`).
- Synchronous open; each consumer runs its own read loop.
- `GestureController.latest_frame()` (`gestures.py:340-352`) is the one
  opportunistic frame-sharing mechanism — `PresenceMonitor` reuses it
  when gesture control is already running (`presence.py:59-65`) instead
  of opening a second capture.

**Problems / gaps**
- No single "camera owner" broadcasting frames to N subscribers — each
  consumer still owns its own read loop even where sharing is possible.
  Fine for today's 2-3 consumers; would not scale cleanly to hand + head
  + eye each wanting frames independently if they become separate
  modules.

**Recommended change**
- Keep `open_camera()` as-is. If eye/gaze tracking is added as its own
  module, route it through `GestureController.latest_frame()` (like
  presence does) rather than opening a third capture — webcam drivers
  generally don't support concurrent readers.

---

## 2. Hand tracking

**Current capability**
- MediaPipe `Hands` (`max_num_hands=1`), in `nikki/perception/gestures.py`
  (686 lines, "v7" per its own docstring — read gestures.py:1-88 for the
  v1-v7 evolution before changing cursor-mapping approach).
- Implemented gestures: pinch-click (thumb+index), pinch-right-click
  (thumb+middle), pinch-zoom (thumb+pinky + vertical move), two-finger
  scroll (index+middle + vertical move), open-palm pause, fist/finger-gun
  held-shape reactions. All mutually exclusive via priority ordering
  (gestures.py:570-593).
- Shared hand-shape classifier: `vision_games.classify_hand()`
  (`vision_games.py:53-69`) — finger-extension counting from the 21
  MediaPipe landmarks, reused by both gesture reactions and RPS/Quick
  Draw games.
- Pinch detection is a Schmitt trigger (`_pinch_active`,
  gestures.py:261-270) — tight engage ratio, loose release ratio,
  scale-invariant to hand size. This is effectively the debouncing /
  stability layer the new plan's confidence-scoring step would add —
  don't build a parallel mechanism for pinch specifically.
- `HandFrame` bus event (`nikki/perception/hand_frame.py`) — normalized
  per-frame hand state (`present, landmarks, handedness, shape,
  confidence, position, velocity`), published every frame
  (gestures.py:374-401). **Zero current subscribers** — this is the
  intended extension seam per its own docstring.

**Problems / gaps**
- No unified confidence abstraction — each gesture has its own
  hand-tuned frame-count/ratio pair rather than a shared 0-1 score.
- `handedness` confidence is captured on `HandFrame` but not used to
  gate anything yet.

**Duplicate logic**
- `vision_games.py`'s `_CameraSession` runs a second, separately
  configured MediaPipe `Hands` session for RPS/Quick Draw
  (`vision_games.py:72-99`). This was already reviewed
  (`NIKKI_AUDIT.md:118`) and deliberately left as-is: the two sessions
  are never concurrent (`commands.py`'s `_CameraPriority` stops gesture
  control before every camera game). Do not "fix" this without
  re-reading that rationale.

**Recommended changes**
- Add a `GestureEvent`-style consumer of `HandFrame` rather than a
  parallel MediaPipe session — this is the one clear "build here, not
  from scratch" seam in the whole audit.
- Generalize `_shape_hold_event()` (gestures.py:238-258, edge-triggered,
  fires once per hold not once per frame) for new discrete gestures
  (swipe, open-palm-as-stop, etc.) instead of reimplementing.

---

## 3. Head tracking

**Current capability**
- Head pose is the **primary cursor driver** today (not a separate
  future feature) — `_head_fracs()` (gestures.py:303-325) computes
  nose-tip offset from eyebrow-midpoint in interocular-distance units,
  via MediaPipe `FaceMesh` (`refine_landmarks=False`).
- Per-session calibration (first-frame center), joystick-style
  continuous steering with deadzone + smoothstep speed ramp
  (`_head_joystick_speed`, gestures.py:290-300), EMA smoothing
  (alpha 0.55, gestures.py:273-287).

**Problems / gaps**
- **No discrete nod/shake classifier exists at all.** Head tracking here
  is continuous pose-as-joystick only. This is a genuine greenfield area
  — nothing to duplicate or collide with.

**Recommended change**
- Nod/shake detection should be a new, separate function reading the
  same `FaceMesh` landmarks already being computed each frame (don't
  spin up a second `FaceMesh` session) — classify vertical/horizontal
  oscillation of nose-tip offset over a short time window, independent
  of the existing joystick-steering path so the two don't fight (e.g.
  nod detection active only while cursor speed is near zero / deadzone).

---

## 4. Eye/gaze tracking

**Current capability:** none. The two eye-corner landmarks used today
(`_LEFT_EYE=33`, `_RIGHT_EYE=263`) are only a static scale reference for
head-offset math, not gaze direction. `FaceMesh` is constructed with
`refine_landmarks=False`, which must be `True` to get iris landmarks —
confirming gaze was never wired in.

**Recommended change**
- Clean-slate build. Enabling `refine_landmarks=True` on the *existing*
  `FaceMesh` instance (rather than a second session) gets iris landmarks
  for gaze estimation at near-zero extra cost, since face mesh is
  already running every frame for head steering.

---

## 5. Cursor/mouse control

**Current capability**
- `pyautogui`, relative/delta-based: head-offset → `dx, dy` added onto
  the cursor's **live real position** (re-read via `pyautogui.position()`
  every frame, not internally tracked) — deliberate design so a physical
  mouse is never fought (gestures.py:653-661).
- Screen-edge clamping with a 4px margin to avoid tripping pyautogui's
  own corner failsafe.
- `_SCREEN_W/H` computed once at import time — won't pick up a
  resolution/monitor change mid-session without restart. Minor gap.
- An earlier version (v6) did finger-tip trackpad-style movement with
  speed-based pointer acceleration; **removed twice** (v5→v6, v6→v7) in
  favor of head-steering. If eye-gaze targeting + hand-pinch-click (the
  new plan's signature interaction) reintroduces absolute/finger-driven
  positioning, that's a third attempt at something deliberately reverted
  twice — worth explicitly deciding whether gaze-targeting replaces or
  coexists with head-joystick steering, not adding as a silent third
  mode.

**Recommended change**
- Decide up front: does gaze-target-then-pinch-click *replace*
  head-joystick cursor movement, or run alongside it? Recommend gaze
  becomes the primary targeting mode and head-joystick is demoted to a
  fallback/accessibility mode, rather than maintaining two simultaneous
  continuous cursor drivers (head offset and gaze point) that could
  fight each other.

---

## 6. Click/drag/scroll implementation

**Current capability:** click/right-click/drag/scroll/zoom all live in
`GestureController._run()` (gestures.py, item 2 above), with Schmitt-trigger
hysteresis, frame-count debounce, and a 0.4s click cooldown. Drag state is
defensively released on hand-loss and on `FailSafeException` so the mouse
button can never get stuck down. Audio click feedback on a throwaway
thread so it never blocks tracking.

**Problems / gaps:** none structural — this is the most hardened part of
the system. New gesture types should follow the same pattern (priority
ordering + hysteresis + cooldown + defensive release on hand-loss) rather
than a new mechanism.

---

## 7. State management

**Current capability:** no formal per-gesture state machine — frame-loop
local booleans/streak-counters with hysteresis, reset together on
hand-loss (gestures.py:420-439, 498-516). Closer to disciplined
if/else-with-hysteresis than a true state machine, though the layered
debounce gives it real rigor.

A separate, actually-formal state machine exists for **overall avatar UI
status** (not gestures): `nikki/core/state_machine.py` — five tiers
`IDLE < AMBIENT < ATTENTION < CONVERSATION < REACTING`, with a
`may_enter()` gate. Gesture control does not currently publish into this
tier system.

**Recommended change**
- If the new architecture wants an explicit
  `IDLE → TRACKING → TARGETING → READY → ACTION → COOLDOWN` machine, build
  it as new, gesture-specific state — don't try to force-fit it onto
  `state_machine.py`'s tier system, which models a different concern
  (avatar UI status, not per-gesture lifecycle). Do consider having
  gesture ACTION events publish into the tier system so gesture-driven
  reactions show up in avatar status the same way other reactions do.

---

## 8. Confidence scoring

**Current capability:** MediaPipe handedness score is captured on
`HandFrame.confidence` but unused. "Confidence" in practice today is
implicit in the hand-tuned debounce/hysteresis constants per gesture type
(item 2), not a unified score.

**Recommended change:** this is a real, non-duplicative gap — a shared
0-1 confidence/stability abstraction (blending detection score + streak
duration + velocity stability) is worth building centrally and is the
kind of foundation piece the new plan already calls for.

---

## 9. Threading/process model

**Current capability**
- `GestureController` runs on its own daemon thread, started/stopped
  via voice command or tray menu — **not always-on**.
- `PresenceMonitor` is a separate daemon thread (60s scan interval,
  opt-in), which opportunistically borrows the gesture camera frame
  when available (recent commit `92d29fc`) instead of opening a second
  capture.
- `vision_games.py` runs inline/blocking on the calling worker thread by
  design, mutually exclusive with gesture control via `commands.py`'s
  `_CameraPriority` context manager.
- All cross-thread communication goes through `nikki/core/bus.py`'s
  Qt-signal-backed `EventBus` (thread-safe publish, queued connection to
  Qt main thread). `GestureController.attach_bus()` is called once at
  startup from `nikki/ui/bubble.py`.
- No dedicated "gesture Performance Controller" — "Performance
  Controller" in recent commits refers to `nikki/avatar/performance.py`
  (speech+animation sync), an unrelated system. Don't conflate the two
  when reading commit history.

**Recommended change:** any new gesture source (head-nod, gaze) should
run inside the *same* `GestureController` thread/loop rather than a new
thread, since `FaceMesh`/`Hands` inference already happens there once per
frame — spinning up parallel threads each doing their own camera reads
would reintroduce the concurrent-reader problem `open_camera()` and the
presence-sharing fix were built to avoid.

---

## 10. Config/logging

**Current capability**
- Camera settings centralized in `config.py`. Gesture thresholds (pinch
  ratios, debounce frame counts, head deadzone/speed, smoothing alpha)
  are module-level constants in `gestures.py`, **not** environment- or
  user-configurable.
- Structured logging via `debug_log.log()` (ring buffer + optional file),
  but gestures only log FPS/perf every 5s — no logging of gesture
  *semantics* (clicks, drags, pauses) today.
- Minor inconsistency: `NIKKI_PRESENCE_SCAN`/`NIKKI_VOICE_INTERRUPT` are
  read via `os.getenv` in their own modules rather than centralized in
  `config.py` like `CAMERA_*`.

**Recommended change:** the new plan's requirement for configurable
confidence thresholds is a real gap, not a duplicate — add new
gesture-sensitivity constants to `config.py` (env-overridable) rather
than as more `gestures.py` module constants, to fix the inconsistency
going forward instead of extending it.

---

## 11. Summary / recommended approach

The existing system is a hardened, single-hand, head-steered-joystick
cursor with hysteresis-heavy hand-gesture clicks/drag/scroll/zoom. Two
things make it a good foundation rather than a blocker:

1. **`HandFrame` bus event already exists with zero subscribers** — the
   intended seam for a new gesture layer to attach to, without a second
   MediaPipe session or camera reader.
2. **`FaceMesh` already runs every frame** for head-steering — nod/shake
   and gaze/iris detection can read the same landmarks (with
   `refine_landmarks=True` for iris) instead of standing up parallel
   inference.

Genuinely greenfield (no existing code to collide with): nod/shake
classification, gaze/iris tracking, unified confidence scoring,
user-configurable sensitivity, gesture-semantics logging.

Needs an explicit design decision before building (not a code gap, a
product decision): does gaze-based targeting replace or coexist with the
current head-joystick cursor steering? Recommend replace-with-fallback
per item 5.

Do not duplicate: `open_camera()`, `vision_games.classify_hand()`, pinch
Schmitt-trigger/debounce/cooldown pattern, `_shape_hold_event()`,
`EventBus` for cross-thread communication. Extend these rather than
rebuilding.
