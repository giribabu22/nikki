"""The card that shows while Nikki starts, so a launch never looks like
nothing happened: her badge, what is loading, and how far along it is.

start() makes the Qt app if there is none and shows the card; step() and
finish() do nothing when no card is up, so callers need not check."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from nikki.ui import ui_logo
from nikki.ui.ui_material import M

_current: Splash | None = None


class Splash(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName("splash")
        self.setAccessibleName("Nikki is starting")
        card = QWidget(self)
        card.setObjectName("splashCard")
        card.setStyleSheet(
            f"QWidget#splashCard {{ background: {M['con']}; border: 1px solid {M['ov']}; border-radius: 28px; }}"
            f"QLabel#splashTitle {{ color: {M['on']}; font-size: 22px; font-weight: 600; background: transparent; }}"
            f"QLabel#splashStatus {{ color: {M['onv']}; font-size: 14px; background: transparent; }}"
            f"QProgressBar {{ background: {M['highest']}; border: none; border-radius: 3px; max-height: 6px; }}"
            f"QProgressBar::chunk {{ background: {M['primary']}; border-radius: 3px; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(card)
        col = QVBoxLayout(card)
        col.setContentsMargins(28, 26, 28, 26)
        col.setSpacing(18)
        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(ui_logo.LogoBadge(56))
        names = QVBoxLayout()
        names.setSpacing(2)
        title = QLabel("Nikki")
        title.setObjectName("splashTitle")
        self.status = QLabel("Starting…")
        self.status.setObjectName("splashStatus")
        names.addWidget(title)
        names.addWidget(self.status)
        head.addLayout(names, 1)
        col.addLayout(head)
        col.addStretch(1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        col.addWidget(self.bar)
        self.setFixedSize(400, 150)
        self._grow = QPropertyAnimation(self.bar, b"value", self)
        self._grow.setDuration(400)
        self._grow.setEasingCurve(QEasingCurve.OutCubic)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(220)

    def place(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())

    def step(self, text: str, percent: int) -> None:
        self.status.setText(text)
        self._grow.stop()
        self._grow.setStartValue(self.bar.value())
        self._grow.setEndValue(max(self.bar.value(), min(percent, 100)))
        self._grow.start()
        _pump()

    def finish(self) -> None:
        self._grow.stop()
        self.bar.setValue(100)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self.close)
        self._fade.start()


def _pump() -> None:
    app = QApplication.instance()
    if app is not None:
        for _ in range(4):
            app.processEvents()


def start(text: str = "Starting…") -> Splash | None:
    global _current
    app = QApplication.instance() or QApplication([])
    from nikki.ui import theme as _theme

    _theme.apply_app_theme(app)
    ui_logo.install(app)
    _current = Splash()
    _current.place()
    _current.status.setText(text)
    _current.show()
    _pump()
    return _current


def current() -> Splash | None:
    return _current


def step(text: str, percent: int) -> None:
    if _current is not None:
        _current.step(text, percent)


def finish() -> None:
    global _current
    if _current is not None:
        _current.finish()
        _current = None
