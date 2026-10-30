# Nikki HCI — End-to-End Task Backlog

Tracks the full hand/head/eye/voice interaction plan as discrete,
independently-testable tasks (T001+), grouped into phases with clear
outputs and dependencies. Status is kept honest against what's actually in
the repo/tests — not aspirational. See `docs/gesture-system-audit.md` for
the original pre-work audit this backlog builds on.

Legend: `DONE` (in repo, tested) · `PARTIAL` (exists but incomplete) ·
`TODO` (not started) · `GAP` (skipped/missing, should be closed before it
blocks later phases).

---

## Phase 0 — Baseline & Architecture

| Task | Description | Status |
|---|---|---|
| T001 | Audit existing perception pipeline | **DONE** — `docs/gesture-system-audit.md` already covers camera init, FaceMesh/MediaPipe lifecycle, hand tracking, gesture detection, cursor mapping, `_run` loop, duplicated sessions, CPU-heavy ops. Written before this task numbering existed; satisfies T001's output, no duplicate file needed. |
| T002 | Define HCI architecture document | **GAP** — the `Perception → Features → Gesture → Confidence → State → Fusion → Intent → Context → Safety → Action` pipeline has been discussed across conversations but never committed to a standalone doc. See `docs/hci/architecture.md` (this session). |
| T003 | Centralized configuration system (thresholds, smoothing, confidence, cooldown, enable/disable, calibration, screen mapping) | **GAP** — thresholds are still module-level constants in `nod.py`/`shake.py`/`gesture_state.py`/`coordinator.py`, not centralized in `nikki/core/config.py`. Flagged already in `docs/gesture-system-audit.md` section 10. Not blocking Phase 1-2 (small, isolated modules), but should land before Phase 12 (calibration) needs a place to persist tuned values, and before Phase 13+ multiplies the number of gesture-specific constants. |

## Phase 1 — Event Foundation

| Task | Description | Status |
|---|---|---|
| T004 | `GestureEvent` schema | **DONE** — `nikki/perception/gesture_event.py` |
| T005 | Gesture state machine (`IDLE→TRACKING→TARGETING→READY→ACTION→COOLDOWN`) | **DONE** — `nikki/perception/gesture_state.py` |
| T006 | Confidence engine (detection + stability + velocity) | **DONE** — `nikki/perception/gesture_confidence.py` |
| T007 | Semantic logging (never per-frame) | **DONE** — `nikki/core/debug_log.py`, used by `gestures.py` and `head_gestures/coordinator.py` |
| T008 | Event/state/confidence/logging tests | **DONE** — `tests/test_gesture_event.py`, `tests/test_gesture_state.py`, `tests/test_gesture_confidence.py` |

## Phase 2 — Head Perception — **HCI-M1 reached**

| Task | Description | Status |
|---|---|---|
| T009 | Head pose extraction (yaw/pitch/roll via solvePnP) | **DONE** — `nikki/perception/head_pose.py` |
| T010 | Head motion history (rolling buffer, velocity, delta, amplitude, direction, smoothing) | **DONE** — `nikki/perception/head_motion_history.py` |
| T011 | Nod detector (down → reversal → up → baseline) | **DONE** — `nikki/perception/head_gestures/nod.py` |
| T012 | Shake detector (left → right → left, reversal-count gated) | **DONE** — `nikki/perception/head_gestures/shake.py` |
| T013 | Head gesture coordinator (FaceMesh → pose → history → nod/shake) | **DONE** — `nikki/perception/head_gestures/coordinator.py` |
| T014 | State-machine integration (edge triggering, cooldown, duplicate suppression) | **DONE** — `coordinator.py`'s per-channel `GestureStateMachine` pair; see module docstring for why confidence is pinned rather than passed through raw |
| T015 | Nod/shake conflict resolution | **DONE** — `_resolve_conflict()` in `coordinator.py` |
| T016 | Live head stream tests (clean nod/shake, jitter, repeated, two-separate) | **DONE** — `tests/test_head_gesture_coordinator.py` (13 tests) |
| T017 | Head subsystem milestone | **DONE — HCI-M1 declared.** See `docs/hci/architecture.md`. Not wired into `gestures.py`'s live `_run` loop yet (deliberate — see coordinator.py docstring); that wiring is a small follow-up, not blocking Phase 3. |

*(2026-10-30: the 11 pre-existing failures mentioned in the snapshots below
are fixed; the full suite is green. See the health tracker in
`docs/gesture-system-audit.md`.)*

**Gesture suite: 112/112 passing.** Overall suite: 11 pre-existing failures
tracked separately in `docs/gesture-system-audit.md`'s "Project health
tracker" — unrelated to HCI work, not to be mixed into this backlog's
DONE/TODO accounting.

## Phase 3 — Hand Interaction Hardening

| Task | Description | Status |
|---|---|---|
| T018 | Audit existing hand gestures (point/pinch/drag/swipe/open-palm) | **DONE** — `docs/hci/hand-gesture-audit.md`. Six findings: `GESTURE_CLICK` is a dead constant (drag-only path), fist/point reactions bypass `GestureEvent` entirely, "confidence" on pinch gestures is actually MediaPipe handedness score not a real detection/stability blend, gesture state lives in loose `_run` locals rather than `GestureStateMachine`, zoom/scroll are intentionally not edge-triggered (continuous, not discrete), and swipe isn't implemented yet (correctly scoped for Phase 13). |
| T019 | Standardize existing hand gestures onto `GestureEvent` | **DONE** — Finding 1: a left pinch released within `_CLICK_DURATION_S` (0.3s) of engaging now also publishes `GESTURE_CLICK` alongside the existing `DRAG_START`/`DRAG_END` pair (`_is_click_duration()`, pure/tested). Finding 2: fist/point shape-hold reactions now also publish `GESTURE_FIST`/`GESTURE_POINT` `GestureEvent`s (via `_GESTURE_REACTION_TO_GESTURE_EVENT`), alongside their unchanged raw `"gesture_fist"`/`"gesture_point"` bus events that `reactions.py` still depends on. New constants in `gesture_event.py`. 4 new tests, all 49 hand-gesture-area tests green. |
| T020 | Move hand confidence toward the shared confidence system where beneficial | **DONE** — Every pinch-based `GestureEvent` (`DRAG_START`/`DRAG_END`/`CLICK`/`RIGHT_CLICK`/`ZOOM`/`SCROLL`) and shape-hold reaction (`FIST`/`POINT`) now reports a real `gesture_confidence.gesture_confidence()` blend instead of the bare MediaPipe handedness score. New pure helpers: `_pinch_detection_score()` (geometric, reuses the exact dist/hand_scale ratio `_pinch_active` already uses), `_pinch_confidence()`, `_shape_confidence()`. Drag confidence is captured at engage time and reused at release (release-time streak is already reset to 0, would falsely score a solid drag's end as unstable — see `hand-gesture-audit.md` T020.1). `_pinch_active`/streak/debounce gating is completely untouched (T020.3, pinned by a dedicated regression test). `HandFrame.confidence` still reports the handedness score unchanged — that's a different, legitimate signal. 20 new tests. |
| T021 | Hand state integration (pinch → candidate → confirmed → click → cooldown) | **DONE** — `GestureController` now exposes `drag_state` (new `DragState` enum: IDLE/CANDIDATE/DRAGGING/COOLDOWN, via a pure `_drag_state()`) and `right_click_state` (the shared `GestureStateMachine`, since right-click is discrete/edge-triggered and click's model fits it directly). Deliberately did NOT force drag through the shared `GestureState`'s single-step ACTION model, per explicit guidance — a held drag spans an arbitrary number of frames, unlike a momentary click. Purely observational: reads the frame's outcome after `_pinch_active`/streak/`_CLICK_COOLDOWN` (100% unchanged) has already decided; never gates the real pyautogui calls. 12 new tests. |
| T022 | Hand gesture regression suite (click, drag, release, accidental pinch, repeated pinch, two hands, lost tracking) | TODO — **NEXT** |

## Phase 4 — Eye/Gaze — **HCI-M2**

Superseded T023-T032 with a finer-grained G-numbered sprint (same scope,
split up so each step stays independently testable, matching the
nod/shake/coordinator pattern from Phase 2). T023-T032 labels are retired;
use G001-G015 below.

| Task | Description | Status |
|---|---|---|
| G001 | Audit existing FaceMesh pipeline, confirm eyes reuse the one session | **DONE** — `docs/hci/facemesh-audit.md`. Confirmed `_run` owns the only `FaceMesh` instance; `head_pose.py` already established the "pure module, caller passes in the landmark list" pattern eyes/ follows too. Full landmark index map (0-467 base + 468-477 iris) and the codebase's mirrored-frame "left"/"right" naming convention documented. |
| G002 | Enable iris landmarks (`refine_landmarks=True`) on the existing session | **DONE** — one-line flip in `gestures.py`'s `_run`, additive only (existing 0-467 indices unaffected). 2 regression-shape tests: flag flipped, still exactly one `FaceMesh(` construction. |
| G003 | `eyes/eye_state.py` — `EyeState(left_open, right_open, blink, confidence, timestamp)` | **DONE** — EAR (eye aspect ratio) based openness classification, scale-free (same normalize-by-rigid-distance idea as `hand_scale`). `blink` is a per-frame snapshot ("both closed this frame"), explicitly not yet an edge-triggered blink event (that's Phase 15, T092/T093). 8 tests. |
| G004 | `eyes/iris_features.py` — `IrisFeatures(left_x, left_y, right_x, right_y, confidence)` | **DONE** — iris position normalized within each eye's own bounding box (0.5,0.5 = centered), confidence ramps down as an eye approaches closed (eyelid occlusion makes iris position unreliable before `eye_state.py` even calls the eye "closed"). 9 tests. |
| G005 | `eyes/gaze_estimator.py` — `GazeEstimate(x, y, confidence, timestamp)` | **DONE** — still eye-relative normalized coordinates, NOT screen coordinates (that's G009). Averages both eyes' iris position weighted by which eye is actually open (a closed eye's iris reading is noise); `GAZE_GAIN` re-centers/expands the narrow raw iris-movement range, an explicit tuning-starting-point pending G009's real per-user calibration. 9 tests. |
| G006 | Gaze smoothing (rolling buffer, jitter rejection, irregular timestamps) | TODO — **NEXT** |
| G007 | Gaze confidence (iris detection + eye visibility + left/right agreement + movement stability) | TODO |
| G008 | Gaze state machine (`GAZE_IDLE→TRACKING→CANDIDATE→STABLE→LOST`) | TODO |
| G009 | Gaze → screen calibration | TODO |
| G010 | Calibration flow (5-point: center/corners) | TODO |
| G011 | Virtual gaze cursor (no click) | TODO |
| G012 | Gaze target detection (`GazeTarget`) | TODO |
| G013 | Gaze dwell detection (`GAZE_ENTER`/`STABLE`/`EXIT`, no auto-click) | TODO |
| G014 | Gaze observability (semantic logging) | TODO |
| G015 | Gaze test suite (20+ tests: jitter, blinking, corners, calibration, target stability, ...) | TODO |

Regression snapshot after G001-G005: eye-perception tests 25/25 (new),
hand-gesture-area 73/73, full suite 1467 passing, same 11 pre-existing
unrelated failures.

## Phase 5 — Eye + Hand — **HCI-M3**

T033–T039: gaze+pinch click, gaze+pinch hold, gaze+drag, gaze+swipe,
conflict handling, multimodal tests, milestone. All **TODO**.

## Phase 6 — Head + Eye + Hand — **HCI-M4**

T040–T045: gaze+nod confirm, gaze+shake cancel, gesture conflict engine,
temporal fusion, multimodal confidence, milestone. All **TODO**.

## Phase 7 — Intent Engine

T046–T050: intent model, gesture→intent mapping, context-aware intent,
intent confidence, intent conflict resolution. All **TODO**.

## Phase 8 — Voice Integration — **HCI-M5**

T051–T056: voice intent schema, voice+gaze, voice+hand, voice+head,
pronoun/context resolution, milestone. All **TODO**.

## Phase 9 — Context Engine

T057–T060: active application detection, window state, target context,
context lifecycle. All **TODO**.

## Phase 10 — Action Engine

T061–T064: mouse/keyboard/window abstractions, application adapters. All
**TODO**.

## Phase 11 — Safety

T065–T069: action risk classification, confirmation engine, gesture
safety, voice safety, emergency stop. All **TODO**.

## Phase 12 — Calibration

T070–T073: initial calibration, screen calibration, personal gesture
calibration, recalibration. All **TODO** — depends on T003 (config
system) existing first, to have somewhere to persist calibrated values.

## Phase 13 — Advanced Hand Gestures

T074–T084: open palm, fist, thumb up/down, V sign, three fingers, two-hand
interaction, rotation, zoom, grab/release, advanced swipe. All **TODO**.
Rule: every new gesture goes through Detection → Confidence → State →
Event → Fusion → Intent, never directly to `mouse.click()`.

## Phase 14 — Advanced Head Gestures

T085–T089: tilt, lean, look direction, attention detection, orientation
as context (not auto-action). All **TODO**.

## Phase 15 — Advanced Eye Interaction

T090–T095: gaze dwell, gaze selection, blink, double blink, look-away
cancellation, attention detection. All **TODO**. Blink-to-click must stay
conservative — natural blinking is frequent.

## Phase 16 — Human Behavior Understanding

T096–T100: natural-vs-intentional movement, talking-movement suppression,
idle behavior, interaction modes (PASSIVE/ACTIVE/FOCUS/DRAG/CONFIRMATION/
PAUSED), attention model. All **TODO**.

## Phase 17 — Performance

T101–T107: FPS/CPU/memory/camera-latency/gesture-latency/action-latency
monitoring, end-to-end latency target (<100-150ms where practical). All
**TODO**.

## Phase 18 — Reliability

T108–T113: camera disconnect recovery, tracking-loss recovery, face/hand/
eye loss recovery, multiple-people detection (don't let a bystander
control the PC). All **TODO**.

## Phase 19 — Testing

T114–T123: unit/integration/e2e/regression/stress tests, low-light,
distance, background, multi-user, long-running stability. All **TODO**.

## Phase 20 — Real-World Dataset

T124–T130: record/label sessions, false positive/negative measurement,
threshold tuning, cross-user comparison, benchmark dataset. All **TODO**.

## Phase 21 — ML Upgrade (only after rule-based system is solid)

T131–T132: feature dataset, gesture classifier (rule-based → classical ML
→ temporal model), still emitting `GestureEvent` — does not replace the
architecture. All **TODO**.

## Phase 22 — Nikki V4 Interaction

Final integration of every subsystem into the full
Perception→Gesture→Fusion→Intent→Context→Safety→Action pipeline.

| Milestone | Result | Status |
|---|---|---|
| M1 | Head gestures | **DONE** |
| M2 | Eye/gaze targeting | TODO |
| M3 | Eye + hand | TODO |
| M4 | Eye + hand + head | TODO |
| M5 | Voice + multimodal | TODO |
| M6 | Context-aware desktop | TODO |
| M7 | Safety + permissions | TODO |
| M8 | Personalized calibration | TODO |
| M9 | Production reliability | TODO |
| M10 | Nikki V4 multimodal assistant | TODO |

---

## Current position

**T001–T021 complete (hand/head foundations). G001–G005 complete
(gaze perception foundations started). HCI-M1 (head gestures) reached.**

Per explicit direction, Phase 3's remaining item (T022, hand regression
suite) is intentionally paused rather than blocking — the priority shifted
to starting Phase 4's gaze work while hand/head are stable, not polishing
hand further right now. T022 stays TODO and should be picked back up
before Phase 5 (eye + hand fusion) needs a fully-hardened hand baseline to
build on.

Phase 4 (gaze) is now mid-flight: G001 confirmed eye/iris perception can
reuse `_run`'s single `FaceMesh` session (no second camera/session, ever).
G002 flipped `refine_landmarks` on. G003-G005 built the pure perception
chain — `EyeState` (openness/blink snapshot) → `IrisFeatures` (iris
position normalized within each eye) → `GazeEstimate` (combined, still
eye-relative normalized coordinates, not screen coordinates yet). All of
it follows the same "pure module, caller passes in the landmark list,
never owns a camera" contract `head_pose.py` established.

Regression snapshot: eye-perception tests 25/25, hand-gesture-area 73/73,
head-gesture-area 113/113, full suite 1467 passing, same 11 pre-existing
unrelated failures. Next actionable task is **G006 — gaze smoothing**
(rolling buffer over `GazeEstimate`, same design quality as
`HeadMotionHistory`: jitter rejection, configurable window, irregular
timestamps handled by real Δt, not frame count).
