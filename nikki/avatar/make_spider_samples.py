"""Kawaii spider-hero CONCEPT SAMPLES -- a small set of candidate designs so
you can pick a favorite look before the full SpiderPet pack is generated.

Renders every variant in the same soft round "kawaii blob" style as the
existing Nikki avatars (flat colors, big eyes, tiny boots, stubby arms) --
the style this pipeline draws well -- with the masked-hero identity added
as white lens eyes, web lines on the head, a chest spider emblem, and
gloved/booted accents.

    python -m nikki.make_spider_samples

Writes at the project root:
    spider_samples_contact.png   -- static contact sheet (all variants, 4 poses)
    spider_samples.html          -- animated preview (loops play in a browser)
    spider_samples/<variant>/<pose>/frame_NNN.png   -- individual frames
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

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "spider_samples"
BASE = 128
SCALE = 3  # contact-sheet upscale so cells look crisp

POSES = ["idle", "happy", "web", "hang"]
POSE_FRAMES = {"idle": 8, "happy": 6, "web": 6, "hang": 8}
POSTER = {"idle": 0, "happy": 0, "web": 2, "hang": 2}  # which frame the sheet shows

# One entry per candidate design. body/light/dark = the main-shade triple
# (soft vertical shading, same as the avatars); belly the lighter patch;
# accent = gloves/boots/antenna tips; line = eyes/outline; top = head accent.
VARIANTS = [
    dict(
        name="classic", label="Classic — Red/Blue",
        tag="The classic masked-hero look, straight from the reference palette",
        body="#D42F30", light="#F0675F", dark="#8A1B1B", belly="#FFD9D3",
        accent="#2A5DB0", accent_dark="#1B3E78", line="#2A1616", top="antennae",
    ),
    dict(
        name="midnight", label="Midnight — Navy/Red",
        tag="A stealthy night-hero: deep navy with red pops",
        body="#2A3D7A", light="#4A63B5", dark="#1A2450", belly="#DCE4FA",
        accent="#D42F30", accent_dark="#8A1B1B", line="#141B33", top="tuft",
    ),
    dict(
        name="blackout", label="Blackout — Anti-hero",
        tag="Dark suit, red eyes -- symbiote energy, still cute",
        body="#26262E", light="#4A4A58", dark="#141418", belly="#C9CED6",
        accent="#D42F30", accent_dark="#8A1B1B", line="#0E0E12", top="tuft",
    ),
    dict(
        name="aurora", label="Aurora — Purple/Pink",
        tag="Playful spider-verse pop: purple body, pink accents",
        body="#7A3FB0", light="#A76FDC", dark="#4E2680", belly="#F0E4FC",
        accent="#F06BAF", accent_dark="#C23E8C", line="#2C1646", top="antennae",
    ),
    dict(
        name="mint", label="Mint — Teal/Orange",
        tag="Fresh, friendly sidekick energy",
        body="#1F8A70", light="#5CBF9E", dark="#11594A", belly="#DFF7EF",
        accent="#F5A73C", accent_dark="#D97F1E", line="#0F3029", top="antennae",
    ),
    dict(
        name="sunset", label="Sunset — Orange/Gold",
        tag="Warm hero sunset palette with blue accents",
        body="#E07B2E", light="#F5A85C", dark="#A55216", belly="#FFEAD2",
        accent="#3E5FB0", accent_dark="#2A3F7A", line="#3A250F", top="tuft",
    ),
    dict(
        name="ghost", label="Ghost — White/Ice",
        tag="Clean white hero with ice-blue accents",
        body="#D8DCE4", light="#F2F4F8", dark="#9AA1AD", belly="#FFFFFF",
        accent="#3E5FB0", accent_dark="#2A3F7A", line="#3A3F4A", top="none",
    ),
]

_CHEEK = "#FF9F9F"


# ---------------------------------------------------------------------------
# Drawing helpers (kawaii blob language -- same as make_avatar.py)
# ---------------------------------------------------------------------------
def _arm(p, v, sx, sy, angle_deg, length, width):
    """Stubby capsule arm with a glove cap. rotate(0) points straight up;
    positive angles tilt clockwise (y-down). Returns the glove-center tip."""
    p.save()
    p.translate(sx, sy)
    p.rotate(angle_deg)
    p.setPen(QPen(QColor(v["line"]), 1.6))
    p.setBrush(QBrush(QColor(v["body"])))
    p.drawRoundedRect(QRectF(-width / 2, -length, width, length), width / 2, width / 2)
    gr = width * 0.72
    p.setBrush(QBrush(QColor(v["accent"])))
    p.drawEllipse(QRectF(-gr, -length - gr * 0.55, gr * 2, gr * 2))
    p.restore()
    a = math.radians(angle_deg)
    gl = length + gr * 0.55
    return sx + gl * math.sin(a), sy - gl * math.cos(a)


def _boot(p, v, x, y, w, h):
    p.setPen(QPen(QColor(v["line"]), 1.6))
    p.setBrush(QBrush(QColor(v["accent"])))
    p.drawRoundedRect(QRectF(x - w / 2, y, w, h), h * 0.4, h * 0.4)


def _top_accent(p, v, cx, body_top, w):
    style = v["top"]
    if style == "antennae":
        for s in (-1, 1):
            bx, by = cx + s * w * 0.20, body_top + 3
            tx, ty = bx + s * 7.0, body_top - 11
            path = QPainterPath(QPointF(bx, by))
            path.quadTo(QPointF(bx + s * 3.0, by - 8), QPointF(tx, ty))
            p.setPen(QPen(QColor(v["line"]), 2.2, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(v["accent"])))
            p.drawEllipse(QRectF(tx - 2.6, ty - 2.6, 5.2, 5.2))
    elif style == "tuft":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(v["light"])))
        p.drawEllipse(QRectF(cx - 7, body_top - 9, 5.5, 9))
        p.drawEllipse(QRectF(cx + 1.5, body_top - 11, 6, 10))
        p.drawEllipse(QRectF(cx - 3, body_top - 13, 6.5, 10))


def _web_top(p, v, cx, body_top, w, h):
    """Thin web strands across the top half, radiating from between the eyes."""
    dark = QColor(v["line"])
    dark.setAlpha(150)
    pen = QPen(dark, 1.5, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for ox in (-6, 6):
        p.drawArc(QRectF(cx + ox - w * 0.16, body_top - h * 0.06, w * 0.32, h * 0.24), 200 * 16, 140 * 16)
    p.drawArc(QRectF(cx - w * 0.24, body_top - h * 0.02, w * 0.48, h * 0.20), 190 * 16, 160 * 16)
    for a in (-38, -16, 16, 38):
        rad = math.radians(a)
        r0, r1 = w * 0.20, w * 0.34
        x0 = cx + r0 * math.sin(rad)
        y0 = body_top + h * 0.20 - r0 * math.cos(rad) * 0.55
        x1 = cx + r1 * math.sin(rad)
        y1 = body_top + h * 0.16 - r1 * math.cos(rad) * 0.55
        p.drawLine(QPointF(x0, y0), QPointF(x1, y1))


def _emblem(p, v, cx, y, s=1.0):
    dark = QColor(v["line"])
    p.save()
    p.translate(cx, y)
    p.scale(s, s)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(dark))
    p.drawEllipse(QRectF(-3.0, -1.5, 4.5, 5.0))
    p.drawEllipse(QRectF(1.2, -1.0, 3.2, 3.2))
    pen = QPen(dark, 1.1, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for side in (-1, 1):
        for ax, ay in ((0, -2), (1.1, -3), (2.3, -2.6), (3.1, -0.5)):
            p.drawLine(QPointF(0, 1.5), QPointF(side * ax, -ay))
    p.restore()


def _eyes(p, v, cx, eye_y, style="lens", slant=0.0, look=0.0):
    dark = QColor(v["line"])
    dx = look * 2.5
    for s in (-1, 1):
        x = cx + s * 11.0 + dx
        p.save()
        p.translate(x, eye_y)
        p.rotate(slant * s)
        if style in ("lens", "determined"):
            p.setPen(QPen(dark, 2.0))
            p.setBrush(QBrush(QColor("#FFFFFF")))
            w, h = 15.0, 10.5
            if style == "determined":
                h = 8.5
            p.drawRoundedRect(QRectF(-w / 2, -h / 2, w, h), h * 0.55, h * 0.55)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(255, 255, 255, 150)))
            p.drawEllipse(QRectF(-w / 2 + 1.8, -h / 2 + 1.2, 2.8, 2.0))
            if style == "determined":
                p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawLine(QPointF(-7, -3.2), QPointF(7, -3.2))
        elif style == "happy":
            p.setPen(QPen(dark, 2.6, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(-5.5, -4.5, 11, 7), 0, 180 * 16)
        elif style == "blink":
            p.setPen(QPen(dark, 2.6, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawLine(QPointF(-6, 0), QPointF(6, 0))
        elif style == "half":
            p.setPen(QPen(dark, 2.0))
            p.setBrush(QBrush(QColor("#FFFFFF")))
            p.drawRoundedRect(QRectF(-7.5, -4.0, 15.0, 8.0), 4.0, 4.0)
            p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(-6.5, -2.0), QPointF(6.5, -2.0))
        p.restore()


def _mouth(p, v, cx, my, style):
    dark = QColor(v["line"])
    if style == "smile":
        p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - 5.5, my, 11, 7), 210 * 16, 120 * 16)
    elif style == "o":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dark))
        p.drawEllipse(QRectF(cx - 2.2, my, 4.4, 5.2))
    elif style == "line":
        p.setPen(QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - 4.5, my + 2), QPointF(cx + 4.5, my + 2))


def _strand(p, x1, y1, x2, y2, puff=1.0):
    path = QPainterPath(QPointF(x1, y1))
    path.quadTo(QPointF((x1 + x2) / 2 + 6, (y1 + y2) / 2 + 14), QPointF(x2, y2))
    p.setPen(QPen(QColor(232, 238, 246, 220), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    if puff > 0.1:
        r = 2.5 + 3.5 * puff
        p.setPen(QPen(QColor(190, 200, 215, 200), 1.4))
        p.setBrush(QBrush(QColor(235, 240, 248, 220)))
        p.drawEllipse(QRectF(x2 - r, y2 - r, r * 2, r * 2))
        for k in range(3):
            a = math.radians(60 * k + 30)
            p.drawLine(QPointF(x2, y2), QPointF(x2 + (r + 3) * math.cos(a), y2 + (r + 3) * math.sin(a)))


def _zzz(p, x, y):
    p.setPen(QPen(QColor(90, 100, 130, 230), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    for k, s in enumerate((5.5, 4.0, 2.8)):
        xx = x + k * 4.5
        yy = y - k * 6.5
        p.drawPolyline(QPolygonF([
            QPointF(xx, yy - s), QPointF(xx + s, yy - s),
            QPointF(xx, yy), QPointF(xx + s, yy),
        ]))


# ---------------------------------------------------------------------------
# Character: standing pose
# ---------------------------------------------------------------------------
def _draw_standing(p, v, pose):
    cx = 64.0
    w, h = 54.0, 56.0
    bottom = 122.0
    dy = pose.get("dy", 0.0)
    lean = pose.get("lean", 0.0)
    sx, sy = pose.get("squash", (1.0, 1.0))
    body_top = bottom + dy - h
    body_cx = cx + lean
    line = QColor(v["line"])

    _top_accent(p, v, body_cx, body_top, w)  # behind the body

    _boot(p, v, body_cx - 9, bottom + dy - 2, 11, 8)
    _boot(p, v, body_cx + 9, bottom + dy - 2, 11, 8)

    p.save()
    p.translate(body_cx, bottom + dy - h * 0.5)
    p.scale(sx, sy)
    p.translate(-body_cx, -(bottom + dy - h * 0.5))

    grad = QLinearGradient(0, body_top, 0, body_top + h)
    grad.setColorAt(0.0, QColor(v["light"]))
    grad.setColorAt(1.0, QColor(v["body"]))
    p.setPen(QPen(line, 2.2))
    p.setBrush(QBrush(grad))
    p.drawEllipse(QRectF(body_cx - w / 2, body_top, w, h))
    sh = QColor(v["dark"])
    sh.setAlpha(110)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(sh))
    p.drawEllipse(QRectF(body_cx - w * 0.42, body_top + h * 0.68, w * 0.84, h * 0.38))
    p.setBrush(QBrush(QColor(v["belly"])))
    p.drawEllipse(QRectF(body_cx - w * 0.26, body_top + h * 0.46, w * 0.52, h * 0.36))

    arms = pose.get("arms", "down")
    arm_len, arm_w = w * 0.30, w * 0.15
    shoulder_y = body_top + h * 0.50
    ax_l = body_cx - w * 0.42
    ax_r = body_cx + w * 0.42
    tip_l = _arm(p, v, ax_l, shoulder_y, -140 if arms == "down" else -50, arm_len, arm_w)
    if arms == "web":
        ang = pose.get("web_arm", 62.0)
        tip_r = _arm(p, v, ax_r, shoulder_y, ang, arm_len, arm_w)
    else:
        tip_r = _arm(p, v, ax_r, shoulder_y, 140 if arms == "down" else 50, arm_len, arm_w)

    _web_top(p, v, body_cx, body_top, w, h)
    _emblem(p, v, body_cx, body_top + h * 0.36, 1.05)

    eye_y = body_top + h * 0.44
    _eyes(p, v, body_cx, eye_y, pose.get("eyes", "lens"), pose.get("slant", 0.0), pose.get("look", 0.0))
    cheek = QColor(_CHEEK)
    cheek.setAlpha(150)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(cheek))
    p.drawEllipse(QRectF(body_cx - 21, eye_y + 2, 6, 3.5))
    p.drawEllipse(QRectF(body_cx + 15, eye_y + 2, 6, 3.5))
    _mouth(p, v, body_cx, eye_y + 6, pose.get("mouth", "smile"))

    p.restore()

    if arms == "web":
        tx, ty = tip_r
        _strand(p, tx, ty, 118.0, 6.0, pose.get("web_puff", 1.0))


# ---------------------------------------------------------------------------
# Character: hanging from a web thread (pendulum)
# ---------------------------------------------------------------------------
def _draw_hang(p, v, swing, zzz=False):
    gx, gy = 64.0, 24.0
    p.setPen(QPen(QColor(232, 238, 246, 210), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(gx, gy + 8), QPointF(gx, -4))
    p.save()
    p.translate(gx, gy)
    p.rotate(swing)
    # arms gripping the thread at local (0,0)
    p.setPen(QPen(QColor(v["body"]), 8.0, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(-9, 14), QPointF(-2, 1))
    p.drawLine(QPointF(9, 14), QPointF(2, 1))
    p.setPen(QPen(QColor(v["line"]), 1.6))
    p.setBrush(QBrush(QColor(v["accent"])))
    p.drawEllipse(QRectF(-4, -4, 8, 8))
    # body
    top = 16.0
    grad = QLinearGradient(0, top, 0, top + 48)
    grad.setColorAt(0.0, QColor(v["light"]))
    grad.setColorAt(1.0, QColor(v["body"]))
    p.setPen(QPen(QColor(v["line"]), 2.2))
    p.setBrush(QBrush(grad))
    p.drawEllipse(QRectF(-23, top, 46, 48))
    sh = QColor(v["dark"])
    sh.setAlpha(110)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(sh))
    p.drawEllipse(QRectF(-19, top + 32, 38, 20))
    p.setBrush(QBrush(QColor(v["belly"])))
    p.drawEllipse(QRectF(-12, top + 22, 24, 20))
    _web_top(p, v, 0, top, 46, 48)
    _emblem(p, v, 0, top + 14, 1.0)
    eye_y = top + 21
    _eyes(p, v, 0, eye_y, "half", 0.0)
    cheek = QColor(_CHEEK)
    cheek.setAlpha(150)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(cheek))
    p.drawEllipse(QRectF(-21, eye_y + 2, 6, 3.5))
    p.drawEllipse(QRectF(15, eye_y + 2, 6, 3.5))
    _mouth(p, v, 0, eye_y + 6, "smile")
    for s in (-1, 1):
        _boot(p, v, s * 10 + swing * 0.35, top + 46, 11, 8)
    if zzz:
        _zzz(p, 26, top - 4)
    p.restore()


# ---------------------------------------------------------------------------
# Frame rendering
# ---------------------------------------------------------------------------
def render(v, pose, i):
    n = POSE_FRAMES[pose]
    img = QImage(BASE, BASE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    if pose == "idle":
        t = i / n
        _draw_standing(p, v, {
            "dy": -2.2 * math.sin(math.tau * t),
            "lean": 0.8 * math.cos(math.tau * 2 * t),
            "eyes": "blink" if i in (3, 6) else "lens",
            "mouth": "smile",
        })
    elif pose == "happy":
        t = (i + 0.5) / n  # half-frame offset closes the bounce loop
        _draw_standing(p, v, {
            "dy": -6.0 * math.cos(math.tau * t),
            "squash": (1.0 + 0.05 * math.cos(math.tau * t), 1.0 - 0.06 * math.cos(math.tau * t)),
            "eyes": "happy",
            "mouth": "o" if i % 2 == 0 else "smile",
            "arms": "up",
        })
    elif pose == "web":
        t = (i + 0.5) / n
        _draw_standing(p, v, {
            "dy": -1.0,
            "lean": -4.0,
            "eyes": "determined",
            "mouth": "line",
            "arms": "web",
            "web_arm": 62.0 + 4.0 * math.cos(math.tau * t),
            "web_puff": 0.5 + 0.5 * math.cos(math.tau * 2 * t),
        })
    elif pose == "hang":
        t = (i + 0.5) / n
        _draw_hang(p, v, 13.0 * math.cos(math.tau * t), zzz=(i in (2, 5)))
    p.end()
    return img


# ---------------------------------------------------------------------------
# Contact sheet + HTML preview
# ---------------------------------------------------------------------------
def _contact_sheet():
    cell = BASE * SCALE
    label_w = 430
    pad = 24
    title_h = 150
    rows = len(VARIANTS)
    cols = len(POSES)
    W = pad * 2 + label_w + cols * cell
    H = pad * 2 + title_h + rows * cell
    sheet = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(QColor("#FFFFFF"))
    p = QPainter(sheet)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QColor("#1A1A24"))
    p.setFont(QFont("Segoe UI", 42, QFont.Bold))
    p.drawText(QRectF(pad, 26, W - pad * 2, 72), Qt.AlignLeft | Qt.AlignVCenter, "SpiderPet — kawaii concept samples")
    p.setFont(QFont("Segoe UI", 22))
    p.setPen(QColor("#7A7A8A"))
    p.drawText(QRectF(pad, 102, W - pad * 2, 36), Qt.AlignLeft | Qt.AlignVCenter,
               "Pick a look (1-7) — I'll generate the full animation pack in that style.")
    for r, v in enumerate(VARIANTS):
        y = title_h + r * cell
        p.setFont(QFont("Segoe UI", 25, QFont.Bold))
        p.setPen(QColor("#1A1A24"))
        p.drawText(QRectF(pad, y, label_w - pad, 42), Qt.AlignLeft | Qt.AlignVCenter, f"{r + 1}. {v['label']}")
        p.setFont(QFont("Segoe UI", 17))
        p.setPen(QColor("#7A7A8A"))
        p.drawText(QRectF(pad, y + 48, label_w - pad, 70), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, v["tag"])
        for c, pose in enumerate(POSES):
            frame = render(v, pose, POSTER[pose]).scaled(cell, cell, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawImage(label_w + pad + c * cell, y, frame)
        p.setPen(QColor("#ECECF2"))
        p.drawLine(0, y + cell, W, y + cell)
    p.end()
    return sheet


def _write_html():
    cards = []
    for r, v in enumerate(VARIANTS):
        figures = []
        for pose in POSES:
            frames = json.dumps([f"spider_samples/{v['name']}/{pose}/frame_{i:03d}.png" for i in range(POSE_FRAMES[pose])])
            figures.append(
                f'<figure data-frames=\'{frames}\'><span class="frame"></span>'
                f'<figcaption>{pose.capitalize()}</figcaption></figure>'
            )
        cards.append(
            f'<section class="card"><h2>{r + 1}. {v["label"]}</h2>'
            f'<p class="tag">{v["tag"]}</p><div class="poses">{"".join(figures)}</div></section>'
        )
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>SpiderPet — kawaii concept samples</title>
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
  <h1>SpiderPet — kawaii concept samples</h1>
  <p class="sub">Each variant loops in 4 poses: Idle, Happy, Web-shoot, Hang. Tell me the number you like best.</p>
  {"".join(cards)}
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
    (ROOT / "spider_samples.html").write_text(html, encoding="utf-8")


# ---------------------------------------------------------------------------
# Export + validation
# ---------------------------------------------------------------------------
def _content_pixels(img: QImage) -> int:
    count = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 0:
                count += 1
    return count


def main() -> None:
    QGuiApplication.instance() or QGuiApplication([])
    OUT.mkdir(parents=True, exist_ok=True)
    total = 0
    empty = []
    for v in VARIANTS:
        for pose in POSES:
            d = OUT / v["name"] / pose
            d.mkdir(parents=True, exist_ok=True)
            for i in range(POSE_FRAMES[pose]):
                frame = render(v, pose, i)
                if _content_pixels(frame) == 0:
                    empty.append(f"{v['name']}/{pose}/frame_{i:03d}")
                frame.save(str(d / f"frame_{i:03d}.png"))
                total += 1
    sheet = _contact_sheet()
    sheet.save(str(ROOT / "spider_samples_contact.png"))
    _write_html()
    print(f"wrote {total} sample frames -> {OUT}")
    print(f"contact sheet -> {ROOT / 'spider_samples_contact.png'}")
    print(f"animated preview -> {ROOT / 'spider_samples.html'}")
    if empty:
        print("WARNING: empty frames:", empty)
    else:
        print("all frames non-empty, 128x128 OK")


if __name__ == "__main__":
    main()
