from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPolygonF

from nikki.core.config import PROJECT_ROOT

SPRITES_DIR = PROJECT_ROOT / "nikki" / "assets" / "sprites"
SOURCE_DIR = SPRITES_DIR / "source"
W, H = 96, 104
PIVOT = QPointF(48.0, 103.0)

GOLD = QColor(255, 206, 84)
PINK = QColor(255, 120, 160)
TEAR = QColor(120, 190, 255)
RED = QColor(226, 64, 64)
INK = QColor(60, 50, 70)


@dataclass
class Pose:
    src: str = "idle"
    index: int = 0
    angle: float = 0.0
    dx: float = 0.0
    dy: float = 0.0
    sx: float = 1.0
    sy: float = 1.0
    tint: QColor | None = None
    effects: tuple = ()


def _image(path: Path) -> QImage:
    return QImage(str(path)).convertToFormat(QImage.Format_ARGB32_Premultiplied)


def _load(row: int) -> list[QImage]:
    manifest = json.loads((SPRITES_DIR / "manifest.json").read_text())
    files = sorted(e["file"] for e in manifest if e["row"] == row)
    return [_image(SPRITES_DIR / f) for f in files]


def _load_source(name: str) -> list[QImage]:
    return [_image(f) for f in sorted(SOURCE_DIR.glob(f"{name}_c*.png"))]


def _sparkle(p: QPainter, x: float, y: float, r: float, color: QColor = GOLD) -> None:
    pts = []
    for i in range(8):
        a = math.pi / 4 * i - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.35
        pts.append(QPointF(x + rr * math.cos(a), y + rr * math.sin(a)))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(color))
    p.drawPolygon(QPolygonF(pts))


def _heart(p: QPainter, x: float, y: float, s: float, alpha: int = 255) -> None:
    c = QColor(PINK)
    c.setAlpha(alpha)
    path = QPainterPath()
    path.moveTo(x, y + s * 0.9)
    path.cubicTo(x - s * 1.2, y + s * 0.1, x - s * 0.6, y - s * 0.8, x, y - s * 0.15)
    path.cubicTo(x + s * 0.6, y - s * 0.8, x + s * 1.2, y + s * 0.1, x, y + s * 0.9)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(c))
    p.drawPath(path)


def _drop(p: QPainter, x: float, y: float, s: float, alpha: int = 255) -> None:
    c = QColor(TEAR)
    c.setAlpha(alpha)
    path = QPainterPath()
    path.moveTo(x, y - s)
    path.cubicTo(x + s * 0.9, y + s * 0.1, x + s * 0.7, y + s * 0.9, x, y + s * 0.9)
    path.cubicTo(x - s * 0.7, y + s * 0.9, x - s * 0.9, y + s * 0.1, x, y - s)
    p.setPen(QPen(QColor(70, 140, 220, alpha), 0.8))
    p.setBrush(QBrush(c))
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(255, 255, 255, int(alpha * 0.8))))
    p.drawEllipse(QPointF(x - s * 0.25, y + s * 0.2), s * 0.18, s * 0.25)


def _note(p: QPainter, x: float, y: float, s: float) -> None:
    p.setPen(QPen(INK, max(1.0, s * 0.22)))
    p.drawLine(QPointF(x + s * 0.45, y), QPointF(x + s * 0.45, y - s * 1.6))
    p.drawLine(QPointF(x + s * 0.45, y - s * 1.6), QPointF(x + s * 1.1, y - s * 1.2))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(INK))
    p.drawEllipse(QPointF(x, y), s * 0.55, s * 0.42)


def _stroke(p: QPainter, path: QPainterPath, color: QColor, width: float) -> None:
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255), width + 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def _dot(p: QPainter, x: float, y: float, r: float, color: QColor) -> None:
    p.setPen(QPen(QColor(255, 255, 255), 1.0))
    p.setBrush(QBrush(color))
    p.drawEllipse(QPointF(x, y), r, r)


def _mark(p: QPainter, x: float, y: float, kind: str, color: QColor, size: float) -> None:
    path = QPainterPath()
    if kind == "!":
        path.moveTo(x, y - size)
        path.lineTo(x, y - size * 0.1)
        _stroke(p, path, color, size * 0.32)
        _dot(p, x, y + size * 0.35, size * 0.18, color)
        return
    r = size * 0.38
    path.arcMoveTo(QRectF(x - r, y - size, r * 2, r * 2), 160)
    path.arcTo(QRectF(x - r, y - size, r * 2, r * 2), 160, -230)
    path.lineTo(x, y - size * 0.1)
    _stroke(p, path, color, size * 0.2)
    _dot(p, x, y + size * 0.3, size * 0.14, color)


def _vein(p: QPainter, x: float, y: float, s: float) -> None:
    p.setBrush(Qt.NoBrush)
    for qx, qy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        cx, cy = x + qx * s * 0.42, y + qy * s * 0.42
        r = s * 0.32
        toward = math.degrees(math.atan2(qy, -qx))
        path = QPainterPath()
        rect = QRectF(cx - r, cy - r, r * 2, r * 2)
        path.arcMoveTo(rect, toward - 55)
        path.arcTo(rect, toward - 55, 110)
        _stroke(p, path, RED, max(1.1, s * 0.13))


def _arcs(p: QPainter, x: float, y: float, n: int, facing: int = 1) -> None:
    p.setPen(QPen(INK, 1.3, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    start = -50 if facing > 0 else 130
    for i in range(n):
        r = 5 + i * 3.5
        p.drawArc(QRectF(x - r, y - r, r * 2, r * 2), start * 16, 100 * 16)


_EFFECTS = {
    "sparkle": _sparkle,
    "heart": _heart,
    "drop": _drop,
    "note": _note,
    "vein": _vein,
    "arcs": _arcs,
}


def _render(pose: Pose, sources: dict[str, list[QImage]]) -> QImage:
    frames = sources[pose.src]
    src = frames[pose.index % len(frames)]
    out = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.translate(PIVOT.x() + pose.dx, PIVOT.y() + pose.dy)
    p.rotate(pose.angle)
    p.scale(pose.sx, pose.sy)
    p.translate(-PIVOT.x(), -PIVOT.y())
    p.drawImage(0, 0, src)
    if pose.tint is not None:
        p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.fillRect(0, 0, W, H, pose.tint)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    p.resetTransform()
    for effect in pose.effects:
        name, *args = effect
        if name == "mark":
            _mark(p, *args)
        else:
            _EFFECTS[name](p, *args)
    p.end()
    return out


def _wave(i: int, n: int) -> float:
    return math.sin(2 * math.pi * i / n)


NEUTRAL, SMILE, CLASPED, CLOSED, HAND_UP, BLUSH = 0, 1, 2, 3, 4, 5


def _ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _envelope(i: int, n: int) -> float:
    t = i / (n - 1)
    return _ease(min(t, 1.0 - t) * 4.0)


def _dance() -> list[Pose]:
    n = 16
    poses = []
    for i in range(n):
        t = i / n
        beat = (0.5 + 0.5 * math.cos(8 * math.pi * t)) ** 2
        side = 12.0 if i < n // 2 else 82.0
        rise = (i % (n // 2)) / (n // 2)
        note = ("note", side, 32.0 - 12.0 * rise, 4.0)
        poses.append(Pose(index=SMILE if i < n // 2 else BLUSH, angle=6.0 * math.sin(2 * math.pi * t),
                          dx=4.0 * math.sin(2 * math.pi * t), sy=1 - 0.045 * beat, sx=1 + 0.025 * beat, effects=(note,)))
    return poses


def _cheer() -> list[Pose]:
    dy = [0.0, 0.0, -3.0, -6.0, -7.0, -4.5, 0.0, 0.0]
    sy = [0.95, 0.9, 1.0, 1.0, 1.0, 1.0, 0.93, 0.98]
    sx = [1.03, 1.06, 0.96, 0.97, 0.98, 0.98, 1.04, 1.01]
    glow = [0.0, 0.0, 0.0, 3.0, 5.0, 4.5, 3.0, 0.0]
    poses = []
    for i in range(8):
        g = glow[i]
        fx = (("sparkle", 14.0, 24.0, g), ("sparkle", 82.0, 18.0, g * 0.9), ("sparkle", 72.0, 6.0, g * 0.6)) if g else ()
        poses.append(Pose(index=BLUSH, sx=sx[i], sy=sy[i], dy=dy[i], effects=fx))
    return poses


def _turn() -> list[Pose]:
    steps = [(0.94, 0.995, 2.0, 1.0), (0.86, 0.985, 0.5, 0.0), (0.9, 0.99, -2.5, -1.0), (0.97, 1.0, -1.5, -0.5)]
    return [Pose(index=NEUTRAL, sx=sx, sy=sy, angle=angle, dx=dx) for sx, sy, angle, dx in steps]


def _wave_hello() -> list[Pose]:
    order = [0, 1, 2, 1, 2, 1, 2, 1, 0, 3]
    sway = [0.0, 0.5, 1.5, 0.5, 1.5, 0.5, 1.5, 0.5, 0.0, 0.0]
    return [Pose(src="hand_wave", index=frame, angle=-tilt) for frame, tilt in zip(order, sway)]


def _grumpy() -> list[Pose]:
    size = [8.0, 8.8, 9.5, 8.8, 8.0, 8.0]
    shade = QColor(40, 30, 60, 26)
    return [Pose(index=NEUTRAL, sy=0.975, tint=shade, effects=(("vein", 72.0, 13.0, size[i]),)) for i in range(6)]


def _sad() -> list[Pose]:
    n = 10
    blue = QColor(70, 110, 200, 34)
    poses = []
    for i in range(n):
        droop = _ease(min(i / 4, 1.0))
        tear_y = 33.0 + 12.0 * (i / (n - 1))
        alpha = 255 if i < n - 2 else 120
        poses.append(Pose(index=CLOSED, angle=-2.0 * droop, sy=1 - 0.035 * droop, tint=blue,
                          effects=(("drop", 41.0, tear_y, 2.6, alpha),)))
    return poses


def _thank_you() -> list[Pose]:
    return [Pose(src="bow", index=i, effects=(("heart", 76.0, 16.0 - i * 1.5, 4.0 + (i % 2) * 0.6, 255 - i * 25),)) for i in range(6)]


def _tease() -> list[Pose]:
    n = 8
    poses = []
    for i in range(n):
        lean = _envelope(i, n)
        fx = (("sparkle", 62.0, 24.0, 2.0 + 2.5 * lean),) if lean > 0.5 else ()
        poses.append(Pose(index=BLUSH, angle=-6.0 * lean, effects=fx))
    return poses


def _apology() -> list[Pose]:
    seq = [0, 1, 2, 3, 4, 5, 5, 5]
    return [Pose(src="bow", index=seq[i], effects=(("drop", 70.0, 16.0 + i * 0.6, 2.8),)) for i in range(8)]


def _stretch() -> list[Pose]:
    n = 10
    poses = []
    for i in range(n):
        t = i / (n - 1)
        reach = _envelope(i, n)
        side = -1.0 if t < 0.6 else 1.0
        poses.append(Pose(index=HAND_UP, angle=6.5 * reach * side * (1.0 if t < 0.6 else 0.5),
                          dy=-3.0 * reach, sx=1.0 - 0.03 * reach))
    return poses


def _happy() -> list[Pose]:
    poses = []
    for i in range(8):
        bounce = abs(math.sin(2 * math.pi * i / 8))
        fx = (("sparkle", 80.0, 16.0, 3.5),) if i in (2, 3) else ((("sparkle", 14.0, 20.0, 3.0),) if i in (6, 7) else ())
        poses.append(Pose(index=SMILE if i < 4 else BLUSH, angle=1.5 * math.sin(2 * math.pi * i / 8),
                          sy=1 - 0.03 * bounce, sx=1 + 0.015 * bounce, effects=fx))
    return poses


def _curious() -> list[Pose]:
    n = 8
    poses = []
    for i in range(n):
        tilt = 2.0 * _envelope(i, n)
        fx = (("mark", 76.0, 16.0, "?", INK, 6.0 + 3.0 * tilt / 2.0),) if tilt > 0.6 else ()
        poses.append(Pose(index=HAND_UP if 1 <= i <= n - 2 else NEUTRAL, angle=tilt, effects=fx))
    return poses


def _playful() -> list[Pose]:
    n = 12
    return [Pose(index=SMILE, angle=2.0 * math.sin(2 * math.pi * i / n), dx=2.0 * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _silly() -> list[Pose]:
    return [Pose(index=BLUSH, angle=3.0 * math.sin(math.pi * i / 2), dx=1.5 * math.sin(math.pi * i / 4)) for i in range(8)]


def _nervous() -> list[Pose]:
    return [Pose(index=CLASPED, dx=1.0 if i % 2 == 0 else -1.0, sy=0.99, effects=(("drop", 69.0, 17.0 + (i % 4) * 0.5, 2.8),)) for i in range(8)]


def _proud() -> list[Pose]:
    twinkle = {1: 3.0, 2: 4.5, 3: 3.0, 5: 2.5}
    return [Pose(index=BLUSH if i in (3, 4) else NEUTRAL, angle=-1.5, sx=1.02,
                 effects=(("sparkle", 78.0, 14.0, twinkle[i]),) if i in twinkle else ()) for i in range(8)]


def _grateful() -> list[Pose]:
    nod = [1.0, 0.99, 0.98, 0.98, 0.99, 1.0, 1.0, 1.0]
    faces = [CLASPED, CLASPED, SMILE, SMILE, SMILE, CLASPED, CLASPED, CLASPED]
    return [Pose(index=faces[i], sy=nod[i], effects=(("heart", 76.0, 16.0, 3.5),) if 2 <= i <= 5 else ()) for i in range(8)]


def _shocked() -> list[Pose]:
    jolt = {0: (0.95, 1.5), 1: (0.97, -1.0), 2: (0.99, 0.5)}
    poses = []
    for i in range(8):
        sy, dx = jolt.get(i, (1.0, 0.0))
        fx = (("mark", 78.0, 16.0, "!", RED, 10.0),) if i <= 3 else ()
        poses.append(Pose(index=HAND_UP if i <= 3 else NEUTRAL, sy=sy, dx=dx, effects=fx))
    return poses


ROWS = {
    3: _turn,
    8: _dance,
    9: _cheer,
    10: _wave_hello,
    11: _grumpy,
    12: _sad,
    13: _thank_you,
    14: _tease,
    15: _apology,
    16: _stretch,
    17: _happy,
    18: _curious,
    19: _playful,
    20: _silly,
    21: _nervous,
    22: _proud,
    23: _grateful,
    24: _shocked,
}


def _content_pixels(img: QImage) -> int:
    return sum(1 for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 0)


def generate(out_dir: Path = SPRITES_DIR) -> list[dict]:
    sources = {"idle": _load(0), "bow": _load(7), "hand_wave": _load_source("hand_wave")}
    manifest_file = out_dir / "manifest.json"
    manifest = [e for e in json.loads(manifest_file.read_text()) if e["row"] not in ROWS]
    for stale in out_dir.glob("r*_c*.png"):
        row = int(stale.stem.split("_")[0][1:])
        if row in ROWS:
            stale.unlink()
    for row, build in ROWS.items():
        for col, pose in enumerate(build()):
            frame = _render(pose, sources)
            name = f"r{row}_c{col}.png"
            frame.convertToFormat(QImage.Format_ARGB32).save(str(out_dir / name))
            manifest.append({"row": row, "col": col, "file": name, "content_pixels": _content_pixels(frame)})
    manifest.sort(key=lambda e: (e["row"], e["col"]))
    manifest_file.write_text(json.dumps(manifest, indent=2))
    return manifest


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    manifest = generate()
    print(f"classic sheet: {len(manifest)} frames in {len({e['row'] for e in manifest})} rows")
    del app


if __name__ == "__main__":
    main()
