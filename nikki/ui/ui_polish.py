"""Two Qt pitfalls fixed in one place for every Nikki window.

1. Qt reads a lone "&" in button, checkbox, group-box and tab text as a
   keyboard-shortcut marker: "Privacy & Permissions" shows as
   "Privacy _Permissions". It is doubled so the "&" shows as written.
2. A style set on a plain QFrame without a selector ("border: ...") also
   applies to every QLabel inside it (QLabel is a QFrame), so each line
   of text gets its own box. The style is scoped to the frame itself.
3. Buttons and group titles carry no emoji: icons come from the glyph set
   in ui_material, so a leading or trailing emoji or arrow is dropped.

polish() is safe to call more than once."""
from __future__ import annotations

import re
import unicodedata

from PySide6.QtWidgets import QAbstractButton, QFrame, QGroupBox, QTabWidget, QWidget

_LONE_AMP = re.compile(r"(?<!&)&(?!&)")


def escape_amp(text: str) -> str:
    return _LONE_AMP.sub("&&", text)


def _is_symbol(ch: str) -> bool:
    if ord(ch) >= 0x1F000 or 0x2190 <= ord(ch) <= 0x21FF or ch in "\ufe0f\u200d\u20e3":
        return True
    return unicodedata.category(ch) in ("So", "Sk", "Cf", "Mn")


def strip_emoji(text: str) -> str:
    words = text.split(" ")
    while len(words) > 1 and words[0] and all(_is_symbol(c) for c in words[0]):
        words.pop(0)
    while len(words) > 1 and words[-1] and all(_is_symbol(c) for c in words[-1]):
        words.pop()
    out = " ".join(words).strip()
    return out if any(c.isalnum() for c in out) else text


def polish(root: QWidget) -> None:
    fix_texts(root)
    from nikki.ui import ui_material

    ui_material.theme(root)


def fix_texts(root: QWidget) -> None:
    for button in root.findChildren(QAbstractButton):
        text = strip_emoji(button.text())
        if "&" in text:
            text = escape_amp(text)
        if text != button.text():
            button.setText(text)
    for group in root.findChildren(QGroupBox):
        title = strip_emoji(group.title())
        if "&" in title:
            title = escape_amp(title)
        if title != group.title():
            group.setTitle(title)
    for tabs in root.findChildren(QTabWidget):
        for i in range(tabs.count()):
            tabs.setTabText(i, escape_amp(tabs.tabText(i)))
    for n, frame in enumerate(root.findChildren(QFrame)):
        style = frame.styleSheet().strip()
        if type(frame) is QFrame and style and "{" not in style:
            frame.setObjectName(frame.objectName() or f"nikkiCard{n}")
            frame.setStyleSheet(f"QFrame#{frame.objectName()} {{ {style} }}")
