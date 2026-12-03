"""Short notes at the bottom of the screen, like an Android snackbar: Nikki
is ready, the Hub is opening, the brain is in basic mode.

show() runs on the Qt thread. post() is safe from any thread once
install() has run on the Qt thread; before that it is dropped."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from nikki.ui.ui_material import M, IconBadge

_GAP = 10
_BOTTOM = 28
_shown: list[Toast] = []
_poster: _Poster | None = None


class Toast(QWidget):
    def __init__(self, title: str, text: str = "", icon: str = "info", tone: str = "purple",
                 ms: int = 4500, action: tuple[str, Callable[[], None]] | None = None) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName("toast")
        self.setAccessibleName(f"{title}. {text}".strip(". "))
        card = QWidget(self)
        card.setObjectName("toastCard")
        card.setStyleSheet(
            f"QWidget#toastCard {{ background: {M['highest']}; border: 1px solid {M['ov']}; border-radius: 18px; }}"
            f"QLabel#toastTitle {{ color: {M['on']}; font-size: 15px; font-weight: 600; background: transparent; }}"
            f"QLabel#toastText {{ color: {M['onv']}; font-size: 13px; background: transparent; }}"
            f"QPushButton#toastAction {{ color: {M['primary']}; background: transparent; border: none; "
            f"font-size: 14px; font-weight: 600; padding: 6px 10px; min-height: 0; }}"
            f"QPushButton#toastAction:hover {{ background: {M['high']}; border-radius: 12px; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(card)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 14, 12)
        row.setSpacing(14)
        self.badge = IconBadge(icon, tone, 36)
        row.addWidget(self.badge, 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = QLabel(title)
        self.title.setObjectName("toastTitle")
        self.text = QLabel(text)
        self.text.setObjectName("toastText")
        self.text.setWordWrap(True)
        self.text.setVisible(bool(text))
        col.addWidget(self.title)
        col.addWidget(self.text)
        row.addLayout(col, 1)
        self.action = None
        if action is not None:
            label, run = action
            self.action = QPushButton(label)
            self.action.setObjectName("toastAction")
            self.action.setCursor(Qt.PointingHandCursor)
            self.action.clicked.connect(lambda: (run(), self.dismiss()))
            row.addWidget(self.action, 0, Qt.AlignVCenter)
        self.setFixedWidth(420)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._ms = ms
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(180)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._closing = False

    def update_text(self, title: str, text: str = "", icon: str = "", tone: str = "purple") -> None:
        self.title.setText(title)
        self.text.setText(text)
        self.text.setVisible(bool(text))
        if icon:
            self.badge.set_icon(icon, tone)
        self.adjustSize()
        _arrange()

    def popup(self) -> Toast:
        self.adjustSize()
        _shown.append(self)
        _arrange()
        self.setWindowOpacity(0.0)
        self.show()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        if self._ms > 0:
            self._timer.start(self._ms)
        return self

    def dismiss(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._timer.stop()
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self.close)
        self._fade.start()

    def closeEvent(self, event) -> None:
        if self in _shown:
            _shown.remove(self)
        _arrange()
        super().closeEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.dismiss()
        super().mouseReleaseEvent(event)


def _arrange() -> None:
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return
    area = screen.availableGeometry()
    bottom = area.bottom() - _BOTTOM
    for toast in reversed(_shown):
        toast.move(area.center().x() - toast.width() // 2, bottom - toast.height())
        bottom -= toast.height() + _GAP


def show(title: str, text: str = "", icon: str = "info", tone: str = "purple", ms: int = 4500,
         action: tuple[str, Callable[[], None]] | None = None) -> Toast | None:
    if QApplication.instance() is None:
        return None
    return Toast(title, text, icon, tone, ms, action).popup()


def busy(title: str, text: str = "") -> Toast | None:
    toast = show(title, text, "sync", "blue", ms=0)
    app = QApplication.instance()
    if toast is not None and app is not None:
        for _ in range(3):
            app.processEvents()
    return toast


class _Poster(QObject):
    note = Signal(str, str, str, str, int)

    def __init__(self) -> None:
        super().__init__()
        self.note.connect(lambda title, text, icon, tone, ms: show(title, text, icon, tone, ms))


def install() -> None:
    global _poster
    if _poster is None and QApplication.instance() is not None:
        _poster = _Poster()


def post(title: str, text: str = "", icon: str = "info", tone: str = "purple", ms: int = 6000) -> bool:
    if _poster is None:
        return False
    _poster.note.emit(title, text, icon, tone, ms)
    return True
