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

LEFT_EYE_EAR_POINTS = (33, 160, 158, 133, 153, 144)
RIGHT_EYE_EAR_POINTS = (362, 385, 387, 263, 373, 380)

LEFT_EYE_OUTER = 33
LEFT_EYE_INNER = 133
RIGHT_EYE_OUTER = 263
RIGHT_EYE_INNER = 362

LEFT_IRIS_CENTER = 468
LEFT_IRIS_CONTOUR = (469, 470, 471, 472)
RIGHT_IRIS_CENTER = 473
RIGHT_IRIS_CONTOUR = (474, 475, 476, 477)

REFINED_LANDMARK_COUNT = 478
