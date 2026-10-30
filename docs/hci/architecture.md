# Nikki HCI Architecture (T002)

The pipeline every input modality (hand, head, eye, voice) funnels
through, and which layer owns which decision. This is the contract new
work should extend, not duplicate — see `docs/hci/backlog.md` for the
task-by-task build order and `docs/gesture-system-audit.md` for the
original pre-work audit.

```text
Perception
   |
   v
Features
   |
   v
Gesture
   |
   v
Confidence
   |
   v
State
   |
   v
Fusion          <- multiple modalities combine here (Phase 5+)
   |
   v
Intent          <- Phase 7+
   |
   v
Context         <- Phase 9+
   |
   v
Safety          <- Phase 11+
   |
   v
Action
```

## Layer responsibilities

**Perception** — raw sensor capture and model inference: camera frames,
MediaPipe `Hands`/`FaceMesh` landmark output. One shared camera/model
session per sensor type, never a second competing reader (see
`open_camera()`, and `docs/gesture-system-audit.md` section 1/9 on why
concurrent camera readers are avoided).

**Features** — perception output reduced to a temporal signal a detector
can reason about: `head_pose.extract_head_pose()` (yaw/pitch/roll from
FaceMesh landmarks), `head_motion_history.HeadMotionHistory` (rolling
buffer → velocity/delta/amplitude/direction). Pure, no gesture semantics
yet.

**Gesture** — "does this trajectory/shape look like gesture X?" Pure,
stateless, testable without a camera: `head_gestures/nod.py`,
`head_gestures/shake.py`. A detector's job stops at a confidence-scored
verdict on one window of samples — it never decides whether to *act*.

**Confidence** — a shared 0-1 scoring vocabulary
(`gesture_confidence.py`'s `weighted_blend()`), not a family of
independently-tuned per-gesture magic numbers.

**State** — "should this count as a NEW event right now?"
(`gesture_state.GestureStateMachine`): edge-triggering, cooldown,
duplicate suppression. Explicitly decoupled from the Gesture layer so a
detector never has to know about debounce, and the State layer never has
to know about trajectory shapes. See `head_gestures/coordinator.py`'s
docstring for a worked example of gluing the two together (and the
deliberate choice to pin confidence to 1.0/0.0 at that boundary rather
than pass a detector's raw score through the state machine's fixed
tiers).

**Fusion** (Phase 5+) — combines simultaneous/near-simultaneous events
from different modalities within a time window (e.g. `GAZE_TARGET` +
`PINCH` within 500ms → click candidate). Not yet built.

**Intent** (Phase 7+) — maps fused gesture evidence to a small,
closed vocabulary (`CLICK`, `DRAG`, `CONFIRM`, `CANCEL`, `OPEN`, ...),
each carrying its own confidence + evidence trail. Not yet built.

**Context** (Phase 9+) — active application, window state, current gaze/
selection target, interaction history. The same intent means different
things in different contexts (a swipe scrolls a browser, seeks a video).
Not yet built.

**Safety** (Phase 11+) — risk-tiers actions (LOW/MEDIUM/HIGH/CRITICAL),
gates HIGH+ behind explicit confirmation, and rejects ambiguous
gesture/voice input rather than guessing. Not yet built.

**Action** — the only layer allowed to touch the OS: mouse, keyboard,
window, application adapters. Everything upstream produces intent, never
raw pyautogui calls.

## Current implementation status (per layer)

| Layer | Hand | Head | Eye | Voice |
|---|---|---|---|---|
| Perception | `gestures.py` (MediaPipe `Hands`) | `head_pose.py` (FaceMesh) | not started | `stt.py` (existing, separate system) |
| Features | inline in `gestures.py` | `head_motion_history.py` | not started | n/a |
| Gesture | inline in `gestures.py` (pinch Schmitt trigger etc.) | `head_gestures/nod.py`, `shake.py` | not started | n/a |
| Confidence | ad hoc per-gesture in `gestures.py` (T020 will migrate) | `gesture_confidence.py` via nod/shake | not started | n/a |
| State | ad hoc streak counters in `gestures.py` (T021 will migrate) | `gesture_state.GestureStateMachine` via `coordinator.py` | not started | n/a |
| Fusion/Intent/Context/Safety/Action | shared, not yet built for any modality — Phases 5-11 |

Hand tracking already has a hardened, production-tested pipeline
(`gestures.py`) that predates this architecture — Phase 3's job is
migrating it onto the shared Confidence/State vocabulary (T019-T021)
without rewriting its proven pinch-detection geometry.

## Design principles carried through every phase

1. **One perception session per sensor**, shared across consumers —
   never a second `FaceMesh`/`Hands`/camera reader.
2. **Detectors are pure and stateless.** A detector answers "does this
   window look like X"; it never owns debounce, cooldown, or action
   execution.
3. **Every new gesture publishes a `GestureEvent`** — no gesture goes
   straight to `mouse.click()`/`keyboard.press()`. See Phase 13's rule
   in the backlog.
4. **Ambiguity is rejected, not guessed.** Close-confidence conflicts
   (nod vs. shake, click vs. drag) resolve to "do nothing" rather than
   picking arbitrarily — see `coordinator._resolve_conflict()`.
5. **Config centralization is a known debt** (T003) — thresholds living
   as module constants is acceptable while a subsystem is small and
   isolated, but should not be carried into Phase 12 (calibration) or
   Phase 13+ (gesture vocabulary expansion) unaddressed.
