"""Cross-cutting constants + helpers shared by the Bubble's mixin modules (kept
here rather than duplicated so each mixin file that needs one of these
imports the same single source of truth)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap

from nikki.avatar import sprites

_SIZE = 64  # fallback drawn-face widget size, used only if sprite assets are missing
_SPRITE_W, _SPRITE_H = sprites.FRAME_SIZE
# The 3D avatar's widget (ui_avatar_3d.py): generous width and height so
# limbs never clip during jumps, gestures, stumbles, dances, and balance recoveries.
_AVATAR_3D_W, _AVATAR_3D_H = 220, 300
_ANIM_TICK_MS = 33  # ~30fps
_CELEBRATE_DURATION_S = 3.0  # game_win: how long the confetti burst overlay stays up

_COLORS = {
    "idle": QColor(66, 133, 244),  # blue
    "listening": QColor(234, 67, 53),  # red
    "thinking": QColor(251, 188, 5),  # yellow
    "speaking": QColor(52, 168, 83),  # green
    "reacting": QColor(155, 81, 224),  # purple
}


def _make_dot_icon(color: QColor) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QBrush(color))
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(2, 2, 28, 28)
    painter.end()
    return QIcon(pixmap)
