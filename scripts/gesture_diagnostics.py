"""Live view of what gesture control sees -- for tuning, and for working out
why a gesture isn't registering. Runs the exact per-frame logic gesture
control runs (GestureController._step) on your webcam, but through a
stand-in mouse that only records what it would have done: the real cursor is
never moved, clicked or scrolled unless you pass --live.

The side panel shows:
  - HEAD: the head's offset from its calibrated center (the dot) against the
    deadzone (inner square) and the full-speed turn (outer box).
  - HAND: the hand shape, and for each pinch the fingertip distance as a
    fraction of hand size, against the engage (|) and release (:) ratios --
    a bar turns green while that gesture is engaged.
  - CURSOR: where the cursor would be on a miniature screen (red = button
    held), and the last few actions.

Usage: python scripts/gesture_diagnostics.py [--live]
Keys:  q / Esc quit   r recenter   p precision mode
"""
import argparse
import sys
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # runnable from anywhere

import cv2
import mediapipe as mp
import numpy as np
import pyautogui

from nikki.perception import gestures, head_pose
from nikki.perception.camera import open_camera

_WINDOW = "Nikki gesture diagnostics"
_PANEL_W = 330
_MIN_H = 600
_FONT = cv2.FONT_HERSHEY_SIMPLEX
_WHITE, _GREY, _DIM = (235, 235, 235), (140, 140, 140), (70, 70, 70)
_GREEN, _YELLOW, _RED, _BLUE = (90, 210, 90), (0, 200, 235), (70, 70, 235), (235, 170, 60)
_STEERING_LANDMARKS = (
    head_pose._LEFT_EYE_OUTER,
    head_pose._RIGHT_EYE_OUTER,
    head_pose._RIGHT_EYE_INNER,
    head_pose._LEFT_EYE_INNER,
    head_pose._FOREHEAD,
    head_pose._NOSE_BASE,
)
_RATIO_MAX = 1.5  # right edge of the pinch bars, in hand-size units


class _DiagnosticMouse:
    """Records every action and keeps a virtual cursor; with live=True it also
    performs them on the real OS mouse (gestures._OsMouse)."""

    def __init__(self, record, live: bool) -> None:
        self.x, self.y = gestures._SCREEN_W / 2, gestures._SCREEN_H / 2
        self.button_down = False
        self._record = record
        self._os = gestures._OsMouse() if live else None

    def move_by(self, dx: int, dy: int) -> None:
        if self._os is not None:
            self._os.move_by(dx, dy)
            self.x, self.y = pyautogui.position()
        else:
            self.x = gestures._clamp(self.x + dx, 0, gestures._SCREEN_W)
            self.y = gestures._clamp(self.y + dy, 0, gestures._SCREEN_H)

    def press(self) -> None:
        self.button_down = True
        self._act("press", "press")

    def release(self) -> None:
        self.button_down = False
        self._act("release", "release")

    def right_click(self) -> None:
        self._act("right_click", "right click")

    def double_click(self) -> None:
        self._act("double_click", "double click")

    def scroll(self, units: int) -> None:
        self._act("scroll", f"scroll {units:+d}", units)

    def hold_ctrl(self, held: bool) -> None:
        self._act("hold_ctrl", "ctrl down" if held else "ctrl up", held)

    def _act(self, method: str, label: str, *args) -> None:
        self._record(label)
        if self._os is not None:
            getattr(self._os, method)(*args)


def _text(img, text, x, y, color=_WHITE, scale=0.45):
    cv2.putText(img, text, (x, y), _FONT, scale, color, 1, cv2.LINE_AA)


def _draw_landmarks(frame, hand_lm, face_lm) -> None:
    h, w = frame.shape[:2]
    if hand_lm is not None:
        points = [(int(p.x * w), int(p.y * h)) for p in hand_lm]
        for a, b in mp.solutions.hands.HAND_CONNECTIONS:
            cv2.line(frame, points[a], points[b], _GREY, 1, cv2.LINE_AA)
        for point in points:
            cv2.circle(frame, point, 3, _GREEN, -1, cv2.LINE_AA)
    if face_lm is not None:
        for i in _STEERING_LANDMARKS:
            cv2.circle(frame, (int(face_lm[i].x * w), int(face_lm[i].y * h)), 3, _BLUE, -1, cv2.LINE_AA)


def _draw_head(panel, telemetry, y: int) -> int:
    _text(panel, "HEAD", 12, y, _GREY)
    box, x0, y0 = 110, 14, y + 10
    span = gestures._HEAD_MAX_DEG
    cv2.rectangle(panel, (x0, y0), (x0 + box, y0 + box), _DIM, 1)
    dz = int(gestures._HEAD_DEADZONE_DEG / span * box / 2)
    cx, cy = x0 + box // 2, y0 + box // 2
    cv2.rectangle(panel, (cx - dz, cy - dz), (cx + dz, cy + dz), _GREY, 1)
    offsets = telemetry["head_offsets"]
    if not telemetry["face_tracked"]:
        status, color = "no face", _RED
    elif offsets is None:
        status, color = "calibrating...", _YELLOW
    else:
        yaw, pitch = offsets
        # Drawn the way the cursor would go: a right turn right, looking up up.
        px = cx + int(gestures._clamp(yaw * gestures._YAW_SIGN / span, -1, 1) * box / 2)
        py = cy + int(gestures._clamp(pitch * gestures._PITCH_SIGN / span, -1, 1) * box / 2)
        moving = max(abs(yaw), abs(pitch)) > gestures._HEAD_DEADZONE_DEG
        cv2.circle(panel, (px, py), 5, _GREEN if moving else _WHITE, -1, cv2.LINE_AA)
        status, color = f"yaw {yaw:+5.1f}  pitch {pitch:+5.1f}", _WHITE
    tx = x0 + box + 14
    _text(panel, status, tx, y0 + 16, color)
    _text(panel, f"deadzone {gestures._HEAD_DEADZONE_DEG:.1f} deg", tx, y0 + 38, _GREY)
    _text(panel, f"full speed {gestures._HEAD_MAX_DEG:.0f} deg", tx, y0 + 58, _GREY)
    _text(panel, "precision ON" if telemetry["precision"] else "precision off", tx, y0 + 78,
          _YELLOW if telemetry["precision"] else _GREY)
    return y0 + box + 24


def _draw_hand(panel, telemetry, y: int) -> int:
    flags = [flag for flag, on in (("PAUSED", telemetry["paused"]), ("DRAGGING", telemetry["dragging"])) if on]
    _text(panel, "HAND", 12, y, _GREY)
    _text(panel, f"shape: {telemetry['shape'] or '-'}   {' '.join(flags)}", 60, y, _YELLOW if flags else _WHITE)
    y += 16
    bar_x, bar_w = 70, 230
    engage_x = bar_x + int(gestures._PINCH_ENGAGE_RATIO / _RATIO_MAX * bar_w)
    release_x = bar_x + int(gestures._PINCH_RELEASE_RATIO / _RATIO_MAX * bar_w)
    labels = {"left": "click", "right": "r-click", "zoom": "zoom", "scroll": "scroll"}
    for name, label in labels.items():
        y += 20
        ratio = telemetry["pinch_ratios"].get(name)
        _text(panel, label, 12, y + 4)
        cv2.rectangle(panel, (bar_x, y - 6), (bar_x + bar_w, y + 6), _DIM, 1)
        if ratio is not None:
            fill = bar_x + int(min(ratio, _RATIO_MAX) / _RATIO_MAX * bar_w)
            engaged = telemetry["engaged"][name]
            color = _GREEN if engaged else (_YELLOW if ratio < gestures._PINCH_ENGAGE_RATIO else _GREY)
            cv2.rectangle(panel, (bar_x, y - 5), (fill, y + 5), color, -1)
        cv2.line(panel, (engage_x, y - 9), (engage_x, y + 9), _WHITE, 1)
        for dot_y in range(y - 9, y + 10, 3):
            cv2.circle(panel, (release_x, dot_y), 0, _WHITE, -1)
    return y + 26


def _draw_cursor(panel, mouse, log, y: int) -> int:
    _text(panel, "CURSOR", 12, y, _GREY)
    mini_w = 150
    mini_h = int(mini_w * gestures._SCREEN_H / gestures._SCREEN_W)
    x0, y0 = 14, y + 10
    cv2.rectangle(panel, (x0, y0), (x0 + mini_w, y0 + mini_h), _DIM, 1)
    dot = (x0 + int(mouse.x / gestures._SCREEN_W * mini_w), y0 + int(mouse.y / gestures._SCREEN_H * mini_h))
    cv2.circle(panel, dot, 4, _RED if mouse.button_down else _WHITE, -1, cv2.LINE_AA)
    now = time.monotonic()
    for i, (stamp, label) in enumerate(log):
        _text(panel, f"{label}  ({now - stamp:.1f}s)", x0 + mini_w + 12, y0 + 12 + i * 18, _WHITE if i == 0 else _GREY)
    return y0 + max(mini_h, 18 * len(log)) + 24


def _draw_aircursor(panel, telemetry, y: int) -> int:
    air = telemetry.get("aircursor", {})
    _text(panel, "AIRCURSOR (HANDS-FREE)", 12, y, _GREY)
    y += 18
    paused = air.get("tracking_paused", False)
    status_txt = "PAUSED (shake head to resume)" if paused else "TRACKING ACTIVE"
    _text(panel, status_txt, 14, y, _RED if paused else _GREEN)
    y += 18
    dwell_on = air.get("dwell_enabled", True)
    prog = air.get("dwell_progress", 0.0)
    _text(panel, f"Dwell click: {'ON' if dwell_on else 'OFF'}", 14, y, _WHITE)
    bar_x, bar_w = 120, 160
    cv2.rectangle(panel, (bar_x, y - 8), (bar_x + bar_w, y + 4), _DIM, 1)
    if dwell_on and prog > 0.0:
        fill = bar_x + int(min(prog, 1.0) * bar_w)
        cv2.rectangle(panel, (bar_x, y - 7), (fill, y + 3), _BLUE, -1)
    _text(panel, f"{int(prog * 100)}%", bar_x + bar_w + 6, y, _GREY, scale=0.38)
    y += 18
    _text(panel, "R-Wink: L-Click | L-Wink: R-Click | 2-Blink: Double", 14, y, _GREY, scale=0.38)
    return y + 22


def _render(frame, hand_lm, face_lm, controller, mouse, log, fps: float, live: bool):
    _draw_landmarks(frame, hand_lm, face_lm)
    h, w = frame.shape[:2]
    canvas = np.zeros((max(h, _MIN_H), w + _PANEL_W, 3), dtype=np.uint8)
    canvas[:h, :w] = frame
    panel = canvas[:, w:]
    _text(panel, "LIVE - drives the real cursor" if live else "DRY RUN - real cursor untouched", 12, 22,
          _RED if live else _GREEN)
    _text(panel, f"{fps:4.1f} fps", 250, 44, _GREY)
    telemetry = controller.telemetry
    y = _draw_head(panel, telemetry, 50)
    y = _draw_aircursor(panel, telemetry, y)
    y = _draw_hand(panel, telemetry, y)
    _draw_cursor(panel, mouse, log, y)
    _text(panel, "q quit   r recenter   p precision   d dwell toggle", 12, canvas.shape[0] - 12, _GREY)
    return canvas


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--live", action="store_true", help="also drive the real OS cursor, like gesture control does")
    args = parser.parse_args()

    cam = open_camera()
    if cam is None:
        print("No camera could be opened -- check NIKKI_CAMERA_INDEX / NIKKI_CAMERA_BACKEND.")
        return 1
    log: deque = deque(maxlen=6)

    def record(label: str) -> None:
        log.appendleft((time.monotonic(), label))

    mouse = _DiagnosticMouse(record, live=args.live)
    controller = gestures.GestureController(mouse=mouse)
    hands, face_mesh = gestures._make_hands(), gestures._make_face_mesh()
    fps, last = 0.0, time.monotonic()
    try:
        while True:
            ok, frame = cam.read()
            if not ok:
                time.sleep(0.03)
                continue
            frame = cv2.flip(frame, 1)
            now = time.monotonic()
            try:
                hand_lm, face_lm = controller._step(frame, hands, face_mesh, now)
            except pyautogui.FailSafeException:  # --live only: the real cursor hit a corner
                controller._release_all(now)
                hand_lm = face_lm = None
                record("fail-safe")
            fps = 0.9 * fps + 0.1 / max(now - last, 1e-3)
            last = now
            cv2.imshow(_WINDOW, _render(frame, hand_lm, face_lm, controller, mouse, log, fps, args.live))
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("r"):
                controller.recenter()
                record("recenter")
            elif key == ord("p"):
                controller.set_precision(not controller.precision)
                record("precision " + ("on" if controller.precision else "off"))
            elif key == ord("d"):
                cfg = controller.aircursor_settings
                cfg.dwell_click_enabled = not cfg.dwell_click_enabled
                record("dwell " + ("on" if cfg.dwell_click_enabled else "off"))
    finally:
        controller._release_all(time.monotonic())
        cam.release()
        hands.close()
        face_mesh.close()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
