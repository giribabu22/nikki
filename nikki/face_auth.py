"""Face-based access gate -- and now, face-based identification.

Uses OpenCV's built-in LBPH recognizer (opencv-contrib-python) instead of the
`face_recognition` package, which depends on `dlib` and is a genuine pain to
build on Windows (needs CMake + a C++ toolchain). LBPH is lighter to install
and good enough for "is this roughly one of the enrolled people" -- it is NOT
strong biometric security. A printed photo held up to the camera can pass.
Treat this as a convenience gate (skip re-saying who you are, get greeted by
name), not a lock on anything sensitive.

Because a camera match can fail (bad lighting, camera moved, glasses off),
there's always a spoken-passphrase fallback (NIKKI_FALLBACK_PASSPHRASE in
.env) so a bad match can never permanently lock you out -- it just means
Nikki won't know your name for that session.

Multiple people can be enrolled by name (`python -m nikki.face_auth "Prem"`).
Each enrollment saves its own cropped face samples under
data/face_auth/samples/<name>/ and retrains one shared LBPH model across
everyone enrolled so far -- so enrolling a second person doesn't erase the
first. identify() returns the matched person's name (or None), which
main.py uses to greet whoever it first sees by name.
"""
from __future__ import annotations

import json
import os
import sys
import time

import cv2
import numpy as np

from .camera import open_camera
from .config import DATA_DIR

FACE_DIR = DATA_DIR / "face_auth"
SAMPLES_DIR = FACE_DIR / "samples"
FACE_DIR.mkdir(parents=True, exist_ok=True)
SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

MODEL_FILE = FACE_DIR / "model.yml"
LABELS_FILE = FACE_DIR / "labels.json"
CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

_CONFIDENCE_THRESHOLD = 70.0  # LBPH: lower distance = better match


def _detect_face_box(gray_frame) -> tuple[int, int, int, int] | None:
    faces = CASCADE.detectMultiScale(gray_frame, scaleFactor=1.2, minNeighbors=5, minSize=(120, 120))
    if len(faces) == 0:
        return None
    return max(faces, key=lambda f: f[2] * f[3])


def _crop_face(gray_frame, box: tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = box
    return cv2.resize(gray_frame[y : y + h, x : x + w], (200, 200))


def _detect_face(gray_frame) -> np.ndarray | None:
    box = _detect_face_box(gray_frame)
    if box is None:
        return None
    return _crop_face(gray_frame, box)


def _load_labels() -> dict[str, int]:
    if not LABELS_FILE.exists():
        return {}
    with LABELS_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def _retrain() -> None:
    """Rebuild the shared model from every enrolled person's saved samples.
    Called after each enrollment; cheap enough (a handful of 200x200 grayscale
    crops per person) to just redo from scratch rather than incrementally
    update."""
    labels = _load_labels()
    faces: list[np.ndarray] = []
    label_ids: list[int] = []

    for name, label_id in labels.items():
        person_dir = SAMPLES_DIR / name
        if not person_dir.exists():
            continue
        for sample_path in person_dir.glob("*.png"):
            img = cv2.imread(str(sample_path), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                faces.append(img)
                label_ids.append(label_id)

    if not faces:
        return

    recognizer = cv2.face.LBPHFaceRecognizer_create()
    recognizer.train(faces, np.array(label_ids, dtype=np.int32))
    recognizer.write(str(MODEL_FILE))


def enroll(name: str, num_samples: int = 20) -> None:
    """Run via `python -m nikki.face_auth "Name"` facing the camera to enroll
    that person. Safe to run again later for a different name -- it adds to
    the shared model rather than replacing it.

    Capture is manual, not automatic: earlier this grabbed a sample from
    every frame that had a detectable face in it, which meant motion blur,
    bad angles, or a half-turned head all silently became training data.
    Now you see a live preview with a green box around the detected face and
    press SPACE yourself to actually take each photo -- so you can pick
    decent, varied angles/expressions and skip the bad ones. Press Q to
    finish early (enrollment still proceeds with however many were taken).
    """
    person_dir = SAMPLES_DIR / name
    person_dir.mkdir(parents=True, exist_ok=True)

    # Re-enrolling the same name (e.g. redoing it with this manual-capture
    # flow after an earlier auto-captured session) must add samples, not
    # silently overwrite the earlier ones at filenames 0.png, 1.png, ... --
    # so new files continue numbering from whatever's already on disk.
    existing_indices = [int(p.stem) for p in person_dir.glob("*.png") if p.stem.isdigit()]
    next_index = max(existing_indices, default=-1) + 1

    cam = open_camera()
    captured = 0
    window = "Enroll face -- SPACE to capture, Q to finish"
    print(f"Enrolling {name}. Press SPACE to capture a photo ({num_samples} suggested), Q to finish early.")
    while captured < num_samples:
        ok, frame = cam.read()
        if not ok:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        box = _detect_face_box(gray)

        display = frame.copy()
        if box is not None:
            x, y, w, h = box
            cv2.rectangle(display, (x, y), (x + w, y + h), (0, 255, 0), 2)
        cv2.putText(
            display,
            f"{captured}/{num_samples} captured -- SPACE to capture, Q to finish",
            (10, 25),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
        )
        cv2.imshow(window, display)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == 32:  # space
            if box is None:
                print("  no face detected in frame, try again")
                continue
            face = _crop_face(gray, box)
            cv2.imwrite(str(person_dir / f"{next_index + captured}.png"), face)
            captured += 1
            print(f"  captured {captured}/{num_samples}")
    cam.release()
    cv2.destroyAllWindows()

    if captured == 0:
        print("No photos captured, enrollment failed.")
        return
    total = len(existing_indices) + captured
    if total < 5:
        print(f"Only {total} total photo(s) for {name} -- recognition may be unreliable with this few. "
              "Consider re-running to add more.")

    labels = _load_labels()
    if name not in labels:
        labels[name] = max(labels.values(), default=-1) + 1
        with LABELS_FILE.open("w", encoding="utf-8") as f:
            json.dump(labels, f, indent=2)

    _retrain()
    print(f"Enrolled {name}. Model saved to {MODEL_FILE}")


def identify(timeout_seconds: float = 8.0) -> str | None:
    """Try to match a face against everyone enrolled, for up to
    timeout_seconds. Returns the matched name, or None on no match / any
    camera or model problem -- callers fall back to the passphrase rather
    than treating this as fatal."""
    if not MODEL_FILE.exists() or not LABELS_FILE.exists():
        return None

    labels = _load_labels()
    id_to_name = {v: k for k, v in labels.items()}

    recognizer = cv2.face.LBPHFaceRecognizer_create()
    recognizer.read(str(MODEL_FILE))

    cam = open_camera()
    if not cam.isOpened():
        return None

    deadline = time.monotonic() + timeout_seconds
    matched_name: str | None = None
    try:
        while time.monotonic() < deadline:
            ok, frame = cam.read()
            if not ok:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            face = _detect_face(gray)
            if face is None:
                continue
            label_id, confidence = recognizer.predict(face)
            if confidence <= _CONFIDENCE_THRESHOLD and label_id in id_to_name:
                matched_name = id_to_name[label_id]
                break
    finally:
        cam.release()
    return matched_name


def identify_or_passphrase(listen_fn) -> str | None:
    """Try the camera first; on failure, ask for the spoken passphrase.
    Returns the recognized person's name on a camera match, NIKKI_OWNER_NAME
    on a passphrase match (we don't know who's actually there, just that they
    knew the phrase), or None if neither worked. `listen_fn` is
    nikki.stt.listen, passed in to avoid a hard dependency on the microphone
    being available during face_auth's own CLI enrollment."""
    from . import tts

    if not MODEL_FILE.exists():
        tts.say("No face is enrolled yet, so I can't check the camera.")
        print('Enroll one with: python -m nikki.face_auth "Your Name"')
    else:
        name = identify()
        if name:
            return name
        tts.say("I couldn't recognize your face.")

    passphrase = os.getenv("NIKKI_FALLBACK_PASSPHRASE")
    if not passphrase:
        tts.say("There's also no fallback passphrase set, so I have no way to let you in.")
        print(
            "Fix by either enrolling a face, setting NIKKI_FALLBACK_PASSPHRASE in .env, "
            "or setting NIKKI_AUTH_REQUIRED=false in .env."
        )
        return None

    from .config import OWNER_NAME

    tts.say("What's the passphrase?")
    spoken = listen_fn(phrase_time_limit=5)
    if spoken and passphrase.lower() in spoken.lower():
        return OWNER_NAME
    return None


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python -m nikki.face_auth "Your Name"')
        sys.exit(1)
    enroll(sys.argv[1])
