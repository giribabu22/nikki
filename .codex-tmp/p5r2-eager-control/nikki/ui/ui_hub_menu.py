from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from nikki.ui.ui_menu_icons import icon_for, sub_of, submenus
from nikki.ui.ui_rows import ExpandRow, LinkRow, Row, SwitchRow, group, scroll_page, section

_SKIP = ("All settings in Nikki Hub",)


def _clean(text: str) -> str:
    text = text.split("\t")[0].replace("&&", "&").rstrip("…").rstrip(".").strip()
    for prefix in ("Start ", "Stop "):
        if text.startswith(prefix):
            text = text[len(prefix):]
            text = text[:1].upper() + text[1:]
    return text


def _icon(action, fallback: tuple[str, str]) -> tuple[str, str]:
    return icon_for(action.text()) or fallback


def _exclusive(menu) -> bool:
    actions = [a for a in menu.actions() if not a.isSeparator()]
    return bool(actions) and all(a.actionGroup() is not None and a.actionGroup().isExclusive() for a in actions)


def _choice_row(action, sub, fallback) -> Row:
    icon, tone = _icon(action, fallback)
    row = Row(icon, tone, _clean(action.text()))
    combo = QComboBox()
    combo.setAccessibleName(_clean(action.text()))
    options = [a for a in sub.actions() if not a.isSeparator()]
    for option in options:
        combo.addItem(_clean(option.text()))

    def sync() -> None:
        combo.blockSignals(True)
        for i, option in enumerate(options):
            if option.isChecked():
                combo.setCurrentIndex(i)
        combo.blockSignals(False)

    def pick(i: int) -> None:
        if 0 <= i < len(options) and not options[i].isChecked():
            options[i].trigger()

    sync()
    combo.currentIndexChanged.connect(pick)
    for option in options:
        option.toggled.connect(lambda _on: sync())
    combo.setMinimumWidth(200)
    row.trail(combo)
    return row


def _chip(action) -> QPushButton:
    chip = QPushButton(_clean(action.text()))
    chip.setCursor(Qt.PointingHandCursor)
    chip.setEnabled(action.isEnabled())
    chip.clicked.connect(action.trigger)
    return chip


def _chips(actions) -> QWidget:
    box = QWidget()
    flow = QVBoxLayout(box)
    flow.setContentsMargins(0, 0, 0, 0)
    flow.setSpacing(8)
    line = None
    for n, action in enumerate(actions):
        if n % 3 == 0:
            line = QHBoxLayout()
            line.setSpacing(8)
            flow.addLayout(line)
        line.addWidget(_chip(action))
    if line is not None:
        line.addStretch()
    return box


def _expand_row(action, sub, fallback) -> ExpandRow:
    icon, tone = _icon(action, fallback)
    row = ExpandRow(icon, tone, _clean(action.text()))
    plain = []
    subs = submenus(sub)
    for item in sub.actions():
        if item.isSeparator():
            continue
        inner = sub_of(sub, item, subs)
        if inner is not None:
            if plain:
                row.body_layout.addWidget(_chips(plain))
                plain = []
            label = QLabel(_clean(item.text()))
            label.setObjectName("rowSub")
            row.body_layout.addWidget(label)
            if _exclusive(inner):
                row.body_layout.addWidget(_choice_row(item, inner, (icon, tone)))
            else:
                row.body_layout.addWidget(_chips([a for a in inner.actions() if not a.isSeparator()]))
        elif item.isCheckable() and not (item.actionGroup() and item.actionGroup().isExclusive()):
            switch = SwitchRow("", tone, _clean(item.text()))
            _bind(switch, item)
            row.body_layout.addWidget(switch)
        else:
            plain.append(item)
    if plain:
        row.body_layout.addWidget(_chips(plain))
    return row


def _bind(row: SwitchRow, action) -> None:
    def sync() -> None:
        row.switch.blockSignals(True)
        row.switch.setChecked(action.isChecked())
        row.switch.blockSignals(False)
        row.title.setText(_clean(action.text()))

    def flip(on: bool) -> None:
        if action.isChecked() != on:
            action.trigger()
        sync()

    sync()
    row.switch.toggled.connect(flip)
    action.changed.connect(sync)
    action.toggled.connect(lambda _on: sync())


def rows_for(menu, fallback: tuple[str, str] = ("list", "grey")) -> list[list[QWidget]]:
    groups: list[list[QWidget]] = [[]]
    subs = submenus(menu)
    for action in menu.actions():
        if action.isSeparator():
            if groups[-1]:
                groups.append([])
            continue
        if type(action).__name__ == "QWidgetAction" or any(action.text().startswith(s) for s in _SKIP):
            continue
        icon, tone = _icon(action, fallback)
        sub = sub_of(menu, action, subs)
        if sub is not None:
            widget = _choice_row(action, sub, fallback) if _exclusive(sub) else _expand_row(action, sub, fallback)
        elif action.isCheckable():
            widget = SwitchRow(icon, tone, _clean(action.text()))
            _bind(widget, action)
        elif not action.isEnabled():
            widget = Row(icon, tone, _clean(action.text()))
        else:
            widget = LinkRow(icon, tone, _clean(action.text()), "", trailing="open" if "…" in action.text() else "")
            widget.clicked.connect(action.trigger)
        groups[-1].append(widget)
    return [g for g in groups if g]


def submenu(bubble, title: str):
    menu = getattr(bubble, "_menu", None) if bubble is not None else None
    if menu is None:
        return None
    return submenus(menu).get(title)


def add_sections(layout: QVBoxLayout, bubble, sections: tuple[tuple[str, str], ...]) -> int:
    added = 0
    for title, heading in sections:
        menu = submenu(bubble, title)
        if menu is None:
            continue
        fallback = icon_for(title) or ("list", "grey")
        for n, rows in enumerate(rows_for(menu, fallback)):
            layout.addSpacing(8)
            if n == 0:
                layout.addWidget(section(heading))
            layout.addLayout(group(rows))
            added += 1
    return added


def build_page(bubble, sections: tuple[tuple[str, str], ...]) -> QWidget:
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 10, 16)
    layout.setSpacing(6)
    if not add_sections(layout, bubble, sections):
        empty = QLabel("Open the Hub from Nikki on your desktop to use this page.")
        empty.setObjectName("emptyState")
        empty.setAlignment(Qt.AlignCenter)
        empty.setWordWrap(True)
        layout.addWidget(empty)
    layout.addStretch()
    return scroll_page(body)
