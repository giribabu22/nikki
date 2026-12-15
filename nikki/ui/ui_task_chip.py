"""A one-line chip beside Nikki while a web task runs ("Reading 2 of 3
pages…") with Pause/Resume and Stop. It hides when no task is active."""
from __future__ import annotations

import threading
import weakref
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from nikki.agent.milestones import chip_text
from nikki.ui import ui_material as mat

_ACTIVE = ("created", "planning", "running", "waiting_approval", "paused", "verifying")


class TaskChip(QFrame):
    _event = Signal(object)
    _bus_event = Signal(str, object)

    def __init__(self, runner: Any, control: Any = None, anchor: Optional[Callable[[], Optional[QWidget]]] = None,
                 progress: Optional[Callable[[], str]] = None, bus: Any = None) -> None:
        super().__init__(None)
        self.runner = runner
        if control is None:
            from nikki.agent import control as control_mod

            control = control_mod
        self._control = control
        self._anchor = anchor
        self._progress = progress or (lambda: "")
        self._explicit_bus = bus
        self._listening_bus: Any = None
        self._feed_active = False
        self._feed_text = ""
        self.setObjectName("taskChip")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        m = mat.M
        self.setStyleSheet(
            f"#taskChip {{ background: {m['high']}; border: 1px solid {m['ov']}; border-radius: 16px; }}"
            f"QLabel {{ color: {m['on']}; font-size: 12px; }}"
            f"QLineEdit {{ background: {m['highest']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 10px; padding: 3px 8px; font-size: 12px; }}"
            f"QPushButton {{ background: {m['highest']}; color: {m['on']}; border: none; border-radius: 12px; padding: 4px 10px; font-size: 12px; }}"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(8)
        self.label = QLabel("")
        self.label.setMinimumWidth(180)
        self.label.setMaximumWidth(320)
        row.addWidget(self.label, 1)
        self.steer_edit = QLineEdit()
        self.steer_edit.setPlaceholderText("Steer task…")
        self.steer_edit.setMaximumWidth(150)
        self.steer_edit.returnPressed.connect(self.send_steer)
        self.steer_btn = QPushButton("Steer")
        self.steer_btn.clicked.connect(self.send_steer)
        row.addWidget(self.steer_edit)
        row.addWidget(self.steer_btn)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self._stop_current)
        row.addWidget(self.pause_btn)
        row.addWidget(self.stop_btn)
        self._event.connect(self._on_event)
        self._bus_event.connect(self._on_bus_event)
        if runner is not None and hasattr(runner, "add_listener"):
            runner.add_listener(self._event.emit)
        self._linger = QTimer(self)
        self._linger.setSingleShot(True)
        self._linger.timeout.connect(self.hide)
        self._connect_bus()
        self.refresh()

    def _connect_bus(self) -> None:
        bus = self._explicit_bus
        if bus is None and self._anchor is not None:
            bubble = self._anchor()
            if bubble is not None:
                bus = getattr(bubble, "bus", None) or getattr(getattr(bubble, "worker", None), "bus", None)
        if bus is None or bus is self._listening_bus or not hasattr(bus, "subscribe"):
            return
        chip_ref = weakref.ref(self)
        for ev_name in ("everyday_steps", "planner_step", "agent_task"):
            def _cb(_n=ev_name, **payload) -> None:
                chip = chip_ref()
                if chip is not None:
                    try:
                        chip._bus_event.emit(_n, payload)
                    except RuntimeError:
                        pass

            bus.subscribe(ev_name, _cb)
        self._listening_bus = bus

    def send_steer(self) -> bool:
        text = self.steer_edit.text().strip()
        if not text:
            return False
        ok = False
        if hasattr(self._control, "steer"):
            ok, _msg = self._control.steer(text)
        if not ok and self.runner is not None and getattr(self.runner, "active", False) and getattr(self.runner, "task_type", "") == "research":
            if hasattr(self.runner, "_steer"):
                self.runner._steer.append(text[:200])
            notes = getattr(self.runner, "steer_notes", None)
            if isinstance(notes, list):
                notes.append(text[:200])
            else:
                try:
                    self.runner.steer_notes = [text[:200]]
                except Exception:
                    pass
            if getattr(self.runner, "_pause", None) is not None and self.runner._pause.is_set() and not getattr(self.runner, "pending_approval", None):
                self.runner.resume()
            ok = True
        if ok:
            self.steer_edit.clear()
            self.refresh()
        return bool(ok)

    def _stop_current(self) -> None:
        view = self.runner.view() if self.runner is not None and getattr(self.runner, "task_id", None) else None
        if (view or {}).get("status") in _ACTIVE:
            self._control.stop()
        elif self._feed_active:
            if hasattr(self._control, "stop_everything"):
                self._control.stop_everything(via="chip")
            self._feed_active = False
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

    @Slot(str, object)
    def _on_bus_event(self, name: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        if name == "everyday_steps":
            ev_type = payload.get("type")
            if ev_type == "started":
                steps = list(payload.get("steps") or [])
                self._feed_active = True
                self._feed_text = f"Step 1 of {len(steps)}: {steps[0]}" if steps else "Working…"
            elif ev_type == "step":
                idx = int(payload.get("index", 0)) + 1
                total = int(payload.get("total", idx))
                cmd = str(payload.get("command") or "")
                self._feed_active = True
                self._feed_text = f"Step {idx} of {total}: {cmd}"
            elif ev_type == "finished":
                results = list(payload.get("results") or [])
                self._feed_active = False
                self._feed_text = "Stopped" if any(r == "failed" for r in results) else "Done"
        elif name == "planner_step":
            summary = str(payload.get("summary") or payload.get("command") or payload.get("tool") or "").strip()
            if payload.get("finished"):
                self._feed_active = False
                self._feed_text = "Done"
            elif summary:
                self._feed_active = True
                self._feed_text = summary
        elif name == "agent_task":
            runner_tid = getattr(self.runner, "task_id", None) if self.runner is not None else None
            if runner_tid and payload.get("task_id") == runner_tid:
                return
            if payload.get("type") == "finished":
                self._feed_active = False
                self._feed_text = "Done"
            elif payload.get("type") == "step":
                self._feed_active = True
                self._feed_text = str(payload.get("summary") or payload.get("tool") or "Working…")
        self.refresh()

    def refresh(self) -> None:
        self._connect_bus()
        view = self.runner.view() if self.runner is not None and getattr(self.runner, "task_id", None) else None
        status = (view or {}).get("status")
        if status in _ACTIVE:
            self.label.setText(chip_text(view, self._progress() if status == "running" else ""))
            self.pause_btn.setText("Resume" if status == "paused" else "Pause")
            self._linger.stop()
            self.pause_btn.setVisible(True)
            self.stop_btn.setVisible(True)
            self.steer_edit.setEnabled(True)
            self.steer_btn.setEnabled(True)
            self.steer_edit.setVisible(True)
            self.steer_btn.setVisible(True)
            self._place()
            if not self.isVisible():
                self.show()
            return
        if self._feed_active:
            self.label.setText(self._feed_text[:70] if len(self._feed_text) <= 70 else self._feed_text[:69] + "…")
            self._linger.stop()
            self.pause_btn.setVisible(False)
            self.steer_edit.setVisible(False)
            self.steer_btn.setVisible(False)
            self.stop_btn.setVisible(True)
            self._place()
            if not self.isVisible():
                self.show()
            return
        if status:
            self.label.setText(chip_text(view, ""))
            self.pause_btn.setText("Resume" if status == "paused" else "Pause")
        elif self._feed_text:
            self.label.setText(self._feed_text)
        else:
            self.label.setText("")
        self.steer_edit.setEnabled(False)
        self.steer_btn.setEnabled(False)
        self.steer_edit.setVisible(False)
        self.steer_btn.setVisible(False)
        if self.isVisible() and not self._linger.isActive():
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
