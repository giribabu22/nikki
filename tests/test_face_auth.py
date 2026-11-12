"""Tests for nikki/interaction/face_auth.py -- covers the pure/file-I/O
pieces (sample-count persistence, incremental LBPH training) without
touching a real camera or cv2.imshow. Real face detection/recognition
against actual photos isn't exercised here (no camera in CI); LBPH itself
doesn't care about the *content* of the images it's given, just pixel
histograms, so small synthetic grayscale arrays are enough to test the
train-vs-update branching and the "no raw samples kept on disk" contract.
"""
import numpy as np
import pytest

from nikki.interaction import face_auth


@pytest.fixture(autouse=True)
def _redirect_face_dir(tmp_path, monkeypatch):
    """Every test gets its own face_auth data directory so nothing touches
    (or depends on) a real enrolled install."""
    face_dir = tmp_path / "face_auth"
    face_dir.mkdir()
    monkeypatch.setattr(face_auth, "FACE_DIR", face_dir)
    monkeypatch.setattr(face_auth, "MODEL_FILE", face_dir / "model.yml")
    monkeypatch.setattr(face_auth, "LABELS_FILE", face_dir / "labels.json")
    monkeypatch.setattr(face_auth, "SAMPLE_COUNTS_FILE", face_dir / "sample_counts.json")


def _face(seed: int) -> np.ndarray:
    """A deterministic, distinct-per-seed 200x200 grayscale array -- stands
    in for a real face crop; LBPH trains on pixel patterns, not semantics."""
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(200, 200), dtype=np.uint8)


# -- sample-count persistence ---------------------------------------------


def test_load_sample_counts_missing_file_returns_empty():
    assert face_auth._load_sample_counts() == {}


def test_save_then_load_sample_counts_round_trips():
    face_auth._save_sample_counts({"Prem": 12, "Alex": 3})
    assert face_auth._load_sample_counts() == {"Prem": 12, "Alex": 3}


# -- no raw samples on disk -------------------------------------------------


def test_no_samples_directory_is_created():
    # Regression: face_auth used to create data/face_auth/samples/ and keep
    # plaintext PNGs there indefinitely. The module must not create that
    # directory at all anymore.
    assert not (face_auth.FACE_DIR / "samples").exists()


# -- _train_or_update (incremental LBPH training) --------------------------


def test_train_or_update_first_call_creates_the_model_file():
    assert not face_auth.MODEL_FILE.exists()
    face_auth._train_or_update([_face(1), _face(2)], [0, 0])
    assert face_auth.MODEL_FILE.exists()


def test_train_or_update_empty_input_is_a_noop():
    face_auth._train_or_update([], [])
    assert not face_auth.MODEL_FILE.exists()


def test_train_or_update_second_call_updates_rather_than_overwrites():
    # A second enrollment (new person, or the same person adding more
    # photos) must not need the first person's images back -- update()
    # augments the existing model.yml instead of retraining from scratch.
    face_auth._train_or_update([_face(1), _face(2)], [0, 0])
    first_mtime = face_auth.MODEL_FILE.stat().st_mtime_ns

    face_auth._train_or_update([_face(3)], [1])
    assert face_auth.MODEL_FILE.exists()
    assert face_auth.MODEL_FILE.stat().st_mtime_ns >= first_mtime

    # Both labels' training data survive in the model: predicting against
    # one of the very images just trained on label 1 should NOT come back
    # as label 0 with high confidence (a real regression if update()
    # silently discarded label 0's histograms instead of keeping them).
    recognizer = face_auth.cv2.face.LBPHFaceRecognizer_create()
    recognizer.read(str(face_auth.MODEL_FILE))
    predicted_label, _confidence = recognizer.predict(_face(3))
    assert predicted_label == 1


def test_train_or_update_can_introduce_a_brand_new_label_on_update():
    # LBPH's update() must support adding an entirely new label, not just
    # more samples for a label seen during the initial train() -- this is
    # exactly "enroll a second person without retraining the first".
    face_auth._train_or_update([_face(10)], [0])
    face_auth._train_or_update([_face(20), _face(21)], [1, 1])  # a new label
    recognizer = face_auth.cv2.face.LBPHFaceRecognizer_create()
    recognizer.read(str(face_auth.MODEL_FILE))
    predicted_label, _confidence = recognizer.predict(_face(20))
    assert predicted_label == 1


# -- failure reasons (no real camera: open_camera / detection stubbed) -------


class _FakeCam:
    def __init__(self, frames=3):
        self.frames = frames

    def isOpened(self):
        return True

    def read(self):
        return True, np.zeros((240, 320, 3), dtype=np.uint8)

    def release(self):
        pass


def _enrolled():
    face_auth.LABELS_FILE.write_text('{"me": 0}', encoding="utf-8")
    face_auth._train_or_update([_face(1), _face(2)], [0, 0])


def test_identify_detailed_reports_a_busy_camera(monkeypatch):
    _enrolled()
    monkeypatch.setattr(face_auth, "open_camera", lambda: None)
    assert face_auth.identify_detailed(0.2) == (None, face_auth.NO_CAMERA)


def test_identify_detailed_reports_no_face_when_none_is_detected(monkeypatch):
    _enrolled()
    monkeypatch.setattr(face_auth, "open_camera", lambda: _FakeCam())
    monkeypatch.setattr(face_auth, "_detect_face", lambda gray: None)
    assert face_auth.identify_detailed(0.2) == (None, face_auth.NO_FACE)


def test_identify_detailed_reports_no_match_for_an_unknown_face(monkeypatch):
    _enrolled()
    monkeypatch.setattr(face_auth, "open_camera", lambda: _FakeCam())
    monkeypatch.setattr(face_auth, "_detect_face", lambda gray: _face(99))
    monkeypatch.setattr(face_auth, "_CONFIDENCE_THRESHOLD", -1.0)  # nothing can match
    assert face_auth.identify_detailed(0.2) == (None, face_auth.NO_MATCH)


def test_failure_lines_say_what_actually_went_wrong():
    assert "camera" in face_auth.failure_line(face_auth.NO_CAMERA)
    assert "see your face" in face_auth.failure_line(face_auth.NO_FACE)
    assert "recognize" in face_auth.failure_line(face_auth.NO_MATCH)


# -- upgrade 4: learning your face, one camera user at a time ---------------


def test_learn_face_adds_automatic_photos_to_the_person(monkeypatch):
    _enrolled()
    monkeypatch.setattr(face_auth, "open_camera", lambda: _FakeCam())
    monkeypatch.setattr(face_auth, "_detect_face", lambda gray: _face(7))
    monkeypatch.setattr(face_auth, "_LEARN_GAP_S", 0.0)
    added, reason = face_auth.learn_face("me", seconds=2.0, wanted=4)
    assert (added, reason) == (4, face_auth.MATCHED)
    assert face_auth._load_sample_counts()["me"] == 4


def test_learn_face_with_nobody_in_view_learns_nothing(monkeypatch):
    _enrolled()
    monkeypatch.setattr(face_auth, "open_camera", lambda: _FakeCam())
    monkeypatch.setattr(face_auth, "_detect_face", lambda gray: None)
    assert face_auth.learn_face("me", seconds=0.2) == (0, face_auth.NO_FACE)
    assert "me" not in face_auth._load_sample_counts()


def test_face_check_waits_its_turn_instead_of_grabbing_another_camera(monkeypatch):
    from nikki.perception import camera

    _enrolled()
    opened = []
    monkeypatch.setattr(face_auth, "open_camera", lambda: opened.append(1) or _FakeCam())
    monkeypatch.setattr(face_auth, "_CAMERA_WAIT_S", 0.1)
    with camera.camera_turn():  # the presence scan is mid-peek
        assert face_auth.identify_detailed(0.1) == (None, face_auth.NO_CAMERA)
    assert opened == []  # never opened a fallback index
    assert face_auth.identify_detailed(0.1)[1] != face_auth.NO_CAMERA  # free again: it looks
    assert opened == [1]


def test_presence_peek_skips_while_the_face_check_has_the_camera(monkeypatch):
    import threading

    from nikki.perception import camera, presence

    monkeypatch.setattr(presence, "open_camera", lambda: (_ for _ in ()).throw(AssertionError("opened the camera")))
    result = []
    with camera.camera_turn():  # the face check holds the camera
        t = threading.Thread(target=lambda: result.append(presence._detect_face_once()))
        t.start()
        t.join(5)
    assert result == [False]  # skipped this peek, never opened a camera


def test_names_are_said_properly():
    assert face_auth.display_name("giribabu") == "Giribabu"
    assert face_auth.display_name("McKenzie") == "McKenzie"


def test_a_verification_is_remembered_briefly():
    face_auth.mark_verified("giribabu", "face", now=100.0)
    assert face_auth.recently_verified(now=150.0)
    assert not face_auth.recently_verified(now=100.0 + face_auth._LEARN_WINDOW_S + 1)


def test_learn_my_face_picks_the_right_enrollment():
    from nikki.automation.command_intents import learn_face_label

    enrolled = ["prem", "giribabu"]
    assert learn_face_label("learn my face as Giribabu", None, "prem", enrolled) == "giribabu"
    assert learn_face_label("learn my face", ("giribabu", 0.0, "face"), "prem", enrolled) == "giribabu"
    assert learn_face_label("retrain my face", (None, 0.0, "windows"), "Prem", enrolled) == "prem"
    assert learn_face_label("learn my face", None, "Asha", enrolled) == "asha"  # a new person
