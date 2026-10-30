from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from nikki.perception import head_pose


def _rx(deg):
    t = np.radians(deg)
    return np.array([[1, 0, 0], [0, np.cos(t), -np.sin(t)], [0, np.sin(t), np.cos(t)]])


def _ry(deg):
    t = np.radians(deg)
    return np.array([[np.cos(t), 0, np.sin(t)], [0, 1, 0], [-np.sin(t), 0, np.cos(t)]])


def _rz(deg):
    t = np.radians(deg)
    return np.array([[np.cos(t), -np.sin(t), 0], [np.sin(t), np.cos(t), 0], [0, 0, 1]])


def _project_landmarks(yaw_deg: float, pitch_deg: float, roll_deg: float, width=640, height=480):
    """Build a synthetic FaceMesh-shaped landmark list by projecting
    head_pose's own 3D model points as an UPRIGHT face under a known head
    rotation -- a round-trip check (rotate -> project -> solvePnP -> recover
    angles) rather than needing real camera footage.

    The model is y-up / z-out-of-the-face while camera axes are y-down /
    z-into-the-scene, hence the trailing _MODEL_TO_CAMERA_AXES. An earlier
    version of this helper left it out and so projected an upside-down
    face -- which is how extract_head_pose's +/-180 pitch wrap on real,
    upright faces went unnoticed. yaw = face toward the image's left edge,
    pitch = looking up (Rx's positive direction tips the face down in y-down
    axes, hence the negation); R = Rz(roll) @ Ry(yaw) @ Rx(-pitch), matching
    the decomposition order head_pose._rotation_matrix_to_euler_degrees
    assumes."""
    rotation_matrix = _rz(roll_deg) @ _ry(yaw_deg) @ _rx(-pitch_deg) @ head_pose._MODEL_TO_CAMERA_AXES
    translation = np.array([0.0, 0.0, 1000.0])
    camera_matrix = head_pose._camera_matrix(width, height)
    rotation_vector, _ = cv2.Rodrigues(rotation_matrix)
    image_points, _ = cv2.projectPoints(
        head_pose._MODEL_POINTS, rotation_vector, translation, camera_matrix, np.zeros((4, 1))
    )
    image_points = image_points.reshape(-1, 2)

    landmarks = [SimpleNamespace(x=0.5, y=0.5) for _ in range(468)]
    for idx, (px, py) in zip(head_pose._POSE_LANDMARK_INDICES, image_points):
        landmarks[idx] = SimpleNamespace(x=px / width, y=py / height)
    return landmarks


def test_rotation_matrix_to_euler_degrees_identity_is_zero():
    yaw, pitch, roll = head_pose._rotation_matrix_to_euler_degrees(np.eye(3))
    assert yaw == pytest.approx(0.0, abs=1e-4)
    assert pitch == pytest.approx(0.0, abs=1e-4)
    assert roll == pytest.approx(0.0, abs=1e-4)


def test_extract_head_pose_returns_none_without_cv2(monkeypatch):
    monkeypatch.setattr(head_pose, "cv2", None)
    landmarks = _project_landmarks(0, 0, 0)
    assert head_pose.extract_head_pose(landmarks, 640, 480) is None


def test_extract_head_pose_frontal_face_is_near_zero():
    landmarks = _project_landmarks(0, 0, 0)
    yaw, pitch, roll = head_pose.extract_head_pose(landmarks, 640, 480)
    assert yaw == pytest.approx(0.0, abs=1.0)
    assert pitch == pytest.approx(0.0, abs=1.0)
    assert roll == pytest.approx(0.0, abs=1.0)


def test_extract_head_pose_recovers_a_turned_head_yaw():
    landmarks = _project_landmarks(yaw_deg=25.0, pitch_deg=0.0, roll_deg=0.0)
    yaw, pitch, roll = head_pose.extract_head_pose(landmarks, 640, 480)
    assert yaw == pytest.approx(25.0, abs=2.0)
    assert pitch == pytest.approx(0.0, abs=2.0)


def test_extract_head_pose_recovers_a_pitched_head():
    landmarks = _project_landmarks(yaw_deg=0.0, pitch_deg=15.0, roll_deg=0.0)
    yaw, pitch, roll = head_pose.extract_head_pose(landmarks, 640, 480)
    assert pitch == pytest.approx(15.0, abs=2.0)
    assert yaw == pytest.approx(0.0, abs=2.0)


def test_extract_head_pose_recovers_a_rolled_head():
    landmarks = _project_landmarks(yaw_deg=0.0, pitch_deg=0.0, roll_deg=20.0)
    yaw, pitch, roll = head_pose.extract_head_pose(landmarks, 640, 480)
    assert roll == pytest.approx(20.0, abs=2.0)


def test_extract_head_pose_sign_convention_left_vs_right_turn():
    right_turn = head_pose.extract_head_pose(_project_landmarks(20.0, 0.0, 0.0), 640, 480)
    left_turn = head_pose.extract_head_pose(_project_landmarks(-20.0, 0.0, 0.0), 640, 480)
    assert right_turn[0] > 0
    assert left_turn[0] < 0


def _nose_minus_eye_mid(landmarks):
    """Where the nose tip sits relative to the midpoint between the outer eye
    corners, in normalized image units -- the image-space ground truth the
    sign conventions are pinned against below, independent of the helper's
    own rotation math."""
    nose = landmarks[head_pose._NOSE_TIP]
    left, right = landmarks[head_pose._LEFT_EYE_OUTER], landmarks[head_pose._RIGHT_EYE_OUTER]
    return nose.x - (left.x + right.x) / 2, nose.y - (left.y + right.y) / 2


def test_extract_head_pose_level_face_does_not_sit_on_the_pitch_wrap():
    # Regression: an upright face looking at the camera used to report pitch
    # ~+/-180, so a 1-degree nod flipped it between -179 and +179 -- a
    # 358-degree jump that flung the head-steered cursor vertically.
    pitches = [head_pose.extract_head_pose(_project_landmarks(0.0, p, 0.0), 640, 480)[1] for p in (-2, -1, 0, 1, 2)]
    assert pitches == pytest.approx([-2, -1, 0, 1, 2], abs=0.5)


def test_extract_head_pose_looking_up_is_positive_pitch_in_image_terms():
    level = _nose_minus_eye_mid(_project_landmarks(0.0, 0.0, 0.0))
    up_landmarks = _project_landmarks(0.0, 12.0, 0.0)
    assert _nose_minus_eye_mid(up_landmarks)[1] < level[1]  # the nose rises in the image
    assert head_pose.extract_head_pose(up_landmarks, 640, 480)[1] > 0


def test_extract_head_pose_positive_yaw_is_the_face_turned_toward_the_image_left():
    level = _nose_minus_eye_mid(_project_landmarks(0.0, 0.0, 0.0))
    turned = _project_landmarks(12.0, 0.0, 0.0)
    assert _nose_minus_eye_mid(turned)[0] < level[0]  # the nose swings toward the image's left edge
    assert head_pose.extract_head_pose(turned, 640, 480)[0] > 0


# -- steering_angles: rigid-landmark yaw/pitch for cursor steering ------------

# A plausible face in millimetres, camera axes (x right, y down, z away from
# the camera), nose tip at the origin -- including the jaw/mouth landmarks
# steering_angles must ignore.
_FACE_MM = {
    head_pose._LEFT_EYE_OUTER: (-45, -35, 25),
    head_pose._RIGHT_EYE_OUTER: (45, -35, 25),
    head_pose._RIGHT_EYE_INNER: (-15, -33, 18),
    head_pose._LEFT_EYE_INNER: (15, -33, 18),
    head_pose._FOREHEAD: (0, -95, 20),
    head_pose._NOSE_BASE: (0, 12, 12),
    head_pose._NOSE_TIP: (0, 0, 0),
    head_pose._CHIN: (0, 75, 20),
    head_pose._MOUTH_LEFT: (-25, 35, 15),
    head_pose._MOUTH_RIGHT: (25, 35, 15),
}


def _mediapipe_face(yaw_deg=0.0, pitch_deg=0.0, roll_deg=0.0, jaw_drop_mm=0.0, width=640, height=480):
    """FaceMesh-shaped landmarks for _FACE_MM under a head rotation (same
    yaw/pitch convention as _project_landmarks), pinhole-projected the way
    FaceMesh reports them: x/y normalized by frame width/height, z as
    relative depth on x's scale."""
    rotation = _rz(roll_deg) @ _ry(yaw_deg) @ _rx(-pitch_deg)
    focal, depth = float(width), 600.0
    landmarks = [SimpleNamespace(x=0.5, y=0.5, z=0.0) for _ in range(478)]
    for idx, point in _FACE_MM.items():
        point = np.array(point, dtype=float)
        if idx in (head_pose._CHIN, head_pose._MOUTH_LEFT, head_pose._MOUTH_RIGHT):
            point = point + np.array([0.0, jaw_drop_mm, 0.0])
        x, y, z = rotation @ point + np.array([0.0, 0.0, depth])
        landmarks[idx] = SimpleNamespace(
            x=(focal * x / z + width / 2) / width,
            y=(focal * y / z + height / 2) / height,
            z=focal * (z - depth) / depth / width,
        )
    return landmarks


def _steering(**pose):
    """steering_angles relative to the level face -- callers steer from a
    calibrated center, so only changes matter."""
    yaw, pitch = head_pose.steering_angles(_mediapipe_face(**pose), 640, 480)
    base_yaw, base_pitch = head_pose.steering_angles(_mediapipe_face(), 640, 480)
    return yaw - base_yaw, pitch - base_pitch


def test_steering_angles_track_yaw_and_pitch_in_head_pose_conventions():
    assert _steering(yaw_deg=10.0) == pytest.approx((10.0, 0.0), abs=1.0)
    assert _steering(yaw_deg=-10.0) == pytest.approx((-10.0, 0.0), abs=1.0)
    assert _steering(pitch_deg=10.0) == pytest.approx((0.0, 10.0), abs=1.0)
    assert _steering(pitch_deg=-10.0) == pytest.approx((0.0, -10.0), abs=1.0)


def test_steering_angles_agree_in_sign_with_extract_head_pose():
    for yaw, pitch in ((12.0, 0.0), (0.0, 12.0), (-8.0, -8.0)):
        steer = _steering(yaw_deg=yaw, pitch_deg=pitch)
        pose = head_pose.extract_head_pose(_project_landmarks(yaw, pitch, 0.0), 640, 480)[:2]
        for turned, steer_angle, pose_angle in zip((yaw, pitch), steer, pose):
            if turned:  # an untouched axis is ~0 in both, with no meaningful sign
                assert steer_angle * pose_angle > 0


def test_steering_angles_ignore_the_jaw():
    # The reason steering_angles exists: talking moves the chin and mouth
    # corners, which extract_head_pose reads as the head pitching.
    assert _steering(jaw_drop_mm=15.0) == pytest.approx((0.0, 0.0), abs=1e-6)
    talking_pitch = head_pose.extract_head_pose(_mediapipe_face(jaw_drop_mm=15.0), 640, 480)[1]
    level_pitch = head_pose.extract_head_pose(_mediapipe_face(), 640, 480)[1]
    assert abs(talking_pitch - level_pitch) > 2.0  # ...which is why the cursor doesn't use it


def test_steering_angles_none_for_degenerate_landmarks():
    collapsed = [SimpleNamespace(x=0.5, y=0.5, z=0.0) for _ in range(478)]
    assert head_pose.steering_angles(collapsed, 640, 480) is None
