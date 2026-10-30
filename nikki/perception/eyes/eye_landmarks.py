"""Shared MediaPipe FaceMesh landmark indices for eye/iris perception --
single-sourced here so eye_state.py/iris_features.py/gaze_estimator.py
don't each redefine the same topology constants. See
docs/hci/facemesh-audit.md for the full index map and the "left"/"right"
naming convention: this codebase's left/right matches the mirrored
selfie-view frame gestures.py's _run flips before processing (cv2.flip),
NOT MediaPipe's own unflipped internal left/right labeling -- landmark
group 33 is "left" and group 263 is "right" throughout this codebase,
same convention head_pose.py already established.
"""
from __future__ import annotations

# Six-point eye-contour sets for EAR (eye aspect ratio), the standard
# MediaPipe FaceMesh landmark subset for eye-openness estimation. Order:
# (outer corner, upper-outer, upper-inner, inner corner, lower-inner,
# lower-outer) -- matches the classic EAR formula's point layout (see
# eye_state.eye_aspect_ratio).
LEFT_EYE_EAR_POINTS = (33, 160, 158, 133, 153, 144)
RIGHT_EYE_EAR_POINTS = (362, 385, 387, 263, 373, 380)

LEFT_EYE_OUTER = 33
LEFT_EYE_INNER = 133
RIGHT_EYE_OUTER = 263
RIGHT_EYE_INNER = 362

# Only present when FaceMesh is constructed with refine_landmarks=True
# (see gestures.py's _run and docs/hci/facemesh-audit.md G002) -- indexing
# into these on a non-refined landmark list will raise/read garbage.
LEFT_IRIS_CENTER = 468
LEFT_IRIS_CONTOUR = (469, 470, 471, 472)
RIGHT_IRIS_CENTER = 473
RIGHT_IRIS_CONTOUR = (474, 475, 476, 477)

# Landmark list length once refine_landmarks=True (468 base + 10 iris) --
# a quick sanity check callers can use to confirm they were handed a
# refined landmark list before indexing into 468+.
REFINED_LANDMARK_COUNT = 478
