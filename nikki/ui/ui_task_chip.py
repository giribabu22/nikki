"""Floating Skydive Live Control HUD (upgraded TaskChip).

Shows running task progress with Pause/Resume, Stop, inline Steer, Mic-Mute
toggle, Screen-Live / sensitive-window status badge, mouse-override feedback,
and a Pinned mode (persisted in NIKKI_HUD_PINNED) so users can keep the live
control pill on-screen between tasks.
"""
from __future__ import annotations

import os
import threading
import weakref
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from nikki.agent.milestones import chip_text
from nikki.ui import ui_material as mat

_ACTIVE = ("created", "planning", "running", "waiting_approval", "paused", "verifying")


def _get_bool_setting(name: str, default: bool) -> bool:
    try:
        from nikki.core import settings

        if name in settings.SETTINGS:
            return settings.get_bool(name)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_task_chip:30", _nikki_exc)
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _save_setting(name: str, value: object) -> None:
    try:
        from nikki.core import settings

        settings.save(name, value)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_task_chip:43", _nikki_exc)


class TaskChip(QFrame):
    _event = Signal(object)
    _bus_event = Signal(str, object)

    def __init__(
        self,
        runner: Any,
        control: Any = None,
        anchor: Optional[Callable[[], Optional[QWidget]]] = None,
        progress: Optional[Callable[[], str]] = None,
        bus: Any = None,
        state: Any = None,
    ) -> None:
        super().__init__(None)
        self.runner = runner
        if control is None:
            from nikki.agent import control as control_mod

            control = control_mod
        self._control = control
        self._anchor = anchor
        self._progress = progress or (lambda: "")
        self._explicit_bus = bus
        self._explicit_state = state
        self._listening_bus: Any = None
        self._subscribed_runner: Any = None
        self._feed_active = False
        self._feed_text = ""

        self._pinned = _get_bool_setting("NIKKI_HUD_PINNED", False)
        self._muted = False
        self._screen_live = False
        self._screen_source = ""
        self._screen_detail = ""
        self._sensitive_info: dict[str, Any] | None = None
        self._mouse_override = False
        self._override_resume_s = 0.0
        self._active_app = ""
        self._dismissed = False
        self._dismissed_task_id: Optional[str] = None
        self._dismissed_feed = False
        self._last_task_id: Optional[str] = None

        self.setObjectName("taskChip")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        m = mat.M
        self.setStyleSheet(
            f"#taskChip {{ background: {m['high']}; border: 1px solid {m['ov']}; border-radius: 16px; }}"
            f"QLabel {{ color: {m['on']}; font-size: 12px; }}"
            f"#screenBadge {{ background: {m['highest']}; color: {m['onv']}; border: 1px solid {m['ov']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            f"#appBadge {{ background: {m['blue_c']}; color: {m['blue']}; border: 1px solid {m['blue']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            f"#statusBadge {{ background: {m['highest']}; color: {m['onv']}; border: 1px solid {m['ov']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            f"#approvalBadge {{ background: {m['amber_c']}; color: {m['amber']}; border: 1px solid {m['amber']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            f"#overrideBadge {{ background: {m['amber_c']}; color: {m['amber']}; border: 1px solid {m['amber']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            f"QLineEdit {{ background: {m['highest']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 10px; padding: 3px 8px; font-size: 12px; }}"
            f"QPushButton {{ background: {m['highest']}; color: {m['on']}; border: 1px solid transparent; border-radius: 12px; padding: 4px 10px; font-size: 12px; }}"
            f"QPushButton:checked {{ background: {m['primary']}; color: {m['on_primary']}; font-weight: 600; }}"
            f"QPushButton#muteBtn:checked {{ background: {m['red_c']}; color: {m['red']}; border: 1px solid {m['red']}; font-weight: 600; }}"
            f"QPushButton#stopBtn {{ background: {m['red_c']}; color: {m['red']}; border: 1px solid {m['red']}; font-weight: 600; }}"
            f"QPushButton#closeBtn {{ background: transparent; color: {m['onv']}; border: 1px solid {m['ov']}; border-radius: 11px; padding: 2px 7px; font-size: 12px; font-weight: 700; }}"
            f"QPushButton#closeBtn:hover {{ background: {m['highest']}; color: {m['on']}; }}"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(6)

        self.app_badge = QLabel("")
        self.app_badge.setObjectName("appBadge")
        self.app_badge.setVisible(False)
        row.addWidget(self.app_badge)

        self.status_badge = QLabel("Ready")
        self.status_badge.setObjectName("statusBadge")
        self.status_badge.setVisible(False)
        row.addWidget(self.status_badge)

        self.approval_badge = QLabel("Approval needed")
        self.approval_badge.setObjectName("approvalBadge")
        self.approval_badge.setVisible(False)
        row.addWidget(self.approval_badge)

        self.screen_badge = QLabel("Screen Off")
        self.screen_badge.setObjectName("screenBadge")
        self.screen_badge.setVisible(False)
        row.addWidget(self.screen_badge)

        self.override_badge = QLabel("")
        self.override_badge.setObjectName("overrideBadge")
        self.override_badge.setVisible(False)
        row.addWidget(self.override_badge)

        self.label = QLabel("")
        self.label.setMinimumWidth(140)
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
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.setToolTip("Stop the currently running task")
        self.stop_btn.clicked.connect(self._stop_current)
        row.addWidget(self.pause_btn)
        row.addWidget(self.stop_btn)

        self.mute_btn = QPushButton("Mic On")
        self.mute_btn.setObjectName("muteBtn")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setAccessibleName("Toggle microphone mute")
        self.mute_btn.setToolTip("Mute or unmute Nikki's microphone")
        self.mute_btn.clicked.connect(self._toggle_mute)
        row.addWidget(self.mute_btn)

        self.pin_btn = QPushButton("Pin")
        self.pin_btn.setObjectName("pinBtn")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self._pinned)
        self.pin_btn.setAccessibleName("Pin Live Control HUD")
        self.pin_btn.setToolTip("Keep the Live Control HUD visible between tasks")
        self.pin_btn.toggled.connect(self._on_pin_toggled)
        row.addWidget(self.pin_btn)

        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("closeBtn")
        self.close_btn.setAccessibleName("Close live bar")
        self.close_btn.setToolTip("Close bar (does not stop Nikki or cancel running tasks)")
        self.close_btn.clicked.connect(self.dismiss)
        row.addWidget(self.close_btn)

        self._event.connect(self._on_event)
        self._bus_event.connect(self._on_bus_event)
        self._attach_runner(runner)

        self._linger = QTimer(self)
        self._linger.setSingleShot(True)
        self._linger.timeout.connect(self._on_linger_timeout)

        self._override_timer = QTimer(self)
        self._override_timer.setSingleShot(True)
        self._override_timer.timeout.connect(self._clear_mouse_override)

        self._connect_bus()
        self._sync_initial_state()
        self.refresh()

    def _attach_runner(self, runner: Any) -> None:
        self.runner = runner
        if runner is not None and runner is not self._subscribed_runner and hasattr(runner, "add_listener"):
            runner.add_listener(self._event.emit)
            self._subscribed_runner = runner

    def set_runner(self, runner: Any, progress: Optional[Callable[[], str]] = None) -> None:
        if progress is not None:
            self._progress = progress
        self._attach_runner(runner)
        self.refresh()

    def _resolve_bus(self) -> Any:
        bus = self._explicit_bus
        if bus is None and self._anchor is not None:
            bubble = self._anchor()
            if bubble is not None:
                bus = getattr(bubble, "bus", None) or getattr(getattr(bubble, "worker", None), "bus", None)
        if bus is None:
            state = self._resolve_state()
            if state is not None:
                bus = getattr(state, "bus", None)
        return bus

    def _resolve_state(self) -> Any:
        if self._explicit_state is not None:
            return self._explicit_state
        ctrl_state = getattr(self._control, "_wired_state", None)
        if ctrl_state is not None and hasattr(ctrl_state, "muted"):
            return ctrl_state
        if self._anchor is not None:
            bubble = self._anchor()
            if bubble is not None:
                st = getattr(getattr(bubble, "worker", None), "state", None)
                if st is not None:
                    return st
        bubble = _bubble()
        if bubble is not None:
            return getattr(getattr(bubble, "worker", None), "state", None)
        return None

    def _sync_initial_state(self) -> None:
        st = self._resolve_state()
        if st is not None and hasattr(st, "muted"):
            self._muted = bool(getattr(st, "muted", False))
        self._sync_mute_button()
        self._sync_pin_button()
        self._sync_screen_badge()

    def _connect_bus(self) -> None:
        bus = self._resolve_bus()
        if bus is None or bus is self._listening_bus or not hasattr(bus, "subscribe"):
            return
        chip_ref = weakref.ref(self)
        events = (
            "everyday_steps",
            "planner_step",
            "agent_task",
            "mute_changed",
            "screen_visibility_changed",
            "sensitive_window",
            "mouse_override",
            "kill_switch_triggered",
            "hud_pin_changed",
            "hud_show_requested",
            "session_context_changed",
            "live_session_changed",
        )
        for ev_name in events:
            def _cb(_n=ev_name, **payload) -> None:
                chip = chip_ref()
                if chip is not None:
                    try:
                        chip._bus_event.emit(_n, payload)
                    except RuntimeError:
                        pass

            bus.subscribe(ev_name, _cb)
        self._listening_bus = bus

    def dismiss(self) -> None:
        """Hide the live bar without terminating Nikki or cancelling tasks."""
        view = self.runner.view() if self.runner is not None and getattr(self.runner, "task_id", None) else None
        self._dismissed = True
        self._dismissed_task_id = str((view or {}).get("task_id") or "") or None
        self._dismissed_feed = self._feed_active
        self._linger.stop()
        self.hide()
        bus = self._resolve_bus()
        if bus is not None and hasattr(bus, "publish"):
            try:
                bus.publish("hud_dismissed", task_id=self._dismissed_task_id or "")
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_task_chip:294", _nikki_exc)

    def reopen(self) -> None:
        """Explicitly show the live bar again after dismissal."""
        self._dismissed = False
        self._dismissed_task_id = None
        self._dismissed_feed = False
        self._linger.stop()
        self.refresh()
        self._place()
        if not self.isVisible():
            self.show()

    def _on_linger_timeout(self) -> None:
        if not self._pinned and not self._dismissed:
            self.hide()

    def _clear_mouse_override(self) -> None:
        self._mouse_override = False
        self._override_resume_s = 0.0
        self.override_badge.setVisible(False)
        self.override_badge.setText("")
        self.refresh()

    def _on_pin_toggled(self, checked: bool) -> None:
        self.set_pinned(checked, persist=True)

    def set_pinned(self, pinned: bool, *, persist: bool = True) -> None:
        pinned = bool(pinned)
        changed = self._pinned != pinned
        self._pinned = pinned
        self._sync_pin_button()
        if persist:
            _save_setting("NIKKI_HUD_PINNED", pinned)
        if pinned:
            self._dismissed = False
            self._dismissed_task_id = None
            self._linger.stop()
        elif changed and not self._has_active_work():
            self._linger.stop()
            self.hide()
            return
        self.refresh()

    def _sync_pin_button(self) -> None:
        self.pin_btn.blockSignals(True)
        self.pin_btn.setChecked(self._pinned)
        self.pin_btn.setText("Pinned" if self._pinned else "Pin")
        self.pin_btn.blockSignals(False)

    def _toggle_mute(self) -> None:
        state = self._resolve_state()
        if state is not None and hasattr(state, "muted"):
            new_muted = not bool(getattr(state, "muted", False))
            state.muted = new_muted
            if hasattr(state, "focus_until"):
                state.focus_until = None
            if not new_muted and hasattr(state, "muted_by_meeting"):
                state.muted_by_meeting = False
        else:
            new_muted = not self._muted
        self._muted = new_muted
        self._sync_mute_button()
        bus = self._resolve_bus()
        if bus is not None and hasattr(bus, "publish"):
            try:
                bus.publish("mute_changed", muted=new_muted)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_task_chip:362", _nikki_exc)

    def _sync_mute_button(self) -> None:
        self.mute_btn.blockSignals(True)
        self.mute_btn.setChecked(self._muted)
        self.mute_btn.setText("Mic Off" if self._muted else "Mic On")
        self.mute_btn.blockSignals(False)

    def _sync_screen_badge(self) -> None:
        m = mat.M
        info = self._sensitive_info
        if info and info.get("sensitive"):
            app = str(info.get("app") or "").strip()
            blocked = bool(info.get("blocked", False))
            reason = str(info.get("reason") or info.get("category") or "Sensitive window").strip()
            if blocked:
                text = f"Blocked: {app}" if app else "Sensitive (Blocked)"
                bg, fg, border = m["red_c"], m["red"], m["red"]
            else:
                text = f"Sensitive: {app}" if app else "Sensitive Window"
                bg, fg, border = m["amber_c"], m["amber"], m["amber"]
            self.screen_badge.setText(text)
            self.screen_badge.setToolTip(reason)
            self.screen_badge.setStyleSheet(
                f"#screenBadge {{ background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            )
            self.screen_badge.setVisible(True)
            return

        if self._screen_live:
            src = f" ({self._screen_source})" if self._screen_source else ""
            self.screen_badge.setText(f"Screen Live{src}")
            self.screen_badge.setToolTip(self._screen_detail or "Nikki is currently viewing or driving the screen")
            self.screen_badge.setStyleSheet(
                f"#screenBadge {{ background: {m['green_c']}; color: {m['green']}; border: 1px solid {m['green']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            )
            self.screen_badge.setVisible(True)
            return

        self.screen_badge.setText("Screen Off")
        self.screen_badge.setToolTip("No active screen capture or browser observation")
        self.screen_badge.setStyleSheet(
            f"#screenBadge {{ background: {m['highest']}; color: {m['onv']}; border: 1px solid {m['ov']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
        )
        self.screen_badge.setVisible(self._pinned)

    def _sync_override_badge(self) -> None:
        if self._mouse_override:
            secs = f" ({self._override_resume_s:.0f}s)" if self._override_resume_s > 0 else ""
            self.override_badge.setText(f"Mouse override{secs}")
            self.override_badge.setToolTip("Human cursor movement detected; agent paused briefly")
            self.override_badge.setVisible(True)
        else:
            self.override_badge.setText("")
            self.override_badge.setVisible(False)

    def _has_active_work(self) -> bool:
        view = self.runner.view() if self.runner is not None and getattr(self.runner, "task_id", None) else None
        return (view or {}).get("status") in _ACTIVE or self._feed_active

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
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("ui.ui_task_chip:439", _nikki_exc)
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
        if isinstance(event, dict):
            ev_type = event.get("type")
            if ev_type in ("mouse_override", "sensitive_window"):
                self._on_bus_event(ev_type, event)
                return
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
        elif name == "mute_changed":
            self._muted = bool(payload.get("muted", False))
            self._sync_mute_button()
            return
        elif name == "screen_visibility_changed":
            self._screen_live = bool(payload.get("live", False))
            self._screen_source = str(payload.get("source") or "").strip()
            self._screen_detail = str(payload.get("detail") or "").strip()
            self._sync_screen_badge()
            if self._dismissed:
                return
            if self._screen_live and not self.isVisible():
                self._linger.stop()
                self._place()
                self.show()
                return
            if self._screen_live:
                self._linger.stop()
                return
        elif name == "sensitive_window":
            if bool(payload.get("sensitive", False)):
                self._sensitive_info = dict(payload)
            else:
                self._sensitive_info = None
            self._sync_screen_badge()
            if self._dismissed:
                return
            if self._sensitive_info:
                self._linger.stop()
                if not self.isVisible():
                    self._place()
                    self.show()
                return
        elif name == "live_session_changed":
            s_state = str(payload.get("session_state") or "").strip()
            narration = str(payload.get("last_narration") or "").strip()
            self._live_session_state = s_state
            self._live_session_narration = narration
            if narration and self._feed_active:
                self._feed_text = narration
                if hasattr(self, "_label"):
                    self._label.setText(narration[:80])
            return
        elif name == "mouse_override":
            paused = bool(payload.get("paused", False))
            self._override_timer.stop()
            if paused:
                self._mouse_override = True
                try:
                    self._override_resume_s = max(0.0, float(payload.get("resume_in_s") or 0.0))
                except (TypeError, ValueError):
                    self._override_resume_s = 0.0
                if self._override_resume_s > 0:
                    self._override_timer.start(int(round(self._override_resume_s * 1000)) + 250)
            else:
                self._mouse_override = False
                self._override_resume_s = 0.0
            self._sync_override_badge()
        elif name == "kill_switch_triggered":
            self._feed_active = False
            self._feed_text = "Stopped"
            self._mouse_override = False
            self._override_resume_s = 0.0
            self._override_timer.stop()
            self._sync_override_badge()
        elif name == "hud_pin_changed":
            self.set_pinned(bool(payload.get("pinned", False)), persist=False)
            return
        elif name == "hud_show_requested":
            self.reopen()
            return
        elif name == "session_context_changed":
            self._active_app = str(payload.get("active_app") or "").strip()
            self._sync_app_badge()
            return
        self.refresh()

    def _sync_app_badge(self) -> None:
        if not self._active_app:
            try:
                from nikki.agent import session_tracker

                s = session_tracker.shared().active()
                if s is not None and s.status != "closed":
                    self._active_app = s.display_name
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_task_chip:598", _nikki_exc)
        if self._active_app:
            self.app_badge.setText(self._active_app)
            self.app_badge.setToolTip(f"Active app session: {self._active_app}")
            self.app_badge.setVisible(True)
        else:
            self.app_badge.setText("")
            self.app_badge.setVisible(False)

    def _sync_status_badges(self, status: Optional[str], view: Optional[dict]) -> None:
        m = mat.M
        labels = {
            "created": ("Starting", m["highest"], m["on"], m["ov"]),
            "planning": ("Planning", m["blue_c"], m["blue"], m["blue"]),
            "running": ("Working", m["green_c"], m["green"], m["green"]),
            "waiting_approval": ("Approval", m["amber_c"], m["amber"], m["amber"]),
            "paused": ("Paused", m["pink_c"], m["pink"], m["pink"]),
            "verifying": ("Checking", m["blue_c"], m["blue"], m["blue"]),
            "completed": ("Done", m["green_c"], m["green"], m["green"]),
            "failed": ("Failed", m["red_c"], m["red"], m["red"]),
            "cancelled": ("Cancelled", m["highest"], m["onv"], m["ov"]),
        }
        if status and status in labels:
            text, bg, fg, border = labels[status]
            self.status_badge.setText(text)
            self.status_badge.setStyleSheet(
                f"#statusBadge {{ background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            )
            self.status_badge.setVisible(True)
        elif self._feed_active:
            self.status_badge.setText("Working")
            self.status_badge.setStyleSheet(
                f"#statusBadge {{ background: {m['green_c']}; color: {m['green']}; border: 1px solid {m['green']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            )
            self.status_badge.setVisible(True)
        elif self._pinned:
            self.status_badge.setText("Ready")
            self.status_badge.setStyleSheet(
                f"#statusBadge {{ background: {m['highest']}; color: {m['onv']}; border: 1px solid {m['ov']}; border-radius: 10px; padding: 2px 8px; font-size: 11px; font-weight: 600; }}"
            )
            self.status_badge.setVisible(True)
        else:
            self.status_badge.setVisible(False)

        if status == "waiting_approval":
            reason = str((view or {}).get("reason") or "Approve or decline in the dialog or by voice.")
            self.approval_badge.setText("Approval needed")
            self.approval_badge.setToolTip(reason)
            self.approval_badge.setVisible(True)
        else:
            self.approval_badge.setVisible(False)

    def refresh(self) -> None:
        self._connect_bus()
        st = self._resolve_state()
        if st is not None and hasattr(st, "muted"):
            self._muted = bool(getattr(st, "muted", False))
        self._sync_mute_button()
        self._sync_pin_button()
        self._sync_screen_badge()
        self._sync_override_badge()
        self._sync_app_badge()

        view = self.runner.view() if self.runner is not None and getattr(self.runner, "task_id", None) else None
        task_id = str((view or {}).get("task_id") or "") or None
        status = (view or {}).get("status")
        # A brand-new task clears dismissal from a previous task.
        if task_id and task_id != self._last_task_id:
            if self._dismissed and self._dismissed_task_id != task_id:
                self._dismissed = False
                self._dismissed_task_id = None
            self._last_task_id = task_id

        self._sync_status_badges(status, view)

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
            if self._dismissed:
                return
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
            if self._dismissed and self._dismissed_feed:
                return
            self._dismissed = False
            self._dismissed_feed = False
            self._place()
            if not self.isVisible():
                self.show()
            return
        if status:
            self.label.setText(chip_text(view, ""))
            self.pause_btn.setText("Resume" if status == "paused" else "Pause")
        elif self._feed_text:
            self.label.setText(self._feed_text)
        elif self._mouse_override:
            self.label.setText("Mouse override — paused")
        elif self._pinned:
            self.label.setText("Live HUD · Ready")
        else:
            self.label.setText("")

        self.steer_edit.setEnabled(False)
        self.steer_btn.setEnabled(False)
        self.steer_edit.setVisible(False)
        self.steer_btn.setVisible(False)
        self.pause_btn.setVisible(False)
        self.stop_btn.setVisible(False)

        if self._dismissed:
            return

        if self._pinned or self._mouse_override:
            self._linger.stop()
            self._place()
            if not self.isVisible():
                self.show()
            return

        if self.isVisible() and not self._linger.isActive():
            self._linger.start(4000)

    def closeEvent(self, event) -> None:
        self._linger.stop()
        self._override_timer.stop()
        super().closeEvent(event)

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
        if self.chip is not None:
            if self.chip.runner is runner:
                self.chip.refresh()
                return
            self.chip.set_runner(runner, progress)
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


def sync_pinned_hud(pinned: bool | None = None) -> bool:
    """Ensure the floating HUD chip exists and reflects NIKKI_HUD_PINNED."""
    global _installer
    app = QApplication.instance()
    if app is None:
        return False
    if pinned is None:
        pinned = _get_bool_setting("NIKKI_HUD_PINNED", False)
    with _lock:
        if _installer is None:
            if not pinned:
                return False
            _installer = _Installer()
            _installer.moveToThread(app.thread())
    if _installer.chip is None and pinned:
        _installer.request.emit(None, None)
    if _installer.chip is not None:
        _installer.chip.set_pinned(bool(pinned), persist=False)
    return True


def show_live_bar(runner: Any = None, progress: Optional[Callable[[], str]] = None) -> bool:
    """Explicitly open or reopen the single floating Screen Live Bar."""
    global _installer
    app = QApplication.instance()
    if app is None:
        return False
    with _lock:
        if _installer is None:
            _installer = _Installer()
            _installer.moveToThread(app.thread())
    if _installer.chip is None:
        if runner is None:
            try:
                from nikki.agent import task_runner

                runner = task_runner.peek()
            except Exception:
                runner = None
        _installer.request.emit(runner, progress)
        app.processEvents()
    if _installer.chip is not None:
        if runner is not None and _installer.chip.runner is not runner:
            _installer.chip.set_runner(runner, progress)
        _installer.chip.reopen()
        return True
    return False


def hide_live_bar() -> bool:
    """Dismiss the floating Screen Live Bar without stopping tasks or Nikki."""
    if _installer is None or _installer.chip is None:
        return False
    _installer.chip.dismiss()
    return True


def is_live_bar_visible() -> bool:
    return bool(_installer is not None and _installer.chip is not None and _installer.chip.isVisible())


def live_session_status() -> dict[str, Any]:
    """Return the unified LiveComputerSession snapshot for the Screen Live Bar."""
    try:
        from nikki.agent.live_session import shared_session

        return shared_session().snapshot()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_task_chip:872", _nikki_exc)
        return {"state": "IDLE", "modality": "text", "active_app": "", "last_narration": ""}
