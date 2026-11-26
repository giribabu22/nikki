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
identify() returns the matched person's name (or None), which main.py uses
to greet whoever it first sees by name.

No raw face photos are kept on disk. Captured crops used to be written to
data/face_auth/samples/<name>/*.png so a full retrain could re-read
everyone's images from scratch on every enrollment; that meant a plaintext,
unencrypted copy of each enrolled person's face sat on disk indefinitely for
no reason a *recognizer*, as opposed to a human reviewing photos, actually
needs. LBPH supports incremental training (recognizer.update(), not just
.train()): a captured crop is fed into the model once, right after capture,
and then discarded from memory -- the model.yml file (a set of learned
histograms, not images) is the only thing persisted. Re-enrolling the same
person later calls update() again under their existing label, which adds to
what the model already learned without needing their earlier photos back.
sample_counts.json keeps a small running count per person (not images) so
the "you should probably add a few more" warning still works across
sessions.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

import numpy as np

from nikki.perception.camera import camera_turn, cv2, open_camera
from nikki.core.config import DATA_DIR


class _LazyCascade:
    def __init__(self) -> None:
        self.__dict__["_real"] = None

    def _load(self):
        real = self.__dict__["_real"]
        if real is None:
            real_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            self.__dict__["_real"] = real_cascade
            return real_cascade
        return real

    def __getattr__(self, name: str):
        return getattr(self._load(), name)


FACE_DIR = DATA_DIR / "face_auth"
FACE_DIR.mkdir(parents=True, exist_ok=True)

MODEL_FILE = FACE_DIR / "model.yml"
LABELS_FILE = FACE_DIR / "labels.json"
SAMPLE_COUNTS_FILE = FACE_DIR / "sample_counts.json"
CASCADE: Any = _LazyCascade()

def _threshold_from_env() -> float:
    try:
        return float(os.getenv("NIKKI_FACE_THRESHOLD", "70"))
    except ValueError:
        return 70.0


_CONFIDENCE_THRESHOLD = _threshold_from_env()  # LBPH: lower distance = better match
_MIN_RECOMMENDED_SAMPLES = 5

# Why a check didn't match, so she can say something true about it.
MATCHED, NO_MODEL, NO_CAMERA, NO_FACE, NO_MATCH = "matched", "no_model", "no_camera", "no_face", "no_match"
_FAILURE_LINES = {
    NO_CAMERA: "I can't get the camera right now.",
    NO_FACE: "I can't see your face. It might be too dark, or I'm looking the wrong way.",
    NO_MATCH: "I couldn't recognize your face.",
}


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


def _load_sample_counts() -> dict[str, int]:
    if not SAMPLE_COUNTS_FILE.exists():
        return {}
    with SAMPLE_COUNTS_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def _save_sample_counts(counts: dict[str, int]) -> None:
    with SAMPLE_COUNTS_FILE.open("w", encoding="utf-8") as f:
        json.dump(counts, f, indent=2)


def _train_or_update(faces: list[np.ndarray], label_ids: list[int]) -> None:
    """Feeds newly captured crops into the shared model and discards them --
    no raw sample images are read from or written to disk. The first-ever
    enrollment (no model.yml yet) does a plain train(); every enrollment
    after that -- a new person or the same person adding more photos --
    calls update() on the existing model, which OpenCV's LBPH recognizer
    supports natively: it adds the new histograms under their label without
    needing the model's earlier training images back."""
    if not faces:
        return
    recognizer = cv2.face.LBPHFaceRecognizer_create()
    labels_arr = np.array(label_ids, dtype=np.int32)
    if MODEL_FILE.exists():
        recognizer.read(str(MODEL_FILE))
        recognizer.update(faces, labels_arr)
    else:
        recognizer.train(faces, labels_arr)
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
    cam = open_camera()
    if cam is None:
        print("Enroll face: no working camera found.")
        return
    captured_faces: list[np.ndarray] = []
    window = "Enroll face -- SPACE to capture, Q to finish"
    print(f"Enrolling {name}. Press SPACE to capture a photo ({num_samples} suggested), Q to finish early.")
    while len(captured_faces) < num_samples:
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
            f"{len(captured_faces)}/{num_samples} captured -- SPACE to capture, Q to finish",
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
            captured_faces.append(_crop_face(gray, box))
            print(f"  captured {len(captured_faces)}/{num_samples}")
    cam.release()
    cv2.destroyAllWindows()

    if not captured_faces:
        print("No photos captured, enrollment failed.")
        return

    total = _add_samples(name, captured_faces)
    if total < _MIN_RECOMMENDED_SAMPLES:
        print(f"Only {total} total photo(s) for {name} -- recognition may be unreliable with this few. "
              "Consider re-running to add more.")
    print(f"Enrolled {name}. Model saved to {MODEL_FILE}")


def _add_samples(name: str, faces: list[np.ndarray]) -> int:
    """Teach the model `faces` as `name` (a new label if needed); returns
    that person's running photo count."""
    labels = _load_labels()
    if name not in labels:
        labels[name] = max(labels.values(), default=-1) + 1
        with LABELS_FILE.open("w", encoding="utf-8") as f:
            json.dump(labels, f, indent=2)
    sample_counts = _load_sample_counts()
    total = sample_counts.get(name, 0) + len(faces)
    sample_counts[name] = total
    _save_sample_counts(sample_counts)
    _train_or_update(faces, [labels[name]] * len(faces))
    return total


def enrolled_names() -> list[str]:
    return sorted(_load_labels()) if LABELS_FILE.exists() else []


def display_name(label: str | None) -> str | None:
    """How to say an enrolled label out loud ("giribabu" -> "Giribabu")."""
    if not label:
        return label
    return label if any(c.isupper() for c in label) else label.title()


# The last time someone was verified, and how: (label or None, monotonic
# time, "face" | "passphrase" | "windows"). "learn my face" is only allowed
# right after a verification, so nobody can teach her a stranger's face.
last_verified: tuple[str | None, float, str] | None = None
_LEARN_WINDOW_S = 180.0


def mark_verified(name: str | None, how: str, now: float | None = None) -> None:
    global last_verified
    last_verified = (name, time.monotonic() if now is None else now, how)


def recently_verified(now: float | None = None, within_s: float = _LEARN_WINDOW_S) -> bool:
    if last_verified is None:
        return False
    now = time.monotonic() if now is None else now
    return now - last_verified[1] <= within_s


_LEARN_SAMPLES = 15
# How long a face check waits for the presence scan to put the camera down.
_CAMERA_WAIT_S = 5.0
_LEARN_SECONDS = 8.0
_LEARN_GAP_S = 0.25  # between captured photos, so they differ a little


def learn_face(name: str, seconds: float = _LEARN_SECONDS, wanted: int = _LEARN_SAMPLES) -> tuple[int, str]:
    """Look at the camera for up to `seconds` and add up to `wanted` photos
    of whoever is there to `name`'s enrollment -- automatic, no key presses
    (the CLI enroll() asks for SPACE per photo). Returns (photos added,
    MATCHED or why not: NO_CAMERA / NO_FACE)."""
    faces: list[np.ndarray] = []
    with camera_turn(timeout=_CAMERA_WAIT_S) as free:
        if not free:
            return 0, NO_CAMERA
        cam = open_camera()
        if cam is None or not cam.isOpened():
            return 0, NO_CAMERA
        deadline = time.monotonic() + seconds
        last = float("-inf")
        try:
            while time.monotonic() < deadline and len(faces) < wanted:
                ok, frame = cam.read()
                if not ok:
                    continue
                now = time.monotonic()
                if now - last < _LEARN_GAP_S:
                    continue
                face = _detect_face(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
                if face is not None:
                    faces.append(face)
                    last = now
        finally:
            cam.release()
    if not faces:
        return 0, NO_FACE
    _add_samples(name, faces)
    _log_attempt("learned", None, len(faces))
    return len(faces), MATCHED


def identify(timeout_seconds: float = 3.0) -> str | None:
    """Try to match a face against everyone enrolled, for up to
    timeout_seconds. Returns the matched name, or None on no match / any
    camera or model problem -- callers fall back to the passphrase rather
    than treating this as fatal."""
    return identify_detailed(timeout_seconds)[0]


def identify_detailed(timeout_seconds: float = 3.0) -> tuple[str | None, str]:
    """identify(), plus why it failed: (name, MATCHED) or (None, one of
    NO_MODEL/NO_CAMERA/NO_FACE/NO_MATCH). The closest distance seen goes to
    the debug log, so a threshold that is too strict for your lighting
    shows up there (NIKKI_FACE_THRESHOLD raises it)."""
    if not MODEL_FILE.exists() or not LABELS_FILE.exists():
        return None, NO_MODEL

    labels = _load_labels()
    id_to_name = {v: k for k, v in labels.items()}

    recognizer = cv2.face.LBPHFaceRecognizer_create()
    recognizer.read(str(MODEL_FILE))

    matched_name: str | None = None
    best: float | None = None
    faces_seen = 0
    # Waits for the presence scan to finish a peek, instead of open_camera()
    # skipping the busy camera for the next index (an IR camera, often).
    with camera_turn(timeout=_CAMERA_WAIT_S) as free:
        cam = open_camera() if free else None
        if cam is None or not cam.isOpened():
            _log_attempt(NO_CAMERA, None, 0)
            return None, NO_CAMERA
        deadline = time.monotonic() + timeout_seconds
        try:
            while time.monotonic() < deadline:
                ok, frame = cam.read()
                if not ok:
                    continue
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                face = _detect_face(gray)
                if face is None:
                    continue
                faces_seen += 1
                label_id, confidence = recognizer.predict(face)
                best = confidence if best is None else min(best, confidence)
                if confidence <= _CONFIDENCE_THRESHOLD and label_id in id_to_name:
                    matched_name = id_to_name[label_id]
                    break
        finally:
            cam.release()
    reason = MATCHED if matched_name else (NO_MATCH if faces_seen else NO_FACE)
    _log_attempt(reason, best, faces_seen)
    return matched_name, reason


def _log_attempt(reason: str, best: float | None, faces_seen: int) -> None:
    try:
        from nikki.core import debug_log

        debug_log.log(
            "face_auth", reason=reason, faces_seen=faces_seen,
            best_distance=None if best is None else round(best, 1), threshold=_CONFIDENCE_THRESHOLD,
        )
    except Exception:
        pass


def failure_line(reason: str) -> str:
    """What she says when the camera check didn't let you in."""
    return _FAILURE_LINES.get(reason, _FAILURE_LINES[NO_MATCH])


def identify_or_passphrase(listen_fn) -> str | None:
    """Try the camera first; on failure, ask for the spoken passphrase.
    Returns the recognized person's name on a camera match, NIKKI_OWNER_NAME
    on a passphrase match (we don't know who's actually there, just that they
    knew the phrase), or None if neither worked. `listen_fn` is
    nikki.stt.listen, passed in to avoid a hard dependency on the microphone
    being available during face_auth's own CLI enrollment."""
    from nikki.interaction import tts

    if not MODEL_FILE.exists():
        tts.say("No face is enrolled yet, so I can't check the camera.")
        print('Enroll one with: python -m nikki.face_auth "Your Name"')
    else:
        name, reason = identify_detailed()
        if name:
            mark_verified(name, "face")
            return display_name(name)
        tts.say(failure_line(reason))

    passphrase = os.getenv("NIKKI_FALLBACK_PASSPHRASE")
    if not passphrase:
        tts.say("There's also no fallback passphrase set, so I have no way to let you in.")
        print(
            "Fix by either enrolling a face, setting NIKKI_FALLBACK_PASSPHRASE in .env, "
            "or setting NIKKI_AUTH_REQUIRED=false in .env."
        )
        return None

    from nikki.core.config import OWNER_NAME

    tts.say("What's the passphrase?")
    spoken = listen_fn(phrase_time_limit=5)
    if spoken and passphrase.lower() in spoken.lower():
        mark_verified(None, "passphrase")
        return display_name(OWNER_NAME)
    return None


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python -m nikki.face_auth "Your Name"')
        sys.exit(1)
    enroll(sys.argv[1])
