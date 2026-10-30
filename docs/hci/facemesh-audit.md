# FaceMesh Pipeline Audit (G001)

Where FaceMesh landmarks are computed today, what already consumes them,
and exactly what changes (and what deliberately doesn't) to add eye/iris
perception on top — without a second camera or a second FaceMesh session.

## Current FaceMesh ownership

There is exactly **one** place a `mediapipe.solutions.face_mesh.FaceMesh`
instance is constructed in this codebase:
[nikki/perception/gestures.py](../../nikki/perception/gestures.py)'s
`GestureController._run`:

```python
face_mesh = mp.solutions.face_mesh.FaceMesh(
    max_num_faces=1, refine_landmarks=False, min_detection_confidence=0.6, min_tracking_confidence=0.6
)
```

Every frame, `_run` calls `face_mesh.process(rgb)` once and, if a face was
found, hands `face_result.multi_face_landmarks[0].landmark` (a flat list
of 468 landmarks, `refine_landmarks=False`) to `_head_fracs()` for the
existing head-steered cursor. That is the **only** live consumer today.

`nikki/perception/head_pose.py`'s `extract_head_pose()` — used by the
nod/shake pipeline (`head_gestures/`) — deliberately does **not** own a
FaceMesh session either; its own module docstring is explicit about this:
"this module does not open its own FaceMesh session or camera; callers
pass in the landmark list `_run` already has." It is not yet wired into
`_run`'s live loop (see `docs/hci/backlog.md` T017 — a known, deliberate
gap), but the moment it is, it will read from the exact same
`face_result.multi_face_landmarks[0].landmark` list `_head_fracs()`
already reads, not a second one.

**Conclusion for G001:** eye/iris perception must follow the identical
pattern — a pure module that takes an already-computed landmark list as
input, never opens its own `FaceMesh`/camera. The one and only change
`_run` itself needs is flipping `refine_landmarks=False` to `True` on the
FaceMesh constructor it already owns (G002). Both the current
`_head_fracs()`-based head steering and the not-yet-wired
`head_pose.extract_head_pose()` read landmark indices in the base 0-467
range, which `refine_landmarks=True` does not renumber or remove — see
"Landmark index map" below.

```text
                       FaceMesh (ONE instance, gestures.py's _run)
                              │
                    refine_landmarks=True (G002)
                              │
              ┌───────────────┼────────────────┐
              ▼                                 ▼
      indices 0-467                     indices 468-477 (NEW)
      (unaffected by the flag)          (only exist once refined)
              │                                 │
   ┌──────────┴──────────┐                      │
   ▼                      ▼                     ▼
_head_fracs()      head_pose.extract_head_pose()   eyes/ (G003+)
(cursor steering,   (nod/shake, not yet wired       iris_features.py,
already live)       into _run — T017 gap)           eye_state.py,
                                                      gaze_estimator.py
```

## Landmark index map

MediaPipe FaceMesh's base topology (0-467) is fixed regardless of
`refine_landmarks`; iris landmarks (468-477) only exist when it's `True`.
Already in use by this codebase (`gestures.py`, `head_pose.py`):

| Index | Landmark | Used by |
|---|---|---|
| 1 | Nose tip | `_head_fracs`, `head_pose` (as `_NOSE_TIP`) |
| 152 | Chin | `head_pose` (as `_CHIN`) |
| 168 | Eyebrow midpoint | `_head_fracs` (as `_EYE_MID`) |
| 33 | **This codebase's "left" eye**, outer corner | `_head_fracs`, `head_pose` (as `_LEFT_EYE`/`_LEFT_EYE_OUTER`) |
| 263 | **This codebase's "right" eye**, outer corner | `_head_fracs`, `head_pose` (as `_RIGHT_EYE`/`_RIGHT_EYE_OUTER`) |
| 61, 291 | Mouth corners | `head_pose` (as `_MOUTH_LEFT`/`_MOUTH_RIGHT`) |

New for eye/iris work, standard MediaPipe FaceMesh topology:

| Index | Landmark |
|---|---|
| 133 | "Left" eye inner corner (pairs with 33) |
| 362 | "Right" eye inner corner (pairs with 263) |
| 468 | Iris center, the eye anchored at outer-corner 33 (this codebase's "left") |
| 469-472 | Iris contour (4 points), same eye as 468 |
| 473 | Iris center, the eye anchored at outer-corner 263 (this codebase's "right") |
| 474-477 | Iris contour (4 points), same eye as 473 |

**Important naming note, worth getting right once rather than
re-deriving it every time this code is touched:** `_run` calls
`cv2.flip(frame, 1)` before any MediaPipe processing (mirrors the image,
selfie-view). `gestures.py`/`head_pose.py` already named landmark 33
`_LEFT_EYE` and 263 `_RIGHT_EYE` — i.e. **"left"/"right" in this codebase
means the user's own left/right as they see themselves in the mirrored
frame**, not MediaPipe's unflipped internal left/right labeling (which is
the anatomical opposite). The new eye/iris modules (G003+) keep this
exact convention for consistency: landmark-group-33 is "left", landmark-
group-263 is "right", throughout.

## What G002+ actually changes

1. **G002**: `refine_landmarks=False` → `True` on `_run`'s one FaceMesh
   constructor. Additive only — the 468 base indices `_head_fracs`/
   `head_pose` already read are unaffected; 10 new indices (468-477)
   become available. No second session, no behavior change to existing
   head steering.
2. **G003+**: new `nikki/perception/eyes/` package, same "pure module,
   caller passes in the landmark list" pattern as `head_pose.py` — never
   opens `FaceMesh` itself.
