"""Procedural avatar generator -- draws brand-new pet characters as full
sprite sheets matching the format sprites.py loads (individual 96x104 PNG
frames, one per cell, plus a manifest.json with the same fields as the
built-in sheet).

Run it to (re)generate the shipped skins into assets/skins/:

    python -m nikki.avatar.make_avatar

Each character is a soft kawaii blob -- same design language as the original
hand-drawn Nikki (flat colors, no outlines, big eyes, blush cheeks, tiny
feet) -- with a per-species flavor: milo is a teal cat with ears + a swishing
tail, coco a mint bunny with long ears, pip an orange chick with a beak and
wings. All share the exact same action-row layout as the built-in sheet, so
no animation code needs to know which avatar is showing -- the row counts are
richer than the built-in sheet (more frames per pose = smoother motion) and
there are four poses the original doesn't have at all:

    row 0  = idle (12)          idle breathing bob, 2 blinks, tail/ear sway
    row 1  = walk right (12)    smooth 6-step cycle (sine foot/body motion)
    row 2  = walk left (12)     mirror of row 1 (pixel-exact, FastTransformation)
    row 3  = turn (8)           smooth squash-and-glance in, then out
    row 4  = sit (8)            the sit-DOWN motion (held sitting = last frame)
    rows 5+6 = sleep (8+8)      deep slow breathing, drifting 'z's
    row 7  = bow (8)            smooth sink-and-compress, ears angle forward
    row 8  = dance (8)          bounce + side sway + arms up (music reaction)
    row 9  = cheer (6)          jump with arms up (game-win celebration)
    row 10 = wave (6)           one arm waving, happy face (farewell/greeting)
    row 11 = grumpy (6)         slumped, half-lidded, frowning (grumpy mood)
    row 12 = sad (8)            slow droop, single teardrop (ignored reaction)
    row 13 = thank_you (6)      grateful nod, hands clasped at chest (praise)
    row 14 = tease (6)          playful wink + head tilt (mischievous chase-catch)
    row 15 = apology (8)        soft sad bow (grumpy-after-teased resolving)
    row 16 = stretch (8)        reach up, back arch, one clean peak (idle antic)
    row 17 = happy (8)          bigger bounce, wiggly ears, joyful eye-squint
    row 18 = curious (8)        head tilt + hold, peering, neutral mouth
    row 19 = playful (8)        zippy side-to-side sway with a mid-loop wink
    row 20 = silly (8)          wobbly tilt, alternating wink/'o' mouth, flailing arms
    row 21 = nervous (8)        quick tiny shivers, shifty half-eyes, self-hug arms
    row 22 = proud (8)          puffed chest, chin/ears up, confident squint
    row 23 = grateful (8)       gentle nod, hands clasped at chest
    row 24 = shocked (8)        periodic startle jolt, wide 'o' mouth throughout

Rows 12-16 (Character 2.0 Phase 12 gap-fill, see ANIMATION_ART_SPEC.md) are
one-shot gestures, same shape as turn/sit/bow/cheer -- not loop-closed.
They're new poses on the PROCEDURAL skins only: the built-in hand-drawn
sheet still lacks them (that half genuinely needs an artist, per the spec
doc), so sprites.SAD/THANK_YOU/TEASE/APOLOGY/STRETCH resolve empty there
and every call site already falls back accordingly.

Rows 17-24 close the mood/animation mismatch moods.BASE_CLIP had before:
eight of the twelve moods (happy, curious, playful, silly, nervous, proud,
grateful, shocked) used to all collapse onto the same plain idle pose,
since only sleepy/excited/grumpy had a dedicated clip. Each of these eight
now gets its own continuous, loop-closed ambient pose (same col/(N-1)
closure convention as row 0's idle, not the walk row's half-frame
offset), so BASE_CLIP can point every mood at genuinely distinct art
instead of a shared fallback. Same "procedural skins only" contract as
rows 8-16: the built-in hand-drawn "nikki" sheet (assets/sprites/) is
intentionally NOT regenerated from this file -- an earlier pass here did
replace it with a procedural character and that was wrong (it changed the
built-in avatar's actual identity, not just its mood coverage), so it's
been restored to the original hand-drawn art. sprites.HAPPY..SHOCKED
resolve empty on "nikki" and ui_animation.py's _sync_action falls back to
plain idle there, same fallback contract as GRUMPY/SAD/etc. always had --
the runtime mood-mouth overlay (ui_animation.py's _draw_mood_mouth) is
what actually carries mood on the built-in sheet instead.

Arms are drawn as stubby capsules off the body's sides for cat/bunny; the
chick keeps its wings. Every new pose is fully parameterized -- add a
character by appending a config to CHARACTERS and re-running.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPolygonF,
    QTransform,
)

from nikki.core.config import PROJECT_ROOT

FRAME_W, FRAME_H = 96, 104  # must match sprites.FRAME_SIZE -- the loader sizes the widget off this
SKINS_DIR = PROJECT_ROOT / "nikki" / "assets" / "skins"

# Number of frames per action row. Rows 0-7 keep the same *meaning* as the
# built-in sheet (sprites.py maps them the same way); rows 8-11 are new poses
# sprites.py exposes as DANCE/CHEER/WAVE/GRUMPY.
ROW_LAYOUT = {
    0: 12, 1: 12, 2: 12, 3: 8, 4: 8, 5: 8, 6: 8, 7: 8, 8: 8, 9: 6, 10: 6, 11: 6,
    12: 8, 13: 6, 14: 6, 15: 8, 16: 8,  # Phase 12 gap-fill: sad/thank_you/tease/apology/stretch
    17: 8, 18: 8, 19: 8, 20: 8, 21: 8, 22: 8, 23: 8, 24: 8,  # mood-idle poses (happy..shocked)
}


@dataclass(frozen=True)
class Character:
    """One avatar's color palette + species features. body/light/dark are the
    main-shade triple (light on top, dark shadow at the bottom -- the same
    soft vertical shading the original hand-drawn frames have); belly is the
    lighter patch; cheek the blush pink; dark_line the eyes/feet/mouth."""

    name: str
    body: str
    light: str
    dark: str
    belly: str
    cheek: str
    dark_line: str
    ears: str  # "cat" | "bunny" | "chick" | "none"
    tail: str  # "cat" | "bunny" | "none"
    beak: bool = False


CHARACTERS: dict[str, Character] = {
    "milo": Character(
        name="milo", body="#4FB8C4", light="#9FE0E6", dark="#2C7A85",
        belly="#E8F9FA", cheek="#FF9F9F", dark_line="#33403F",
        ears="cat", tail="cat",
    ),
    "coco": Character(
        name="coco", body="#8AC77F", light="#C9E8B8", dark="#5A9A52",
        belly="#F2FAE6", cheek="#FFA8B0", dark_line="#34402F",
        ears="bunny", tail="bunny",
    ),
    "pip": Character(
        name="pip", body="#F5A73C", light="#FFD08E", dark="#D97F1E",
        belly="#FFEECB", cheek="#FF9F9F", dark_line="#43321E",
        ears="chick", tail="none", beak=True,
    ),
}


def _foot(p: QPainter, x: float, y: float, w: float, h: float) -> None:
    p.drawRoundedRect(QRectF(x - w / 2, y, w, h), h * 0.4, h * 0.4)


def _ear_triangle(p: QPainter, ch: Character, bx: float, by: float, ew: float, eh: float, tilt: float) -> None:
    p.save()
    p.translate(bx, by)
    p.rotate(math.degrees(tilt))
    p.setBrush(QBrush(QColor(ch.light)))
    p.setPen(Qt.NoPen)
    p.drawPolygon(QPolygonF([QPointF(-ew * 0.5, 0), QPointF(ew * 0.5, 0), QPointF(0, -eh)]))
    inner = QColor(ch.cheek)
    inner.setAlpha(170)
    p.setBrush(QBrush(inner))
    p.drawPolygon(QPolygonF([QPointF(-ew * 0.22, -1), QPointF(ew * 0.22, -1), QPointF(0, -eh * 0.55)]))
    p.restore()


def _ear_bunny(p: QPainter, ch: Character, bx: float, by: float, ew: float, eh: float, tilt: float) -> None:
    p.save()
    p.translate(bx, by)
    p.rotate(math.degrees(tilt))
    p.setBrush(QBrush(QColor(ch.light)))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(-ew * 0.5, -eh, ew, eh), ew * 0.4, ew * 0.4)
    inner = QColor(255, 195, 200, 190)
    p.setBrush(QBrush(inner))
    p.drawRoundedRect(QRectF(-ew * 0.26, -eh * 0.92, ew * 0.52, eh * 0.78), ew * 0.2, ew * 0.2)
    p.restore()


def _tuft(p: QPainter, ch: Character, cx: float, top: float) -> None:
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(ch.light)))
    p.drawEllipse(QRectF(cx - 6, top - 8, 5, 8))
    p.drawEllipse(QRectF(cx + 1, top - 10, 5, 8))
    p.drawEllipse(QRectF(cx - 2.5, top - 12, 6, 9))


def _draw_arm(p: QPainter, color: QColor, sx: float, sy: float, angle_deg: float, length: float, width: float) -> None:
    """A stubby capsule arm, drawn from its shoulder point. rotate(0) points
    straight up; positive angles tilt clockwise (y-down screen coords)."""
    p.save()
    p.translate(sx, sy)
    p.rotate(angle_deg)
    p.setBrush(QBrush(color))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(-width / 2, -length, width, length), width / 2, width / 2)
    p.restore()


def _draw_arms(
    p: QPainter, ch: Character, body_cx: float, shoulder_y: float, w: float,
    arms: str, wave_phase: float,
) -> None:
    """Cat/bunny get stubby arms; the chick keeps its wings instead."""
    if ch.ears not in ("cat", "bunny"):
        return
    color = QColor(ch.light)
    length, width = w * 0.30, w * 0.15
    sx, sy = body_cx - w * 0.42, shoulder_y
    sx2 = body_cx + w * 0.42
    if arms == "up":
        _draw_arm(p, color, sx, sy, -50, length, width)
        _draw_arm(p, color, sx2, sy, 50, length, width)
    elif arms == "down":
        _draw_arm(p, color, sx, sy, -140, length, width)
        _draw_arm(p, color, sx2, sy, 140, length, width)
    elif arms == "sulk":
        # Hanging straight down at the sides reads as dejected (paired with
        # the slumped body + frown); a wider outward angle reads as arms
        # akimbo instead.
        _draw_arm(p, color, sx, sy, -180, length, width)
        _draw_arm(p, color, sx2, sy, 180, length, width)
    elif arms == "wave":
        _draw_arm(p, color, sx, sy, -140, length, width)
        # The waving arm sweeps between a raised wave and a lower pump; cos
        # (not sin) keeps the sweep closed at the loop boundary.
        sweep = 30 + 60 * (0.5 + 0.5 * math.cos(math.tau * wave_phase))
        _draw_arm(p, color, sx2, sy, sweep, length, width)
    elif arms == "clasped":
        # Phase 12 gap-fill (thank_you): both arms angled inward, meeting
        # low at the chest -- a grateful pose, distinct from "up"'s
        # outward-diverging reach and "down"'s resting angle.
        _draw_arm(p, color, sx, sy, 70, length, width)
        _draw_arm(p, color, sx2, sy, -70, length, width)


def _draw_eye(p: QPainter, dark: QColor, ex: float, eye_y: float, shape: str) -> None:
    """One eye at (ex, eye_y). Split out of _draw_character so "wink" (Phase
    12 gap-fill) can draw a different shape per side -- every other `eyes`
    value still draws the same shape on both eyes, calling this twice."""
    if shape == "open":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dark))
        p.drawEllipse(QRectF(ex - 3.5, eye_y - 4.5, 7, 9))
        p.setBrush(QBrush(QColor(255, 255, 255, 235)))
        p.drawEllipse(QRectF(ex - 1.5, eye_y - 3.0, 2.6, 2.6))
    elif shape == "blink":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dark))
        p.drawRoundedRect(QRectF(ex - 4.0, eye_y - 1.2, 8, 2.4), 1.2, 1.2)
    elif shape == "half":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dark))
        p.drawEllipse(QRectF(ex - 3.5, eye_y - 2.0, 7, 4))
    elif shape in ("sleepy", "happy"):
        # Closed happy arcs: used for sleep and for the cheer's ^ ^ eyes.
        pen = QPen(dark, 2.6, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(ex - 5.0, eye_y - 3.0, 10, 6), 0, 180 * 16)


def _draw_character(
    p: QPainter,
    ch: Character,
    cx: float,
    bottom: float,
    w: float,
    h: float,
    dy: float,
    lean: float,
    eyes: str,
    mouth: str | None,
    feet: str,
    ear_tilt: float,
    tail_sway: float,
    zzz: int,
    arms: str = "down",
    wave_phase: float = 0.0,
    tilt_deg: float = 0.0,
    foot_off_l: float = 0.0,
    foot_off_r: float = 0.0,
    foot_lift_l: float = 0.0,
    foot_lift_r: float = 0.0,
    tear: bool = False,
) -> None:
    body_top = bottom + dy - h
    body_cx = cx + lean
    body = QColor(ch.body)

    # Tail draws first so it sits behind the body.
    if ch.tail == "cat":
        p.save()
        p.translate(body_cx + w * 0.44, bottom + dy - h * 0.14)
        p.rotate(-25 + 30 * math.sin(tail_sway * 2))
        p.setBrush(QBrush(body))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(-w * 0.03, -h * 0.13, w * 0.20, h * 0.24))
        p.restore()
    elif ch.tail == "bunny":
        p.save()
        p.translate(body_cx - w * 0.44, bottom + dy - h * 0.16)
        p.setBrush(QBrush(QColor(ch.light)))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(-w * 0.06, -h * 0.09, w * 0.13, h * 0.20))
        p.restore()

    # Feet (behind the body). "tucked" = no feet (sit/bow); otherwise the
    # two feet ride on per-foot offsets so the walk cycle can place each one
    # independently (smooth sine motion instead of two discrete poses).
    if feet != "tucked":
        foot_col = QColor(ch.dark_line)
        p.setBrush(QBrush(foot_col))
        p.setPen(Qt.NoPen)
        fw, fh = 11.0, 8.0
        fy = bottom + dy - 2
        _foot(p, body_cx - 8 + foot_off_l, fy - foot_lift_l, fw, fh)
        _foot(p, body_cx + 8 + foot_off_r, fy - foot_lift_r, fw, fh)

    # Everything above the feet shares the body's (optional) tilt -- grumpy
    # slumps the whole upper body instead of just the head.
    p.save()
    if tilt_deg:
        p.translate(body_cx, bottom + dy - h * 0.5)
        p.rotate(tilt_deg)
        p.translate(-body_cx, -(bottom + dy - h * 0.5))

    # Body with soft top-to-bottom shading (matches the original's gradient).
    grad = QLinearGradient(0, body_top, 0, body_top + h)
    grad.setColorAt(0.0, QColor(ch.light))
    grad.setColorAt(1.0, body)
    p.setBrush(QBrush(grad))
    p.drawEllipse(QRectF(body_cx - w / 2, body_top, w, h))
    # Dark crescent at the bottom for depth, then the belly patch over it.
    sh = QColor(ch.dark)
    sh.setAlpha(110)
    p.setBrush(QBrush(sh))
    p.drawEllipse(QRectF(body_cx - w * 0.42, body_top + h * 0.70, w * 0.84, h * 0.36))
    p.setBrush(QBrush(QColor(ch.belly)))
    p.drawEllipse(QRectF(body_cx - w * 0.28, body_top + h * 0.42, w * 0.56, h * 0.40))

    # Arms (cat/bunny only) -- behind the ears/face but over the body.
    _draw_arms(p, ch, body_cx, body_top + h * 0.48, w, arms, wave_phase)

    # Ears / tuft.
    if ch.ears == "cat":
        _ear_triangle(p, ch, body_cx - w * 0.16, body_top + 2, w * 0.17, h * 0.30, ear_tilt)
        _ear_triangle(p, ch, body_cx + w * 0.16, body_top + 2, w * 0.17, h * 0.30, -ear_tilt)
    elif ch.ears == "bunny":
        _ear_bunny(p, ch, body_cx - w * 0.16, body_top + 2, w * 0.13, h * 0.48, ear_tilt)
        _ear_bunny(p, ch, body_cx + w * 0.16, body_top + 2, w * 0.13, h * 0.48, -ear_tilt)
    elif ch.ears == "chick":
        _tuft(p, ch, body_cx, body_top + 2)

    # Face.
    eye_y = body_top + h * 0.44
    ex_l, ex_r = body_cx - 11.0, body_cx + 11.0
    dark = QColor(ch.dark_line)
    p.setPen(Qt.NoPen)
    if eyes == "wink":
        # Phase 12 gap-fill (tease): asymmetric -- one eye open, one closed
        # -- unlike every other `eyes` value, which draws the same shape on
        # both sides.
        _draw_eye(p, dark, ex_l, eye_y, "open")
        _draw_eye(p, dark, ex_r, eye_y, "blink")
    else:
        _draw_eye(p, dark, ex_l, eye_y, eyes)
        _draw_eye(p, dark, ex_r, eye_y, eyes)

    # Cheeks.
    cheek = QColor(ch.cheek)
    cheek.setAlpha(150)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(cheek))
    p.drawEllipse(QRectF(ex_l - 10.0, eye_y + 2.5, 6, 3.5))
    p.drawEllipse(QRectF(ex_r + 4.0, eye_y + 2.5, 6, 3.5))

    # Mouth.
    if mouth == "smile":
        pen = QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(body_cx - 5.5, eye_y + 5.0, 11, 7), 210 * 16, 120 * 16)
    elif mouth == "frown":
        pen = QPen(dark, 2.2, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(body_cx - 5.5, eye_y + 5.0, 11, 7), 30 * 16, 120 * 16)
    elif mouth == "o":
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(dark))
        p.drawEllipse(QRectF(body_cx - 2.2, eye_y + 5.5, 4.4, 5.2))

    # Phase 12 gap-fill (sad): a single teardrop under the left eye.
    if tear:
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(120, 170, 220, 200)))
        p.drawEllipse(QRectF(ex_l - 2.0, eye_y + 6.0, 4.0, 6.0))

    # Chick beak + wings.
    if ch.beak:
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(243, 132, 43)))
        p.drawPolygon(QPolygonF([
            QPointF(body_cx - 3.5, eye_y + 4.0),
            QPointF(body_cx + 3.5, eye_y + 4.0),
            QPointF(body_cx, eye_y + 9.5),
        ]))
        p.setBrush(QBrush(QColor(ch.light)))
        p.drawEllipse(QRectF(body_cx - w * 0.56, body_top + h * 0.52, w * 0.15, h * 0.26))
        p.drawEllipse(QRectF(body_cx + w * 0.41, body_top + h * 0.52, w * 0.15, h * 0.26))

    # Floating 'z's while asleep.
    if zzz:
        zcol = QColor(70, 70, 95, 210)
        zpen = QPen(zcol, 2, Qt.SolidLine, Qt.RoundCap)
        p.setPen(zpen)
        p.setBrush(Qt.NoBrush)
        for k in range(3):
            size = 4.5 + k * 2.0
            x = body_cx + w * 0.52 + 4 - k * 4
            y = body_top - 8 - k * 6 - zzz * 2
            p.drawPolyline(QPolygonF([
                QPointF(x, y),
                QPointF(x + size, y),
                QPointF(x, y + size),
                QPointF(x + size, y + size),
            ]))

    p.restore()


def _render_frame(ch: Character, row: int, col: int) -> QImage:
    img = QImage(FRAME_W, FRAME_H, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)

    cx = 48.0
    w, h = 54.0, 56.0
    bottom = 94.0
    dy, lean = 0.0, 0.0
    eyes, mouth = "open", "smile"
    feet, ear_tilt, tail_sway, zzz = "auto", 0.0, 0.0, 0
    arms, wave_phase, tilt_deg = "down", 0.0, 0.0
    foot_off_l = foot_off_r = foot_lift_l = foot_lift_r = 0.0
    tear = False

    if row == 0:  # idle -- full breathing cycle, 2 blinks, tail/ear sway
        t = col / (ROW_LAYOUT[0] - 1)
        dy = -2.5 * math.sin(math.tau * t)
        tail_sway = 0.5 * math.sin(math.tau * t)
        ear_tilt = 0.05 * math.sin(math.tau * 2 * t)
        if col in (3, 9):
            eyes = "blink"
        # No baked mouth: idle/walk/the held sit pose are the "mood-neutral"
        # actions ui_animation.py's _draw_mood_mouth overlays live (moods.py
        # BASE_CLIP only swaps the *resting* clip per mood -- these shared
        # poses need their mouth supplied at paint time instead, or the
        # overlay would double up with whatever's baked in here).
        mouth = None
    elif row in (1, 2):  # walk -- smooth closed sine step cycle, one blink
        # LOOP CLOSURE: the looping rows sample at a half-frame offset
        # t=(col+0.5)/N and use even function forms (cos, |cos|, 0.5-0.5*cos)
        # so frame N-1 blends exactly into frame 0. A raw sin() sampled at
        # col/N starts at 0 and ends off-cycle -- frame N-1 != frame 0 --
        # which reads as a visible hitch every loop.
        t = (col + 0.5) / ROW_LAYOUT[1]
        foot_off_r = 8.0 * math.cos(math.tau * t)
        foot_off_l = -8.0 * math.cos(math.tau * t)
        foot_lift_r = 2.5 * (0.5 - 0.5 * math.cos(math.tau * t))
        foot_lift_l = 2.5 * (0.5 + 0.5 * math.cos(math.tau * t))
        dy = -2.0 * abs(math.cos(math.tau * t))
        lean = 1.5
        tail_sway = 0.4 * math.cos(math.tau * t)
        if col == 7:
            eyes = "blink"
        mouth = None  # see row 0's comment -- overlaid live instead
    elif row == 3:  # turn -- squash down to a sliver and back, glancing aside
        t = col / (ROW_LAYOUT[3] - 1)
        scale = 1.0 - 0.55 * math.sin(math.pi * t)
        w *= scale
        h *= scale
        lean = 2.5 * math.sin(math.pi * t)
        if scale < 0.8:
            eyes = "half"
    elif row == 4:  # sit -- the sit-DOWN motion (held sitting = last frame)
        prog = col / (ROW_LAYOUT[4] - 1)
        w = 54.0 + (62.0 - 54.0) * prog
        h = 56.0 - (56.0 - 42.0) * prog
        bottom = 94.0 + (96.0 - 94.0) * prog
        dy = -1.5 * math.sin(math.pi * prog)
        feet = "tucked" if prog > 0.6 else "auto"
        if col == ROW_LAYOUT[4] - 1:
            # Only the held last frame is "mood-neutral" (ui_animation.py's
            # _sync_action reuses just this frame, action name "sitting",
            # for the whole time the pet stays seated) -- the sit-DOWN
            # transition itself isn't overlaid, so it keeps its baked smile.
            mouth = None
    elif row in (5, 6):  # sleep -- deep slow breathing across all 16 frames
        idx = col + (ROW_LAYOUT[5] if row == 6 else 0)
        t = idx / (ROW_LAYOUT[5] + ROW_LAYOUT[6] - 1)
        dy = -3.5 * math.sin(math.tau * t)
        ear_tilt = 0.08 * math.sin(math.tau * t)
        eyes, mouth = "sleepy", None
        # 'z's only on cols 1/3/5 so the last sleep frame (col 7) matches the
        # first (col 0) -- the combined 16-frame sleep clip must loop cleanly.
        if row == 6 and col in (1, 3, 5):
            zzz = 1 + (col % 3)
    elif row == 7:  # bow -- sink down and compress, ears angle forward
        prog = col / (ROW_LAYOUT[7] - 1)
        dy = 8.0 + prog * 10.0
        h *= 1.0 - 0.30 * prog
        w *= 1.0 - 0.12 * prog
        bottom = 96.0
        feet = "tucked"
        ear_tilt = 0.45 * prog
    elif row == 8:  # dance -- bounce, side sway, arms up (music reaction)
        t = (col + 0.5) / ROW_LAYOUT[8]  # half-frame offset closes the loop
        dy = -3.5 * math.cos(math.tau * t)
        lean = 2.5 * math.cos(math.tau * 2 * t)
        tail_sway = 0.8 * math.cos(math.tau * 2 * t)
        ear_tilt = 0.10 * math.cos(math.tau * 2 * t)
        arms, mouth = "up", "o"
    elif row == 9:  # cheer -- a jump with arms up (game-win celebration)
        t = col / (ROW_LAYOUT[9] - 1)
        dy = -8.0 * math.sin(math.pi * t)
        arms = "up"
        eyes, mouth = "happy", "o" if 1 <= col <= 3 else "smile"
    elif row == 10:  # wave -- one arm waving, happy face (farewell/greeting)
        t = (col + 0.5) / ROW_LAYOUT[10]  # half-frame offset closes the loop
        arms, wave_phase = "wave", t
        dy = -1.5 * math.cos(math.tau * t)
        mouth = "smile"
    elif row == 11:  # grumpy -- slumped, half-lidded, frowning (grumpy mood)
        t = col / (ROW_LAYOUT[11] - 1)
        dy = 1.5 - 0.8 * math.sin(math.tau * t)
        w *= 0.97
        h *= 0.95
        tilt_deg = 3.0
        eyes, mouth = "half", "frown"
        arms = "sulk"
        ear_tilt = 0.12
    elif row == 12:  # sad -- slow droop, single teardrop (ignored reaction)
        prog = col / (ROW_LAYOUT[12] - 1)
        dy = 3.0 * prog
        h *= 1.0 - 0.12 * prog
        eyes, mouth = "half", "frown"
        arms = "sulk"
        ear_tilt = 0.35 * prog
        tear = prog > 0.4
    elif row == 13:  # thank_you -- grateful nod, hands clasped at chest
        t = col / (ROW_LAYOUT[13] - 1)
        dy = 2.0 * math.sin(math.pi * t)
        eyes, mouth = "happy", "smile"
        arms = "clasped"
    elif row == 14:  # tease -- playful wink + head tilt
        t = col / (ROW_LAYOUT[14] - 1)
        lean = 3.0 * math.sin(math.pi * t)
        eyes, mouth = "wink", "smile"
    elif row == 15:  # apology -- a soft, sad bow (bow's sink + sad's face)
        prog = col / (ROW_LAYOUT[15] - 1)
        dy = 6.0 * prog
        h *= 1.0 - 0.20 * prog
        eyes, mouth = "half", "frown"
        arms = "sulk"
        ear_tilt = 0.35 * prog
        feet = "tucked" if prog > 0.6 else "auto"
    elif row == 16:  # stretch -- reach up, back arch, one clean peak
        t = col / (ROW_LAYOUT[16] - 1)
        stretch = math.sin(math.pi * t)
        w *= 1.0 - 0.15 * stretch
        h *= 1.0 + 0.20 * stretch
        dy = -4.0 * stretch
        arms = "up"
        eyes, mouth = "half", "o"
    elif row == 17:  # happy -- bigger bounce, wiggly ears, joyful eye-squint
        t = col / (ROW_LAYOUT[17] - 1)
        dy = -4.0 * math.sin(math.tau * t)
        lean = 1.0 * math.sin(math.tau * 2 * t)
        ear_tilt = 0.12 * math.sin(math.tau * 2 * t)
        tail_sway = 0.6 * math.sin(math.tau * t)
        eyes = "happy" if col in (2, 6) else "open"
        mouth = "smile"
    elif row == 18:  # curious -- head tilt + hold, peering, neutral mouth
        t = col / (ROW_LAYOUT[18] - 1)
        dy = -1.0 * math.sin(math.tau * t)
        tilt_deg = 8.0 * math.sin(math.pi * t)
        lean = 3.0 * math.sin(math.pi * t)
        ear_tilt = 0.15 * math.sin(math.pi * t)
        eyes, mouth = "open", None
    elif row == 19:  # playful -- zippy side-to-side sway with a mid-loop wink
        t = col / (ROW_LAYOUT[19] - 1)
        dy = -3.5 * math.sin(math.tau * t)
        lean = 4.0 * math.sin(math.tau * 2 * t)
        tail_sway = 1.0 * math.sin(math.tau * 2 * t)
        ear_tilt = 0.15 * math.sin(math.tau * 2 * t)
        eyes = "wink" if col == 3 else "open"
        mouth = "smile"
    elif row == 20:  # silly -- wobbly tilt, alternating wink/'o' mouth, flailing arms
        t = col / (ROW_LAYOUT[20] - 1)
        tilt_deg = 10.0 * math.sin(math.tau * 2 * t)
        dy = -3.0 * abs(math.sin(math.tau * 2 * t))
        lean = 3.0 * math.cos(math.tau * 2 * t)
        # A single mid-loop wink (not col % 3 == 0): that would land on col 0
        # AND col 6 but not col 7 -- since col 0/col 7 must match for the
        # clip to loop cleanly, an asymmetric modulo breaks it.
        eyes = "wink" if col == 3 else "open"
        mouth = "o" if col in (2, 5) else "smile"
        arms = "up" if col in (1, 4, 6) else "down"
    elif row == 21:  # nervous -- quick tiny shivers, shifty half-eyes, self-hug arms
        t = col / (ROW_LAYOUT[21] - 1)
        dy = -1.0 * math.sin(math.tau * 4 * t)
        lean = 1.5 * math.sin(math.tau * 3 * t)
        tilt_deg = 2.0 * math.sin(math.tau * 5 * t)
        ear_tilt = 0.08 * math.sin(math.tau * 4 * t)
        eyes = "half"
        # col in (2, 5), not col % 2 == 0: the latter puts col 0 at "frown"
        # and col 7 at None, breaking the loop's first/last-frame match.
        mouth = "frown" if col in (2, 5) else None
        arms = "sulk"
    elif row == 22:  # proud -- puffed chest, chin/ears up, confident squint
        t = col / (ROW_LAYOUT[22] - 1)
        w *= 1.05
        dy = -3.0 - 1.0 * math.sin(math.tau * t)
        tilt_deg = -3.0
        ear_tilt = 0.15
        eyes = "happy" if col in (2, 5) else "open"
        mouth = "smile"
        arms = "up" if col == 3 else "down"
    elif row == 23:  # grateful -- gentle nod, hands clasped at chest
        t = col / (ROW_LAYOUT[23] - 1)
        dy = 2.0 * math.sin(math.pi * t)
        ear_tilt = 0.10 * math.sin(math.pi * t)
        arms = "clasped"
        eyes = "happy" if col in (3, 4) else "open"
        mouth = "smile"
    elif row == 24:  # shocked -- periodic startle jolt, wide 'o' mouth throughout
        t = col / (ROW_LAYOUT[24] - 1)
        jolt = abs(math.sin(math.tau * 2 * t))
        dy = -3.0 * jolt
        tilt_deg = 6.0 * math.sin(math.tau * 2 * t)
        ear_tilt = 0.2 * jolt
        foot_lift_l = foot_lift_r = 1.5 * jolt
        eyes, mouth = "open", "o"

    _draw_character(
        p, ch, cx, bottom, w, h, dy, lean, eyes, mouth, feet, ear_tilt, tail_sway, zzz,
        arms=arms, wave_phase=wave_phase, tilt_deg=tilt_deg, tear=tear,
        foot_off_l=foot_off_l, foot_off_r=foot_off_r,
        foot_lift_l=foot_lift_l, foot_lift_r=foot_lift_r,
    )
    p.end()

    if row == 2:  # walk-left = mirror of the right-facing cycle
        # FastTransformation (not Smooth): a pure horizontal flip of a
        # symmetric frame is pixel-exact -- smooth resampling would blur the
        # mirror and break the pixel-perfect invariant the tests rely on.
        img = img.transformed(QTransform().scale(-1, 1), Qt.FastTransformation)
    return img


def _content_pixels(img: QImage) -> int:
    count = 0
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 0:
                count += 1
    return count


def generate(name: str) -> Path:
    ch = CHARACTERS[name]
    out = SKINS_DIR / name
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for row, cols in sorted(ROW_LAYOUT.items()):
        for col in range(cols):
            frame = _render_frame(ch, row, col)
            fname = f"r{row}_c{col}.png"
            frame.save(str(out / fname))
            manifest.append({"row": row, "col": col, "file": fname, "content_pixels": _content_pixels(frame)})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return out


def main() -> None:
    for name in CHARACTERS:
        path = generate(name)
        print(f"generated avatar '{name}' -> {path}")


if __name__ == "__main__":
    main()
