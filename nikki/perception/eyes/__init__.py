"""Eye/iris perception package exports.

Exposes:
- Eye landmarks (eye_landmarks)
- Eye openness / EAR computation (eye_state)
- Iris feature extraction (iris_features)
- Normalized gaze estimation (gaze_estimator)
- Gaze smoothing & dynamics (gaze_smoothing)
- Gaze confidence scoring (gaze_confidence)
- Gaze state machine (gaze_state)
- Screen calibration (calibration)
- Virtual gaze cursor & targets (gaze_target)
- Look and hold dwell detection (gaze_dwell)
"""
from nikki.perception.eyes.calibration import (
    CalibrationPoint,
    CalibrationSession,
    GazeCalibration,
    load_calibration,
    save_calibration,
)
from nikki.perception.eyes.eye_state import EyeState, compute_eye_state, eye_aspect_ratio
from nikki.perception.eyes.gaze_confidence import compute_gaze_confidence
from nikki.perception.eyes.gaze_dwell import (
    GAZE_DWELL,
    GAZE_ENTER,
    GAZE_EXIT,
    GAZE_STABLE,
    DwellEvent,
    GazeDwellDetector,
)
from nikki.perception.eyes.gaze_estimator import GazeEstimate, estimate_gaze
from nikki.perception.eyes.gaze_smoothing import GazeOneEuroFilter, GazeSmoother, GazeSnapshot
from nikki.perception.eyes.gaze_state import GazeState, GazeStateMachine
from nikki.perception.eyes.gaze_target import (
    GazeCursorPosition,
    GazeTarget,
    VirtualGazeCursor,
)
from nikki.perception.eyes.iris_features import IrisFeatures, compute_iris_features, normalized_iris_position
from nikki.perception.eyes.wink_detector import WinkBlinkDetector, WinkEvent

__all__ = [
    "EyeState",
    "compute_eye_state",
    "eye_aspect_ratio",
    "IrisFeatures",
    "compute_iris_features",
    "normalized_iris_position",
    "GazeEstimate",
    "estimate_gaze",
    "GazeOneEuroFilter",
    "GazeSmoother",
    "GazeSnapshot",
    "compute_gaze_confidence",
    "GazeState",
    "GazeStateMachine",
    "CalibrationPoint",
    "GazeCalibration",
    "GazeTarget",
    "GazeCursorPosition",
    "VirtualGazeCursor",
    "GAZE_ENTER",
    "GAZE_STABLE",
    "GAZE_DWELL",
    "GAZE_EXIT",
    "DwellEvent",
    "GazeDwellDetector",
    "WinkBlinkDetector",
    "WinkEvent",
]
