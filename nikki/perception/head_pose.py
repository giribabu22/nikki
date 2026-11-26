"""Head pose (yaw/pitch/roll, in degrees) extracted from the SAME MediaPipe
FaceMesh landmarks gestures.py's _run already computes every frame for
head-steered cursor control -- this module does not open its own FaceMesh
session or camera; callers pass in the landmark list _run already has.

This is deliberately pose extraction only -- no gesture classification
(nod/shake) lives here. Two estimators, for two different jobs:

  - extract_head_pose(): yaw/pitch/roll via solvePnP against a generic
    (not per-user-calibrated) 3D face model and 6 FaceMesh landmarks --
    the 6-point set (nose tip, chin, eye corners, mouth corners) commonly
    used for head-pose estimation from MediaPipe FaceMesh. Approximate
    camera intrinsics (focal length = frame width, principal point = frame
    center, zero lens distortion) are used since Nikki has no per-device
    camera calibration step -- adequate for relative yaw/pitch/roll
    (nod/shake detection cares about CHANGE in angle over time, not
    absolute accuracy), not for precision AR-style pose.
  - steering_angles(): yaw/pitch only, from rigid landmarks only (eye
    corners, forehead, nose base) -- what gestures.py steers the cursor
    with. The chin and mouth corners extract_head_pose() relies on move
    whenever the user talks, which solvePnP reads as the head pitching;
    for a voice-driven pet that made the cursor wander mid-sentence (the
    same jaw problem an earlier, chin-based cursor version hit).

Sign convention, shared by both and stated in image terms because callers
differ on mirroring: positive yaw = the face turned toward the image's left
edge (the subject's right on a raw camera frame, their LEFT on a mirrored/
selfie frame like gestures.py's), positive pitch = looking up.
"""
from __future__ import annotations

import numpy as np

try:
    from nikki.perception.camera import cv2
except ImportError:  # pragma: no cover -- cv2 is already a hard dependency of gestures.py
    cv2 = None

# FaceMesh landmark indices for the 6-point pose model -- the base 468-point
# topology, unchanged by refine_landmarks=True (which only appends iris points).
_NOSE_TIP = 1
_CHIN = 152
_LEFT_EYE_OUTER = 33
_RIGHT_EYE_OUTER = 263
_MOUTH_LEFT = 61
_MOUTH_RIGHT = 291

_POSE_LANDMARK_INDICES = (_NOSE_TIP, _CHIN, _LEFT_EYE_OUTER, _RIGHT_EYE_OUTER, _MOUTH_LEFT, _MOUTH_RIGHT)

# Generic 3D face model, arbitrary units, nose tip at the origin -- a
# standard reference model for this class of solvePnP head-pose estimation
# (not fitted to any specific person; see module docstring on why that's
# fine for relative yaw/pitch/roll).
_MODEL_POINTS = np.array(
    [
        (0.0, 0.0, 0.0),  # nose tip
        (0.0, -330.0, -65.0),  # chin
        (-225.0, 170.0, -135.0),  # left eye, outer corner
        (225.0, 170.0, -135.0),  # right eye, outer corner
        (-150.0, -150.0, -125.0),  # mouth, left corner
        (150.0, -150.0, -125.0),  # mouth, right corner
    ],
    dtype=np.float64,
)

# The model above is y-up / z-out-of-the-face, the usual convention for this
# reference model, while solvePnP's image/camera axes are y-down /
# z-into-the-scene -- so an upright face looking straight at the camera
# solves to a 180-degree rotation about x, which parked pitch right on the
# +/-180 wrap: a 1-degree nod flipped it between -179 and +179. Re-expressing
# the solved rotation in camera axes makes that pose the identity instead.
_MODEL_TO_CAMERA_AXES = np.diag([1.0, -1.0, -1.0])

# Rigid landmarks for steering_angles() -- none of them move with the jaw
# or lips. Across the face: both eyes' outer and inner corners. Down it:
# top of the forehead to the base of the nose.
_RIGHT_EYE_INNER = 133
_LEFT_EYE_INNER = 362
_FOREHEAD = 10
_NOSE_BASE = 2


def _camera_matrix(frame_width: int, frame_height: int) -> np.ndarray:
    """Approximate camera intrinsics -- see module docstring on why an
    uncalibrated estimate (focal length = frame width, principal point =
    frame center) is good enough here."""
    focal_length = float(frame_width)
    center = (frame_width / 2.0, frame_height / 2.0)
    return np.array(
        [[focal_length, 0.0, center[0]], [0.0, focal_length, center[1]], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )


def _rotation_matrix_to_euler_degrees(rotation_matrix: np.ndarray) -> tuple[float, float, float]:
    """Rotation matrix -> (yaw, pitch, roll) in degrees, standard XYZ Euler
    decomposition. Pure so it's unit-testable independent of solvePnP/cv2
    landmark plumbing, same reasoning as gestures.py's pure helpers."""
    sy = np.sqrt(rotation_matrix[0, 0] ** 2 + rotation_matrix[1, 0] ** 2)
    singular = sy < 1e-6
    if not singular:
        pitch = np.arctan2(rotation_matrix[2, 1], rotation_matrix[2, 2])
        yaw = np.arctan2(-rotation_matrix[2, 0], sy)
        roll = np.arctan2(rotation_matrix[1, 0], rotation_matrix[0, 0])
    else:
        pitch = np.arctan2(-rotation_matrix[1, 2], rotation_matrix[1, 1])
        yaw = np.arctan2(-rotation_matrix[2, 0], sy)
        roll = 0.0
    return float(np.degrees(yaw)), float(np.degrees(pitch)), float(np.degrees(roll))


def extract_head_pose(
    face_landmarks, frame_width: int, frame_height: int
) -> tuple[float, float, float] | None:
    """(yaw, pitch, roll) in degrees from a MediaPipe FaceMesh landmark list
    (the same `face_result.multi_face_landmarks[0].landmark` gestures.py's
    _run already has), or None if pose estimation fails (e.g. solvePnP
    can't converge on a degenerate landmark configuration -- rare, but not
    impossible on a partially-visible face). frame_width/frame_height are
    the camera frame's pixel dimensions, needed to convert MediaPipe's
    normalized (0-1) landmark coordinates into the pixel-space solvePnP
    expects.

    Sign convention: see the module docstring (positive yaw = face turned
    toward the image's left edge, positive pitch = looking up) -- callers
    doing nod/shake detection should treat pitch sign flips as "up/down"
    and yaw sign flips as "left/right" without needing to re-derive the
    convention."""
    if cv2 is None:
        return None

    image_points = np.array(
        [
            (face_landmarks[i].x * frame_width, face_landmarks[i].y * frame_height)
            for i in _POSE_LANDMARK_INDICES
        ],
        dtype=np.float64,
    )
    camera_matrix = _camera_matrix(frame_width, frame_height)
    dist_coeffs = np.zeros((4, 1), dtype=np.float64)

    ok, rotation_vector, _translation_vector = cv2.solvePnP(
        _MODEL_POINTS, image_points, camera_matrix, dist_coeffs, flags=cv2.SOLVEPNP_ITERATIVE
    )
    if not ok:
        return None

    rotation_matrix, _ = cv2.Rodrigues(rotation_vector)
    yaw, pitch, roll = _rotation_matrix_to_euler_degrees(rotation_matrix @ _MODEL_TO_CAMERA_AXES)
    # In y-down camera axes a positive x-rotation tips the face down.
    return yaw, -pitch, roll


def steering_angles(face_landmarks, frame_width: int, frame_height: int) -> tuple[float, float] | None:
    """(yaw, pitch) in degrees from rigid landmarks only, same sign
    convention as extract_head_pose() -- see the module docstring for why
    cursor steering needs this instead of extract_head_pose().

    Builds the face's own axes from FaceMesh's 3D landmarks -- across the
    eyes, and down the forehead-to-nose-base midline made perpendicular to
    that -- and reads where the face's forward direction points. FaceMesh's
    z is relative depth on roughly the same scale as x, so x and z are both
    scaled by the frame width (and y by its height) to get comparable
    pixel-like units. The absolute angles carry a per-person offset (that
    midline isn't exactly square to the line of sight), so callers steer
    from a calibrated center rather than from zero. None if the landmarks
    are degenerate (e.g. collapsed onto a point)."""
    points = np.array(
        [
            (face_landmarks[i].x * frame_width, face_landmarks[i].y * frame_height, getattr(face_landmarks[i], "z", 0.0) * frame_width)
            for i in (_LEFT_EYE_OUTER, _RIGHT_EYE_OUTER, _RIGHT_EYE_INNER, _LEFT_EYE_INNER, _FOREHEAD, _NOSE_BASE)
        ],
        dtype=np.float64,
    )
    outer_l, outer_r, inner_r, inner_l, forehead, nose_base = points
    across = (outer_r - outer_l) + (inner_l - inner_r)  # toward the image's right edge
    down = nose_base - forehead
    across_len = np.linalg.norm(across)
    if across_len < 1e-6:
        return None
    across /= across_len
    down -= down.dot(across) * across
    down_len = np.linalg.norm(down)
    if down_len < 1e-6:
        return None
    forward = np.cross(down / down_len, across)  # out of the face, toward the camera when facing it
    yaw = np.degrees(np.arctan2(-forward[0], -forward[2]))
    pitch = np.degrees(np.arctan2(-forward[1], np.hypot(forward[0], forward[2])))
    return float(yaw), float(pitch)
