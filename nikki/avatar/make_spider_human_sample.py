"""A/B sample: kawaii blob Classic vs. a HUMAN-SHAPED Spider-Man-style
Classic (red/blue costume), so you can pick the look before the full pack.

    python -m nikki.make_spider_human_sample

Writes at the project root:
    spider_human_sample.png    -- side-by-side contact sheet
    spider_human_sample.html   -- animated preview of both styles
    spider_human_sample/kawaii_classic/<pose>/frame_NNN.png
    spider_human_sample/human_classic/<pose>/frame_NNN.png
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

# Reuse the approved kawaii drawer for comparison row A
from nikki.avatar.make_spider_samples import POSE_FRAMES, POSES, VARIANTS, render as kawaii_render

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "spider_human_sample"
BASE = 128
SCALE = 3

# Classic red/blue palette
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

# Angle convention: 0 = straight down, 90 = right (screen y-down), 180 = up.


def _limb_end(x: float, y: float, ang_deg: float, length: float) -> tuple[float, float]:
    a = math.radians(ang_deg)
    return x + length * math.sin(a), y + length * math.cos(a)


def _capsule(p: QPainter, x1, y1, x2, y2, width: float, color: QColor) -> None:
    """Thick round-capped limb with a comic outline (NOT a thin stick)."""
    p.setPen(QPen(C["dark"], width + 3.0, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _web_strand(p: QPainter, x1, y1, x2, y2, ctrl=None) -> None:
    path = QPainterPath(QPointF(x1, y1))
    if ctrl:
        path.quadTo(QPointF(ctrl[0], ctrl[1]), QPointF(x2, y2))
    else:
        path.lineTo(x2, y2)
    p.setPen(QPen(QColor(232, 238, 246, 220), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


def _emblem(p: QPainter, x: float, y: float, s: float = 1.0) -> None:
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
    grad = QLinearGradient(0, cy - 19, 0, cy + 19)
    grad.setColorAt(0.0, C["light_red"])
    grad.setColorAt(1.0, C["dark_red"])
    p.setPen(QPen(C["dark"], 2.5))
    p.setBrush(QBrush(grad))
    p.drawEllipse(QRectF(cx - 21, cy - 19, 42, 38))
    # web lines across the mask top
    pen = QPen(QColor(20, 20, 26, 150), 1.4, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for ox in (-6, 6):
        p.drawArc(QRectF(cx + ox - 13, cy - 16, 26, 16), 200 * 16, 140 * 16)
    p.drawArc(QRectF(cx - 18, cy - 12, 36, 12), 190 * 16, 160 * 16)
    _eyes(p, cx, cy - 2, pose.get("eyes", "lens"), pose.get("slant", 0.0), pose.get("look", 0.0))
    _mouth(p, cx, cy + 10, pose.get("mouth", "smile"))


def _torso(p: QPainter, cx: float, top: float, height: float) -> None:
    """Hero-suit torso: wider at the shoulders, nipped at the waist."""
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
    # chest webbing
    pen = QPen(QColor(20, 20, 26, 150), 1.4, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(cx - 11, top + 5, 22, 11), 200 * 16, 140 * 16)
    p.drawArc(QRectF(cx - 9, top + 12, 18, 9), 200 * 16, 140 * 16)
    _emblem(p, cx, top + 8, 1.1)


def _arm(p: QPainter, sx: float, sy: float, ang: float, bend: float) -> None:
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


def _qmark(p: QPainter, x: float, y: float, s: float = 1.0) -> None:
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


def _zzz(p: QPainter, x: float, y: float) -> None:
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


def _draw_stand(p: QPainter, pose: dict) -> None:
    dy = pose.get("dy", 0.0)
    dx = pose.get("dx", 0.0)
    lean = pose.get("lean", 0.0)
    sx, sy = pose.get("squash", (1.0, 1.0))
    cx = CX + dx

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

    ll = pose.get("ll", (4.0, -6.0))
    lr = pose.get("lr", (-4.0, 6.0))
    _leg(p, cx - 8, HIP, ll[0], ll[1])
    _leg(p, cx + 8, HIP, lr[0], lr[1])

    p.save()
    p.translate(cx, HIP)
    p.rotate(lean)
    # local coords: (0,0) is the hip; torso sits above it, head above that
    _torso(p, 0, -30, 32)
    _head(p, 0, -50, pose)
    p.restore()

    al = pose.get("al", (10.0, -4.0))
    ar = pose.get("ar", (-10.0, 4.0))
    _arm(p, cx - 15, HIP - 20, al[0], al[1])
    _arm(p, cx + 15, HIP - 20, ar[0], ar[1])

    if pose.get("web", 0):
        hx, hy = _limb_end(cx + 15, HIP - 20, ar[0], UPPER)
        hx, hy = _limb_end(hx, hy, ar[0] + ar[1], FOREARM)
        _web_strand(p, hx, hy, 118.0, 6.0, ctrl=((hx + 118) / 2 + 4, (hy + 6) / 2 + 14))
        puff = pose.get("web_puff", 1.0)
        if puff > 0.1:
            r = 2.5 + 3.5 * puff
            p.setPen(QPen(QColor(190, 200, 215, 200), 1.4))
            p.setBrush(QBrush(QColor(235, 240, 248, 220)))
            p.drawEllipse(QRectF(118 - r, 6 - r, r * 2, r * 2))

    if pose.get("qmark", 0):
        _qmark(p, cx + 30, HIP - 72, 1.1)
    p.restore()


def _draw_hang(p: QPainter, pose: dict) -> None:
    gx, gy = CX, 26.0
    swing = pose.get("hang", 0.0)
    p.setPen(QPen(QColor(232, 238, 246, 210), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(gx, gy + 6), QPointF(gx, -4))
    p.save()
    p.translate(gx, gy)
    p.rotate(swing)
    # arms gripping the thread at local (0,0)
    for s in (-1, 1):
        _capsule(p, s * 10, 12, s * 3, 1, 8.0, C["blue"])
        p.setPen(QPen(C["dark"], 2.0))
        p.setBrush(QBrush(C["red"]))
        p.drawEllipse(QRectF(s * 3 - 4, 1 - 4, 8, 8))
    _torso(p, 0, 24, 30)
    _head(p, 0, 6, pose)
    _leg(p, -7, 54, 14, -20)
    _leg(p, 7, 54, 166, 20)
    if pose.get("zzz", 0):
        _zzz(p, 30, 8)
    p.restore()


def render_human(pose: str, i: int) -> QImage:
    n = POSE_FRAMES[pose]
    img = QImage(BASE, BASE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    if pose == "idle":
        t = i / n
        _draw_stand(p, {
            "dy": -1.8 * math.sin(math.tau * t),
            "lean": 1.0 * math.cos(math.tau * 2 * t),
            "al": (8, -4), "ar": (-8, 4), "ll": (4, -6), "lr": (-4, 6),
            "eyes": "blink" if i in (3, 6) else "lens",
            "mouth": "smile",
        })
    elif pose == "happy":
        t = (i + 0.5) / n
        _draw_stand(p, {
            "dy": -5.0 * math.cos(math.tau * t),
            "squash": (1.0 + 0.04 * math.cos(math.tau * t), 1.0 - 0.05 * math.cos(math.tau * t)),
            "al": (220, 20), "ar": (140, -20),
            "ll": (6, -14), "lr": (-6, 14),
            "eyes": "happy", "mouth": "o" if i % 2 == 0 else "grin",
        })
    elif pose == "web":
        t = (i + 0.5) / n
        _draw_stand(p, {
            "dy": -1.0, "lean": -4.0,
            "al": (8, -4), "ar": (72, -15), "ll": (6, -6), "lr": (-6, 6),
            "eyes": "determined", "mouth": "line",
            "web": 1, "web_puff": 0.5 + 0.5 * math.cos(math.tau * 2 * t),
        })
    elif pose == "hang":
        t = (i + 0.5) / n
        _draw_hang(p, {"hang": 12.0 * math.cos(math.tau * t), "eyes": "lens", "mouth": "line"})
    p.end()
    return img


def _content_pixels(img: QImage) -> int:
    count = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 0:
                count += 1
    return count


def _contact_sheet() -> QImage:
    cell = BASE * SCALE
    pad = 24
    rows = 2
    cols = len(POSES)
    label_w = 520
    title_h = 150
    W = pad * 2 + label_w + cols * cell
    H = pad * 2 + title_h + rows * cell
    sheet = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(QColor("#FFFFFF"))
    p = QPainter(sheet)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QColor("#1A1A24"))
    p.setFont(QFont("Segoe UI", 40, QFont.Bold))
    p.drawText(QRectF(pad, 24, W - pad * 2, 70), Qt.AlignLeft | Qt.AlignVCenter,
               "SpiderPet — A/B style choice (red & blue)")
    p.setFont(QFont("Segoe UI", 21))
    p.setPen(QColor("#7A7A8A"))
    p.drawText(QRectF(pad, 100, W - pad * 2, 34), Qt.AlignLeft | Qt.AlignVCenter,
               "Pick A (kawaii blob) or B (human Spider-Man style) — the full pack will be built in that look.")

    def row(r, label, tag, renderer, pose_idx):
        y = title_h + r * cell
        p.setFont(QFont("Segoe UI", 26, QFont.Bold))
        p.setPen(QColor("#1A1A24"))
        p.drawText(QRectF(pad, y, label_w - pad, 42), Qt.AlignLeft | Qt.AlignVCenter, label)
        p.setFont(QFont("Segoe UI", 17))
        p.setPen(QColor("#7A7A8A"))
        p.drawText(QRectF(pad, y + 48, label_w - pad, 90), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, tag)
        for c, pose in enumerate(POSES):
            frame = renderer(pose, pose_idx[pose]).scaled(cell, cell, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawImage(label_w + pad + c * cell, y, frame)
        p.setPen(QColor("#ECECF2"))
        p.drawLine(0, y + cell, W, y + cell)

    kawaii = VARIANTS[0]
    row(0, "A. Kawaii Classic (blob)", "The soft round style you saw in the 7 samples — cute, proven, animates smoothly.", lambda pose, i: kawaii_render(kawaii, pose, i), {"idle": 0, "happy": 0, "web": 2, "hang": 2})
    row(1, "B. Human Classic (Spider-Man)", "A human-shaped chibi hero: red/blue suit, mask with white lenses, real arms & legs, chest emblem.", render_human, {"idle": 0, "happy": 0, "web": 2, "hang": 2})
    p.end()
    return sheet


def _write_html() -> None:
    def card(style, label, tag, renderer):
        figures = []
        for pose in POSES:
            frames = json.dumps([f"spider_human_sample/{style}/{pose}/frame_{i:03d}.png" for i in range(POSE_FRAMES[pose])])
            figures.append(
                f"<figure data-frames='{frames}'><span class=\"frame\"></span>"
                f"<figcaption>{pose.capitalize()}</figcaption></figure>"
            )
        return (f"<section class=\"card\"><h2>{label}</h2><p class=\"tag\">{tag}</p>"
                f"<div class=\"poses\">{''.join(figures)}</div></section>")

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>SpiderPet — A/B style choice</title>
<style>
  body {{ margin: 0; padding: 32px; background: #f4f4f8; color: #1a1a24;
         font-family: "Segoe UI", system-ui, sans-serif; }}
  h1 {{ margin: 0 0 4px; font-size: 28px; }}
  .sub {{ color: #7a7a8a; margin: 0 0 28px; }}
  .card {{ background: #fff; border-radius: 14px; padding: 20px 24px;
          margin-bottom: 20px; box-shadow: 0 2px 10px rgba(20,20,40,.06); }}
  .card h2 {{ margin: 0 0 2px; font-size: 20px; }}
  .card .tag {{ color: #7a7a8a; margin: 0 0 14px; font-size: 14px; }}
  .poses {{ display: flex; gap: 18px; flex-wrap: wrap; }}
  figure {{ margin: 0; text-align: center; }}
  .frame {{ display: block; width: 220px; height: 220px; background:
           repeating-conic-gradient(#f0f0f5 0 25%, #ffffff 0 50%) 0 0/20px 20px;
           border-radius: 10px; border: 1px solid #ececf2; }}
  .frame img {{ width: 200px; height: 200px; object-fit: contain;
                image-rendering: pixelated; margin: 10px; }}
  figcaption {{ margin-top: 6px; font-size: 13px; color: #7a7a8a; }}
</style>
</head>
<body>
  <h1>SpiderPet — A/B style choice (red &amp; blue)</h1>
  <p class="sub">Both loop in 4 poses: Idle, Happy, Web-shoot, Hang. Tell me A or B.</p>
  {card("kawaii_classic", "A. Kawaii Classic (blob)", "The soft round style from the 7 samples — cute and proven.", lambda pose, i: kawaii_render(VARIANTS[0], pose, i))}
  {card("human_classic", "B. Human Classic (Spider-Man)", "Human-shaped chibi hero: red/blue suit, white-lens mask, real arms & legs, chest emblem.", render_human)}
<script>
  document.querySelectorAll('figure[data-frames]').forEach(function (fig) {{
    var frames = JSON.parse(fig.getAttribute('data-frames'));
    var img = new Image();
    var holder = fig.querySelector('.frame');
    var i = 0;
    img.onload = function () {{
      holder.appendChild(img);
      setInterval(function () {{
        i = (i + 1) % frames.length;
        img.src = frames[i];
      }}, 120);
    }};
    img.src = frames[0];
  }});
</script>
</body>
</html>"""
    (ROOT / "spider_human_sample.html").write_text(html, encoding="utf-8")


def main() -> None:
    QGuiApplication.instance() or QGuiApplication([])
    OUT.mkdir(parents=True, exist_ok=True)
    empty = []
    total = 0
    for style, renderer in (("kawaii_classic", lambda pose, i: kawaii_render(VARIANTS[0], pose, i)),
                            ("human_classic", render_human)):
        for pose in POSES:
            d = OUT / style / pose
            d.mkdir(parents=True, exist_ok=True)
            for i in range(POSE_FRAMES[pose]):
                frame = renderer(pose, i)
                if _content_pixels(frame) == 0:
                    empty.append(f"{style}/{pose}/frame_{i:03d}")
                frame.save(str(d / f"frame_{i:03d}.png"))
                total += 1
    sheet = _contact_sheet()
    sheet.save(str(ROOT / "spider_human_sample.png"))
    _write_html()
    print(f"wrote {total} frames -> {OUT}")
    print(f"contact sheet -> {ROOT / 'spider_human_sample.png'}")
    print(f"animated preview -> {ROOT / 'spider_human_sample.html'}")
    if empty:
        print("WARNING: empty frames:", empty)
    else:
        print("all frames non-empty, 128x128 OK")


if __name__ == "__main__":
    main()
