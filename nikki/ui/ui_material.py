from __future__ import annotations

import re
import tempfile
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QImage, QPainter, QPainterPath, QPen, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLabel,
    QPushButton,
    QSlider,
    QWidget,
)

M = {
    "bg": "#050505",
    "low": "#121214",
    "con": "#1c1c1e",
    "high": "#262629",
    "highest": "#313135",
    "on": "#fafafa",
    "onv": "#a1a1a8",
    "outline": "#6c6c73",
    "ov": "#2e2e32",
    "primary": "#3e91ff",
    "on_primary": "#ffffff",
    "pc": "#10284d",
    "on_pc": "#ffffff",
    "sc": "#1b2d4a",
    "on_sc": "#d6e6ff",
    "green": "#4cd380",
    "green_c": "#12341f",
    "amber": "#ffb340",
    "amber_c": "#3d2a08",
    "red": "#ff6b5e",
    "red_c": "#5c1712",
    "blue": "#6aaeff",
    "blue_c": "#10284d",
    "pink": "#ff7aa6",
    "pink_c": "#4d1428",
    "gold": "#f2c14e",
    "gold_c": "#3d2f0a",
}

LIGHT_M = {
    "bg": "#f6f7fb",
    "low": "#ffffff",
    "con": "#ffffff",
    "high": "#eceef4",
    "highest": "#e1e4ec",
    "on": "#16181d",
    "onv": "#585d69",
    "outline": "#8a8f9c",
    "ov": "#d5d9e2",
    "primary": "#165fc4",
    "on_primary": "#ffffff",
    "pc": "#dce9ff",
    "on_pc": "#0b2a5b",
    "sc": "#e4edfb",
    "on_sc": "#163a6b",
    "green": "#146b3a",
    "green_c": "#dcf4e6",
    "amber": "#9a5b00",
    "amber_c": "#fff1d9",
    "red": "#c4291e",
    "red_c": "#fde4e1",
    "blue": "#165fc4",
    "blue_c": "#dce9ff",
    "pink": "#b3185a",
    "pink_c": "#fde4ee",
    "gold": "#8a6200",
    "gold_c": "#fff3cc",
}


def _apply_theme() -> None:
    from nikki.ui import theme as _theme

    if not _theme.system_is_dark():
        M.update(LIGHT_M)


_apply_theme()

TONES = {
    "purple": ("#8b6cf6", "#ffffff"),
    "blue": ("#3e91ff", "#ffffff"),
    "green": ("#2fbf71", "#ffffff"),
    "orange": ("#ff8a2b", "#ffffff"),
    "pink": ("#ff4f8b", "#ffffff"),
    "teal": ("#19b5a9", "#ffffff"),
    "grey": ("#7d7d85", "#ffffff"),
    "gold": ("#e0a526", "#ffffff"),
    "red": ("#f0483e", "#ffffff"),
}

_GLYPHS = {
    "home": ("\ue80f", "🏠"),
    "chat": ("\ue8bd", "💬"),
    "devices": ("\ue772", "🎛️"),
    "brain": ("\ue99a", "🧠"),
    "settings": ("\ue713", "⚙️"),
    "help": ("\ue897", "❓"),
    "mic": ("\ue720", "🎙️"),
    "speaker": ("\ue767", "🔊"),
    "camera": ("\ue722", "📷"),
    "shield": ("\uea18", "🛡️"),
    "restart": ("\ue72c", "🚀"),
    "repair": ("\ue90f", "🩺"),
    "person": ("\ue77b", "🙂"),
    "power": ("\ue7e8", "⏻"),
    "keyboard": ("\ue765", "⌨️"),
    "chevron": ("\ue76c", "›"),
    "chevron_down": ("\ue70d", "⌄"),
    "chevron_up": ("\ue70e", "⌃"),
    "tasks": ("\ue774", "🧭"),
    "calendar": ("\ue787", "📅"),
    "games": ("\ue7fc", "🎮"),
    "moves": ("\ue805", "🚶"),
    "palette": ("\ue790", "🎨"),
    "eye": ("\ue890", "👁️"),
    "screen": ("\ue7f4", "🖥️"),
    "search": ("\ue721", "🔍"),
    "mute": ("\ue74f", "🔇"),
    "history": ("\ue81c", "🕘"),
    "note": ("\ue70b", "📝"),
    "chart": ("\ue9d2", "📊"),
    "info": ("\ue946", "ℹ️"),
    "lock": ("\ue72e", "🔒"),
    "bulb": ("\uea80", "💡"),
    "send": ("\ue724", "➤"),
    "check": ("\ue73e", "✓"),
    "timer": ("\ue916", "⏱️"),
    "music": ("\uec4f", "🎵"),
    "download": ("\ue896", "⬇️"),
    "sync": ("\ue895", "🔄"),
    "bug": ("\uebe8", "🐞"),
    "access": ("\ue776", "♿"),
    "hand": ("\ue815", "✋"),
    "star": ("\ue734", "⭐"),
    "emoji": ("\ue76e", "😊"),
    "open": ("\ue8a7", "↗"),
    "list": ("\ue71d", "☰"),
    "warning": ("\ue7ba", "⚠️"),
    "folder": ("\ue8b7", "📁"),
    "talk": ("\ue8f2", "🗨️"),
    "flash": ("\ue945", "⚡"),
    "window": ("\ue7c4", "🪟"),
}


_FAMILIES = {
    "dark0": ("#090d16", "#0b0f19", "#0f172a", "#1e1b4b"),
    "dark1": ("#1e293b",),
    "line": ("#334155",),
    "line2": ("#475569", "#64748b"),
    "muted": ("#94a3b8", "#cbd5e1"),
    "text": ("#f8fafc", "#e2e8f0", "#f1f5f9", "#ffffff"),
    "accent": ("#6366f1", "#4f46e5", "#8b5cf6", "#a855f7", "#818cf8", "#a5b4fc", "#c4b5fd"),
    "blue": ("#3b82f6", "#38bdf8", "#93c5fd", "#7dd3fc", "#0284c7", "#0369a1", "#0c4a6e"),
    "green": ("#10b981", "#6ee7b7", "#064e3b", "#22c55e", "#34d399"),
    "amber": ("#f59e0b", "#fcd34d", "#451a03", "#fbbf24"),
    "red": ("#ef4444", "#dc2626", "#f87171"),
    "pink": ("#ec4899",),
}

_ROLES = {
    "dark0": (M["bg"], M["bg"]),
    "dark1": (M["high"], M["high"]),
    "line": (M["highest"], M["ov"]),
    "line2": (M["ov"], M["outline"]),
    "muted": (M["ov"], M["onv"]),
    "text": (M["on"], M["on"]),
    "accent": (M["pc"], M["primary"]),
    "blue": (M["blue_c"], M["blue"]),
    "green": (M["green_c"], M["green"]),
    "amber": (M["amber_c"], M["amber"]),
    "red": (M["red_c"], M["red"]),
    "pink": (M["pink_c"], M["pink"]),
}

_COLOR_MAP = {
    hexv: _ROLES[family]
    for family, values in _FAMILIES.items()
    for hexv in values
}

_DECL = re.compile(r"([a-zA-Z-]+)(\s*:\s*)([^;{}]+)")
_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_RADIUS = re.compile(r"border-radius\s*:\s*(\d+)px")
_BTN_RADIUS = re.compile(r"border-radius\s*:\s*[^;{}]+;?")
_PAD = re.compile(r"padding\s*:\s*(\d+)px")


_ICON_FAMILY_CACHE: str | None = None
_ASSETS_CACHE_KEY: tuple[str, ...] | None = None
_ASSETS_CACHE: dict[str, str] | None = None


def icon_family() -> str:
    global _ICON_FAMILY_CACHE
    if _ICON_FAMILY_CACHE is None:
        families = set(QFontDatabase.families())
        found = ""
        for name in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
            if name in families:
                found = name
                break
        _ICON_FAMILY_CACHE = found
    return _ICON_FAMILY_CACHE


def glyph(name: str) -> tuple[str, str]:
    symbol, emoji = _GLYPHS.get(name, ("", "•"))
    family = icon_family()
    return (symbol, family) if family and symbol else (emoji, "")


def glyph_icon(name: str, color: str = "", size: int = 20) -> QIcon:
    from PySide6.QtGui import QFont, QPixmap

    text, family = glyph(name)
    icon = QIcon()
    for scale in (1, 2):
        pix = QPixmap(size * scale, size * scale)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        font = QFont(family) if family else QFont()
        font.setPixelSize(int(size * scale * (0.8 if family else 0.7)))
        p.setFont(font)
        p.setPen(QColor(color or M["onv"]))
        p.drawText(QRectF(0, 0, size * scale, size * scale), Qt.AlignCenter, text)
        p.end()
        pix.setDevicePixelRatio(scale)
        icon.addPixmap(pix)
    return icon


def remap_css(css: str, role_hint: str = "") -> str:
    if not css or "#" not in css:
        return css

    def fix_decl(m: re.Match) -> str:
        prop, sep, value = m.group(1), m.group(2), m.group(3)
        slot = 0 if prop.lower().startswith("background") or role_hint == "bg" else 1

        def fix_hex(h: re.Match) -> str:
            mapped = _COLOR_MAP.get(h.group(0).lower())
            return mapped[slot] if mapped else h.group(0)

        return prop + sep + _HEX.sub(fix_hex, value)

    return _DECL.sub(fix_decl, css)


_BASE_BLOCK = re.compile(r"(QPushButton\s*\{)([^}]*)(\})")


def _pill(body: str) -> str:
    body = _BTN_RADIUS.sub("", body).strip().rstrip(";").strip()
    if not body:
        return ""
    pad = _PAD.search(body)
    radius = min(18, int(pad.group(1)) + 8) if pad else 18
    return f"{body}; border-radius: {radius}px;"


def _restyle(widget: QWidget) -> None:
    if widget.property("material_native"):
        return
    css = widget.styleSheet()
    if not css:
        return
    new = remap_css(css)
    extra = getattr(widget, "_material_css", "")
    if extra and not new.endswith(extra):
        new += extra
    if isinstance(widget, QPushButton) and not widget.property("pill"):
        new = new.replace("font-weight: bold", "font-weight: 600")
        if "{" not in new:
            new = _pill(new)
        else:
            new = _BASE_BLOCK.sub(lambda b: b.group(1) + " " + _pill(b.group(2)) + " " + b.group(3), new, count=1)
    elif not extra and not isinstance(widget, (QAbstractButton, QLabel)) and not widget.property("preserve_radius"):
        new = _RADIUS.sub(lambda r: "border-radius: 20px" if 6 <= int(r.group(1)) <= 14 else r.group(0), new)
    if new != css:
        widget.setStyleSheet(new)


def _refresh(root: QWidget) -> None:
    root._material_fresh = True
    root.style().unpolish(root)
    root.style().polish(root)
    root.update()


def _combo_popup_open(combo: QComboBox) -> bool:
    view = combo.view()
    return view is not None and view.isVisible()


def _should_block_wheel(obj) -> bool:
    if not isinstance(obj, QWidget):
        return False
    if isinstance(obj, QComboBox):
        return not _combo_popup_open(obj)
    if isinstance(obj, (QAbstractSpinBox, QSlider)):
        return not obj.hasFocus()
    # Child widget inside a closed QComboBox (e.g., editable line edit),
    # while leaving the combo's popup view and its scrollbars untouched.
    parent = obj.parentWidget()
    while parent is not None:
        if isinstance(parent, QComboBox):
            view = parent.view()
            if view is not None and (obj is view or view.isAncestorOf(obj)):
                return False
            return not _combo_popup_open(parent)
        if parent.isWindow():
            break
        parent = parent.parentWidget()
    return False


class _WheelGuard(QObject):
    """App-wide filter so mouse-wheel scrolling over a closed dropdown (or
    unfocused spinbox/slider) scrolls the page instead of changing values."""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._forwarding = False

    def eventFilter(self, obj, event) -> bool:
        if self._forwarding or event.type() != QEvent.Wheel:
            return False
        if not _should_block_wheel(obj):
            return False
        event.ignore()
        gpos = event.globalPosition()
        target = obj.parentWidget()
        self._forwarding = True
        try:
            while target is not None:
                if not _should_block_wheel(target):
                    ppos = QPointF(target.mapFromGlobal(gpos.toPoint()))
                    fwd = QWheelEvent(
                        ppos,
                        gpos,
                        event.pixelDelta(),
                        event.angleDelta(),
                        event.buttons(),
                        event.modifiers(),
                        event.phase(),
                        event.inverted(),
                    )
                    fwd.ignore()
                    QApplication.sendEvent(target, fwd)
                    if fwd.isAccepted():
                        break
                if target.isWindow():
                    break
                target = target.parentWidget()
        finally:
            self._forwarding = False
        return True


def install_wheel_guard(app=None):
    target = app if app is not None else QApplication.instance()
    if target is None:
        return None
    guard = getattr(target, "_material_wheel_guard", None)
    if guard is None:
        guard = _WheelGuard(target)
        target.installEventFilter(guard)
        target._material_wheel_guard = guard
    return guard


class _Watcher(QObject):
    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._busy = False

    def watch(self, widget: QWidget) -> None:
        for w in [widget, *widget.findChildren(QWidget)]:
            if w.property("_material_watched"):
                continue
            w.setProperty("_material_watched", True)
            w.installEventFilter(self)
            _restyle(w)

    def eventFilter(self, obj, event) -> bool:
        if self._busy:
            return False
        kind = event.type()
        if kind == QEvent.StyleChange and isinstance(obj, QWidget):
            self._busy = True
            try:
                _restyle(obj)
            finally:
                self._busy = False
        elif kind == QEvent.ChildAdded and isinstance(event.child(), QWidget):
            child = event.child()
            if not child.property("_material_watched"):
                self._busy = True
                try:
                    self.watch(child)
                finally:
                    self._busy = False
        return False


def _asset_dir() -> Path:
    path = Path(tempfile.gettempdir()) / "nikki_ui"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save(name: str, w: int, h: int, draw) -> None:
    for scale, suffix in ((1, ""), (2, "@2x")):
        img = QImage(w * scale, h * scale, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(scale, scale)
        draw(p)
        p.end()
        img.save(str(_asset_dir() / f"{name}{suffix}.png"))


def _switch(on: bool, disabled: bool = False):
    def draw(p: QPainter) -> None:
        track = QRectF(1, 1, 50, 30)
        if on:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(M["primary"] if not disabled else M["ov"]))
            p.drawRoundedRect(track, 15, 15)
            p.setBrush(QColor(M["on_primary"] if not disabled else M["outline"]))
            p.drawEllipse(QPointF(36, 16), 12, 12)
        else:
            p.setPen(QPen(QColor(M["outline"] if not disabled else M["ov"]), 2))
            p.setBrush(QColor(M["highest"]))
            p.drawRoundedRect(track, 15, 15)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(M["outline"] if not disabled else M["ov"]))
            p.drawEllipse(QPointF(16, 16), 8, 8)
    return draw


def _chevron_down(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(3, 5)
    path.lineTo(7, 9)
    path.lineTo(11, 5)
    p.setPen(QPen(QColor(M["onv"]), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def _chevron_right(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(5, 3)
    path.lineTo(9, 7)
    path.lineTo(5, 11)
    p.setPen(QPen(QColor(M["onv"]), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def _check(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(3.5, 9.5)
    path.lineTo(7, 13)
    path.lineTo(14.5, 5.5)
    p.setPen(QPen(QColor(M["primary"]), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def _make_assets() -> dict[str, str]:
    global _ASSETS_CACHE_KEY, _ASSETS_CACHE
    key = (M["primary"], M["on_primary"], M["outline"], M["highest"], M["ov"], M["onv"])
    if _ASSETS_CACHE is not None and _ASSETS_CACHE_KEY == key:
        if all(Path(p).exists() for p in _ASSETS_CACHE.values()):
            return _ASSETS_CACHE
    files = {
        "switch_on": (52, 32, _switch(True)),
        "switch_off": (52, 32, _switch(False)),
        "switch_on_dis": (52, 32, _switch(True, True)),
        "switch_off_dis": (52, 32, _switch(False, True)),
        "chevron_down": (14, 14, _chevron_down),
        "chevron_right": (14, 14, _chevron_right),
        "check": (18, 18, _check),
    }
    for name, (w, h, draw) in files.items():
        _save(name, w, h, draw)
    _ASSETS_CACHE_KEY = key
    _ASSETS_CACHE = {name: (_asset_dir() / f"{name}.png").as_posix() for name in files}
    return _ASSETS_CACHE


def _theme_tokens() -> dict[str, str]:
    is_dark = M["bg"].lower() == "#050505"
    if is_dark:
        return {
            "btn_hover": "#2b3f61",
            "btn_pressed": "#354d75",
            "btn_dis_bg": "#1f1f22",
            "btn_dis_fg": "#5d5d63",
            "primary_hover": "#5aa2ff",
            "primary_pressed": "#2d7ee6",
            "text_hover": "rgba(62, 145, 255, 0.14)",
            "expand_hover": "rgba(255, 255, 255, 0.05)",
            "card_border": "none",
            "row_border": "none",
            "sidebar_border": "none",
            "hero_bg": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d4fa3, stop:1 #0c2148)",
            "hero_sub": "#c7d9f7",
            "hero_btn": "rgba(255, 255, 255, 0.14)",
            "hero_btn_hover": "rgba(255, 255, 255, 0.24)",
        }
    return {
        "btn_hover": "#d3e2fa",
        "btn_pressed": "#bfd5f7",
        "btn_dis_bg": "#eceef4",
        "btn_dis_fg": "#8a8f9c",
        "primary_hover": "#114fa5",
        "primary_pressed": "#0d4088",
        "text_hover": "rgba(22, 95, 196, 0.10)",
        "expand_hover": "rgba(22, 24, 29, 0.04)",
        "card_border": f"1px solid {M['ov']}",
        "row_border": f"1px solid {M['ov']}",
        "sidebar_border": f"1px solid {M['ov']}",
        "hero_bg": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d4fa3, stop:1 #163a7a)",
        "hero_sub": "#dbe7fc",
        "hero_btn": "rgba(255, 255, 255, 0.18)",
        "hero_btn_hover": "rgba(255, 255, 255, 0.28)",
    }


def stylesheet() -> str:
    a = _make_assets()
    m = M
    t = _theme_tokens()
    return f"""
QWidget {{ color: {m['on']}; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 14px; }}
QMainWindow, QDialog, QWidget#hubRoot {{ background: {m['bg']}; }}
QLabel {{ background: transparent; border: none; padding: 0;}}
QListWidget, QListView, QTreeWidget, QTreeView, QTableWidget, QTableView {{ background: {m['con']}; color: {m['on']};
    border: 1px solid {m['ov']}; border-radius: 16px; padding: 6px; outline: none;
    alternate-background-color: {m['high']}; selection-background-color: {m['sc']}; selection-color: {m['on_sc']}; }}
QListWidget::item, QListView::item, QTreeView::item {{ padding: 6px 8px; border-radius: 10px; }}
QListWidget::item:selected, QListView::item:selected, QTreeView::item:selected {{ background: {m['sc']}; color: {m['on_sc']}; }}
QListWidget::item:hover, QListView::item:hover, QTreeView::item:hover {{ background: {m['high']}; }}
QHeaderView::section {{ background: {m['high']}; color: {m['onv']}; border: none; padding: 6px 10px; }}
QPushButton {{ background: {m['sc']}; color: {m['on_sc']}; border: none; border-radius: 18px;
    padding: 9px 20px; font-weight: 600; min-height: 20px; }}
QPushButton:hover {{ background: {t['btn_hover']}; }}
QPushButton:pressed {{ background: {t['btn_pressed']}; }}
QPushButton:disabled {{ background: {t['btn_dis_bg']}; color: {t['btn_dis_fg']}; }}
QPushButton[variant="primary"] {{ background: {m['primary']}; color: {m['on_primary']}; }}
QPushButton[variant="primary"]:hover {{ background: {t['primary_hover']}; }}
QPushButton[variant="primary"]:pressed {{ background: {t['primary_pressed']}; }}
QPushButton[variant="text"] {{ background: transparent; color: {m['primary']}; padding: 8px 12px; }}
QPushButton[variant="text"]:hover {{ background: {t['text_hover']}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
    background: {m['highest']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 12px;
    padding: 8px 12px; selection-background-color: {m['pc']}; selection-color: {m['on_pc']}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 2px solid {m['primary']}; }}
QTextBrowser {{ background: {m['con']}; border: {t['card_border']}; border-radius: 20px; padding: 10px; }}
QComboBox {{ background: {m['highest']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 12px;
    padding: 8px 36px 8px 14px; min-height: 20px; }}
QComboBox:hover {{ border-color: {m['outline']}; }}
QComboBox::drop-down {{ border: none; width: 32px; }}
QComboBox::down-arrow {{ image: url({a['chevron_down']}); width: 14px; height: 14px; }}
QComboBox QAbstractItemView {{ background: {m['high']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 12px;
    padding: 6px; selection-background-color: {m['sc']}; selection-color: {m['on_sc']}; outline: none; }}
QCheckBox {{ spacing: 12px; background: transparent; }}
QCheckBox::indicator {{ width: 52px; height: 32px; border: none; background: transparent; border-radius: 0; }}
QCheckBox::indicator:unchecked {{ border: none; background: transparent; image: url({a['switch_off']}); }}
QCheckBox::indicator:checked {{ border: none; background: transparent; image: url({a['switch_on']}); }}
QCheckBox::indicator:unchecked:disabled {{ border: none; background: transparent; image: url({a['switch_off_dis']}); }}
QCheckBox::indicator:checked:disabled {{ border: none; background: transparent; image: url({a['switch_on_dis']}); }}
QRadioButton {{ spacing: 10px; background: transparent; }}
QRadioButton::indicator {{ width: 18px; height: 18px; border-radius: 11px; border: 2px solid {m['outline']}; }}
QRadioButton::indicator:checked {{ border: 2px solid {m['primary']};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
    stop:0 {m['primary']}, stop:0.5 {m['primary']}, stop:0.56 transparent); }}
QGroupBox {{ background: {m['con']}; border: {t['card_border']}; border-radius: 20px; margin-top: 28px;
    padding: 18px 16px 16px 16px; font-size: 14px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 16px; top: 4px; padding: 0; color: {m['primary']}; }}
QSlider::groove:horizontal {{ height: 4px; background: {m['highest']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {m['primary']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {m['primary']}; width: 6px; margin: -10px 0; border-radius: 3px; }}
QProgressBar {{ background: {m['highest']}; border: none; border-radius: 4px; height: 8px; text-align: center;
    color: transparent; }}
QProgressBar::chunk {{ background: {m['primary']}; border-radius: 4px; }}
QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar::tab {{ background: transparent; color: {m['onv']}; padding: 8px 18px; border-radius: 16px; margin: 2px; }}
QTabBar::tab:selected {{ background: {m['sc']}; color: {m['on_sc']}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: {m['ov']}; border-radius: 3px; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: {m['outline']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px 4px; }}
QScrollBar::handle:horizontal {{ background: {m['ov']}; border-radius: 3px; min-width: 40px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none; border: none; width: 0; height: 0; }}
QToolTip {{ background: {m['highest']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 8px; padding: 6px 10px; }}
QMenu {{ background: {m['con']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 12px; padding: 6px; }}
QMenu::item {{ padding: 8px 18px; border-radius: 8px; }}
QMenu::item:selected {{ background: {m['sc']}; color: {m['on_sc']}; }}
QMessageBox {{ background: {m['high']}; }}
QFrame#sidebar {{ background: {m['low']}; border: {t['sidebar_border']}; border-radius: 22px; }}
QLabel#brand {{ font-size: 21px; font-weight: 700; color: {m['on']}; }}
QLabel#pageTitle {{ font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-size: 30px; font-weight: 600; color: {m['on']}; }}
QLabel#pageSubtitle {{ font-size: 13px; color: {m['onv']}; }}
QLabel#section {{ font-size: 12px; font-weight: 700; color: {m['onv']}; padding: 8px 0 2px 16px; }}
QLabel#rowTitle {{ font-size: 15px; font-weight: 500; color: {m['on']}; }}
QLabel#rowSub {{ font-size: 13px; color: {m['onv']}; }}
QLabel#muted {{ font-size: 13px; color: {m['onv']}; }}
QPushButton[nav="true"] {{ background: transparent; border-radius: 14px; padding: 0; text-align: left;
    min-height: 36px; max-height: 36px; }}
QPushButton[nav="true"]:hover {{ background: {m['high']}; }}
QPushButton[nav="true"]:checked {{ background: {m['sc']}; }}
QPushButton[ghost="true"] {{ background: transparent; color: {m['onv']}; text-align: left;
    padding: 6px 14px; border-radius: 14px; min-height: 18px; }}
QPushButton[ghost="true"]:hover {{ background: {m['high']}; color: {m['on']}; }}
QFrame#row, QPushButton#linkRow {{ background: {m['con']}; border: {t['row_border']}; border-radius: 0px; }}
QPushButton#linkRow {{ padding: 0; text-align: left; min-height: 70px; }}
QPushButton#linkRow:hover {{ background: {m['high']}; }}
QFrame#row[group="first"], QPushButton#linkRow[group="first"] {{
    border-top-left-radius: 20px; border-top-right-radius: 20px; }}
QFrame#row[group="last"], QPushButton#linkRow[group="last"] {{
    border-bottom-left-radius: 20px; border-bottom-right-radius: 20px; }}
QFrame#row[group="only"], QPushButton#linkRow[group="only"] {{ border-radius: 20px; }}
QFrame#heroCard {{ border: none; border-radius: 22px; background: {t['hero_bg']}; }}
QLabel#heroTitle {{ font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-size: 28px; font-weight: 600;
    color: #ffffff; }}
QLabel#heroSub {{ font-size: 14px; color: {t['hero_sub']}; }}
QPushButton[variant="hero"] {{ background: {t['hero_btn']}; color: #ffffff; }}
QPushButton[variant="hero"]:hover {{ background: {t['hero_btn_hover']}; }}
QLabel[chip="ok"] {{ background: {m['green_c']}; color: {m['green']}; border-radius: 12px; padding: 3px 12px;
    min-height: 18px; font-size: 12px; font-weight: 600; }}
QLabel[chip="warn"] {{ background: {m['amber_c']}; color: {m['amber']}; border-radius: 12px; padding: 3px 12px;
    min-height: 18px; font-size: 12px; font-weight: 600; }}
QLabel[chip="off"] {{ background: {m['highest']}; color: {m['onv']}; border-radius: 12px; padding: 3px 12px;
    min-height: 18px; font-size: 12px; font-weight: 600; }}
QLabel[chip="busy"] {{ background: {m['pc']}; color: {m['on_pc']}; border-radius: 12px; padding: 3px 12px;
    min-height: 18px; font-size: 12px; font-weight: 600; }}
QFrame#row[clickable="true"]:hover {{ background: {m['high']}; }}
QPushButton#expandHead {{ background: transparent; border: none; border-radius: 0px; padding: 0; text-align: left;
    min-height: 64px; }}
QPushButton#expandHead:hover {{ background: {t['expand_hover']}; }}
QLineEdit#search {{ background: {m['high']}; border: 2px solid transparent; border-radius: 20px;
    padding: 8px 14px; min-height: 24px; font-size: 14px; }}
QLineEdit#search:focus {{ border: 2px solid {m['primary']}; background: {m['con']}; }}
QLabel#emptyState {{ font-size: 14px; color: {m['onv']}; padding: 24px; }}
QFrame#card {{ background: {m['con']}; border: {t['card_border']}; border-radius: 20px; }}
QLabel#cardTitle {{ font-size: 13px; font-weight: 700; color: {m['onv']}; }}
QLabel#bigNumber {{ font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-size: 38px; font-weight: 600; }}
QLabel#cardBody {{ font-size: 15px; color: {m['on']}; }}
QPushButton[seg="true"] {{ background: transparent; color: {m['onv']}; border-radius: 16px; padding: 7px 16px; }}
QPushButton[seg="true"]:checked {{ background: {m['primary']}; color: {m['on_primary']}; }}
QPushButton[variant="danger"] {{ background: {m['red_c']}; color: {m['red']}; }}
QPushButton[variant="ok"] {{ background: #1f8f55; color: #ffffff; }}
QPushButton[variant="ok"]:hover {{ background: #26a864; }}
QPushButton[small="true"] {{ padding: 6px 14px; min-height: 16px; font-size: 13px; }}
QFrame#bubbleMe {{ background: {m['primary']}; border: none; border-radius: 18px; }}
QFrame#bubbleNikki {{ background: {m['high']}; border: {t['card_border']}; border-radius: 18px; }}
QFrame#navPanel {{ background: transparent; }}
QLabel#navSection {{ font-size: 11px; font-weight: 700; color: {m['outline']}; padding: 10px 0 3px 12px; }}
QPushButton[chip="true"] {{ background: {m['con']}; color: {m['on']}; border: 1px solid {m['ov']};
    border-radius: 16px; padding: 6px 13px; font-weight: 500; font-size: 13px; min-height: 18px; }}
QPushButton[chip="true"]:hover {{ background: {m['high']}; border-color: {m['outline']}; }}
QPushButton#sendButton {{ background: {m['primary']}; border-radius: 22px; padding: 0; min-height: 0; }}
QPushButton#sendButton:hover {{ background: {t['primary_hover']}; }}
QFrame#screenBar {{ background: transparent; border: none; }}
QPushButton#openLiveBarBtn {{ background: {m['con']}; color: {m['on']}; border: 1px solid {m['ov']};
    border-radius: 12px; padding: 5px 12px; font-size: 12px; font-weight: 600; min-height: 16px; }}
QPushButton#openLiveBarBtn:hover {{ background: {m['high']}; border-color: {m['outline']}; }}
QFrame#homeQuickCard {{ background: {m['con']}; border: {t['card_border']}; border-radius: 18px; }}
QFrame#homeQuickCard:hover {{ background: {m['high']}; }}
"""


class IconBadge(QLabel):
    def __init__(self, name: str, tone: str = "purple", size: int = 40) -> None:
        super().__init__()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.set_icon(name, tone)

    def set_icon(self, name: str, tone: str) -> None:
        text, family = glyph(name)
        bg, fg = TONES.get(tone, TONES["purple"])
        size = self.width()
        font = f"font-family: '{family}'; font-size: {int(size * 0.45)}px;" if family else f"font-size: {int(size * 0.45)}px;"
        self.setText(text)
        self.setStyleSheet(f"QLabel {{ background: {bg}; color: {fg}; border-radius: {size // 2}px; {font} }}")


def theme(root: QWidget) -> None:
    install_wheel_guard()
    if not root.property("_material_themed"):
        root.setProperty("_material_themed", True)
        root._material_css = stylesheet()
        root.setStyleSheet(remap_css(root.styleSheet()) + root._material_css)
        root._material_watcher = _Watcher(root)
    root._material_watcher.watch(root)
    if root.isVisible():
        _refresh(root)
    else:
        root._material_fresh = True


def menu_css() -> str:
    m = M
    a = _make_assets()
    return (f"QMenu {{ background: {m['con']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 16px;"
            f" padding: 6px; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 14px; }}"
            f" QMenu::item {{ padding: 8px 36px 8px 14px; border-radius: 10px; background: transparent;"
            f" min-height: 20px; margin: 1px 0; }}"
            f" QMenu::item:selected {{ background: {m['high']}; color: {m['on']}; }}"
            f" QMenu::item:disabled {{ color: {m['outline']}; }}"
            f" QMenu::icon {{ padding-left: 12px; }}"
            f" QMenu::indicator {{ width: 18px; height: 18px; padding-left: 12px; }}"
            f" QMenu::indicator:checked {{ image: url({a['check']}); }}"
            f" QMenu::indicator:unchecked {{ image: none; }}"
            f" QMenu::right-arrow {{ image: url({a['chevron_right']}); width: 14px; height: 14px; padding-right: 12px; }}"
            f" QMenu::separator {{ height: 1px; background: {m['ov']}; margin: 6px 14px; }}"
            f" QWidget#menuHeader {{ background: transparent; }}"
            f" QLabel#menuTitle {{ font-size: 15px; font-weight: 600; color: {m['on']}; }}"
            f" QLabel#menuStatus {{ font-size: 12px; color: {m['onv']}; }}")


def style_menu(menu) -> None:
    from PySide6.QtWidgets import QMenu

    if not menu.styleSheet():
        menu.setStyleSheet(menu_css())
    menus = [menu, *menu.findChildren(QMenu)]
    for each in menus:
        each.setAttribute(Qt.WA_TranslucentBackground, True)
        each.setWindowFlag(Qt.FramelessWindowHint, True)
        each.setWindowFlag(Qt.NoDropShadowWindowHint, True)


def _theme_window(widget: QWidget) -> None:
    from PySide6.QtWidgets import QDialog, QMainWindow

    if not isinstance(widget, (QDialog, QMainWindow)) or widget.property("_material_themed"):
        return
    if widget.testAttribute(Qt.WA_TranslucentBackground):
        return
    from nikki.ui import ui_polish

    ui_polish.polish(widget)


def install(app) -> None:
    install_wheel_guard(app)

    def on_focus(window) -> None:
        if window is None:
            return
        for widget in app.topLevelWidgets():
            if widget.windowHandle() is window:
                _theme_window(widget)

    app._material_focus_hook = on_focus
    app.focusWindowChanged.connect(on_focus)
