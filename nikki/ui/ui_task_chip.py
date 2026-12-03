"""A one-line chip beside Nikki while a web task runs ("Reading 2 of 3
pages…") with Pause/Resume and Stop. It hides when no task is active."""
from __future__ import annotations

import threading
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from nikki.agent.milestones import chip_text
from nikki.ui import ui_material as mat

_ACTIVE = ("created", "planning", "running", "waiting_approval", "paused", "verifying")


class TaskChip(QFrame):
    _event = Signal(object)

    def __init__(self, runner: Any, control: Any = None, anchor: Optional[Callable[[], Optional[QWidget]]] = None,
                 progress: Optional[Callable[[], str]] = None) -> None:
        super().__init__(None)
        self.runner = runner
        if control is None:
            from nikki.agent import control as control_mod

            control = control_mod
        self._control = control
        self._anchor = anchor
        self._progress = progress or (lambda: "")
        self.setObjectName("taskChip")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        m = mat.M
        self.setStyleSheet(
            f"#taskChip {{ background: {m['high']}; border: 1px solid {m['ov']}; border-radius: 16px; }}"
            f"QLabel {{ color: {m['on']}; font-size: 12px; }}"
            f"QPushButton {{ background: {m['highest']}; color: {m['on']}; border: none; border-radius: 12px; padding: 4px 10px; font-size: 12px; }}"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(8)
        self.label = QLabel("")
        self.label.setMinimumWidth(180)
        self.label.setMaximumWidth(320)
        row.addWidget(self.label, 1)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(lambda: self._control.stop())
        row.addWidget(self.pause_btn)
        row.addWidget(self.stop_btn)
        self._event.connect(self._on_event)
        runner.add_listener(self._event.emit)
        self._linger = QTimer(self)
        self._linger.setSingleShot(True)
        self._linger.timeout.connect(self.hide)
        self.refresh()

    def _toggle_pause(self) -> None:
        if self.runner.view().get("status") == "paused":
            self._control.resume()
        else:
            self._control.pause()
        self.refresh()

    @Slot(object)
    def _on_event(self, event: dict) -> None:
        self.refresh()

    def refresh(self) -> None:
        view = self.runner.view() if getattr(self.runner, "task_id", None) else None
        status = (view or {}).get("status")
        self.label.setText(chip_text(view, self._progress() if status == "running" else ""))
        self.pause_btn.setText("Resume" if status == "paused" else "Pause")
        if status in _ACTIVE:
            self._linger.stop()
            self.pause_btn.setVisible(True)
            self.stop_btn.setVisible(True)
            self._place()
            if not self.isVisible():
                self.show()
        elif self.isVisible() and not self._linger.isActive():
            self.pause_btn.setVisible(False)
            self.stop_btn.setVisible(False)
            self._linger.start(4000)

    def _place(self) -> None:
        anchor = self._anchor() if self._anchor else None
        self.adjustSize()
        if anchor is not None and anchor.isVisible():
            geo = anchor.frameGeometry()
            screen = anchor.screen().availableGeometry() if anchor.screen() else None
            x = geo.center().x() - self.width() // 2
            y = geo.bottom() + 6
            if screen is not None:
                x = max(screen.left() + 4, min(x, screen.right() - self.width() - 4))
                if y + self.height() > screen.bottom():
                    y = geo.top() - self.height() - 6
            self.move(x, y)
            return
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.right() - self.width() - 16, area.bottom() - self.height() - 16)


def _bubble() -> Optional[QWidget]:
    app = QApplication.instance()
    if app is None:
        return None
    return next((w for w in app.topLevelWidgets() if hasattr(w, "open_app_window") and hasattr(w, "worker")), None)


class _Installer(QObject):
    request = Signal(object, object)

    def __init__(self) -> None:
        super().__init__()
        self.chip: Optional[TaskChip] = None
        self.request.connect(self._install)

    @Slot(object, object)
    def _install(self, runner: Any, progress: Any) -> None:
        if self.chip is not None and self.chip.runner is runner:
            self.chip.refresh()
            return
        self.chip = TaskChip(runner, anchor=_bubble, progress=progress)


_installer: Optional[_Installer] = None
_lock = threading.Lock()


def install(runner: Any, progress: Optional[Callable[[], str]] = None) -> bool:
    global _installer
    app = QApplication.instance()
    if app is None:
        return False
    with _lock:
        if _installer is None:
            _installer = _Installer()
            _installer.moveToThread(app.thread())
    _installer.request.emit(runner, progress)
    return True
