from __future__ import annotations

import re

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap

from nikki.ui.ui_material import M, glyph, glyph_icon

ICONS = (
    ("open nikki hub", "home", "purple"), ("type to nikki", "keyboard", "blue"), ("look at my screen", "screen", "blue"),
    ("mute", "mute", "grey"), ("unmute", "mute", "grey"), ("today", "calendar", "blue"), ("day view", "note", "blue"),
    ("reflection", "chart", "green"), ("conversation history", "history", "teal"), ("activities", "games", "orange"),
    ("interview dashboard", "chart", "purple"), ("interview", "person", "purple"), ("practice", "person", "purple"),
    ("revise", "history", "purple"), ("experience level", "star", "purple"), ("games", "games", "orange"),
    ("trivia", "bulb", "orange"), ("word guess", "note", "orange"), ("guess the number", "chart", "orange"),
    ("rock paper scissors", "hand", "orange"), ("hide and seek", "eye", "orange"), ("memory cards", "list", "orange"),
    ("reaction time", "timer", "orange"), ("quick draw", "palette", "orange"), ("interview type", "talk", "purple"),
    ("inside apps", "window", "teal"), ("what can i click", "window", "teal"), ("read notepad", "speaker", "teal"),
    ("how has it gone", "chart", "teal"), ("click or type", "keyboard", "teal"), ("turn it on in setup", "settings", "grey"),
    ("gold", "star", "orange"), ("rates", "star", "orange"), ("total cost", "star", "orange"),
    ("target price", "warning", "orange"), ("hourly", "timer", "orange"), ("moves", "moves", "teal"),
    ("sit in", "moves", "teal"), ("phone", "moves", "teal"), ("ball", "moves", "teal"), ("dance", "music", "pink"),
    ("sleep", "timer", "blue"), ("bow", "moves", "teal"), ("daily routine", "timer", "blue"),
    ("physics", "flash", "green"), ("stand up", "moves", "teal"), ("appearance", "palette", "pink"),
    ("desktop", "eye", "grey"), ("avatar", "person", "pink"), ("outfit", "palette", "pink"),
    ("size", "palette", "pink"), ("walking speed", "moves", "pink"), ("3d", "person", "pink"),
    ("all settings", "settings", "grey"), ("settings", "settings", "grey"), ("behavior", "emoji", "purple"),
    ("keep listening", "mic", "green"), ("follow cursor", "moves", "blue"), ("sit on windows", "window", "blue"),
    ("gesture", "hand", "pink"), ("hand play", "hand", "orange"), ("accessibility", "access", "green"),
    ("large targets", "access", "green"), ("calibration", "access", "green"), ("setup and api", "lock", "purple"),
    ("voice models", "download", "blue"), ("re-enroll face", "camera", "orange"), ("feature status", "info", "grey"),
    ("updates", "sync", "blue"), ("crash reports", "bug", "grey"), ("debug", "bug", "grey"), ("help", "help", "teal"),
    ("quit", "power", "grey"),
)


def icon_for(text: str) -> tuple[str, str] | None:
    low = text.lower()
    for key, icon, tone in ICONS:
        if re.search(rf"\b{re.escape(key)}\b", low):
            return icon, tone
    return None


def toggle_icon(name: str, size: int = 18) -> QIcon:
    icon = glyph_icon(name, M["onv"], size)
    text, family = glyph(name)
    for scale in (1, 2):
        pix = QPixmap(size * scale, size * scale)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(M["primary"]))
        p.drawRoundedRect(QRectF(0, 0, size * scale, size * scale), 5 * scale, 5 * scale)
        font = QFont(family) if family else QFont()
        font.setPixelSize(int(size * scale * (0.62 if family else 0.55)))
        p.setFont(font)
        p.setPen(QColor(M["on_primary"]))
        p.drawText(QRectF(0, 0, size * scale, size * scale), Qt.AlignCenter, text)
        p.end()
        pix.setDevicePixelRatio(scale)
        icon.addPixmap(pix, QIcon.Normal, QIcon.On)
        icon.addPixmap(pix, QIcon.Active, QIcon.On)
        icon.addPixmap(pix, QIcon.Selected, QIcon.On)
    return icon


def submenus(menu) -> dict:
    from PySide6.QtWidgets import QMenu

    return {sub.title(): sub for sub in menu.findChildren(QMenu, options=Qt.FindDirectChildrenOnly)}


def sub_of(menu, action, subs: dict | None = None):
    subs = submenus(menu) if subs is None else subs
    found = subs.get(action.text())
    return found if found is not None and found.menuAction() is action else None


def _exclusive(action) -> bool:
    group = action.actionGroup()
    return group is not None and group.isExclusive()


def apply(menu, inherited: str = "") -> None:
    actions = [a for a in menu.actions() if not a.isSeparator() and type(a).__name__ != "QWidgetAction"]
    named = {a: icon_for(a.text().split("\t")[0]) for a in actions}
    subs = submenus(menu)
    for action in actions:
        found = named[action]
        name = found[0] if found else ""
        child = sub_of(menu, action, subs)
        if child is not None:
            apply(child, name)
        if _exclusive(action) or not action.icon().isNull():
            continue
        name = name or inherited or "list"
        action.setProperty("glyph", name)
        action.setIcon(toggle_icon(name) if action.isCheckable() else glyph_icon(name, size=18))
