# Hand Gesture Audit (T018)

Inventory of every hand gesture `nikki/perception/gestures.py`'s
`GestureController._run` currently recognizes, how each is detected/
debounced/published today, and exactly what T019-T022 need to change to
bring them onto the shared `GestureEvent`/confidence/state architecture
without touching the underlying pinch-detection geometry (which is
already hardened — see `docs/gesture-system-audit.md` section 6: "the
most hardened part of the system... new gesture types should follow the
same pattern, not a new mechanism").

Source of truth for line numbers: `nikki/perception/gestures.py` as of
this audit.

## Gesture inventory

| Gesture | Trigger | Detection | Debounce/hysteresis | Cooldown | Published as | Confidence source |
|---|---|---|---|---|---|---|
| **Left click / drag** | thumb+index pinch | `_pinch_active` Schmitt trigger (`_PINCH_ENGAGE_RATIO`=0.4 / `_PINCH_RELEASE_RATIO`=0.6 of hand scale) | `_DEBOUNCE_FRAMES`=3 consecutive frames (`left_pinch_streak`) | `_CLICK_COOLDOWN`=0.4s (`last_click_time`) | `GESTURE_DRAG_START` on engage, `GESTURE_DRAG_END` on release — **no standalone `GESTURE_CLICK`, see Finding 1** | MediaPipe handedness classification score, passed through unchanged |
| **Right click** | thumb+middle pinch | Same Schmitt trigger, gated `not left_pinch_active` (priority) | `_DEBOUNCE_FRAMES`=3 (`right_pinch_streak`) | `_CLICK_COOLDOWN`=0.4s, shared with left click's `last_click_time` | `GESTURE_RIGHT_CLICK` | MediaPipe handedness score |
| **Zoom** | thumb+pinky pinch, held + wrist Y movement | Same Schmitt trigger, gated `not left/right_pinch_active` | None beyond the pinch's own hysteresis (fires every frame `abs(zoom_delta) > 1` while active) | None — continuous while held | `GESTURE_ZOOM`, once per qualifying frame (not edge-triggered) | MediaPipe handedness score |
| **Scroll** | index+middle pinch, held + index Y movement | Same Schmitt trigger, gated `not left/right/zoom_active` | None beyond the pinch's own hysteresis | None — continuous while held | `GESTURE_SCROLL`, once per qualifying frame (not edge-triggered) | MediaPipe handedness score |
| **Pause / resume** | open palm ("paper" shape, all 4 fingers extended) | `vision_games.classify_hand()` finger-extension count | `_PAUSE_DEBOUNCE_FRAMES`=5 consecutive frames (stricter than clicks) | None (edge-triggered on state change) | `GESTURE_PAUSE` / `GESTURE_RESUME` | Not confidence-scored — pure shape match |
| **Fist reaction** | closed fist ("rock" shape), held | `vision_games.classify_hand()` + `_shape_hold_event()` edge-trigger | `_GESTURE_REACTION_FRAMES`=8 | Implicit — `_shape_hold_event` won't refire until the shape changes | Raw bus event `"gesture_fist"` (**not** a `GestureEvent` — see Finding 2) | Not confidence-scored |
| **Point / finger-gun reaction** | "gun" shape, held | Same as fist | Same, 8 frames | Same | Raw bus event `"gesture_point"` (**not** a `GestureEvent` — see Finding 2) | Not confidence-scored |
| **Swipe** | — | **Not implemented.** No swipe detector exists anywhere in `gestures.py`. Directional intent today only exists as scroll (continuous index+middle drag) or zoom (continuous thumb+pinky drag) — neither is a discrete "swipe" gesture. | — | — | — | — |

Every gesture above also publishes `HandFrame` on every processed frame
(`_publish_hand_frame`) regardless of which gesture is active — that's a
separate, continuous per-frame channel (position/velocity/shape/
confidence), not itself part of the discrete-gesture inventory.

## Findings

**Finding 1 — `GESTURE_CLICK` is a dead constant.** `gesture_event.py`
defines `GESTURE_CLICK = "CLICK"` and it's covered by
`tests/test_gesture_event.py`, but `gestures.py` never publishes it: a
thumb+index pinch always goes straight to `GESTURE_DRAG_START` (real
`pyautogui.mouseDown()`), and a quick pinch-release only shows up as a
`DRAG_START` immediately followed by a `DRAG_END` — a consumer wanting
"a click just happened" as a single semantic event has to infer it from
that pair's timing itself. This is a legitimate simplification for the
existing pyautogui mouse (click IS mouseDown+mouseUp, no reason to
distinguish them there), but it means **any future consumer of
`GestureEvent`** (fusion/intent layers, Phase 5+) will need either a
short-drag-equals-click inference rule, or `_run` needs to start
publishing `GESTURE_CLICK` explicitly for sub-`_CLICK_COOLDOWN` drag
pairs. Flagging for T019 to decide, not fixing here — this audit is
read-only.

**Finding 2 — Shape-hold reactions bypass `GestureEvent` entirely.** Fist
and point reactions publish a raw string event name (`"gesture_fist"`,
`"gesture_point"`) straight onto the bus, consumed by `reactions.py`'s
table — not a `GestureEvent`. This predates the `GestureEvent` schema and
was never migrated. T019's job.

**Finding 3 — Confidence is not really confidence.** Every pinch-based
gesture (click/right-click/zoom/scroll) reports the *hand's* MediaPipe
handedness classification score as the `GestureEvent.confidence` — a
"how sure is this a left vs. right hand" score, not "how sure is this
gesture real." The actual trust signal for these gestures today lives
entirely in the Schmitt-trigger hysteresis + frame-count debounce,
outside the confidence field. `gesture_event.py`'s own docstring already
flags this ("NOT yet the blended detection+stability score... this field
is just where it will land"). T020's job: build a real per-gesture
confidence (pinch-distance-derived detection score + streak-based
stability, via `gesture_confidence.gesture_confidence()`, which already
has the exact detection/stability/velocity-stability shape needed) and
stop conflating it with handedness.

**Finding 4 — State lives in loose locals, not `GestureStateMachine`.**
`left_pinch_streak`, `right_pinch_streak`, `zoom_active`, `scroll_active`,
`pause_streak`, `dragging`, `ctrl_held` are all independent local
variables inside `_run`'s closure, each with its own hand-rolled
reset-on-hand-loss logic (the `if not hand_result.multi_hand_landmarks`
branch resets seven of them by hand, one at a time). This is proven and
well-tested (40 tests in `test_gestures.py`), but it's a second lifecycle
mechanism sitting alongside `gesture_state.GestureStateMachine` doing
conceptually the same job (candidate → confirmed → cooldown) with none of
the shared vocabulary. `docs/gesture-system-audit.md` section 7 already
recommended against forcing this into a rewrite; T021 should evaluate
whether migrating is worth the regression risk to a hardened pipeline, or
whether the right call is "leave pinch's own hysteresis as the
mechanism, just publish through the shared state *concepts*
(candidate/confirmed) without replacing the trigger logic itself."

**Finding 5 — Zoom/scroll are not edge-triggered.** Unlike
click/right-click/pause (each fires once per debounced transition),
`GESTURE_ZOOM` and `GESTURE_SCROLL` publish a fresh `GestureEvent` on
*every* qualifying frame while held (once per frame `abs(delta) > 1`) —
by design, since they're continuous actions, not discrete ones. Worth
keeping in mind for T021: not every hand gesture should be forced through
an edge-triggered confirm/cooldown model; continuous gestures are a
legitimately different shape (matches `GestureEvent`'s own docstring
distinction from `HandFrame`: "edge-triggered... not once per frame" is
a description of *discrete* gestures, and zoom/scroll aren't discrete).

**Finding 6 — "Swipe" doesn't exist yet.** T018's brief listed
Point/Pinch/Drag/Swipe/Open-palm as gestures to audit; swipe is not
implemented anywhere in the current codebase. It's correctly scoped for
Phase 13 (T084 "Advanced swipe"), not something T019-T022 need to
migrate — nothing to migrate.

## T020.1 — Confidence audit (before any change)

Exact locations, before T020 touched anything:

- **MediaPipe handedness/detection score** — computed once per frame at
  `handedness, confidence = classification.label, classification.score`
  (from `hand_result.multi_handedness[0].classification[0]`). This single
  per-frame `confidence` value was reused, unchanged, for:
  - `HandFrame.confidence` (via `_publish_hand_frame`) — legitimate use,
    `HandFrame.confidence`'s own docstring says exactly this.
  - Every `GestureEvent.confidence` published that frame: `DRAG_START`,
    `DRAG_END`, `CLICK` (T019), `RIGHT_CLICK`, `ZOOM`, `SCROLL`, `FIST`
    (T019), `POINT` (T019) — eight call sites, all fed the same
    hand-identity score, none of them anything gesture-specific.
- **Pinch confidence** — did not exist. `_pinch_active()` returns a bare
  bool (Schmitt trigger engage/release), no soft score derived from the
  actual fingertip distance.
- **Streak stability** — `left_pinch_streak`/`right_pinch_streak` existed
  and were compared against `_DEBOUNCE_FRAMES`, but purely as a gate
  (`>=` threshold to act), never converted into a 0-1 stability
  contribution. `zoom_active`/`scroll_active` had no streak counters at
  all (continuous gestures, gated only by `_pinch_active`'s hysteresis).
- **Drag confidence** — same per-frame handedness score at both
  `DRAG_START` and `DRAG_END`; nothing derived from hold duration or the
  streak that gated `DRAG_START` in the first place. By the `DRAG_END`
  frame, `left_pinch_streak` has already reset to 0 (pinch just released,
  same statement that resets it also gates the `elif dragging` branch) --
  so naively recomputing confidence at release time would score the
  *end* of a drag as maximally unstable regardless of how solid the drag
  actually was.
- **`GestureEvent.confidence` population** — all 8 sites listed above; no
  site called `gesture_confidence.gesture_confidence()`, despite it
  already existing and being purpose-built for exactly this (T006/M1).

This matches Finding 3 from the original T018 audit above, now with exact
call-site inventory. **T020.2+ below changes what `confidence` computes,
not the `_pinch_active`/streak logic that decides whether a gesture fires
at all (T020.3)** -- ordering of the fields.

## What T019-T022 actually need to do

1. **T019 (standardize onto `GestureEvent`)**: migrate the two
   shape-hold reactions (Finding 2) to publish real `GestureEvent`s
   alongside (not instead of, to avoid breaking `reactions.py`) their
   current raw bus events. Decide Finding 1's click-vs-drag question.
2. **T020 (confidence integration)**: replace the handedness-score
   stand-in (Finding 3) with `gesture_confidence.gesture_confidence()`,
   fed real pinch-distance detection + streak-based stability, for the
   four pinch-based gestures. Zoom/scroll can reuse the same call.
3. **T021 (state integration) — DONE.** Resolved Finding 4 by wrapping,
   not replacing, per the lean above: `_pinch_active`/streak/
   `_CLICK_COOLDOWN` are byte-for-byte unchanged; `GestureController` now
   also exposes `drag_state` (a new `DragState` enum: IDLE/CANDIDATE/
   DRAGGING/COOLDOWN, computed by a pure `_drag_state()` from the exact
   same locals `_run` already tracks) and `right_click_state` (the shared
   `gesture_state.GestureStateMachine`, since right-click IS discrete/
   edge-triggered and fits that model directly — unlike drag, which spans
   an arbitrary number of frames and doesn't fit the shared machine's
   single-step ACTION model). Both are purely observational: they read
   this frame's *outcome* after the real firing logic has already
   decided, never the other way around. 12 new tests, including a full
   IDLE→CANDIDATE→DRAGGING→COOLDOWN→IDLE lifecycle sequence test and two
   regression-shape tests pinning both the "state reads after firing, not
   before" ordering and hand-loss reset.
4. **T022 (regression suite)**: the existing 40 tests in
   `test_gestures.py` already cover click/drag/release/pause/reactions/
   hand-loss/priority-ordering — T022 should audit *coverage gaps*
   against that existing suite (two-hand interaction and "accidental
   pinch" scenarios aren't explicitly covered today) rather than starting
   from zero.
