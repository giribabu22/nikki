"""Procedural generator for an ORIGINAL human-shaped chibi spider-hero
desktop-pet animation library (inspired by classic masked-hero costumes, not
any particular licensed character). The hero is a small humanoid with the
classic red/blue costume: red masked head + red hero-suit torso with chest
webbing and a spider emblem, blue arms and legs, red gloves and boots, and
big white mask lenses -- drawn in a thick-capsule comic style that survives
procedural generation well.

Renders ~43 animations -- many idles, walk/run (separate baked left+right),
jump/land/fall, web-shooting/charging/swinging (pendulum hang), sleeping
hanging from a web, all AI assistant states, cursor/desktop interactions,
expressions, and rare easter eggs -- plus an effects set (web shots, dust,
bubbles, sparkles...) and a props set.

Output is a standalone production asset pack, per the spec:

    SpiderPet/
      <Category>/<animation>/<animation>_NNN.png      (every frame)
      <Category>/<animation>/<animation>_sheet.png    (one sprite sheet)
      <Category>/<animation>/<animation>.json         (metadata)
      Effects/...  Props/...                          (single/multi-frame PNGs)
      manifest.json                                   (pack summary)
      README.md                                       (usage notes)

Every animation is rendered at 128x128, then exported at 128/256/512 with
smooth upscaling. Frames are authored at 24 fps and every animation loops
cleanly (keyframe interpolation returns toward the first keyframe, so the
loop is visually seamless). Left/right animations (walk/run) are baked as
separate files (right authored, left pixel-exact mirrored).

Run:  python -m nikki.make_spider        (from the project root)
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QTransform,
)

OUT = Path(__file__).resolve().parent.parent.parent / "SpiderPet"
BASE = 128
SIZES = (128, 256, 512)
FPS = 24

# Classic red/blue costume palette
C = {
    "red": QColor("#D42F30"),
    "light_red": QColor("#F0675F"),
    "dark_red": QColor("#8A1B1B"),
    "blue": QColor("#2A5DB0"),
    "dark_blue": QColor("#1B3E78"),
    "grey": QColor("#C9CED6"),
    "dark": QColor("#16161C"),
    "white": QColor("#FFFFFF"),
}

CX = 64.0
GROUND = 122.0
HIP = 98.0
THIGH, SHIN, BOOT = 10.0, 9.0, 6.0
UPPER, FOREARM = 14.0, 12.0

# Limb angle convention: 0 = straight down, 90 = pointing right (screen
# y-down), 180 = straight up, 270/-90 = pointing left.


def _ease(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _interp(a: dict, b: dict, t: float) -> dict:
    t = _ease(t)
    out: dict = {}
    for key, va in a.items():
        vb = b[key]
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            out[key] = va + (vb - va) * t
        elif isinstance(va, str) or isinstance(vb, str):
            out[key] = vb if t > 0.5 else va
        elif va is None or vb is None:
            out[key] = vb if t > 0.5 else va
        elif isinstance(va, (list, tuple)):
            out[key] = [va[i] + (vb[i] - va[i]) * t for i in range(len(va))]
        else:
            out[key] = vb
    return out


def _limb_end(x: float, y: float, ang_deg: float, length: float) -> tuple[float, float]:
    a = math.radians(ang_deg)
    return x + length * math.sin(a), y + length * math.cos(a)


def _capsule(p: QPainter, x1, y1, x2, y2, width: float, color: QColor) -> None:
    """Thick round-capped limb with a comic outline (never a thin stick)."""
    p.setPen(QPen(C["dark"], width + 3.0, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _draw_web_strand(p: QPainter, x1, y1, x2, y2, ctrl=None) -> None:
    path = QPainterPath(QPointF(x1, y1))
    if ctrl:
        path.quadTo(QPointF(ctrl[0], ctrl[1]), QPointF(x2, y2))
    else:
        path.lineTo(x2, y2)
    p.setPen(QPen(QColor(232, 238, 246, 220), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


def _draw_ball(p: QPainter, x: float, y: float, r: float) -> None:
    p.setPen(QPen(C["dark"], 1.6))
    p.setBrush(QBrush(QColor(235, 240, 248)))
    p.drawEllipse(QRectF(x - r, y - r, r * 2, r * 2))
    p.setPen(QPen(QColor(120, 130, 150), 1.2))
    for k in range(3):
        a = math.radians(k * 60)
        p.drawLine(
            QPointF(x - r * 0.8 * math.cos(a), y - r * 0.8 * math.sin(a)),
            QPointF(x + r * 0.8 * math.cos(a), y + r * 0.8 * math.sin(a)),
        )


def _draw_qmark(p: QPainter, x: float, y: float, s: float = 1.0) -> None:
    p.save()
    p.translate(x, y)
    p.scale(s, s)
    p.setPen(QPen(C["dark"], 3.0, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(-5.0, -9.0, 10.0, 10.0), 40 * 16, 280 * 16)
    p.drawLine(QPointF(0, 0), QPointF(0, 4.5))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(C["dark"]))
    p.drawEllipse(QRectF(-1.8, 7.5, 3.6, 3.6))
    p.restore()


def _draw_zzz(p: QPainter, x: float, y: float) -> None:
    pen = QPen(QColor(90, 100, 130, 230), 2.4, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for k, s in enumerate((6.0, 4.5, 3.0)):
        yy = y - k * 7
        xx = x + k * 5
        p.drawPolyline(QPolygonF([
            QPointF(xx, yy - s), QPointF(xx + s, yy - s),
            QPointF(xx, yy), QPointF(xx + s, yy),
        ]))


def _draw_emblem(p: QPainter, x: float, y: float, s: float = 1.0) -> None:
    p.save()
    p.translate(x, y)
    p.scale(s, s)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(C["dark"]))
    p.drawEllipse(QRectF(-3.0, -1.5, 4.5, 5.0))
    p.drawEllipse(QRectF(1.2, -1.0, 3.2, 3.2))
    pen = QPen(C["dark"], 1.1, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for side in (-1, 1):
        for ax, ay in ((0, -2), (1.1, -3), (2.3, -2.6), (3.1, -0.5)):
            p.drawLine(QPointF(0, 1.5), QPointF(side * ax, -ay))
    p.restore()


def _lens(p: QPainter, w: float, h: float) -> None:
    p.setPen(QPen(C["dark"], 2.0))
    p.setBrush(QBrush(C["white"]))
    p.drawRoundedRect(QRectF(-w / 2, -h / 2, w, h), h * 0.5, h * 0.5)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(255, 255, 255, 150)))
    p.drawEllipse(QRectF(-w / 2 + 2, -h / 2 + 1.2, 3.0, 2.2))


def _eyes(p: QPainter, cx: float, cy: float, style: str, slant: float, look: float) -> None:
    dark = C["dark"]
    dx = look * 2.5
    for s in (-1, 1):
        x = cx + s * 12.0 + dx
        p.save()
        p.translate(x, cy)
        p.rotate(slant * s)
        if style == "wink":
            if s == 1:
                p.setPen(QPen(dark, 2.6, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawLine(QPointF(-6, 0), QPointF(6, 0))
            else:
                _lens(p, 16, 11)
        elif style in ("lens", "determined", "wide", "angry", "sad"):
            w, h = 16.0, 11.0
            if style == "wide":
                w, h = 18.0, 13.0
            elif style == "determined":
                h = 9.0
            elif style == "angry":
                h = 10.0
            _lens(p, w, h)
            if style == "angry":
                p.setPen(QPen(dark, 2.4, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawLine(QPointF(-7, -4.5), QPointF(7, -4.5))
            if style == "sad":
                p.setPen(QPen(dark, 2.0, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(QRectF(-7.0, -2.0, 14.0, 7.0), 200 * 16, 140 * 16)
        elif style == "happy":
            p.setPen(QPen(dark, 2.6, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(-6.0, -4.5, 12, 7), 0, 180 * 16)
        elif style == "blink":
            p.setPen(QPen(dark, 2.6, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawLine(QPointF(-6.5, 0), QPointF(6.5, 0))
        elif style == "half":
            p.setPen(QPen(dark, 2.0))
            p.setBrush(QBrush(C["white"]))
            p.drawRoundedRect(QRectF(-8.0, -4.0, 16.0, 8.0), 4.0, 4.0)
            p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(-7.0, -2.0), QPointF(7.0, -2.0))
        p.restore()


def _mouth(p: QPainter, cx: float, my: float, style: str | None) -> None:
    dark = C["dark"]
    if style is None:
        return
    if style == "smile":
        p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - 5.5, my, 11, 7), 210 * 16, 120 * 16)
    elif style == "grin":
        p.setPen(QPen(dark, 2.0))
        p.setBrush(QBrush(C["white"]))
        p.drawRoundedRect(QRectF(cx - 6.0, my - 2.0, 12.0, 8.0), 4.0, 4.0)
        p.setPen(QPen(dark, 1.6))
        p.drawLine(QPointF(cx - 4, my + 3), QPointF(cx + 4, my + 3))
    elif style == "o":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dark))
        p.drawEllipse(QRectF(cx - 2.4, my, 4.8, 5.6))
    elif style == "line":
        p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - 4.5, my + 2), QPointF(cx + 4.5, my + 2))
    elif style == "frown":
        p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - 5.5, my - 2.0, 11, 7), 30 * 16, 120 * 16)


def _head(p: QPainter, cx: float, cy: float, pose: dict) -> None:
    """Masked head: red rounded head, web lines across the mask, big white
    lenses, mouth. Drawn in local space (origin = head center)."""
    grad = QLinearGradient(0, cy - 19, 0, cy + 19)
    grad.setColorAt(0.0, C["light_red"])
    grad.setColorAt(1.0, C["dark_red"])
    p.setPen(QPen(C["dark"], 2.5))
    p.setBrush(QBrush(grad))
    p.drawEllipse(QRectF(cx - 21, cy - 19, 42, 38))
    pen = QPen(QColor(20, 20, 26, 150), 1.4, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for ox in (-6, 6):
        p.drawArc(QRectF(cx + ox - 13, cy - 16, 26, 16), 200 * 16, 140 * 16)
    p.drawArc(QRectF(cx - 18, cy - 12, 36, 12), 190 * 16, 160 * 16)
    _eyes(p, cx, cy - 2, pose.get("eyes", "lens"), pose.get("slant", 0.0), pose.get("look", 0.0))
    _mouth(p, cx, cy + 10, pose.get("mouth", "smile"))


def _torso(p: QPainter, cx: float, top: float, height: float) -> None:
    """Hero-suit torso: wider at the shoulders, nipped at the waist, with
    chest webbing and the spider emblem."""
    w_sh = 27.0
    w_waist = 19.0
    w_hip = 23.0
    path = QPainterPath(QPointF(cx - w_sh / 2, top))
    path.lineTo(cx + w_sh / 2, top)
    path.quadTo(QPointF(cx + w_sh / 2, top + height * 0.45), QPointF(cx + w_waist / 2, top + height * 0.55))
    path.lineTo(cx + w_hip / 2, top + height)
    path.lineTo(cx - w_hip / 2, top + height)
    path.lineTo(cx - w_waist / 2, top + height * 0.55)
    path.quadTo(QPointF(cx - w_sh / 2, top + height * 0.45), QPointF(cx - w_sh / 2, top))
    grad = QLinearGradient(0, top, 0, top + height)
    grad.setColorAt(0.0, C["light_red"])
    grad.setColorAt(1.0, C["dark_red"])
    p.setPen(QPen(C["dark"], 2.5))
    p.setBrush(QBrush(grad))
    p.drawPath(path)
    pen = QPen(QColor(20, 20, 26, 150), 1.4, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(cx - 11, top + 5, 22, 11), 200 * 16, 140 * 16)
    p.drawArc(QRectF(cx - 9, top + 12, 18, 9), 200 * 16, 140 * 16)
    _draw_emblem(p, cx, top + 8, 1.1)


def _arm(p: QPainter, sx: float, sy: float, ang: float, bend: float) -> tuple[float, float]:
    """Blue upper arm + red forearm + red glove; returns the glove center."""
    ex, ey = _limb_end(sx, sy, ang, UPPER)
    _capsule(p, sx, sy, ex, ey, 9.0, C["blue"])
    a2 = ang + bend
    hx, hy = _limb_end(ex, ey, a2, FOREARM)
    _capsule(p, ex, ey, hx, hy, 8.0, C["red"])
    p.setPen(QPen(C["dark"], 2.0))
    p.setBrush(QBrush(C["red"]))
    p.drawEllipse(QRectF(hx - 5, hy - 5, 10, 10))
    return hx, hy


def _leg(p: QPainter, hx: float, hy: float, ang: float, bend: float) -> None:
    kx, ky = _limb_end(hx, hy, ang, THIGH)
    _capsule(p, hx, hy, kx, ky, 10.0, C["blue"])
    a2 = ang + bend
    ax, ay = _limb_end(kx, ky, a2, SHIN)
    _capsule(p, kx, ky, ax, ay, 8.5, C["blue"])
    bx, by = _limb_end(ax, ay, a2, BOOT)
    _capsule(p, ax, ay, bx, by, 11.0, C["red"])


def _draw_stand(p: QPainter, pose: dict) -> None:
    dy = pose.get("dy", 0.0)
    dx = pose.get("dx", 0.0)
    lean = pose.get("lean", 0.0)
    sx, sy = pose.get("squash", (1.0, 1.0))
    cx = CX + dx

    # ground shadow (scales with height, shrinks while airborne)
    sh = QColor(20, 20, 30)
    sh.setAlpha(max(25, 80 - int(dy * 5)))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(sh))
    p.drawEllipse(QRectF(cx - 22, GROUND + 2, 44, 8))

    p.save()
    p.translate(0, dy)
    p.translate(cx, GROUND)
    p.scale(sx, sy)
    p.translate(-cx, -GROUND)

    # legs (behind the torso)
    ll = pose.get("ll", (4.0, -6.0))
    lr = pose.get("lr", (-4.0, 6.0))
    _leg(p, cx - 8, HIP, ll[0], ll[1])
    _leg(p, cx + 8, HIP, lr[0], lr[1])

    # torso + head (rotate together around the hip)
    p.save()
    p.translate(cx, HIP)
    p.rotate(lean)
    _torso(p, 0, -30, 32)
    _head(p, 0, -50, pose)
    p.restore()

    # arms in front
    al = pose.get("al", (8.0, -4.0))
    ar = pose.get("ar", (-8.0, 4.0))
    _arm(p, cx - 15, HIP - 20, al[0], al[1])
    hand_r = _arm(p, cx + 15, HIP - 20, ar[0], ar[1])

    # web strand from the right glove
    if pose.get("web", 0):
        hx, hy = hand_r
        _draw_web_strand(p, hx, hy, 118.0, 6.0, ctrl=((hx + 118) / 2 + 4, (hy + 6) / 2 + 14))
        puff = pose.get("web_puff", 0.0)
        if puff > 0.1:
            r = 2.5 + 3.5 * puff
            p.setPen(QPen(QColor(190, 200, 215, 200), 1.4))
            p.setBrush(QBrush(QColor(235, 240, 248, 220)))
            p.drawEllipse(QRectF(118 - r, 6 - r, r * 2, r * 2))

    # charging web ball at the glove
    charge = pose.get("charge", 0.0)
    if charge > 0.1:
        _draw_ball(p, hand_r[0] + 5, hand_r[1], 3.0 + 8.0 * charge)

    # juggled web ball (above the head)
    ball = pose.get("ball", None)
    if isinstance(ball, (list, tuple)) and len(ball) == 3:
        _draw_ball(p, cx + ball[0], HIP - 58 + ball[1], ball[2])

    if pose.get("qmark", 0):
        _draw_qmark(p, cx + 28, HIP - 72, 1.1)
    if pose.get("zzz", 0):
        _draw_zzz(p, cx + 20, HIP - 74)
    p.restore()


def _draw_hang(p: QPainter, pose: dict) -> None:
    """Body hangs from a web thread by both hands, swinging as a pendulum.
    Coordinates are local to the grip point (0,0) = the hands on the line."""
    gx, gy = CX, 26.0
    swing = pose.get("hang", 0.0)
    p.setPen(QPen(QColor(232, 238, 246, 210), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(gx, gy + 8), QPointF(gx, -4))
    p.save()
    p.translate(gx, gy)
    p.rotate(swing)
    # torso + dangling legs
    _torso(p, 0, 24, 30)
    ll = pose.get("ll", (10.0, -8.0))
    lr = pose.get("lr", (-10.0, 8.0))
    _leg(p, -7, 54, ll[0], ll[1])
    _leg(p, 7, 54, lr[0], lr[1])
    # head
    _head(p, 0, 6, pose)
    # arms gripping the thread (drawn in front of the head so the hands and
    # line stay visible)
    for s in (-1, 1):
        _capsule(p, s * 10, 12, s * 3, 1, 8.0, C["blue"])
        p.setPen(QPen(C["dark"], 2.0))
        p.setBrush(QBrush(C["red"]))
        p.drawEllipse(QRectF(s * 3 - 4, 1 - 4, 8, 8))
    if pose.get("zzz", 0):
        _draw_zzz(p, 28, 10)
    p.restore()


def _render_frame(pose: dict) -> QImage:
    img = QImage(BASE, BASE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    if pose.get("hang") is not None:
        _draw_hang(p, pose)
    else:
        _draw_stand(p, pose)
    p.end()
    if pose.get("flip", 0):
        # walk-left/run-left are pixel-exact mirrors of the right versions
        img = img.transformed(QTransform().scale(-1, 1), Qt.FastTransformation)
    return img


def _default_pose() -> dict:
    return {
        "dy": 0.0, "dx": 0.0, "lean": 0.0, "squash": (1.0, 1.0),
        "eyes": "lens", "mouth": "smile", "look": 0.0, "slant": 0.0,
        "al": (8.0, -4.0), "ar": (-8.0, 4.0), "ll": (4.0, -6.0), "lr": (-4.0, 6.0),
        "web": 0, "web_puff": 0.0, "charge": 0.0, "ball": None,
        "qmark": 0, "zzz": 0, "hang": None, "flip": 0,
    }


def P(**kw) -> dict:
    pose = _default_pose()
    pose.update(kw)
    return pose


# ---------------------------------------------------------------------------
# Animation library: (category, name, frames, [keyframes], blink_at, zzz_at)
# Keyframes ease back toward the first, so every animation loops cleanly.
# ---------------------------------------------------------------------------
def _a(cat, name, frames, keys, blink_at=(), zzz_at=(), fps=FPS):
    return {"cat": cat, "name": name, "frames": frames, "keys": keys,
            "blink_at": blink_at, "zzz_at": zzz_at, "fps": fps}


def _flip(keys):
    return [dict(k, flip=1) for k in keys]


ANIMATIONS = [
    # ---- Idle ----
    _a("Idle", "idle_normal", 16, [
        P(al=(8, -4), ar=(-8, 4), ll=(4, -6), lr=(-4, 6), mouth="smile"),
        P(al=(8, -4), ar=(-8, 4), ll=(4, -6), lr=(-4, 6), dy=-1.6, squash=(1.02, 0.97), mouth="smile"),
        P(al=(8, -4), ar=(-8, 4), ll=(4, -6), lr=(-4, 6), mouth="smile"),
    ], blink_at=(5, 11)),
    _a("Idle", "idle_lookaround", 16, [
        P(look=-1, lean=-2, mouth="smile"),
        P(look=0, lean=0, mouth="smile"),
        P(look=1, lean=2, mouth="smile"),
        P(look=0, lean=0, mouth="smile"),
    ], blink_at=(7,)),
    _a("Idle", "idle_breathing", 16, [
        P(squash=(1, 1)),
        P(dy=-2.0, squash=(1.05, 0.94)),
        P(squash=(1, 1)),
    ], blink_at=(8,)),
    _a("Idle", "idle_blink", 10, [
        P(mouth="smile"), P(mouth="smile"), P(mouth="smile"), P(mouth="smile"),
        P(eyes="blink"), P(mouth="smile"), P(mouth="smile"),
    ]),
    _a("Idle", "idle_stretch", 20, [
        P(dy=0, squash=(1, 1)),
        P(dy=-3.5, squash=(0.94, 1.1), ar=(140, 30), al=(220, -30), mouth="o"),
        P(dy=-1.5, squash=(0.96, 1.05), ar=(145, 35), al=(215, -35), mouth="o"),
        P(dy=0, squash=(1, 1), mouth="smile"),
    ]),
    _a("Idle", "idle_hero_pose", 20, [
        P(lean=-8, ar=(60, 5), al=(-60, -5), eyes="determined", mouth="smile"),
        P(lean=-4, ar=(60, 5), al=(-60, -5), eyes="determined", mouth="smile", dy=-1),
        P(lean=-8, ar=(60, 5), al=(-60, -5), eyes="determined", mouth="smile"),
    ]),
    _a("Idle", "idle_wave", 16, [
        P(ar=(135, 40), mouth="smile"),
        P(ar=(150, 55), mouth="smile"),
        P(ar=(135, 40), mouth="smile"),
        P(ar=(125, 50), mouth="smile"),
    ], blink_at=(9,)),
    _a("Idle", "idle_think", 24, [
        P(al=(115, 35), look=-1, eyes="half", mouth="line", qmark=1),
        P(al=(113, 33), look=-1, eyes="half", mouth="line", qmark=1, lean=-1),
        P(al=(115, 35), look=-1, eyes="half", mouth="line", qmark=1),
        P(al=(113, 33), look=-1, eyes="half", mouth="line", qmark=1, lean=1),
    ], blink_at=(12,)),
    _a("Idle", "idle_dance", 32, [
        P(dy=-3.5, lean=4, ar=(140, 20), al=(220, 20), squash=(0.97, 1.05), mouth="smile"),
        P(dy=0, lean=0, ar=(135, 25), al=(225, 25), mouth="smile"),
        P(dy=-3.5, lean=-4, ar=(220, 20), al=(140, 20), squash=(0.97, 1.05), mouth="smile"),
        P(dy=0, lean=0, ar=(225, 25), al=(135, 25), mouth="smile"),
        P(dy=-2, lean=2, ar=(145, 15), al=(215, 15), mouth="smile"),
        P(dy=0, lean=0, ar=(140, 20), al=(220, 20), mouth="smile"),
    ], blink_at=(20,)),
    # ---- Walk / Run (baked separate left+right) ----
    _a("Walk", "walk_right", 20, [
        P(dy=-2.0, lean=5, ll=(30, -20), lr=(-18, -4), ar=(-20, 10), al=(30, -10), mouth="smile"),
        P(dy=-0.5, lean=5, ll=(2, 0), lr=(-2, 0), ar=(0, 0), al=(0, 0), mouth="smile"),
        P(dy=-2.0, lean=5, ll=(-18, -4), lr=(30, -20), ar=(30, -10), al=(-20, 10), mouth="smile"),
        P(dy=-0.5, lean=5, ll=(-2, 0), lr=(2, 0), ar=(0, 0), al=(0, 0), mouth="smile"),
    ], blink_at=(9, 17)),
    _a("Walk", "walk_left", 20, _flip([
        P(dy=-2.0, lean=5, ll=(30, -20), lr=(-18, -4), ar=(-20, 10), al=(30, -10), mouth="smile"),
        P(dy=-0.5, lean=5, ll=(2, 0), lr=(-2, 0), ar=(0, 0), al=(0, 0), mouth="smile"),
        P(dy=-2.0, lean=5, ll=(-18, -4), lr=(30, -20), ar=(30, -10), al=(-20, 10), mouth="smile"),
        P(dy=-0.5, lean=5, ll=(-2, 0), lr=(2, 0), ar=(0, 0), al=(0, 0), mouth="smile"),
    ]), blink_at=(9, 17)),
    _a("Run", "run_right", 24, [
        P(dy=-5.0, lean=12, ll=(40, -30), lr=(-30, -10), ar=(-50, 40), al=(55, 40), mouth="line", eyes="determined"),
        P(dy=-2.0, lean=12, ll=(-6, 0), lr=(6, 0), ar=(-25, 45), al=(25, 45), mouth="line", eyes="determined"),
        P(dy=-5.0, lean=12, ll=(-30, -10), lr=(40, -30), ar=(55, 40), al=(-50, 40), mouth="line", eyes="determined"),
        P(dy=-2.0, lean=12, ll=(6, 0), lr=(-6, 0), ar=(25, 45), al=(-25, 45), mouth="line", eyes="determined"),
    ], blink_at=(11, 21)),
    _a("Run", "run_left", 24, _flip([
        P(dy=-5.0, lean=12, ll=(40, -30), lr=(-30, -10), ar=(-50, 40), al=(55, 40), mouth="line", eyes="determined"),
        P(dy=-2.0, lean=12, ll=(-6, 0), lr=(6, 0), ar=(-25, 45), al=(25, 45), mouth="line", eyes="determined"),
        P(dy=-5.0, lean=12, ll=(-30, -10), lr=(40, -30), ar=(55, 40), al=(-50, 40), mouth="line", eyes="determined"),
        P(dy=-2.0, lean=12, ll=(6, 0), lr=(-6, 0), ar=(25, 45), al=(-25, 45), mouth="line", eyes="determined"),
    ]), blink_at=(11, 21)),
    # ---- Jump / Land / Fall ----
    _a("Jump", "jump", 24, [
        P(dy=2, squash=(1.08, 0.9), ll=(20, 30), lr=(-14, 20), ar=(-30, 15), al=(40, 15), eyes="determined", mouth="line"),
        P(dy=-3, squash=(0.94, 1.1), ll=(30, -15), lr=(-22, 10), ar=(150, 20), al=(-150, -20), mouth="o"),
        P(dy=-9, squash=(0.96, 1.06), ll=(25, 40), lr=(15, 35), ar=(170, 20), al=(-170, -20), mouth="o"),
        P(dy=-11, squash=(1.0, 1.0), ll=(20, 45), lr=(-10, 40), ar=(175, 25), al=(-175, -25), mouth="o"),
        P(dy=-5, squash=(0.97, 1.06), ll=(-20, 20), lr=(20, 10), ar=(140, 30), al=(-140, -30), mouth="o"),
        P(dy=0, squash=(1.16, 0.84), ll=(-6, 20), lr=(6, 14), ar=(10, 10), al=(-10, -10), mouth="line"),
    ]),
    _a("Jump", "double_jump", 32, [
        P(dy=2, squash=(1.08, 0.9), ll=(18, 25), lr=(-12, 18), eyes="determined", mouth="line"),
        P(dy=-6, squash=(0.95, 1.08), ll=(30, -10), lr=(-22, 8), ar=(140, 20), al=(220, 20), mouth="o"),
        P(dy=-11, squash=(1.02, 0.98), ll=(20, 40), lr=(15, 38), ar=(170, 25), al=(-170, -25), mouth="o"),
        P(dy=-7, squash=(1.06, 0.94), ll=(-5, 45), lr=(5, 42), ar=(160, 20), al=(-160, -20), mouth="o"),
        P(dy=-12, squash=(0.98, 1.05), ll=(15, 40), lr=(-12, 38), ar=(170, 25), al=(-170, -25), mouth="o"),
        P(dy=-4, squash=(0.97, 1.06), ll=(-18, 20), lr=(18, 10), ar=(130, 30), al=(-130, -30), mouth="o"),
        P(dy=0, squash=(1.16, 0.84), ll=(-6, 18), lr=(6, 12), ar=(10, 10), al=(-10, -10), mouth="line"),
    ]),
    _a("Jump", "short_hop", 18, [
        P(dy=1, squash=(1.1, 0.88), ll=(12, 20), lr=(-8, 15), mouth="line"),
        P(dy=-4, squash=(0.95, 1.08), ll=(15, -10), lr=(-12, 5), ar=(140, 20), al=(220, 20), mouth="o"),
        P(dy=0, squash=(1.14, 0.86), ll=(-4, 15), lr=(4, 10), ar=(10, 10), al=(-10, -10), mouth="smile"),
    ]),
    _a("Land", "land", 16, [
        P(dy=-7, squash=(0.95, 1.08), ll=(-8, 10), lr=(8, 6), ar=(20, 10), al=(-20, -10), mouth="o"),
        P(dy=0, squash=(1.22, 0.8), ll=(-12, 28), lr=(12, 22), ar=(10, 25), al=(-10, -25), mouth="line"),
        P(dy=0, squash=(1.0, 1.0), ll=(4, 0), lr=(-4, 0), ar=(8, 8), al=(-8, -8), mouth="smile"),
    ]),
    _a("Land", "hero_landing", 28, [
        P(dy=-10, squash=(0.9, 1.14), ll=(20, 25), lr=(-14, 20), ar=(140, 20), al=(220, 20), mouth="o"),
        P(dy=-3, squash=(1.0, 1.0), ll=(15, 15), lr=(-10, 12), ar=(140, 20), al=(220, 20), mouth="o"),
        P(dy=0, squash=(1.26, 0.74), ll=(25, 40), lr=(-20, 35), ar=(150, 20), al=(210, 20), mouth="line", eyes="determined"),
        P(dy=0, squash=(1.2, 0.8), ll=(22, 36), lr=(-18, 32), ar=(145, 20), al=(215, 20), eyes="determined", mouth="line"),
        P(dy=0, squash=(1.06, 0.95), ll=(8, 10), lr=(-6, 8), ar=(20, 10), al=(-20, -10), eyes="determined", mouth="smile"),
        P(dy=0, squash=(1.0, 1.0), ll=(4, 0), lr=(-4, 0), ar=(8, 8), al=(-8, -8), mouth="smile"),
    ]),
    _a("Fall", "fall", 16, [
        P(dy=-6, lean=-8, ar=(170, 40), al=(60, 30), ll=(-20, 20), lr=(20, 15), mouth="o", eyes="wide"),
        P(dy=-2, lean=0, ar=(60, 30), al=(-60, -30), ll=(-10, 15), lr=(10, 20), mouth="o", eyes="wide"),
        P(dy=2, lean=8, ar=(-60, 30), al=(170, -40), ll=(20, 20), lr=(-20, 15), mouth="o", eyes="wide"),
        P(dy=3, lean=0, ar=(0, 20), al=(0, -20), ll=(0, 15), lr=(0, 20), mouth="o", eyes="wide"),
    ]),
    # ---- Web ----
    _a("Web", "web_shoot", 20, [
        P(ar=(55, 10), al=(8, -4), lean=2, eyes="determined", mouth="line"),
        P(ar=(72, -15), al=(8, -4), lean=-6, web=1, web_puff=0.9, eyes="determined", mouth="line"),
        P(ar=(68, -12), al=(8, -4), lean=-4, web=1, web_puff=0.5, eyes="determined", mouth="line"),
        P(ar=(55, 10), al=(8, -4), lean=0, eyes="determined", mouth="smile"),
    ]),
    _a("Web", "web_charge", 24, [
        P(ar=(50, 5), al=(8, -4), charge=0.0, lean=0, eyes="determined", mouth="line"),
        P(ar=(60, 5), al=(8, -4), charge=0.35, lean=-2, eyes="determined", mouth="line"),
        P(ar=(68, 0), al=(8, -4), charge=0.75, lean=-4, eyes="determined", mouth="line"),
        P(ar=(74, -4), al=(8, -4), charge=1.0, lean=-5, eyes="determined", mouth="o"),
        P(ar=(50, 5), al=(8, -4), charge=0.3, lean=-2, eyes="determined", mouth="line"),
    ]),
    _a("Web", "web_swing", 44, [
        P(hang=-15.0, ll=(30, -20), lr=(10, -10), mouth="line"),
        P(hang=-8.0, ll=(20, -15), lr=(0, -5), mouth="line"),
        P(hang=0.0, ll=(0, -10), lr=(10, -5), mouth="line"),
        P(hang=8.0, ll=(-20, -15), lr=(0, -5), mouth="line"),
        P(hang=15.0, ll=(-30, -20), lr=(-10, -10), mouth="line"),
        P(hang=8.0, ll=(-20, -15), lr=(0, -5), mouth="line"),
        P(hang=0.0, ll=(0, -10), lr=(10, -5), mouth="line"),
        P(hang=-8.0, ll=(20, -15), lr=(0, -5), mouth="line"),
    ]),
    _a("Web", "web_release", 16, [
        P(hang=6.0, ll=(20, -15), lr=(-10, -5), mouth="line"),
        P(hang=0.0, ll=(10, -10), lr=(10, -5), mouth="line"),
        P(dy=-8, lean=14, ar=(140, 30), al=(220, -30), ll=(20, 20), lr=(-15, 15), mouth="o"),
        P(dy=-4, lean=8, ar=(120, 30), al=(240, -30), ll=(-15, 20), lr=(15, 15), mouth="o"),
    ]),
    # ---- Crawl (screen-edge peek) ----
    _a("Crawl", "crawl_peek", 20, [
        P(dx=-30, lean=5, ll=(8, 8), lr=(-8, 8), look=1, mouth="smile"),
        P(dx=-26, lean=4, ll=(6, 6), lr=(-6, 6), look=1, mouth="smile"),
        P(dx=-30, lean=5, ll=(8, 8), lr=(-8, 8), look=1, mouth="smile"),
    ], blink_at=(10, 16)),
    # ---- Sleep (hanging from a web) ----
    _a("Sleep", "sleep_hang", 40, [
        P(hang=-3.5, eyes="half", mouth=None, ll=(10, -8), lr=(-10, -8)),
        P(hang=0.0, eyes="half", mouth=None, ll=(6, -6), lr=(-6, -6)),
        P(hang=3.5, eyes="half", mouth=None, ll=(-10, -8), lr=(10, -8)),
        P(hang=0.0, eyes="half", mouth=None, ll=(-6, -6), lr=(6, -6)),
    ], zzz_at=(8, 18, 28, 38)),
    _a("Sleep", "sleep_wake", 20, [
        P(hang=0.0, eyes="half", ll=(6, -6), lr=(-6, -6)),
        P(hang=0.0, eyes="open", ll=(4, -4), lr=(-4, -4)),
        P(dy=-2, lean=-5, ar=(140, 30), al=(220, -30), squash=(0.95, 1.06), mouth="o"),
        P(dy=-1, lean=-3, ar=(140, 20), al=(220, -20), squash=(0.97, 1.03), mouth="smile"),
        P(dy=0, lean=0, mouth="smile"),
    ]),
    # ---- AI assistant states ----
    _a("AI", "ai_listening", 20, [
        P(lean=7, ar=(115, 45), al=(8, -4), look=1, eyes="lens", mouth="line"),
        P(lean=5, ar=(112, 42), al=(8, -4), look=1, eyes="lens", mouth="line"),
        P(lean=7, ar=(115, 45), al=(8, -4), look=1, eyes="lens", mouth="line"),
    ]),
    _a("AI", "ai_thinking", 24, [
        P(al=(115, 35), look=-1, eyes="half", mouth="line", qmark=1),
        P(al=(113, 33), look=-1, eyes="half", mouth="line", qmark=1, lean=-1),
        P(al=(115, 35), look=-1, eyes="half", mouth="line", qmark=1),
        P(al=(113, 33), look=-1, eyes="half", mouth="line", qmark=1, lean=1),
    ], blink_at=(12,)),
    _a("AI", "ai_speaking", 24, [
        P(mouth="o"),
        P(mouth="line"),
        P(mouth="smile"),
        P(mouth="o"),
    ], blink_at=(10, 20)),
    _a("AI", "ai_searching", 20, [
        P(look=-1, lean=-4, mouth="line"),
        P(look=0, lean=0, mouth="line"),
        P(look=1, lean=4, mouth="line"),
        P(look=0, lean=0, mouth="line"),
    ], blink_at=(9, 17)),
    _a("AI", "ai_success", 20, [
        P(dy=-1, ar=(140, 20), al=(220, 20), eyes="happy", mouth="grin"),
        P(dy=-5, ar=(140, 20), al=(220, 20), eyes="happy", mouth="grin", squash=(0.95, 1.08)),
        P(dy=-1, ar=(140, 20), al=(220, 20), eyes="happy", mouth="grin"),
        P(dy=0, eyes="happy", mouth="grin"),
    ]),
    _a("AI", "ai_error", 16, [
        P(eyes="wide", mouth="o", ar=(150, 20), al=(210, 20), qmark=1),
        P(eyes="wide", mouth="o", ar=(150, 20), al=(210, 20), qmark=1, lean=-3),
        P(eyes="wide", mouth="o", ar=(150, 20), al=(210, 20), qmark=1),
    ]),
    # ---- Cursor / Desktop ----
    _a("Cursor", "cursor_follow", 24, [
        P(dx=6, lean=4, ll=(12, -8), lr=(-10, -4), mouth="smile"),
        P(dx=0, lean=0, ll=(2, 0), lr=(-2, 0), mouth="smile"),
        P(dx=-6, lean=-4, ll=(-12, -8), lr=(10, -4), mouth="smile"),
        P(dx=0, lean=0, ll=(-2, 0), lr=(2, 0), mouth="smile"),
    ], blink_at=(11, 21)),
    _a("Cursor", "cursor_point", 16, [
        P(ar=(60, 5), lean=6, look=1, eyes="determined", mouth="line"),
        P(ar=(62, 8), lean=4, look=1, eyes="determined", mouth="line"),
        P(ar=(60, 5), lean=6, look=1, eyes="determined", mouth="line"),
    ]),
    _a("Desktop", "desktop_peek", 20, [
        P(dx=30, lean=-4, ll=(8, 8), lr=(-8, 8), look=-1, mouth="smile"),
        P(dx=26, lean=-3, ll=(6, 6), lr=(-6, 6), look=-1, mouth="smile"),
        P(dx=30, lean=-4, ll=(8, 8), lr=(-8, 8), look=-1, mouth="smile"),
    ], blink_at=(10, 16)),
    # ---- Expressions ----
    _a("Expressions", "expr_happy", 12, [
        P(dy=-1, eyes="happy", mouth="grin", ar=(140, 20), al=(220, 20)),
        P(dy=-3, eyes="happy", mouth="grin", ar=(140, 20), al=(220, 20), squash=(0.97, 1.04)),
        P(dy=-1, eyes="happy", mouth="grin", ar=(140, 20), al=(220, 20)),
    ]),
    _a("Expressions", "expr_surprised", 10, [
        P(eyes="wide", mouth="o", ar=(150, 20), al=(210, 20), dy=-3, squash=(0.94, 1.08)),
        P(eyes="wide", mouth="o", ar=(150, 20), al=(210, 20), dy=-2),
        P(eyes="wide", mouth="o", ar=(150, 20), al=(210, 20), dy=-3, squash=(0.94, 1.08)),
    ]),
    _a("Expressions", "expr_sad", 10, [
        P(eyes="sad", mouth="frown", dy=0.5),
        P(eyes="sad", mouth="frown", dy=1, squash=(0.98, 0.99), lean=-2),
        P(eyes="sad", mouth="frown", dy=0.5),
    ]),
    _a("Expressions", "expr_angry", 10, [
        P(eyes="angry", mouth="frown", lean=7, ll=(10, 8), lr=(-8, 6), ar=(-25, 15), al=(35, -15)),
        P(eyes="angry", mouth="frown", lean=5, ll=(8, 6), lr=(-6, 4), ar=(-25, 15), al=(35, -15)),
        P(eyes="angry", mouth="frown", lean=7, ll=(10, 8), lr=(-8, 6), ar=(-25, 15), al=(35, -15)),
    ]),
    _a("Expressions", "expr_determined", 10, [
        P(eyes="determined", mouth="line", lean=3),
        P(eyes="determined", mouth="line", lean=4, dy=-1),
        P(eyes="determined", mouth="line", lean=3),
    ]),
    _a("Expressions", "expr_sleepy", 12, [
        P(eyes="half", mouth=None, dy=0),
        P(eyes="half", mouth=None, dy=1.5, squash=(0.99, 0.97), lean=1),
        P(eyes="half", mouth=None, dy=0),
    ]),
    # ---- Rare easter eggs ----
    _a("Rare", "rare_web_ball", 24, [
        P(ar=(120, 30), al=(200, -20), ball=(-26, -18, 5), eyes="happy", mouth="smile"),
        P(ar=(60, 20), al=(240, -20), ball=(2, -34, 5), eyes="happy", mouth="smile"),
        P(ar=(-30, 20), al=(-60, 25), ball=(26, -16, 5), eyes="happy", mouth="smile"),
        P(ar=(-150, -20), al=(-70, 20), ball=(0, -38, 5), eyes="happy", mouth="smile"),
        P(ar=(-160, -30), al=(120, 30), ball=(-22, -14, 5), eyes="happy", mouth="smile"),
    ], blink_at=(16,)),
    _a("Rare", "rare_finger_guns", 16, [
        P(ar=(58, 2), al=(-120, 100), look=1, eyes="wink", mouth="smile"),
        P(ar=(60, 4), al=(-118, 100), look=1, eyes="wink", mouth="smile"),
        P(ar=(58, 2), al=(-120, 100), look=1, eyes="wink", mouth="smile"),
    ]),
]
def _frame_pose(anim: dict, i: int) -> dict:
    keys = anim["keys"]
    n = anim["frames"]
    segs = len(keys)
    base, rem = divmod(n, segs)
    counts = [base + (1 if s < rem else 0) for s in range(segs)]
    acc = 0
    for s, cnt in enumerate(counts):
        if i < acc + cnt:
            t = (i - acc) / cnt
            pose = _interp(keys[s], keys[(s + 1) % segs], t)
            break
        acc += cnt
    else:
        pose = dict(keys[-1])
    pose["eyes"] = "blink" if i in anim["blink_at"] else pose["eyes"]
    pose["zzz"] = 1 if i in anim["zzz_at"] else pose.get("zzz", 0)
    return pose


def render_animation(anim: dict) -> list[QImage]:
    return [_render_frame(_frame_pose(anim, i)) for i in range(anim["frames"])]


def _grid_dims(n: int) -> tuple[int, int]:
    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    return cols, rows


def _make_sheet(frames: list[QImage], size: int) -> QImage:
    cols, rows = _grid_dims(len(frames))
    sheet = QImage(cols * size, rows * size, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(Qt.transparent)
    p = QPainter(sheet)
    for i, frame in enumerate(frames):
        p.drawImage((i % cols) * size, (i // cols) * size, frame)
    p.end()
    return sheet


def _write_png(img: QImage, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(path))


def _content_bbox(img: QImage):
    minx = miny = 10**9
    maxx = maxy = -1
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 0:
                minx, miny = min(minx, x), min(miny, y)
                maxx, maxy = max(maxx, x), max(maxy, y)
    return (minx, miny, maxx, maxy) if maxx >= 0 else None


def export_pack(only=None) -> None:
    """Export every animation at every size + sheets + JSON, plus effects,
    props, manifest, README and the previews. `only` = a single animation
    name (tests). Frames and sheets live in per-size subfolders so the
    128/256/512 exports never collide:

        <anim>/128/<anim>_NNN.png + <anim>_sheet.png
        <anim>/256/...   <anim>/512/...
    """
    manifest = {"fps": FPS, "base": BASE, "sizes": list(SIZES), "animations": []}
    anims = [a for a in ANIMATIONS if only is None or a["name"] == only]
    for anim in anims:
        frames128 = render_animation(anim)
        folder = OUT / anim["cat"] / anim["name"]
        meta = {
            "name": anim["name"],
            "category": anim["cat"],
            "frames": anim["frames"],
            "fps": anim["fps"],
            "loops": True,
            "base_frame_size": [BASE, BASE],
            "sizes": {},
            "tags": [],
        }
        for size in SIZES:
            sub = folder / str(size)
            frames = [f.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation) for f in frames128]
            for i, frame in enumerate(frames):
                _write_png(frame, sub / f"{anim['name']}_{i + 1:03d}.png")
            sheet = _make_sheet(frames, size)
            _write_png(sheet, sub / f"{anim['name']}_sheet.png")
            cols, rows = _grid_dims(len(frames))
            meta["sizes"][str(size)] = {
                "frame_size": [size, size],
                "sheet": f"{size}/{anim['name']}_sheet.png",
                "sheet_cols": cols,
                "sheet_rows": rows,
                "sheet_size": [cols * size, rows * size],
            }
        (folder / f"{anim['name']}.json").write_text(json.dumps(meta, indent=2))
        manifest["animations"].append({
            "name": anim["name"], "category": anim["cat"], "frames": anim["frames"], "fps": anim["fps"],
        })
        print(f"  {anim['cat']}/{anim['name']}: {anim['frames']} frames x {len(SIZES)} sizes")
    _export_effects()
    _export_props()
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    _write_readme()
    _export_previews(anims)
    print(f"done: {OUT}")


# ---------------------------------------------------------------------------
# Effects (transparent PNGs) -- each is a list of frames
# ---------------------------------------------------------------------------
EFFECTS = {
    "web_shot": 4, "web_explosion": 4, "impact_ring": 6, "dust": 4,
    "sparkles": 4, "stars": 4, "sweat_drop": 2, "question_mark": 2,
    "heart": 3, "music_note": 3, "thinking_bubble": 3, "sleep_bubble": 4,
    "typing_bubble": 3, "loading_bubble": 4, "shadow": 1, "speed_lines": 3,
    "impact_stars": 3, "footprints": 2, "glow": 3, "exclamation": 2,
}


def _effect_frames(name: str) -> list[QImage]:
    c = CX
    frames: list[QImage] = []

    def new() -> QImage:
        img = QImage(BASE, BASE, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        return img

    def ring(img: QImage, r: float, w: float, alpha: int) -> None:
        p = QPainter(img)
        pen = QPen(QColor(235, 240, 248, alpha), w)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(c - r, c - r, r * 2, r * 2))
        p.end()

    if name == "web_shot":
        for k in range(4):
            img = new()
            p = QPainter(img)
            x = 24 + k * 22
            _draw_web_strand(p, 20, c, x, c - 14, ctrl=(30, c - 30))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(235, 240, 248)))
            p.drawEllipse(QRectF(x - 5, c - 19, 10, 10))
            p.end()
            frames.append(img)
    elif name == "web_explosion":
        for k in range(4):
            img = new()
            p = QPainter(img)
            p.setPen(QPen(QColor(232, 238, 246, 230), 2.0, Qt.SolidLine, Qt.RoundCap))
            for j in range(10):
                a = math.radians(j * 36)
                r0 = 10 + k * 8
                r1 = r0 + 16
                p.drawLine(QPointF(c + r0 * math.cos(a), c + r0 * math.sin(a)),
                           QPointF(c + r1 * math.cos(a), c + r1 * math.sin(a)))
            p.end()
            frames.append(img)
    elif name == "impact_ring":
        for k in range(6):
            img = new()
            ring(img, 12 + k * 9, 4.0, max(30, 200 - k * 30))
            frames.append(img)
    elif name == "dust":
        for k in range(4):
            img = new()
            p = QPainter(img)
            p.setPen(Qt.NoPen)
            for j in range(6):
                a = math.radians(j * 60 + k * 20)
                r = 14 + k * 10
                d = 8 - k * 1.4
                sh = QColor(150, 150, 160, max(30, 130 - k * 28))
                p.setBrush(QBrush(sh))
                p.drawEllipse(QRectF(c + r * math.cos(a) - d / 2, c + r * math.sin(a) - d / 2, d, d))
            p.end()
            frames.append(img)
    elif name == "sparkles":
        for k in range(4):
            img = new()
            p = QPainter(img)
            p.setPen(Qt.NoPen)
            for j in range(5):
                a = math.radians(j * 72 + k * 18)
                r = 30
                t = 1.0 - k / 4
                d = 10 * t + 2
                col = QColor(255, 224, 130, int(255 * t))
                p.setBrush(QBrush(col))
                p.drawEllipse(QRectF(c + r * math.cos(a) - d / 2, c + r * math.sin(a) - d / 2, d, d))
            p.end()
            frames.append(img)
    elif name == "stars":
        for k in range(4):
            img = new()
            p = QPainter(img)
            pen = QPen(QColor(255, 214, 90, max(60, 255 - k * 40)), 3.0, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            d = 14 + k * 8
            for j in range(4):
                a = math.radians(j * 90 + 45 + k * 15)
                p.drawLine(QPointF(c + (d - 10) * math.cos(a), c + (d - 10) * math.sin(a)),
                           QPointF(c + d * math.cos(a), c + d * math.sin(a)))
            p.end()
            frames.append(img)
    elif name == "sweat_drop":
        for k in range(2):
            img = new()
            p = QPainter(img)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(150, 200, 255, 235)))
            path = QPainterPath(QPointF(c, 30))
            path.quadTo(QPointF(c + 14, 62), QPointF(c, 74))
            path.quadTo(QPointF(c - 14, 62), QPointF(c, 30))
            p.drawPath(path)
            p.end()
            frames.append(img)
    elif name == "question_mark":
        for k in range(2):
            img = new()
            p = QPainter(img)
            _draw_qmark(p, c, 58, 2.2) if k == 0 else _draw_qmark(p, c, 52, 2.0)
            p.end()
            frames.append(img)
    elif name == "exclamation":
        for k in range(2):
            img = new()
            p = QPainter(img)
            p.setPen(QPen(C["dark"], 9.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(c, 34), QPointF(c, 66))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(C["dark"]))
            p.drawEllipse(QRectF(c - 7, 74, 14, 14))
            p.end()
            frames.append(img)
    elif name == "heart":
        for k in range(3):
            img = new()
            p = QPainter(img)
            s = 0.85 + 0.15 * (k % 2)
            p.save()
            p.translate(c, 56)
            p.scale(s, s)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(255, 90, 110, 235)))
            p.drawEllipse(QRectF(-14, -12, 14, 14))
            p.drawEllipse(QRectF(0, -12, 14, 14))
            path = QPolygonF([QPointF(-15, -3), QPointF(15, -3), QPointF(0, 15)])
            p.drawPolygon(path)
            p.restore()
            p.end()
            frames.append(img)
    elif name == "music_note":
        for k in range(3):
            img = new()
            p = QPainter(img)
            p.setPen(QPen(QColor(70, 70, 90, 230), 4.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(c, 40), QPointF(c, 82))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(70, 70, 90, 230)))
            p.drawEllipse(QRectF(c - 6, 78, 13, 9))
            p.drawEllipse(QRectF(c + 12 - 6 + k * 6, 62, 13, 9))
            p.end()
            frames.append(img)
    elif name in ("thinking_bubble", "sleep_bubble", "typing_bubble", "loading_bubble"):
        count = 4 if name in ("sleep_bubble", "loading_bubble") else 3
        for k in range(count):
            img = new()
            p = QPainter(img)
            if name == "sleep_bubble":
                p.setBrush(QBrush(QColor(255, 255, 255, 235)))
                p.setPen(QPen(QColor(150, 150, 170, 220), 2))
                p.drawRoundedRect(QRectF(c - 34, 26, 68, 44), 12, 12)
                _draw_zzz(p, c - 8, 52)
                p.end()
            else:
                p.setBrush(QBrush(QColor(255, 255, 255, 235)))
                p.setPen(QPen(QColor(150, 150, 170, 220), 2))
                p.drawRoundedRect(QRectF(c - 30, 30, 60, 40), 12, 12)
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(QColor(110, 110, 130, 220)))
                dots = {"thinking_bubble": 3, "typing_bubble": 3, "loading_bubble": 4}[name]
                for j in range(dots):
                    pop = 0.55 + 0.45 * math.sin(k * 1.4 + j * 2.1)
                    d = 5 + 4 * pop if j == k % dots else 5
                    p.drawEllipse(QRectF(c - 16 + j * 12 - d / 2, 50 - d / 2, d, d))
                p.end()
            frames.append(img)
    elif name == "shadow":
        img = new()
        p = QPainter(img)
        p.setPen(Qt.NoPen)
        sh = QColor(20, 20, 30, 110)
        p.setBrush(QBrush(sh))
        p.drawEllipse(QRectF(c - 40, 66, 80, 16))
        p.end()
        frames.append(img)
    elif name == "speed_lines":
        for k in range(3):
            img = new()
            p = QPainter(img)
            pen = QPen(QColor(230, 230, 240, max(60, 200 - k * 50)), 3.0, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            for j in range(6):
                y = 24 + j * 14
                p.drawLine(QPointF(10, y), QPointF(30 + k * 16, y))
            p.end()
            frames.append(img)
    elif name == "impact_stars":
        for k in range(3):
            img = new()
            p = QPainter(img)
            p.setPen(Qt.NoPen)
            for j in range(8):
                a = math.radians(j * 45 + k * 20)
                r = 34 + k * 12
                col = QColor(255, 200, 80, max(60, 220 - k * 60))
                p.setBrush(QBrush(col))
                p.drawEllipse(QRectF(c + r * math.cos(a) - 5, c + r * math.sin(a) - 5, 10, 10))
            p.end()
            frames.append(img)
    elif name == "footprints":
        for k in range(2):
            img = new()
            p = QPainter(img)
            p.setPen(QPen(QColor(120, 125, 140, 170), 5.0, Qt.SolidLine, Qt.RoundCap))
            for j in range(k + 3):
                x = 20 + j * 28
                p.drawEllipse(QRectF(x - 5, c - 6, 10, 6))
            p.end()
            frames.append(img)
    elif name == "glow":
        for k in range(3):
            img = new()
            p = QPainter(img)
            col = QColor(120, 200, 255, 60 + k * 20)
            p.setBrush(QBrush(col))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(c - 44, c - 44, 88, 88))
            p.end()
            frames.append(img)
    return frames


def _export_effects() -> None:
    folder = OUT / "Effects"
    for name in EFFECTS:
        frames = _effect_frames(name)
        cols, rows = _grid_dims(len(frames))
        for size in SIZES:
            sub = folder / name / str(size)
            scaled = [f.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation) for f in frames]
            for i, frame in enumerate(scaled):
                _write_png(frame, sub / f"{name}_{i + 1:03d}.png")
            _write_png(_make_sheet(scaled, size), sub / f"{name}_sheet.png")
        meta = {"name": name, "category": "Effects", "frames": len(frames), "fps": FPS,
                "sizes": {str(s): {"sheet": f"{s}/{name}_sheet.png", "sheet_cols": cols, "sheet_rows": rows} for s in SIZES}}
        (folder / name / f"{name}.json").write_text(json.dumps(meta, indent=2))
        print(f"  Effects/{name}: {len(frames)} frame(s)")


# ---------------------------------------------------------------------------
# Props (single-frame transparent PNGs)
# ---------------------------------------------------------------------------
def _prop_image(name: str) -> QImage:
    img = QImage(BASE, BASE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)

    def body(x, y, w, h, color, radius):
        p.setPen(QPen(C["dark"], 2.5))
        p.setBrush(QBrush(color))
        p.drawRoundedRect(QRectF(x - w / 2, y - h / 2, w, h), radius, radius)

    if name == "coffee_cup":
        body(64, 62, 40, 44, QColor(210, 90, 90), 8)
        p.setPen(QPen(C["dark"], 2.5))
        p.drawArc(QRectF(76, 56, 26, 26), 270 * 16, 180 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(120, 40, 40)))
        p.drawRoundedRect(QRectF(50, 44, 28, 8), 4, 4)
    elif name == "laptop":
        body(64, 44, 88, 58, QColor(70, 70, 80), 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(180, 215, 255)))
        p.drawRoundedRect(QRectF(28, 28, 72, 44), 4, 4)
        p.setPen(QPen(C["dark"], 2.0))
        p.drawLine(QPointF(24, 78), QPointF(104, 78))
        p.drawLine(QPointF(40, 78), QPointF(40, 88))
        p.drawLine(QPointF(88, 78), QPointF(88, 88))
    elif name == "phone":
        body(64, 60, 44, 76, QColor(40, 42, 50), 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(150, 210, 255)))
        p.drawRoundedRect(QRectF(50, 46, 28, 56), 4, 4)
        p.setBrush(QBrush(QColor(200, 200, 210)))
        p.drawEllipse(QRectF(58, 38, 12, 4))
    elif name == "book":
        p.setPen(QPen(C["dark"], 2.5))
        p.setBrush(QBrush(QColor(230, 80, 80)))
        p.drawRoundedRect(QRectF(38, 40, 52, 60), 5, 5)
        p.setBrush(QBrush(QColor(255, 255, 255)))
        p.drawRoundedRect(QRectF(46, 46, 8, 48), 3, 3)
        p.drawLine(QPointF(66, 52), QPointF(80, 52))
        p.drawLine(QPointF(66, 62), QPointF(80, 62))
        p.drawLine(QPointF(66, 72), QPointF(80, 72))
    elif name == "mini_spider":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(C["dark_red"]))
        p.drawEllipse(QRectF(56, 56, 20, 16))
        p.drawEllipse(QRectF(52, 52, 12, 12))
        pen = QPen(C["dark"], 2.0, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        for side in (-1, 1):
            for i in range(4):
                a = math.radians(20 + i * 22) * side
                p.drawLine(QPointF(62, 60), QPointF(62 + side * 28 * math.cos(a), 60 + 22 * math.sin(a)))
        p.drawLine(QPointF(66, 56), QPointF(78, 46))
    elif name == "headphones":
        p.setPen(QPen(C["dark"], 4.0, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(34, 36, 60, 48), 0, 180 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(50, 52, 60)))
        p.drawEllipse(QRectF(30, 62, 16, 22))
        p.drawEllipse(QRectF(82, 62, 16, 22))
    elif name == "magnifying_glass":
        p.setPen(QPen(C["dark"], 5.0))
        p.setBrush(QBrush(QColor(190, 225, 255, 160)))
        p.drawEllipse(QRectF(34, 30, 44, 44))
        p.setPen(QPen(C["dark"], 7.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(72, 68), QPointF(98, 94))
    elif name == "gift_box":
        body(64, 62, 60, 48, QColor(230, 90, 90), 4)
        p.setPen(QPen(C["dark"], 2.5))
        p.setBrush(QBrush(QColor(240, 220, 120)))
        p.drawRoundedRect(QRectF(50, 40, 28, 14), 4, 4)
        p.drawLine(QPointF(34, 62), QPointF(94, 62))
        p.drawLine(QPointF(64, 40), QPointF(64, 88))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(240, 240, 250)))
        p.drawEllipse(QRectF(58, 34, 12, 12))
    elif name == "backpack":
        body(64, 56, 52, 64, QColor(60, 70, 140), 10)
        p.setPen(QPen(C["dark"], 2.0))
        p.drawArc(QRectF(46, 22, 36, 40), 0, 180 * 16)
        p.drawRoundedRect(QRectF(50, 64, 28, 10), 4, 4)
    elif name == "spider_logo":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(C["dark"]))
        p.drawEllipse(QRectF(50, 58, 20, 26))
        p.drawEllipse(QRectF(48, 52, 12, 12))
        pen = QPen(C["dark"], 5.0, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        for side in (-1, 1):
            for i in range(4):
                a = math.radians(15 + i * 25) * side
                p.drawLine(QPointF(58, 62), QPointF(58 + side * 42 * math.cos(a), 62 + 34 * math.sin(a)))
    p.end()
    return img


PROPS = ["coffee_cup", "laptop", "phone", "book", "mini_spider", "headphones",
         "magnifying_glass", "gift_box", "backpack", "spider_logo"]


def _export_props() -> None:
    folder = OUT / "Props"
    for name in PROPS:
        frame = _prop_image(name)
        for size in SIZES:
            sub = folder / name / str(size)
            scaled = frame.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            _write_png(scaled, sub / f"{name}.png")
        meta = {"name": name, "category": "Props", "frames": 1, "fps": FPS,
                "sizes": {str(s): {"file": f"{s}/{name}.png"} for s in SIZES}}
        (folder / name / f"{name}.json").write_text(json.dumps(meta, indent=2))
        print(f"  Props/{name}")


def _export_previews(anims: list[dict]) -> None:
    """Two ways to eyeball the pack without an engine: a static PNG contact
    sheet at the project root, and an HTML page that actually plays every
    animation (open SpiderPet_preview.html in a browser)."""
    # PNG contact sheet: frame 0 of every animation, rows per animation
    rows = len(anims)
    pad = 4
    sheet_w = BASE + pad
    sheet_h = rows * (BASE + pad) + pad
    sheet = QImage(sheet_w, sheet_h, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(QColor(24, 26, 34))
    p = QPainter(sheet)
    for r, anim in enumerate(anims):
        frames128 = render_animation(anim)
        p.drawImage(pad, pad + r * (BASE + pad), frames128[0])
    p.end()
    _write_png(sheet, Path(__file__).resolve().parent.parent.parent / "SpiderPet_preview.png")

    # HTML preview: plays every animation at 128px using the exported frames
    cards = []
    for anim in anims:
        name = anim["name"]
        frames = anim["frames"]
        paths = [f"SpiderPet/{anim['cat']}/{name}/128/{name}_{i + 1:03d}.png" for i in range(frames)]
        cards.append(f"""<div class="card"><h3>{anim['cat']} / {name} <span class=meta>{frames} frames</span></h3>"""
        f"<img class=anim data-srcs=\"{','.join(paths)}\" alt=\"{name}\"></div>")
    html = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>SpiderPet -- preview all animations</title>
<style>
body{background:#17181f;color:#e8eaf0;font-family:Segoe UI,Arial,sans-serif;margin:0;padding:24px}
h1{font-size:20px}h3{margin:0 0 8px;font-size:13px;font-weight:600}
.meta{color:#8a93a6;font-weight:400;margin-left:6px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:14px}
.card{background:#22242e;border:1px solid #2e3140;border-radius:10px;padding:10px;text-align:center}
img.anim{width:128px;height:128px;image-rendering:auto}
</style></head><body>
<h1>SpiderPet -- original chibi spider-hero</h1><p>Every animation plays in a loop. Right-click > Open in new tab to zoom a frame.</p>
<div class="grid">""" + "\n".join(cards) + """</div>
<script>
for (const img of document.querySelectorAll('img.anim')) {
  const srcs = img.dataset.srcs.split(',');
  let i = 0;
  setInterval(() => { img.src = srcs[i]; i = (i + 1) % srcs.length; }, 1000 / 24);
}
</script></body></html>"""
    (OUT.parent / "SpiderPet_preview.html").write_text(html)
    print("  previews: SpiderPet_preview.png + SpiderPet_preview.html")


def _write_readme() -> None:
    total = sum(a["frames"] for a in ANIMATIONS)
    (OUT / "README.md").write_text(
        f"""# SpiderPet -- original chibi spider-hero animation pack

An original, procedurally generated chibi spider-hero (red/blue masked hero
with web effects) -- inspired by classic masked-hero costumes, not any
licensed character.

## Contents

- **{len(ANIMATIONS)} animations, {total} frames** authored at 128x128 and
  exported at 128 / 256 / 512 px. Every animation loops cleanly (last frame
  blends exactly into the first).
- Each animation folder has per-size subfolders (`128/`, `256/`, `512/`):
  - `<animation>_NNN.png` -- individual transparent frames (24 fps)
  - `<animation>_sheet.png` -- a sprite sheet at that resolution
  - `<animation>.json` (at the animation root) -- metadata (frame count,
    fps, sheet grid, per-size layout)
- `Effects/` -- transparent effect PNGs (web shots, dust, bubbles, sparkles,
  shadows, speed lines, ...)
- `Props/` -- transparent props (coffee cup, laptop, mini spider, ...)
- `manifest.json` -- pack summary
- `SpiderPet_preview.png` (project root) -- contact sheet of every
  animation's first frame; `SpiderPet_preview.html` plays them all live.

## Left / right

Walk and run are baked as separate left+right files; nothing needs runtime
mirroring.

## Using it

Any engine (Godot/Unity/Electron/Tauri/custom) can load the JSON, pick the
resolution, and play frames at the recorded fps. For a swinging/hanging
animation, rotate the frame around the web grip point (top-center) if you
want to re-angle the pendulum.

## Regenerating

    python -m nikki.make_spider
"""
    )


def main() -> None:
    export_pack()


if __name__ == "__main__":
    main()
