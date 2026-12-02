"""Two Qt pitfalls fixed in one place for every Nikki window.

1. Qt reads a lone "&" in button, checkbox, group-box and tab text as a
   keyboard-shortcut marker: "Privacy & Permissions" shows as
   "Privacy _Permissions". It is doubled so the "&" shows as written.
2. A style set on a plain QFrame without a selector ("border: ...") also
   applies to every QLabel inside it (QLabel is a QFrame), so each line
   of text gets its own box. The style is scoped to the frame itself.

polish() is safe to call more than once."""
from __future__ import annotations

import re

from PySide6.QtWidgets import QAbstractButton, QFrame, QGroupBox, QTabWidget, QWidget

_LONE_AMP = re.compile(r"(?<!&)&(?!&)")


def escape_amp(text: str) -> str:
    return _LONE_AMP.sub("&&", text)


def polish(root: QWidget) -> None:
    for button in root.findChildren(QAbstractButton):
        if "&" in button.text():
            button.setText(escape_amp(button.text()))
    for group in root.findChildren(QGroupBox):
        if "&" in group.title():
            group.setTitle(escape_amp(group.title()))
    for tabs in root.findChildren(QTabWidget):
        for i in range(tabs.count()):
            tabs.setTabText(i, escape_amp(tabs.tabText(i)))
    for n, frame in enumerate(root.findChildren(QFrame)):
        style = frame.styleSheet().strip()
        if type(frame) is QFrame and style and "{" not in style:
            frame.setObjectName(frame.objectName() or f"nikkiCard{n}")
            frame.setStyleSheet(f"QFrame#{frame.objectName()} {{ {style} }}")
    from nikki.ui import ui_material

    ui_material.theme(root)
