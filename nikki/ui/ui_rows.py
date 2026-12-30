from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nikki.ui.ui_material import M, IconBadge, glyph, glyph_icon


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_pos(widget: QWidget, i: int, n: int) -> None:
    widget.setProperty("group", "only" if n == 1 else "first" if i == 0 else "last" if i == n - 1 else "mid")
    repolish(widget)


def texts(title: str, sub: str = "") -> tuple[QVBoxLayout, QLabel, QLabel]:
    col = QVBoxLayout()
    col.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("rowTitle")
    t.setWordWrap(True)
    s = QLabel(sub)
    s.setObjectName("rowSub")
    s.setWordWrap(True)
    if not sub:
        s.hide()
    for label in (t, s):
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
    col.addWidget(t)
    col.addWidget(s)
    return col, t, s


def section(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("section")
    return label


def group(widgets: list[QWidget]) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(1)
    regroup(widgets)
    for w in widgets:
        box.addWidget(w)
    return box


def regroup(widgets: list[QWidget]) -> None:
    shown = [w for w in widgets if not (w.isHidden() and w.testAttribute(Qt.WA_WState_ExplicitShowHide))]
    for i, w in enumerate(shown):
        set_pos(w, i, len(shown))


def glyph_label(name: str, size: int = 14, color: str = "") -> QLabel:
    text, family = glyph(name)
    label = QLabel(text)
    label.setAttribute(Qt.WA_TransparentForMouseEvents)
    tint = color or M["onv"]
    label.setStyleSheet(f"font-family: '{family}'; font-size: {size}px; color: {tint};" if family
                        else f"font-size: {size + 6}px; color: {tint};")
    return label


class Row(QFrame):
    def __init__(self, icon: str, tone: str, title: str, sub: str = "") -> None:
        super().__init__()
        self.setObjectName("row")
        self.setMinimumHeight(56)
        self.line = QHBoxLayout(self)
        self.line.setContentsMargins(20, 14, 20, 14)
        self.line.setSpacing(16)
        if icon:
            self.badge = IconBadge(icon, tone)
            self.line.addWidget(self.badge, 0, Qt.AlignVCenter)
        col, self.title, self.sub = texts(title, sub)
        self.line.addLayout(col, 1)

    def trail(self, widget: QWidget) -> QWidget:
        self.line.addWidget(widget, 0, Qt.AlignVCenter)
        return widget


class StatusCard(Row):
    def __init__(self, icon: str, tone: str, title: str) -> None:
        super().__init__(icon, tone, title, "Checking…")
        self.status = self.sub
        self.chip = self.trail(QLabel())
        self.button = self.trail(QPushButton())
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.hide()
        self.action = ""

    def show_state(self, level: str, text: str, label: str, chip: str) -> None:
        self.status.setText(text)
        self.status.show()
        self.chip.setText(chip)
        self.chip.setProperty("chip", level)
        repolish(self.chip)
        self.chip.updateGeometry()
        self.button.setText(label)
        self.button.setVisible(bool(label))
        self.button.setProperty("variant", "primary" if level == "warn" else "")
        repolish(self.button)


class SwitchRow(Row):
    def __init__(self, icon: str, tone: str, title: str, sub: str = "", switch: QCheckBox | None = None) -> None:
        super().__init__(icon, tone, title, sub)
        self.switch = switch or QCheckBox()
        self.switch.setText("")
        self.switch.setCursor(Qt.PointingHandCursor)
        self.switch.setAccessibleName(title)
        self.trail(self.switch)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("clickable", "true")

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.switch.isEnabled():
            self.switch.toggle()
        super().mouseReleaseEvent(event)


class SwitchGroup:
    def __init__(self, parent: QVBoxLayout, title: str, icons: dict[str, tuple[str, str]] | None = None) -> None:
        parent.addSpacing(12)
        parent.addWidget(section(title))
        self.box = QVBoxLayout()
        self.box.setSpacing(1)
        parent.addLayout(self.box)
        self.icons = icons or {}
        self.rows: list[QWidget] = []

    def addWidget(self, widget: QWidget) -> QWidget:
        if isinstance(widget, QCheckBox):
            from nikki.ui.ui_polish import strip_emoji

            title = strip_emoji(widget.text())
            icon, tone = next((v for k, v in self.icons.items() if k.lower() in title.lower()), ("settings", "grey"))
            widget = SwitchRow(icon, tone, title, widget.toolTip(), switch=widget)
        self.box.addWidget(widget)
        self.rows.append(widget)
        regroup(self.rows)
        return widget


class LinkRow(QPushButton):
    def __init__(self, icon: str, tone: str, title: str, sub: str = "", trailing: str = "chevron") -> None:
        super().__init__()
        self.setObjectName("linkRow")
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 14, 20, 14)
        row.setSpacing(16)
        if icon:
            row.addWidget(IconBadge(icon, tone))
        col, self.title, self.sub = texts(title, sub)
        row.addLayout(col, 1)
        if trailing:
            row.addWidget(glyph_label(trailing))
        self.setMinimumHeight(76 if sub else 60)


class ExpandRow(QFrame):
    toggled = Signal(bool)

    def __init__(self, icon: str, tone: str, title: str, sub: str = "") -> None:
        super().__init__()
        self.setObjectName("row")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = QPushButton()
        self.header.setObjectName("expandHead")
        self.header.setCursor(Qt.PointingHandCursor)
        self.header.setAccessibleName(title)
        head = QHBoxLayout(self.header)
        head.setContentsMargins(20, 14, 20, 14)
        head.setSpacing(16)
        if icon:
            head.addWidget(IconBadge(icon, tone))
        col, self.title, self.sub = texts(title, sub)
        head.addLayout(col, 1)
        self._chevron = glyph_label("chevron_down")
        head.addWidget(self._chevron)
        self.header.clicked.connect(lambda: self.set_open(self.body.isHidden()))
        outer.addWidget(self.header)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(76, 0, 24, 16)
        self.body_layout.setSpacing(10)
        self.body.hide()
        outer.addWidget(self.body)

    def set_open(self, on: bool) -> None:
        if on != self.body.isHidden():
            return
        self.body.setVisible(on)
        self._chevron.setText(glyph("chevron_up" if on else "chevron_down")[0])
        self.toggled.emit(on)


def phrase_label(phrase: str, note: str = "") -> QLabel:
    from html import escape

    body = f"<span style='color:{M['on']}'>{escape(phrase)}</span>"
    if note:
        body += f"<br><span style='color:{M['onv']}; font-size:13px'>{escape(note)}</span>"
    label = QLabel(body)
    label.setTextFormat(Qt.RichText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def scroll_page(body: QWidget) -> QWidget:
    page = QWidget()
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(body)
    outer.addWidget(scroll)
    return page


def search_field(placeholder: str) -> QLineEdit:
    field = QLineEdit()
    field.setObjectName("search")
    field.setPlaceholderText(placeholder)
    field.setClearButtonEnabled(True)
    field.addAction(glyph_icon("search", M["onv"]), QLineEdit.LeadingPosition)
    field.setAccessibleName(placeholder)
    return field
