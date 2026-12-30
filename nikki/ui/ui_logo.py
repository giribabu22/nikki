from __future__ import annotations

import sys
from functools import lru_cache

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from nikki.core.config import PROJECT_ROOT

LOGO_DIR = PROJECT_ROOT / "nikki" / "assets" / "logo"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256, 512)
TRAY_SIZES = (16, 20, 24, 32, 40, 48, 64)
APP_ID = "Nikki.Companion"


def _file(size: int):
    return LOGO_DIR / f"nikki-{size}.png"


@lru_cache(maxsize=None)
def _source(px: int) -> QPixmap:
    best = next((s for s in SIZES if s >= px), SIZES[-1])
    return QPixmap(str(_file(best)))


@lru_cache(maxsize=64)
def pixmap(size: int, dpr: float = 1.0) -> QPixmap:
    px = max(1, round(size * dpr))
    pm = _source(px)
    if not pm.isNull() and pm.width() != px:
        pm = pm.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pm = QPixmap(pm)
    pm.setDevicePixelRatio(dpr)
    return pm


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    icon = QIcon()
    for size in SIZES:
        path = _file(size)
        if path.is_file():
            icon.addFile(str(path), QSize(size, size))
    return icon


@lru_cache(maxsize=None)
def tray_icon(status: str = "idle") -> QIcon:
    from nikki.ui.ui_shared import _COLORS

    if status == "idle" or status not in _COLORS:
        return app_icon()
    icon = QIcon()
    for size in TRAY_SIZES:
        pm = QPixmap(_source(size))
        if pm.isNull():
            continue
        if pm.width() != size:
            pm = pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        d = size * 0.46
        ring = max(1.0, size / 16)
        p.setPen(QPen(QColor("#ffffff"), ring))
        p.setBrush(_COLORS[status])
        p.drawEllipse(size - d - ring / 2, size - d - ring / 2, d, d)
        p.end()
        icon.addPixmap(pm)
    return icon


class LogoBadge(QWidget):
    def __init__(self, size: int = 40, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAccessibleName("Nikki")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(self.rect(), pixmap(self.width(), round(self.devicePixelRatioF(), 2)))
        p.end()


def install(app) -> None:
    if app.property("_nikki_logo"):
        return
    app.setProperty("_nikki_logo", True)
    app.setWindowIcon(app_icon())
    if sys.platform.startswith("linux"):
        app.setDesktopFileName("nikki")
    elif sys.platform == "win32" and not getattr(sys, "frozen", False):
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_logo:100", _nikki_exc)
